"""跨源事实差异检测：只陈述两侧取值与出处，不作临床判断。

三类硬冲突：

- ``unit_mismatch``：同 ``item_code`` 不同单位（两侧 value/unit/出处齐全才算硬冲突）；
- ``time_field``：报告时间早于采样时间等时间字段自相矛盾；
- ``narrated_vs_sampled``：叙述说「昨日」，但对应采样早了数天。

信息不足时产出 ``kind='needs_review'`` 且 ``needs_review=True`` 的冲突，
绝不硬判谁对谁错。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import combinations
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..common import normalize_time
from ..types import Conflict, SourceRef

# 相对时间词（仅用于识别叙述口径，不参与临床解释）
_RELATIVE_DAY_WORDS = ("昨日", "昨天", "前日", "前天", "数日前", "几天前", "日前")

# narrated_vs_sampled 触发的最小天数差
NARRATED_SAMPLED_MIN_DAYS = 3


def _as_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(normalize_time(str(value)))
    except (ValueError, TypeError):
        return None


def _ref(value: Dict[str, Any], index: int, sources: Sequence[SourceRef]) -> SourceRef:
    """取第 index 条取值的出处：优先用显式 sources[index]，缺省用取值自带字段拼。"""
    raw_ref = None
    if index < len(sources):
        raw_ref = sources[index]
    src = str(value.get("source") or (raw_ref.source if raw_ref else ""))
    doc_id = str(value.get("doc_id") or (raw_ref.doc_id if raw_ref else ""))
    offset = value.get("offset") or ((raw_ref.offset if raw_ref else (0, 0)))
    if isinstance(offset, dict):
        offset_pair = (int(offset.get("start", 0)), int(offset.get("end", 0)))
    elif isinstance(offset, (tuple, list)) and len(offset) >= 2:
        offset_pair = (int(offset[0]), int(offset[1]))
    else:
        offset_pair = (0, 0)
    quote_hash = str(value.get("quote_hash") or (raw_ref.quote_hash if raw_ref else ""))
    return SourceRef(src, doc_id, offset_pair, quote_hash)


def _provenance(ref: SourceRef) -> Dict[str, Any]:
    return {
        "source": ref.source,
        "doc_id": ref.doc_id,
        "offset": {"start": ref.offset[0], "end": ref.offset[1]},
        "quote_hash": ref.quote_hash,
    }


def _side(value: Dict[str, Any], ref: SourceRef, field: str = "") -> Dict[str, Any]:
    """一侧的完整陈述：值 + 出处，供 GUI 展开两侧对比。"""
    side: Dict[str, Any] = {
        "item_code": str(value.get("item_code") or ""),
        "value": value.get("value", ""),
        "unit": str(value.get("unit") or value.get("uom") or ""),
        "basis": str(value.get("basis") or value.get("time_basis") or ""),
        "provenance": _provenance(ref),
    }
    if field:
        side["field"] = field
    for key in ("time", "sampled_at", "reported_at", "narrated_at", "text"):
        if key in value:
            side[key] = value[key]
    return side


def _complete(ref: SourceRef, value: Dict[str, Any]) -> bool:
    """信息齐全：出处有源+文档号，且取值有实际内容。"""
    return bool(
        ref.source
        and ref.doc_id
        and (str(value.get("value", "")) or str(value.get("text", "")))
    )


def _conflict(
    kind: str,
    left: Dict[str, Any],
    right: Dict[str, Any],
    explanation: str,
    refs: Sequence[SourceRef],
    needs_review: bool = False,
) -> Conflict:
    return Conflict(
        kind=kind,
        left=left,
        right=right,
        explanation=explanation,
        sources=list(refs),
        needs_review=needs_review,
    )


def _review(
    left: Dict[str, Any],
    right: Dict[str, Any],
    explanation: str,
    refs: Sequence[SourceRef],
) -> Conflict:
    """信息不足：只标复核，不硬判。"""
    return _conflict("needs_review", left, right, explanation, refs, needs_review=True)


def _unit_conflicts(values: Sequence[Dict[str, Any]], refs: Sequence[SourceRef]) -> List[Conflict]:
    out: List[Conflict] = []
    by_code: Dict[str, List[int]] = {}
    for i, value in enumerate(values):
        code = str(value.get("item_code") or "")
        if code:
            by_code.setdefault(code, []).append(i)

    for code, indices in by_code.items():
        for i, j in combinations(indices, 2):
            ui = str(values[i].get("unit") or values[i].get("uom") or "")
            uj = str(values[j].get("unit") or values[j].get("uom") or "")
            if not ui or not uj or ui == uj:
                continue
            left = _side(values[i], refs[i])
            right = _side(values[j], refs[j])
            if _complete(refs[i], values[i]) and _complete(refs[j], values[j]):
                out.append(
                    _conflict(
                        "unit_mismatch",
                        left,
                        right,
                        f"同指标 {code} 两侧单位不一致：{ui} / {uj}；未做换算，不下临床判断",
                        (refs[i], refs[j]),
                    )
                )
            else:
                out.append(
                    _review(
                        left,
                        right,
                        f"同指标 {code} 疑似单位不一致（{ui} / {uj}），但取值或出处不足，需人工复核",
                        (refs[i], refs[j]),
                    )
                )
    return out


def _time_field_conflicts(values: Sequence[Dict[str, Any]], refs: Sequence[SourceRef]) -> List[Conflict]:
    out: List[Conflict] = []
    seen: set = set()

    def emit(i: int, j: int, sampled: datetime, reported: datetime) -> None:
        key = (i, j, sampled, reported)
        if key in seen or reported >= sampled:
            return
        seen.add(key)
        left = _side(values[i], refs[i], "sampled_at")
        right = _side(values[j], refs[j], "reported_at")
        explanation = (
            f"报告时间 {reported.isoformat()} 早于采样时间 {sampled.isoformat()}；"
            "仅陈述时间字段矛盾，不下临床判断"
        )
        if _complete(refs[i], values[i]) and _complete(refs[j], values[j]):
            out.append(_conflict("time_field", left, right, explanation, (refs[i], refs[j])))
        else:
            out.append(_review(left, right, explanation + "（信息不全，需人工复核）", (refs[i], refs[j])))

    # 同一条取值内部自带两个时间字段
    for i, value in enumerate(values):
        sampled = _as_datetime(value.get("sampled_at"))
        reported = _as_datetime(value.get("reported_at"))
        if sampled and reported:
            emit(i, i, sampled, reported)

    # 跨两条：一条有 sampled_at，另一条有 reported_at
    for i, j in combinations(range(len(values)), 2):
        code_i = str(values[i].get("item_code") or "")
        code_j = str(values[j].get("item_code") or "")
        if code_i and code_j and code_i != code_j:
            continue
        for a, b in ((i, j), (j, i)):
            sampled = _as_datetime(values[a].get("sampled_at"))
            reported = _as_datetime(values[b].get("reported_at"))
            if sampled and reported:
                emit(a, b, sampled, reported)
    return out


def _narrated_conflicts(values: Sequence[Dict[str, Any]], refs: Sequence[SourceRef]) -> List[Conflict]:
    out: List[Conflict] = []
    for i, value in enumerate(values):
        text = str(value.get("text") or value.get("body_text") or "")
        basis = str(value.get("basis") or value.get("time_basis") or "")
        is_narrated = bool(basis == "narrated") or any(word in text for word in _RELATIVE_DAY_WORDS)
        if not is_narrated:
            continue
        narrated = _as_datetime(
            value.get("narrated_at") or value.get("time") or value.get("reported_at")
        )
        if narrated is None:
            continue
        for j, sample_value in enumerate(values):
            sampled = _as_datetime(sample_value.get("sampled_at"))
            if sampled is None:
                continue
            gap = narrated - sampled
            if gap < timedelta(days=NARRATED_SAMPLED_MIN_DAYS):
                continue
            days = gap.days
            left = _side(value, refs[i], "narrated")
            right = _side(sample_value, refs[j], "sampled_at")
            explanation = (
                f"叙述口径（含相对时间词）指向 {narrated.date().isoformat()}，"
                f"但采样时间为 {sampled.date().isoformat()}，相差 {days} 天；"
                "仅陈述差异，不下临床判断"
            )
            if _complete(refs[i], value) and _complete(refs[j], sample_value):
                out.append(
                    _conflict("narrated_vs_sampled", left, right, explanation, (refs[i], refs[j]))
                )
            else:
                out.append(_review(left, right, explanation + "（信息不全，需人工复核）", (refs[i], refs[j])))
    return out


def detect_conflicts(values: List[dict], sources: List[SourceRef]) -> List[Conflict]:
    """检测跨源事实差异；每一条冲突都带两侧取值与两侧出处。"""
    refs = [_ref(value, i, sources) for i, value in enumerate(values)]
    conflicts: List[Conflict] = []
    conflicts.extend(_unit_conflicts(values, refs))
    conflicts.extend(_time_field_conflicts(values, refs))
    conflicts.extend(_narrated_conflicts(values, refs))
    return conflicts


__all__ = ["detect_conflicts", "NARRATED_SAMPLED_MIN_DAYS"]
