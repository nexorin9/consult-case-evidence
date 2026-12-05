"""三源原始记录 → NormalizedRecord 的确定性映射。

原则（与 types.py 的注释一致）：**一律透传院内原值，不推断位义**。

- 时间用 ``common.make_timepoint`` 归一，口径显著留痕：
  EMR ``authored_at`` → ``narrated``，LIS ``sampled_at`` → ``sampled``，
  RIS ``reported_at`` → ``reported``；原值同时保存在 ``TimePoint.raw``。
- 单位原样透传，绝不换算（mg/dL 与 g/L 的差异交给 ``merge/conflicts`` 去发现）。
- 缺字段进 ``missing_fields`` 而非填默认值，下游可据此拒绝不完整的依据。

关于切段：``ingest.parsing.parse_document`` 的签名是 ``(CorpusDocument) -> ParsedDocument``，
返回的是制度条款 ``Clause``（带标题层级、会剔网页残渣），与本层的患者记录正文形状不符。
按契约允许的回退路径，这里自建 ``split_sections(text)``，返回 ``(text, start, end)``
三元组并填进 ``ParsedSection``；字符偏移相对原始正文，可直接回查。
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ..common import make_timepoint
from ..types import (
    BASIS_NARRATED,
    BASIS_REPORTED,
    BASIS_SAMPLED,
    SOURCE_EMR,
    SOURCE_LIS,
    SOURCE_RIS,
    NormalizedRecord,
    ParsedSection,
)

# 每源必填字段（readers 已按同一组字段在出站时校验；这里再核对一次，防止调用方绕过 reader）
_EMR_REQUIRED = ("doc_id", "source_type", "authored_at", "title", "body_text")
_LIS_REQUIRED = ("result_id", "item_code", "value", "unit", "sampled_at", "abnormal_flag")
_RIS_REQUIRED = ("report_id", "modality", "exam_no", "body_text", "reported_at")


def split_sections(text: str) -> List[Tuple[str, int, int]]:
    """把正文按行切成非空段，返回 ``(段文本, 绝对起点, 绝对终点)``。

    偏移以传入的原始 ``text`` 为基准，且 ``text[start:end] == 段文本`` 恒成立，
    保证后续引用回查精确到字符。全篇无换行时退化为单段。
    """
    if not isinstance(text, str) or not text:
        return []

    sections: List[Tuple[str, int, int]] = []
    offset = 0
    for raw_line in text.splitlines(keepends=True):
        leading = len(raw_line) - len(raw_line.lstrip())
        core = raw_line.strip()
        start = offset + leading
        offset += len(raw_line)
        if not core:
            continue
        sections.append((core, start, start + len(core)))

    if not sections and text.strip():  # pragma: no cover - splitlines 已覆盖绝大多数情形
        leading = len(text) - len(text.lstrip())
        core = text.strip()
        sections.append((core, leading, leading + len(core)))
    return sections


def _sections(doc_id: str, text: str, source: str) -> List[ParsedSection]:
    triples = split_sections(text)
    return [
        ParsedSection(
            doc_id=doc_id,
            text=segment,
            start=start,
            end=end,
            source=source,
            unsplit=len(triples) <= 1,
        )
        for segment, start, end in triples
    ]


def _missing(record: Dict[str, Any], required: Tuple[str, ...]) -> List[str]:
    return [name for name in required if name not in record or record[name] is None]


def _base_record(record: Dict[str, Any], doc_id: str, source: str) -> NormalizedRecord:
    """公共字段：患者引用/就诊号若随记录带过来就透传，否则留空。

    ``patient_ref`` / ``visit_no`` 属于调用上下文而非三源自身的业务字段，
    readers 的响应 schema 不含它们，因此不把它们塞进 ``missing_fields``；
    调用方可在 normalize 前把它们并入每条记录以实现透传。
    """
    return NormalizedRecord(
        doc_id=doc_id,
        patient_ref=str(record.get("patient_ref", "") or ""),
        visit_no=str(record.get("visit_no", "") or ""),
        source=source,
        source_type=str(record.get("source_type", "") or ""),
        fields=dict(record),
    )


def _as_text(value: Any) -> str:
    """把院内标量转成 str；None 视为空，数字/布尔按原样字符串化，不做单位换算。"""
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def normalize_emr(records: List[Dict[str, Any]]) -> List[NormalizedRecord]:
    """EMR 文档：``authored_at`` 作为叙述时间，正文切段保留偏移。"""
    out: List[NormalizedRecord] = []
    for record in records:
        doc_id = _as_text(record.get("doc_id"))
        item = _base_record(record, doc_id, SOURCE_EMR)
        item.missing_fields = _missing(record, _EMR_REQUIRED)
        item.title = _as_text(record.get("title"))
        item.body_text = _as_text(record.get("body_text"))
        raw_time = record.get("authored_at")
        if raw_time is not None:
            item.time = make_timepoint(_as_text(raw_time), BASIS_NARRATED, SOURCE_EMR)
        item.sections = _sections(doc_id, item.body_text, SOURCE_EMR)
        out.append(item)
    return out


def normalize_lis(records: List[Dict[str, Any]]) -> List[NormalizedRecord]:
    """LIS 结果：``result_id`` 充当 doc_id，``sampled_at`` 为采样时间，单位原样透传。"""
    out: List[NormalizedRecord] = []
    for record in records:
        doc_id = _as_text(record.get("result_id"))
        item = _base_record(record, doc_id, SOURCE_LIS)
        item.missing_fields = _missing(record, _LIS_REQUIRED)
        item.item_code = _as_text(record.get("item_code"))
        item.value = _as_text(record.get("value"))
        item.unit = _as_text(record.get("unit"))  # 透传，不换算
        item.title = _as_text(record.get("title") or record.get("item_code"))
        raw_time = record.get("sampled_at")
        if raw_time is not None:
            item.time = make_timepoint(_as_text(raw_time), BASIS_SAMPLED, SOURCE_LIS)
        body = _as_text(record.get("body_text"))
        item.body_text = body
        item.sections = _sections(doc_id, body, SOURCE_LIS)
        out.append(item)
    return out


def normalize_ris(records: List[Dict[str, Any]]) -> List[NormalizedRecord]:
    """RIS 报告：``report_id`` 充当 doc_id，``reported_at`` 为报告时间。"""
    out: List[NormalizedRecord] = []
    for record in records:
        doc_id = _as_text(record.get("report_id"))
        item = _base_record(record, doc_id, SOURCE_RIS)
        item.missing_fields = _missing(record, _RIS_REQUIRED)
        item.title = _as_text(record.get("title") or record.get("exam_no"))
        item.body_text = _as_text(record.get("body_text"))
        raw_time = record.get("reported_at")
        if raw_time is not None:
            item.time = make_timepoint(_as_text(raw_time), BASIS_REPORTED, SOURCE_RIS)
        item.sections = _sections(doc_id, item.body_text, SOURCE_RIS)
        out.append(item)
    return out


# ---- 诊断 / 手术操作的官方口径 ----

def _diagnosis_fields(raw: Dict[str, Any]) -> Dict[str, str]:
    """单条诊断：主要字段齐备（缺失留空），编码/值域一律透传原值。"""
    return {
        "name": _as_text(raw.get("name") or raw.get("diagnosis_name") or raw.get("diagnosis")),
        "diagnosis_code": _as_text(raw.get("diagnosis_code") or raw.get("code")),
        "admission_condition": _as_text(raw.get("admission_condition") or raw.get("condition")),
    }


def normalize_diagnosis(entry: Dict[str, Any]) -> Dict[str, Any]:
    """诊断口径：**唯一主要诊断 + 其他诊断**，各带编码与入院病情。

    支持三种院内写法：显式 ``primary``/``others``、扁平 ``diagnoses`` 列表
    （带 ``principal`` 标记者为主要诊断，取第一条；无标记则取首条）、
    或单条诊断字典。编码位数与值域原样保留，不补零、不截断、不重编码。
    """
    primary_raw: Dict[str, Any] = {}
    others_raw: List[Dict[str, Any]] = []

    if "primary" in entry or "primary_diagnosis" in entry:
        candidate = entry.get("primary", entry.get("primary_diagnosis"))
        primary_raw = candidate if isinstance(candidate, dict) else {}
        for key in ("others", "other_diagnoses"):
            value = entry.get(key)
            if isinstance(value, list):
                others_raw = [x for x in value if isinstance(x, dict)]
                break
    elif isinstance(entry.get("diagnoses"), list):
        diagnoses = [x for x in entry["diagnoses"] if isinstance(x, dict)]
        principal = [d for d in diagnoses if d.get("principal") or d.get("is_primary")]
        chosen = principal[0] if principal else (diagnoses[0] if diagnoses else {})
        primary_raw = chosen
        others_raw = [d for d in diagnoses if d is not chosen]
    else:
        primary_raw = entry

    return {
        "primary_diagnosis": _diagnosis_fields(primary_raw),
        "other_diagnoses": [_diagnosis_fields(d) for d in others_raw],
    }


_PROCEDURE_FIELDS = ("name", "code", "date", "anesthesia", "operator")


def normalize_procedure(entry: Dict[str, Any]) -> Dict[str, Any]:
    """手术及操作：``name/code/date/anesthesia/operator`` 五项原样透传。

    单条记录返回一个扁平字典；若传入 ``procedures`` / ``surgeries`` 列表，
    返回 ``{"procedures": [逐条透传, ...]}``。
    """
    for key in ("procedures", "surgeries"):
        value = entry.get(key)
        if isinstance(value, list):
            return {
                "procedures": [
                    {name: _as_text(raw.get(name)) for name in _PROCEDURE_FIELDS}
                    for raw in value
                    if isinstance(raw, dict)
                ]
            }
    return {name: _as_text(entry.get(name)) for name in _PROCEDURE_FIELDS}
