"""跨源事件归并：同一临床事件把 EMR / LIS / RIS 的出处并在一起。

归并键是可解释的三元组 ``(指标名, 时间窗, 单位/量纲)``：

- 指标名取 ``event_key`` 的前缀（约定格式 ``<指标>::<时间>``，兼容 ``| @ # :``）；
- 时间窗为归一时间 ±1 天（86400 秒）；
- 单位/量纲取事件 ``values`` 里的 ``unit``/``uom``/``dimension``。

三条绝不退让的纪律：

1. **同名不同次不并**：两次住院的同名指标时间差远大于 1 天，必然保持两个事件；
2. **跨源并出处**：并成一个事件时把每一侧的 ``doc_id``/``offset`` 全留下；
3. **不确定就标出来**：一个窗口里同一来源出现多条、无法判断一一对应时，
   标 ``one_to_many`` 等人工，绝不自行挑一条；落单的标 ``unmerged``。

不做任何临床语义判断，只看键字段。
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..common import normalize_time
from ..types import MergedEvent, SourceRef

# 时间窗：±1 天
WINDOW_SECONDS = 86400.0

# 归一后事件上要剔除的临时标记（清洗合并事件的 tags 时用）
_RESOLVED_TAGS = ("unmerged", "one_to_many")


def _indicator(event: MergedEvent) -> str:
    """指标名：优先 event_key 前缀，其次 values 里的指标字段。"""
    key = (event.event_key or "").strip()
    for sep in ("::", "|", "@", "#", ":"):
        if sep in key:
            prefix = key.split(sep, 1)[0].strip()
            if prefix:
                return prefix
    if key:
        return key
    for value in event.values:
        for field in ("item", "indicator", "name", "item_code", "title"):
            name = value.get(field)
            if name:
                return str(name)
    return ""


def _unit(event: MergedEvent) -> str:
    """单位/量纲：透传，不换算。"""
    for value in event.values:
        for field in ("unit", "uom", "dimension"):
            unit = value.get(field)
            if unit:
                return str(unit)
    return ""


def _event_time(event: MergedEvent) -> Optional[datetime]:
    """事件的归一时间；取不到返回 None（不编造时间）。"""
    raw = (event.time or "").strip()
    if not raw:
        for value in event.values:
            for field in ("time", "sampled_at", "reported_at", "narrated_at", "raw_time"):
                candidate = value.get(field)
                if candidate:
                    raw = str(candidate)
                    break
            if raw:
                break
    if not raw:
        return None
    try:
        return datetime.fromisoformat(normalize_time(raw))
    except (ValueError, TypeError):
        return None


def _source_names(event: MergedEvent) -> List[str]:
    """事件涉及的来源名（用于一对多判定）。"""
    names: List[str] = []
    for ref in event.sources:
        if ref.source:
            names.append(ref.source)
    if not names:
        for value in event.values:
            src = value.get("source")
            if src:
                names.append(str(src))
    return names


def _compatible(a: MergedEvent, b: MergedEvent) -> bool:
    """两事件是否落在同一 (指标, 时间窗, 单位) 归并键上。"""
    if _indicator(a) != _indicator(b) or _unit(a) != _unit(b):
        return False
    ta, tb = _event_time(a), _event_time(b)
    if ta is None or tb is None:
        # 时间都缺失时只按指标+单位归组，不臆造时间差
        return ta == tb
    return abs((ta - tb).total_seconds()) <= WINDOW_SECONDS


def _merge_component(events: Sequence[MergedEvent]) -> MergedEvent:
    """把一个连通分量并成一条事件，保留每一侧的出处与取值。"""
    ordered = sorted(
        events,
        key=lambda e: ((e.time == ""), e.time, e.event_key),
    )
    head = ordered[0]

    sources: List[SourceRef] = []
    seen_refs: Set[Tuple[str, str, int, int]] = set()
    values: List[Dict[str, object]] = []
    conflicts = []
    tags: List[str] = []
    for event in ordered:
        for ref in event.sources:
            marker = (ref.source, ref.doc_id, ref.offset[0], ref.offset[1])
            if marker not in seen_refs:
                seen_refs.add(marker)
                sources.append(ref)
        values.extend(deepcopy(event.values))
        conflicts.extend(deepcopy(event.conflicts))
        for tag in event.tags:
            if tag not in _RESOLVED_TAGS and tag not in tags:
                tags.append(tag)

    summary = head.summary
    if len(sources) > len(head.sources):
        suffix = f"（已合并 {len(sources)} 处出处）"
        if suffix not in summary:
            summary = f"{summary}{suffix}"

    return MergedEvent(
        event_key=head.event_key,
        time=head.time,
        time_basis=head.time_basis,
        sources=sources,
        values=values,
        conflicts=conflicts,
        summary=summary,
        tags=tags,
    )


def _tag_copy(event: MergedEvent, tag: str) -> MergedEvent:
    """给孤立/歧义事件打标，返回副本，不改动入参。"""
    tags = list(event.tags)
    if tag not in tags:
        tags.append(tag)
    return replace(event, tags=tags, sources=deepcopy(event.sources),
                   values=deepcopy(event.values), conflicts=deepcopy(event.conflicts))


def merge_events(events: List[MergedEvent]) -> List[MergedEvent]:
    """跨源归并事件；同名不同次保持独立，不确定处显式标记。

    对输入不做原地修改；输出顺序按每个连通分量首次出现的位置，稳定可复现。
    """
    if not events:
        return []

    working = [deepcopy(e) for e in events]
    n = len(working)

    # 1) 兼容关系（同一归并键的连边）
    neighbours: List[Set[int]] = [set() for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if _compatible(working[i], working[j]):
                neighbours[i].add(j)
                neighbours[j].add(i)

    # 2) 连通分量
    components: List[List[int]] = []
    seen: Set[int] = set()
    for start in range(n):
        if start in seen:
            continue
        stack = [start]
        comp: Set[int] = set()
        while stack:
            node = stack.pop()
            if node in comp:
                continue
            comp.add(node)
            stack.extend(neighbours[node] - comp)
        seen |= comp
        components.append(sorted(comp))

    # 3) 分类：同源多条 -> one_to_many；落单 -> unmerged；否则跨源并一条
    result: List[MergedEvent] = []
    for comp in components:
        members = [working[i] for i in comp]
        source_counts = Counter(name for e in members for name in _source_names(e))
        has_duplicate_source = any(count >= 2 for count in source_counts.values())

        if has_duplicate_source:
            # 一个窗口里同一来源出现多条，无法一一对应 -> 标出来等人工
            result.extend(_tag_copy(e, "one_to_many") for e in members)
        elif len(comp) == 1:
            result.append(_tag_copy(members[0], "unmerged"))
        else:
            result.append(_merge_component(members))
    return result


__all__ = ["merge_events", "WINDOW_SECONDS"]
