#!/usr/bin/env python3
"""确定性合成夹具生成器（脱敏，无患者可识别明细）。

用途：给召回/规模/冲突三组基准提供**同一份可复现**的输入。所有随机性都来自
一个 ``random.Random(seed)``；同一种子、同一规模参数，产出逐字节一致，
manifest 里的 sha256 也一致。

覆盖的脏数据/边界（都是合成值，不含真实患者信息）：

- 生僻字（龘/靐/麤/鱻，均在 CJK 统一表意文字区，可被 index.lexical 切词）；
- GBK/UTF-8 混编：JSON 统一用 ``ensure_ascii=True`` 写成 ``\\uXXXX`` 转义，
  同一份记录里既有中文也有数值/单位，模拟院内两种编码拼接后的结果；
- 超长字段：若干条正文长度数千字，验证索引与报告不被撑爆；
- 空值脏行：value/unit/title/quote_hash 为空，验证降级不抛异常。

按固定规则注入两类时间口径冲突，供 ``eval_conflicts.py`` 评测：

1. ``unit_mismatch``：同 item_code（GLU）两种单位 mg/dL 与 g/L，不做换算；
2. ``narrated_vs_sampled``：叙述含「昨日」指向 D 日，采样早 3 天（D-3）。

三源字段清单（与 ingest/readers.py 的出站解析字段对齐）：

- EMR: doc_id, patient_ref, visit_no, source, source_type, authored_at, title, body_text
- LIS: doc_id(result_id), patient_ref, visit_no, source, item_code, value, unit, sampled_at, abnormal_flag
- RIS: doc_id(report_id), patient_ref, visit_no, source, modality, exam_no, body_text, reported_at

用法::

    PYTHONPATH=src python3 scripts/make_fixtures.py --out data/fixtures --patients 200 --docs 800 --seed 42
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
_HERE = Path(__file__).resolve().parent
# 让本脚本既能直接运行，也能被 tests/benchmarks import
for _p in (ROOT / "src", _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from consult_evidence.common import make_timepoint, sha256_text  # noqa: E402
from consult_evidence.types import (  # noqa: E402
    BASIS_NARRATED,
    BASIS_REPORTED,
    BASIS_SAMPLED,
    SOURCE_EMR,
    SOURCE_LIS,
    SOURCE_RIS,
    NormalizedRecord,
    ParsedSection,
    SourceRef,
)

# ---- 三源字段清单（供 --help 展示，也与落盘字段一一对应）----
EMR_FIELDS = ("doc_id", "patient_ref", "visit_no", "source", "source_type", "authored_at", "title", "body_text")
LIS_FIELDS = ("doc_id", "patient_ref", "visit_no", "source", "item_code", "value", "unit", "sampled_at", "abnormal_flag")
RIS_FIELDS = ("doc_id", "patient_ref", "visit_no", "source", "modality", "exam_no", "body_text", "reported_at")

# 脱敏临床短语（不含姓名/身份证/电话等可识别明细）
_CLINICAL_PHRASES: Tuple[str, ...] = (
    "持续性头痛伴恶心", "血压控制不佳需复诊", "血红蛋白明显下降", "右肺上叶磨玻璃结节",
    "空腹血糖偏高复查", "血清肌酐轻度升高", "胸闷气促活动后加重", "发热伴咳嗽咳痰",
    "腹部影像见异常占位", "心电图提示心房颤动", "白细胞计数偏高", "血小板计数减少",
    "尿蛋白阳性待查", "肝功能转氨酶升高", "左膝关节疼痛肿胀", "甲状腺功能减退随访",
    "睡眠障碍夜间憋醒", "餐后血糖波动较大", "冠脉造影显示狭窄", "脑部磁共振未见新发",
    "血钾偏低需补钾", "C反应蛋白升高", "术后切口愈合良好", "贫血相关指标复查",
    "慢性咳嗽病史询问", "腰背部酸痛活动受限", "心律不齐动态观察", "消化道出血风险",
    "类风湿因子阳性", "高密度脂蛋白偏低",
)
# 生僻字（均在 \u4e00-\u9fff 区间，index.lexical.tokenize 可切分）
_RARE_CHARS: Tuple[str, ...] = ("龘", "靐", "麤", "鱻", "龥", "齾")

# 时间基准（所有时间均为合成值）
_DAYS = ("2024-03", "2024-04", "2024-05", "2024-06")


def _patient_ref(i: int) -> str:
    """合成患者号：PAT-0001 起（仅为夹具标识，非真实患者）。"""
    return f"PAT-{i + 1:04d}"


def _visit_no(patient_idx: int, visit_seq: int) -> str:
    return f"V{patient_idx + 1:04d}-{visit_seq:02d}"


def _stamp(rng: random.Random) -> str:
    month = rng.choice(_DAYS)
    day = rng.randint(1, 28)
    hour = rng.randint(0, 23)
    minute = rng.randint(0, 59)
    return f"{month}-{day:02d}T{hour:02d}:{minute:02d}:00"


def _body(rng: random.Random, phrase: str, unique_token: str) -> str:
    """一段可被检索的病历正文：主题短语 + 唯一检索词 + 叙述口径。"""
    rare = rng.choice(_RARE_CHARS)
    return (
        f"主诉：{phrase}。现病史记载患者自述不适，{rare}（生僻字样例）。"
        f"检查指标 {unique_token} 已记录，建议结合临床进一步评估。"
    )


def generate(patients: int, docs: int, seed: int) -> Dict[str, Any]:
    """按给定规模与种子生成一份完整夹具，返回内存字典（不落盘）。

    Args:
        patients: 患者数（夹具标识数量），至少 1。
        docs: 文档总数，分配到三个 source；至少 3。
        seed: 随机种子。

    Returns:
        dict: 含 ``seed/patients/docs/records/conflicts/queries/manifest``。
              ``records`` 为 ``{EMR:[...], LIS:[...], RIS:[...]}``。
              ``conflicts`` 为注入的待评测冲突用例（含 expect_kind）。
              ``queries`` 为脱敏查询（含 target_doc_id 便于算命中率/MRR）。
    """
    rng = random.Random(seed)
    patients = max(1, int(patients))
    docs = max(3, int(docs))

    # 先把文档数确定性地分到三源（余数依次给 EMR/LIS/RIS）
    base, extra = divmod(docs, 3)
    quotas = {
        SOURCE_EMR: base + (1 if extra >= 1 else 0),
        SOURCE_LIS: base + (1 if extra >= 2 else 0),
        SOURCE_RIS: base,
    }
    per_source: Dict[str, List[Dict[str, Any]]] = {
        SOURCE_EMR: [], SOURCE_LIS: [], SOURCE_RIS: []
    }

    # 预生成每篇文档的主题与唯一检索词，保证 query 与 target 一一对应。
    # 用 qNNN 作为唯一 ascii 词：tokenize 后为独立词，FTS5 可精确命中且互不干扰。
    plans: List[Dict[str, Any]] = []
    for i in range(docs):
        plans.append(
            {
                "phrase": _CLINICAL_PHRASES[i % len(_CLINICAL_PHRASES)],
                "unique_token": f"q{i:04d}",
                "patient_idx": rng.randrange(patients),
                "visit_seq": rng.randint(1, 3),
            }
        )

    counters = {SOURCE_EMR: 0, SOURCE_LIS: 0, SOURCE_RIS: 0}

    for i, plan in enumerate(plans):
        source = (
            SOURCE_EMR if counters[SOURCE_EMR] < quotas[SOURCE_EMR]
            else SOURCE_LIS if counters[SOURCE_LIS] < quotas[SOURCE_LIS]
            else SOURCE_RIS
        )
        counters[source] += 1
        seq = counters[source]
        doc_id = f"{source}-{seq:05d}"
        patient_ref = _patient_ref(plan["patient_idx"])
        visit_no = _visit_no(plan["patient_idx"], plan["visit_seq"])
        body = _body(rng, plan["phrase"], plan["unique_token"])
        stamp = _stamp(rng)
        # 少量超长字段、少量空值脏行（固定规则，不用随机分支影响可复现）
        overlong = (i % 197 == 0)
        dirty = (i % 89 == 0)
        if overlong:
            body = body + "。" + ("长期随访记录" * 600)

        if source == SOURCE_EMR:
            per_source[source].append(
                {
                    "doc_id": doc_id,
                    "patient_ref": patient_ref,
                    "visit_no": visit_no,
                    "source": SOURCE_EMR,
                    "source_type": "病程记录",
                    "authored_at": stamp,
                    "title": "" if dirty else f"病程记录-{plan['phrase'][:4]}",
                    "body_text": body,
                    "_plan_index": i,
                }
            )
        elif source == SOURCE_LIS:
            per_source[source].append(
                {
                    "doc_id": doc_id,
                    "patient_ref": patient_ref,
                    "visit_no": visit_no,
                    "source": SOURCE_LIS,
                    "item_code": ("GLU" if i % 3 == 0 else "HGB"),
                    "value": "" if dirty else str(rng.randint(60, 180)),
                    "unit": "" if dirty else ("mg/dL" if i % 5 == 0 else "g/L"),
                    "sampled_at": stamp,
                    "abnormal_flag": "" if dirty else rng.choice(("N", "H", "L")),
                    "_plan_index": i,
                }
            )
        else:
            per_source[source].append(
                {
                    "doc_id": doc_id,
                    "patient_ref": patient_ref,
                    "visit_no": visit_no,
                    "source": SOURCE_RIS,
                    "modality": rng.choice(("CT", "MR", "US")),
                    "exam_no": f"EX{i:05d}",
                    "body_text": body,
                    "reported_at": stamp,
                    "_plan_index": i,
                }
            )

    # ---- 注入时间口径冲突（固定规则，不依赖随机）----
    conflicts: List[Dict[str, Any]] = _build_conflict_cases()

    # ---- 脱敏查询：从每篇文档取「主题短语 + 唯一词」，target 即该文档 ----
    # 取前 64 篇（保证 recall≥30、scale≥50 都有足够样本）
    # _plan_index 在文档创建时已记录，按它可精确定位 target 与唯一检索词。
    by_plan_index: Dict[int, str] = {}
    for records in per_source.values():
        for rec in records:
            by_plan_index[int(rec["_plan_index"])] = rec["doc_id"]
            if rec["source"] == SOURCE_LIS:
                # LIS 无正文，补唯一检索词（仅夹具内部使用；to_normalized 会
                # 把它并入正文以便 FTS5 命中）。
                rec["_search_hint"] = plans[int(rec["_plan_index"])]["unique_token"]

    queries: List[Dict[str, str]] = []
    for plan in plans[:64]:
        idx = int(plan["unique_token"][1:])
        queries.append(
            {
                "query_id": f"Q{len(queries) + 1:03d}",
                "query": f"{plan['phrase']} {plan['unique_token']}",
                "target_doc_id": by_plan_index.get(idx, ""),
            }
        )

    # ---- manifest：计数 + sha256（对规范化内容整体取指纹）----
    counts = {src: len(per_source[src]) for src in (SOURCE_EMR, SOURCE_LIS, SOURCE_RIS)}
    canonical = json.dumps(
        {
            "EMR": per_source[SOURCE_EMR],
            "LIS": per_source[SOURCE_LIS],
            "RIS": per_source[SOURCE_RIS],
            "conflicts": conflicts,
            "queries": queries,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    manifest: Dict[str, Any] = {
        "seed": seed,
        "patients": patients,
        "docs": docs,
        "counts": counts,
        "total_docs": docs,
        "conflicts": len(conflicts),
        "queries": len(queries),
        "sha256": sha256_text(canonical),
        "field_lists": {
            SOURCE_EMR: list(EMR_FIELDS),
            SOURCE_LIS: list(LIS_FIELDS),
            SOURCE_RIS: list(RIS_FIELDS),
        },
        "encoding_note": "GBK/UTF-8 混编以 unicode 转义（ensure_ascii=True）形式落盘，不依赖本地编码",
    }

    return {
        "seed": seed,
        "patients": patients,
        "docs": docs,
        "records": per_source,
        "conflicts": conflicts,
        "queries": queries,
        "manifest": manifest,
    }


def _build_conflict_cases() -> List[Dict[str, Any]]:
    """构造两组注入冲突的可评测用例（values + sources + expect_kind）。

    只在内存里描述，不做临床判断；eval_conflicts 会送进真实的 detect_conflicts。
    """
    cases: List[Dict[str, Any]] = []

    # 1) 单位口径冲突：同 GLU，mg/dL 与 g/L，取值与出处齐全
    for i in range(15):
        left_doc = f"FIX-LIS-U{i + 1:02d}-L"
        right_doc = f"FIX-LIS-U{i + 1:02d}-R"
        values = [
            {
                "item_code": "GLU", "value": str(90 + i), "unit": "mg/dL",
                "source": SOURCE_LIS, "doc_id": left_doc,
                "offset": {"start": 0, "end": 12}, "quote_hash": f"u{i:02d}l",
                "sampled_at": f"2024-03-{i + 1:02d}T08:00:00",
            },
            {
                "item_code": "GLU", "value": f"{(90 + i) / 18:.1f}", "unit": "g/L",
                "source": SOURCE_LIS, "doc_id": right_doc,
                "offset": {"start": 0, "end": 12}, "quote_hash": f"u{i:02d}r",
                "sampled_at": f"2024-03-{i + 1:02d}T09:00:00",
            },
        ]
        sources = [
            SourceRef(SOURCE_LIS, left_doc, (0, 12), f"u{i:02d}l"),
            SourceRef(SOURCE_LIS, right_doc, (0, 12), f"u{i:02d}r"),
        ]
        cases.append(
            {
                "case_id": f"CU{i + 1:02d}", "expect_kind": "unit_mismatch",
                "values": values, "sources": [s.to_dict() for s in sources],
            }
        )

    # 2) 叙述 vs 采样：叙述含「昨日」指向 D 日，采样恰早 3 天
    for i in range(15):
        narrated_day = 10 + i
        sampled_day = narrated_day - 3
        left_doc = f"FIX-EMR-N{i + 1:02d}"
        right_doc = f"FIX-LIS-N{i + 1:02d}"
        values = [
            {
                "item_code": "GLU", "value": f"{6.0 + i * 0.1:.1f}", "unit": "mmol/L",
                "source": SOURCE_EMR, "doc_id": left_doc, "basis": BASIS_NARRATED,
                "text": "患者自述昨日血糖偏高", "narrated_at": f"2024-04-{narrated_day:02d}T08:00:00",
                "offset": {"start": 0, "end": 16}, "quote_hash": f"n{i:02d}l",
            },
            {
                "item_code": "GLU", "value": f"{5.9 + i * 0.1:.1f}", "unit": "mmol/L",
                "source": SOURCE_LIS, "doc_id": right_doc,
                "sampled_at": f"2024-04-{sampled_day:02d}T08:00:00",
                "offset": {"start": 0, "end": 12}, "quote_hash": f"n{i:02d}r",
            },
        ]
        sources = [
            SourceRef(SOURCE_EMR, left_doc, (0, 16), f"n{i:02d}l"),
            SourceRef(SOURCE_LIS, right_doc, (0, 12), f"n{i:02d}r"),
        ]
        cases.append(
            {
                "case_id": f"CN{i + 1:02d}", "expect_kind": "narrated_vs_sampled",
                "values": values, "sources": [s.to_dict() for s in sources],
            }
        )

    # 3) 干净对照集：同指标同单位、时间顺序正常、无相对时间词 -> 应零冲突
    for i in range(30):
        values = [
            {
                "item_code": "HGB", "value": str(120 + i), "unit": "g/L",
                "source": SOURCE_LIS, "doc_id": f"FIX-CLEAN-{i + 1:02d}-L",
                "sampled_at": f"2024-05-{i + 1:02d}T08:00:00",
                "offset": {"start": 0, "end": 12}, "quote_hash": f"c{i:02d}l",
            },
            {
                "item_code": "HGB", "value": str(118 + i), "unit": "g/L",
                "source": SOURCE_LIS, "doc_id": f"FIX-CLEAN-{i + 1:02d}-R",
                "sampled_at": f"2024-05-{i + 1:02d}T10:00:00",
                "offset": {"start": 0, "end": 12}, "quote_hash": f"c{i:02d}r",
            },
        ]
        sources = [
            SourceRef(SOURCE_LIS, values[0]["doc_id"], (0, 12), f"c{i:02d}l"),
            SourceRef(SOURCE_LIS, values[1]["doc_id"], (0, 12), f"c{i:02d}r"),
        ]
        cases.append(
            {
                "case_id": f"CK{i + 1:02d}", "expect_kind": "none",
                "values": values, "sources": [s.to_dict() for s in sources],
            }
        )
    return cases


def case_to_sources(case: Dict[str, Any]) -> List[SourceRef]:
    """把夹具里 dict 形式的出处还原为 SourceRef（供评测脚本调用）。"""
    out: List[SourceRef] = []
    for raw in case.get("sources", []):
        offset = raw.get("offset", {})
        out.append(
            SourceRef(
                source=raw.get("source", ""),
                doc_id=raw.get("doc_id", ""),
                offset=(int(offset.get("start", 0)), int(offset.get("end", 0))),
                quote_hash=raw.get("quote_hash", ""),
            )
        )
    return out


def to_normalized(record: Dict[str, Any]) -> NormalizedRecord:
    """把夹具记录转成 NormalizedRecord，供 IndexStore 直接 upsert。

    空值脏行保留空值，不填假值；LIS 的 ``_search_hint`` 合并进正文，
    使唯一检索词可被 FTS5 命中（脱敏合成词，非患者信息）。
    """
    source = record["source"]
    doc_id = record["doc_id"]
    patient_ref = record.get("patient_ref", "")
    visit_no = record.get("visit_no", "")
    if source == SOURCE_EMR:
        raw_time, basis, unit, value = record.get("authored_at", ""), BASIS_NARRATED, "", ""
        title, body = record.get("title", ""), record.get("body_text", "")
        source_type = "病程记录"
        item_code = ""
    elif source == SOURCE_LIS:
        raw_time, basis = record.get("sampled_at", ""), BASIS_SAMPLED
        unit, value = record.get("unit", ""), record.get("value", "")
        title = ""
        body = f"检验项目 {record.get('item_code', '')} {value} {unit} {record.get('_search_hint', '')}".strip()
        source_type = "检验结果"
        item_code = record.get("item_code", "")
    else:
        raw_time, basis, unit, value = record.get("reported_at", ""), BASIS_REPORTED, "", ""
        title = ""
        body = record.get("body_text", "")
        source_type = "影像报告"
        item_code = ""
    if not body.strip():
        # FTS5 contentless 表不接受空 token 串；给一个稳定的占位词
        body = "空值脏行占位"
    return NormalizedRecord(
        doc_id=doc_id,
        patient_ref=patient_ref,
        visit_no=visit_no,
        source=source,
        source_type=source_type,
        time=make_timepoint(raw_time, basis, source),
        unit=unit,
        value=value,
        item_code=item_code,
        title=title,
        body_text=body,
        sections=[
            ParsedSection(
                doc_id=doc_id, text=body, start=0, end=len(body),
                source=source, title=title, unsplit=True,
            )
        ],
        fields={"department": "合成科室"},
    )


def write_fixture(data: Dict[str, Any], out: str | Path) -> Path:
    """把 generate() 的结果落盘：三源 JSONL + conflicts/queries JSONL + manifest.json。"""
    out_dir = Path(out).expanduser()
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    for source, records in data["records"].items():
        path = out_dir / f"{source.lower()}.jsonl"
        with path.open("w", encoding="utf-8") as fh:
            for rec in records:
                # ensure_ascii=True：GBK/UTF-8 混编统一以 unicode 转义落盘
                fh.write(json.dumps(rec, ensure_ascii=True, sort_keys=True) + "\n")
    for name, key in (("conflicts", "conflicts"), ("queries", "queries")):
        path = out_dir / f"{name}.jsonl"
        with path.open("w", encoding="utf-8") as fh:
            for rec in data[key]:
                fh.write(json.dumps(rec, ensure_ascii=True, sort_keys=True) + "\n")
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(data["manifest"], ensure_ascii=True, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_dir


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "确定性合成夹具生成器：产出 EMR/LIS/RIS 三源 JSONL + manifest.json。\n"
            f"默认规模：--patients 200 --docs 800 --seed 42。\n"
            f"三源字段清单：\n"
            f"  EMR: {', '.join(EMR_FIELDS)}\n"
            f"  LIS: {', '.join(LIS_FIELDS)}\n"
            f"  RIS: {', '.join(RIS_FIELDS)}\n"
            "含生僻字、GBK/UTF-8 混编（unicode 转义）、超长字段、空值脏行；"
            "固定注入单位口径与时间口径冲突。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--out", default="data/fixtures", help="输出目录（默认 data/fixtures）")
    parser.add_argument("--patients", type=int, default=200, help="患者数（默认 200）")
    parser.add_argument("--docs", type=int, default=800, help="文档总数（默认 800）")
    parser.add_argument("--seed", type=int, default=42, help="随机种子（默认 42）")
    return parser


def main(argv: List[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    data = generate(args.patients, args.docs, args.seed)
    out_dir = write_fixture(data, args.out)
    mf = data["manifest"]
    print(
        f"夹具已写入 {out_dir}：患者 {mf['patients']}、文档 {mf['total_docs']}、"
        f"三源 {mf['counts']}、冲突 {mf['conflicts']}、sha256={mf['sha256'][:16]}…"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
