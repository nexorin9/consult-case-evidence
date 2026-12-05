"""证据线时间轴：按统一时间升序渲染，冲突与留白显式可见。

每条显示时间、口径、来源与摘要；冲突条目带语义色边框与类型标签，点击展开
两侧取值与出处；单源失败条目显示留白原因占位条且不可选择。
"""

from __future__ import annotations

from typing import List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from .widgets import ListItemWidget

BASIS_LABEL = {
    "sampled": "采样",
    "reported": "报告",
    "narrated": "叙述",
}


def _source_label(entry) -> str:
    """取条目的来源标识；单源失败时给出可读占位，不伪造来源。"""
    if entry.source:
        return entry.source
    sources = [s.source for s in entry.sources if s.source]
    return "/".join(dict.fromkeys(sources)) if sources else "来源不可用"


def _conflict_detail(conflicts) -> str:
    """把冲突两侧取值与出处拼成可读明细。"""
    lines: List[str] = []
    for conflict in conflicts:
        left = conflict.left if isinstance(conflict.left, str) else _value_of(conflict.left)
        right = conflict.right if isinstance(conflict.right, str) else _value_of(conflict.right)
        refs = "; ".join(
            f"{s.doc_id}[{s.offset[0]}:{s.offset[1]}]"
            for s in conflict.sources
        )
        lines.append(
            f"{conflict.kind}  左：{left}  /  右：{right}"
            + (f"  出处：{refs}" if refs else "")
        )
    return "\n".join(lines)


def _value_of(data: dict) -> str:
    """从取值字典里挑出值/单位/原文的可读串。"""
    for key in ("value", "raw", "text", "source_type", "item_code"):
        if key in data and data[key] not in (None, ""):
            unit = data.get("unit", "")
            return f"{data[key]}{unit}".strip()
    return str(data)


class TimelineList(QListWidget):
    """时间轴列表控件；点击事件通过 ``entrySelected`` 发出 doc_id 或 blank 标记。"""

    entrySelected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entries: List = []
        self._expanded_row = -1
        self.itemClicked.connect(self._on_item_clicked)

    def set_entries(self, entries: List) -> None:
        """按给定顺序渲染全部条目；不重排、不去重、不补造时间。"""
        self.clear()
        self._entries = list(entries or [])
        self._expanded_row = -1
        for index, entry in enumerate(self._entries):
            item = QListWidgetItem(self)
            widget = ListItemWidget(self)
            widget.setObjectName("timelineItem")

            basis = BASIS_LABEL.get(entry.time_basis, entry.time_basis or "未标口径")
            when = entry.time or entry.raw_time or "时间未定位"
            meta = f"{when}  ·  {basis}  ·  {_source_label(entry)}"

            if entry.blank:
                widget.set_data(
                    meta=meta,
                    summary=f"留白：{entry.blank_reason or '该源本时段无记录'}",
                    kind="warning",
                    tag="留白",
                )
                widget.setProperty("uiBlank", "true")
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            elif entry.conflicts:
                kinds = "/".join(c.kind for c in entry.conflicts)
                widget.set_data(
                    meta=meta,
                    summary=entry.summary or entry.raw_time,
                    kind="conflict",
                    tag=f"冲突·{kinds}",
                )
                widget.setProperty("uiConflict", "true")
                if not entry.selectable:
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            else:
                widget.set_data(
                    meta=meta,
                    summary=entry.summary or entry.raw_time or "无摘要",
                    kind="neutral",
                    tag="已定位" if entry.selectable else "不可选",
                )
                if not entry.selectable:
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled)

            item.setSizeHint(widget.sizeHint())
            self.setItemWidget(item, widget)
            item.setData(Qt.UserRole, index)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        """点击展开/收起明细，并发信号供上层同步引用面板。"""
        row = self.row(item)
        if row < 0 or row >= len(self._entries):
            return
        entry = self._entries[row]
        widget = self.itemWidget(item)
        if isinstance(widget, ListItemWidget):
            if self._expanded_row == row:
                widget.set_detail("")
                self._expanded_row = -1
            else:
                if self._expanded_row >= 0:
                    previous = self.item(self._expanded_row)
                    if previous is not None:
                        prev_widget = self.itemWidget(previous)
                        if isinstance(prev_widget, ListItemWidget):
                            prev_widget.set_detail("")
                widget.set_detail(_conflict_detail(entry.conflicts))
                self._expanded_row = row

        if entry.blank:
            self.entrySelected.emit("blank")
            return
        if entry.sources:
            self.entrySelected.emit(entry.sources[0].doc_id)
        elif entry.source:
            self.entrySelected.emit(entry.source)
        else:
            self.entrySelected.emit("")

    @property
    def entries(self) -> List:
        return list(self._entries)

    def entry_at(self, row: int):
        """按渲染顺序取回条目，供测试与详情联动使用。"""
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None
