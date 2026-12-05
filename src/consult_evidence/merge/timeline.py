"""时间轴装配：把归并事件排成可点选的时间线，失败源显式留白。

纪律：

- 按归一时间升序，逐条保留 ``raw_time`` / ``time_basis``；
- 单源失败（``source_status[src] == 'failed'``）不静默丢失，插一条
  ``blank=True``、``selectable=False`` 的占位条，带可读原因；
- 相邻两条间隔超过 30 天时，在较晚条目摘要上追加断层提示，
  只说「该时段无 X 源记录」，不下临床判断。
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Sequence

from ..common import normalize_time
from ..types import MergedEvent, SOURCES, TimelineEntry

GAP_DAYS = 30
_GAP_SECONDS = GAP_DAYS * 86400.0


def _raw_time(event: MergedEvent) -> str:
    """原始时间：从 values 里找，找不到退回归一时间（仍需逐条留痕）。"""
    for value in event.values:
        for field in ("raw_time", "time_raw", "raw", "time"):
            candidate = value.get(field)
            if candidate:
                return str(candidate)
    return event.time


def _primary_source(event: MergedEvent) -> str:
    if event.sources:
        return event.sources[0].source
    for value in event.values:
        src = value.get("source")
        if src:
            return str(src)
    return ""


def _all_sources(events: Sequence[MergedEvent]) -> List[str]:
    """全时间线涉及的来源名，去掉常见前缀 BOM，保序去重。"""
    names: List[str] = []
    for event in events:
        for name in [s.source for s in event.sources] + [
            str(v["source"]) for v in event.values if v.get("source")
        ]:
            clean = name.strip()
            if clean and clean not in names:
                names.append(clean)
    return names or list(SOURCES)


def _as_datetime(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(normalize_time(value))
    except (ValueError, TypeError):
        return None


def assemble_timeline(
    events: List[MergedEvent],
    source_status: Optional[Dict[str, str]] = None,
) -> List[TimelineEntry]:
    """装配时间轴：真实条目按时间升序，失败源留白在末尾，断层追加提示。"""
    status = source_status or {}

    ordered = sorted(
        enumerate(events),
        key=lambda pair: ((pair[1].time == ""), pair[1].time, pair[0]),
    )
    ordered_events = [event for _, event in ordered]

    entries: List[TimelineEntry] = []
    for event in ordered_events:
        entries.append(
            TimelineEntry(
                time=event.time,
                time_basis=event.time_basis,
                raw_time=_raw_time(event),
                sources=list(event.sources),
                summary=event.summary,
                conflicts=list(event.conflicts),
                source=_primary_source(event),
                selectable=True,
            )
        )

    # 时间断层提示：只落在较晚条目的 summary 上
    present = _all_sources(ordered_events)
    source_note = "/".join(present)
    for i in range(1, len(entries)):
        prev = _as_datetime(entries[i - 1].time)
        cur = _as_datetime(entries[i].time)
        if prev is None or cur is None:
            continue
        if (cur - prev).total_seconds() > _GAP_SECONDS:
            hint = f"该时段无 {source_note} 源记录"
            if hint not in entries[i].summary:
                entries[i].summary = (
                    f"{entries[i].summary}；{hint}" if entries[i].summary else hint
                )

    # 单源失败留白：真实条目不变，留白置于末尾且不参与时间排序
    for src, state in status.items():
        if state != "failed":
            continue
        reason = str(status.get(f"{src}_reason", ""))
        entries.append(
            TimelineEntry(
                time="",
                time_basis="",
                raw_time="",
                sources=[],
                summary=f"{src} 源取数失败，本源记录留白",
                conflicts=[],
                blank=True,
                blank_reason=reason,
                source=src,
                selectable=False,
            )
        )
    return entries


__all__ = ["assemble_timeline", "GAP_DAYS"]
