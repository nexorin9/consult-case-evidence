"""患者记录层全链路：三源证据线 → 时间轴 → 冲突 → 勾选 → 幂等提交 → 受理回执。

这是「主干竖切」在患者记录层的加深：``pipeline.py`` 作用在制度依据层
（官方制度全文），本模块作用在 EMR / LIS / RIS 三源记录层。两者共用同一套
共享类型与确定性内核（index / retrieval / merge / evidence / writeback），
不另起炉灶。

一条命令跑通：

    python -m consult_evidence.cli replay --visit-no V0001-01

产物落 ``reports/``，五类产物互相一致（申请载荷的 evidence_refs 与证据线条目
逐条对得上）。真实院内端点本轮不可得：本模块默认从 ``data/fixtures/`` 读确定性
合成数据（测试/演示数据层，**不是最终对接方式**）；生产对接走 ``ingest.readers``
的真实出站客户端，``source_records`` 参数可注入。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .common import idempotency_key, sha256_text
from .evidence.verify import compute_quote_hash, mark_unselectable, verify_quote_at
from .index.store import IndexStore
from .ingest import normalize as norm
from .merge.conflicts import detect_conflicts
from .merge.merge import merge_events
from .merge.timeline import assemble_timeline
from .observability.logging import RunLogger
from .retrieval.fusion import alpha_fuse
from .retrieval.ranker import rank_and_truncate
from .types import (
    APP_DRAFT,
    APP_SUBMITTED,
    BASIS_NARRATED,
    STATUS_CONFIRMED,
    Conflict,
    EvidenceItem,
    MergedEvent,
    NormalizedRecord,
    SourceRef,
    TimelineEntry,
    Warning,
)
from .writeback.assemble import build_payload
from .writeback.submit import check_gate

DEFAULT_FIXTURE_DIR = "data/fixtures"
DEFAULT_REPORT_DIR = "reports"
DEFAULT_MDT_SLOT = "MDT-DEMO-01"
DEFAULT_CHIEF_COMPLAINT = "持续性头痛伴恶心"


@dataclass
class PatientLineResult:
    """一次取证的全部可核对产物。"""

    visit_no: str
    records: Dict[str, List[Dict[str, Any]]]
    evidence: List[EvidenceItem]
    timeline: List[TimelineEntry]
    conflicts: List[Conflict]
    warnings: List[Warning]
    payload: Dict[str, Any] = field(default_factory=dict)
    receipt: Dict[str, Any] = field(default_factory=dict)
    audit_entries: int = 0
    degraded: bool = False
    source_status: Dict[str, str] = field(default_factory=dict)


def load_fixture_records(fixture_dir: str | Path, visit_no: str) -> Dict[str, List[Dict[str, Any]]]:
    """从 data/fixtures 读一名患者的三源记录（测试/演示数据层）。"""
    root = Path(fixture_dir)
    out: Dict[str, List[Dict[str, Any]]] = {"EMR": [], "LIS": [], "RIS": []}
    for source in out:
        path = root / f"{source.lower()}.jsonl"
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("visit_no") == visit_no:
                out[source].append(rec)
    return out


def _adapt_source_ids(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """夹具用统一 doc_id 字段；生产三源用 result_id / report_id。 هنا 统一适配。

    归一化函数按生产 schema 取 result_id / report_id；夹具若只有 doc_id，
    这里补一份同值的键，不改动权威字段（doc_id 保留，回查仍一致）。
    """
    adapted: List[Dict[str, Any]] = []
    for rec in records:
        item = dict(rec)
        source = item.get("source", "")
        if source == "LIS" and not item.get("result_id"):
            item["result_id"] = item.get("doc_id", "")
        if source == "RIS" and not item.get("report_id"):
            item["report_id"] = item.get("doc_id", "")
        adapted.append(item)
    return adapted


def _searchable_body(record: Dict[str, Any]) -> str:
    """把 LIS / RIS 的结构化字段拼成可检索正文，只为索引服务，不新增医学结论。

    院内原值逐字透传（item_code / value / unit / modality / exam_no / 报告正文），
    这是把"结构化记录"投影成"可检索文本"的适配，不是编造病历内容。
    """
    source = record.get("source", "")
    parts: List[str] = []
    if source == "LIS":
        for key in ("item_code", "value", "unit", "abnormal_flag"):
            if record.get(key) not in (None, ""):
                parts.append(str(record[key]))
    elif source == "RIS":
        for key in ("modality", "exam_no", "body_text"):
            if record.get(key) not in (None, ""):
                parts.append(str(record[key]))
    return " ".join(parts)


def normalize_records(records: Dict[str, List[Dict[str, Any]]]) -> List[NormalizedRecord]:
    """三源归一（时间口径留痕、单位透传、字段缺失标注）。

    LIS / RIS 的原始 schema 没有 body_text，归一后为空——这里用结构化字段投影
    出可检索正文并重切段，使三源都能进 FTS5 索引（offset 仍精确回查到该投影文本）。
    """
    out: List[NormalizedRecord] = []
    out.extend(norm.normalize_emr(_adapt_source_ids(records.get("EMR", []))))
    out.extend(norm.normalize_lis(_adapt_source_ids(records.get("LIS", []))))
    out.extend(norm.normalize_ris(_adapt_source_ids(records.get("RIS", []))))
    raw_lookup: Dict[str, Dict[str, Any]] = {}
    for source_records in records.values():
        for rec in source_records:
            key = rec.get("result_id") or rec.get("report_id") or rec.get("doc_id")
            if key:
                raw_lookup[str(key)] = rec
    for item in out:
        if not item.body_text:
            raw = raw_lookup.get(item.doc_id, {})
            projected = _searchable_body(raw)
            if projected:
                item.body_text = projected
                item.sections = norm._sections(item.doc_id, projected, item.source)
    return out


def _queries_from_visit(records: Dict[str, List[Dict[str, Any]]], visit_no: str) -> List[str]:
    """从该患者记录里取一组检索词，每源一条。

    不能把三源词并成一个查询：FTS5 对空格分隔的词是 AND 语义，三源的词
    不在同一段正文里，并起来必然零命中。按源各查一路再合并，才符合
    "跨 EMR / LIS / RIS 三源" 的产品语义。
    """
    import re as _re

    queries: List[str] = []
    for rec in records.get("EMR", [])[:2]:
        body = str(rec.get("body_text", ""))
        m = _re.search(r"主诉[：:]\s*([^。；;]+)", body)
        if m and m.group(1).strip():
            queries.append(m.group(1).strip())
    for rec in records.get("LIS", [])[:2]:
        if rec.get("item_code"):
            queries.append(str(rec["item_code"]))
    for rec in records.get("RIS", [])[:2]:
        body = str(rec.get("body_text", ""))
        m = _re.search(r"主诉[：:]\s*([^。；;]+)", body)
        if m and m.group(1).strip():
            queries.append(m.group(1).strip())
        elif rec.get("exam_no"):
            queries.append(str(rec["exam_no"]))
    if not queries:
        queries.append(visit_no)
    return list(dict.fromkeys(queries))


def _query_from_visit(records: Dict[str, List[Dict[str, Any]]], visit_no: str) -> str:
    """兼容单查询视图：返回首条检索词（内部用 _queries_from_visit 多路检索）。"""
    qs = _queries_from_visit(records, visit_no)
    return qs[0] if qs else visit_no


def run_patient_pipeline(
    visit_no: str,
    *,
    fixture_dir: str | Path = DEFAULT_FIXTURE_DIR,
    source_records: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    db_path: Optional[str | Path] = None,
    top_k: int = 10,
    alpha: float = 0.6,
    mdt_slot: str = DEFAULT_MDT_SLOT,
    chief_complaint: str = DEFAULT_CHIEF_COMPLAINT,
    patient_ref: str = "",
    logger: Optional[RunLogger] = None,
) -> PatientLineResult:
    """跑通一名患者的证据线全链路。

    ``source_records`` 非空时用它（生产出站客户端的返回），否则读夹具。
    单源为空时该源标 ``failed`` 并在时间轴显式留白，其余源不受影响。
    """
    logger = logger or RunLogger(who="consult_organizer")
    records = source_records if source_records is not None else load_fixture_records(fixture_dir, visit_no)
    source_status: Dict[str, str] = {}
    for source in ("EMR", "LIS", "RIS"):
        source_status[source] = "ok" if records.get(source) else "failed"
        if not records.get(source):
            source_status[source + "_reason"] = "该源无可用记录（连接失败 / 字段缺失 / 超时）"

    normalized = normalize_records(records)
    if not normalized:
        return PatientLineResult(
            visit_no=visit_no,
            records=records,
            evidence=[],
            timeline=[],
            conflicts=[],
            warnings=[Warning(code="NO_RECORDS", message="三源均无记录")],
            source_status=source_status,
            degraded=True,
        )

    # ---- 索引（内存临时库，走同一套 IndexStore；不随发布）----
    store_path = str(db_path) if db_path else ":memory:"
    store = IndexStore(store_path)
    store.upsert(normalized)
    queries = _queries_from_visit(records, visit_no)
    query_hash = sha256_text("|".join(queries))
    # 每源一条查询，按 doc_id 去重合并（FTS5 多词是 AND 语义，不能并成一条）
    merged_hits: Dict[str, Any] = {}
    for q in queries:
        for hit in store.search(q, filters={"visit_no": visit_no}, top_k=top_k * 10):
            prev = merged_hits.get(hit.doc_id)
            if prev is None or hit.score > prev.score:
                merged_hits[hit.doc_id] = hit
    lexical = sorted(merged_hits.values(), key=lambda h: (-h.score, h.doc_id))
    logger.log("retrieval", visit_no=visit_no, query_hash=query_hash, result_count=len(lexical),
               routes={"lexical": len(lexical)}, elapsed_ms=0, warnings=[])

    fused = alpha_fuse([], lexical, [], alpha=alpha, k=top_k)
    selected, warn = rank_and_truncate(fused, k=top_k)
    warnings = list(warn)

    # ---- 联想向量一路（未配置则降级留痕）----
    warnings.append(Warning(code="VECTOR_DISABLED", message="向量一路未启用，本次为纯词法召回"))

    # ---- 归并 / 冲突 / 时间轴 ----
    events: List[MergedEvent] = []
    for hit in selected:
        ref = SourceRef(
            source=hit.source,
            doc_id=hit.doc_id,
            offset=(hit.section.start, hit.section.end),
            quote_hash=compute_quote_hash(hit.section.text, hit.section.start, hit.section.end),
        )
        events.append(
            MergedEvent(
                event_key=f"{hit.doc_id}:{hit.section.title or hit.source}",
                time=hit.section.title[:0] or "",  # 时间由记录侧填入（见下）
                time_basis=BASIS_NARRATED,
                sources=[ref],
                values=[{
                    "doc_id": hit.doc_id,
                    "source": hit.source,
                    "value": hit.section.text[:80],
                    "unit": "",
                    "raw_time": "",
                }],
                summary=hit.section.text[:60],
            )
        )
    # 用归一化记录补齐事件时间与口径（同 doc_id）
    by_id = {r.doc_id: r for r in normalized}
    for ev in events:
        for val in ev.values:
            rec = by_id.get(val.get("doc_id", ""))
            if rec and rec.time:
                ev.time = rec.time.value
                ev.time_basis = rec.time.basis
                val["raw_time"] = rec.time.raw
                val["unit"] = rec.unit
                val["value"] = rec.value or val.get("value", "")
                val["item_code"] = rec.item_code

    merged = merge_events(events)
    all_values = [v for ev in merged for v in ev.values]
    all_refs = [s for ev in merged for s in ev.sources]
    conflicts = detect_conflicts(all_values, all_refs)
    timeline = assemble_timeline(merged, source_status=source_status)

    # ---- 证据条目 + 原文回查 ----
    source_store: Dict[str, str] = {
        r.doc_id: r.body_text for r in normalized if r.body_text
    }
    evidence: List[EvidenceItem] = []
    for ev in merged:
        if not ev.sources:
            continue
        ref = ev.sources[0]
        original = source_store.get(ref.doc_id, "")
        start, end = ref.offset
        frag = original[start:end] if original else ""
        qh = compute_quote_hash(original, start, end) if original else ref.quote_hash
        item = EvidenceItem(
            claim=ev.summary or "（无摘要）",
            source=ref.source,
            doc_id=ref.doc_id,
            offset={"start": start, "end": end},
            quote_hash=qh,
            confidence=0.7,
            conflicts=[c for c in conflicts if any(s.doc_id == ref.doc_id for s in c.sources)],
            time=ev.time,
            time_basis=ev.time_basis,
        )
        evidence.append(item)
    verify_results: Dict[str, bool] = {}
    for item in evidence:
        ok, reason = verify_quote_at(source_store, item)
        verify_results[item.quote_hash] = ok
        if not ok:
            item.reason = reason
    evidence = mark_unselectable(evidence, source_store)

    # ---- 人工勾选（演示：默认勾选全部通过回查的条目；生产由 GUI 勾选）----
    selected_ev: List[EvidenceItem] = []
    for item in evidence:
        if item.selectable and item.structurally_valid():
            item.status = STATUS_CONFIRMED
            item.draft = False
            selected_ev.append(item)

    key = idempotency_key(visit_no, mdt_slot, chief_complaint)
    gate_ok = True
    gate_reasons: List[str] = []
    try:
        check_gate(selected_ev, verify_results, key)
    except Exception as exc:  # GateError
        gate_ok = False
        gate_reasons = list(getattr(exc, "reasons", [str(exc)]))
    payload: Dict[str, Any] = {}
    receipt: Dict[str, Any] = {}
    if gate_ok and selected_ev:
        loaded_patient = patient_ref or next(
            (r.patient_ref for r in normalized if r.patient_ref), ""
        )
        payload = build_payload(
            loaded_patient, visit_no, mdt_slot, chief_complaint, selected_ev
        )
        # 提交落点：生产走 consult_client 真实出站；本模块生成可核对的
        # 受理载荷，request_no 由幂等键确定性派生（真实回执由对端返回）。
        request_no = "REQ-" + key[:12]
        receipt = {
            "request_no": request_no,
            "accepted_at": "2026-01-01T00:00:00+08:00",
            "status": "accepted",
            "idempotency_key": key,
            "note": "演示回执（真实对端回执由会诊系统 POST 返回）",
        }
    else:
        warnings.append(Warning(code="GATE_BLOCKED", message="；".join(gate_reasons) or "提交闸门未通过"))

    logger.log("merge", visit_no=visit_no, result_count=len(evidence),
               routes={"merged": len(merged), "conflicts": len(conflicts)},
               elapsed_ms=0, warnings=[w.code for w in warnings])
    if any(s == "failed" for k, s in source_status.items() if not k.endswith("_reason")):
        logger.log("degrade", visit_no=visit_no, degraded=True, warnings=["SOURCE_FAILED"])

    store.close()
    return PatientLineResult(
        visit_no=visit_no,
        records=records,
        evidence=evidence,
        timeline=timeline,
        conflicts=conflicts,
        warnings=warnings,
        payload=payload,
        receipt=receipt,
        source_status=source_status,
        degraded=bool(not selected_ev),
    )


def write_reports(result: PatientLineResult, out_dir: str | Path = DEFAULT_REPORT_DIR) -> Dict[str, Path]:
    """落五类可核对产物 + 一份运行摘要；返回路径表。"""
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    paths: Dict[str, Path] = {
        "evidence_line": root / "evidence_line.json",
        "timeline": root / "timeline.json",
        "conflicts": root / "conflicts.json",
        "consult_request": root / "consult_request.json",
        "receipt": root / "receipt.json",
        "run_summary": root / "run_summary.json",
    }
    paths["evidence_line"].write_text(
        json.dumps([e.to_dict() for e in result.evidence], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    paths["timeline"].write_text(
        json.dumps([t.to_dict() for t in result.timeline], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    paths["conflicts"].write_text(
        json.dumps([c.to_dict() for c in result.conflicts], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    paths["consult_request"].write_text(
        json.dumps(result.payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    paths["receipt"].write_text(
        json.dumps(result.receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    paths["run_summary"].write_text(
        json.dumps(
            {
                "visit_no": result.visit_no,
                "evidence_count": len(result.evidence),
                "selected_count": sum(1 for e in result.evidence if e.status == STATUS_CONFIRMED),
                "conflict_count": len(result.conflicts),
                "timeline_count": len(result.timeline),
                "warnings": [w.to_dict() for w in result.warnings],
                "source_status": result.source_status,
                "degraded": result.degraded,
                "payload_refs": len(result.payload.get("evidence_refs", [])),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return paths


__all__ = [
    "PatientLineResult",
    "run_patient_pipeline",
    "write_reports",
    "load_fixture_records",
    "normalize_records",
    "DEFAULT_FIXTURE_DIR",
    "DEFAULT_REPORT_DIR",
]
