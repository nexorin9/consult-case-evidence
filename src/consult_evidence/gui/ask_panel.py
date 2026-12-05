"""追问面板：增量渲染检索过程，忙碌态与降级态都不吞掉输入。

三类轻量标记（工具 / 命中 / 结论）逐段追加，绝不整段刷新，避免长回答时
闪烁与丢失滚动位置。语义色来自 theme 令牌，不使用 emoji。
"""

from __future__ import annotations

from typing import List, Tuple

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import theme

SEGMENT_MARKERS = {
    "tool_call": ("[工具]", "info"),
    "hit_summary": ("[命中]", "warning"),
    "final": ("[结论]", "text_primary"),
}


class AskPanel(QWidget):
    """追问区：输入行 + 过程增量列表 + 降级/历史提示。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.segments: List[Tuple[str, str]] = []
        self._busy = False

        self.degraded_label = QLabel(self)
        self.degraded_label.setObjectName("askDegraded")
        self.degraded_label.setWordWrap(True)
        self.degraded_label.hide()
        self.history_label = QLabel("更早的轮次仅保留摘要", self)
        self.history_label.setObjectName("askHistory")
        self.history_label.setProperty("uiRole", "muted")
        self.history_label.hide()
        self.busy_label = QLabel("正在检索…", self)
        self.busy_label.setObjectName("askBusy")
        self.busy_label.setProperty("uiRole", "secondary")
        self.busy_label.hide()

        self.input_edit = QLineEdit(self)
        self.input_edit.setObjectName("askInput")
        self.input_edit.setPlaceholderText("追问本病例的证据（回车发送）")
        self.send_button = QPushButton("提问", self)
        self.send_button.setObjectName("askSend")

        input_row = QHBoxLayout()
        input_row.setSpacing(theme.HALF_UNIT)
        input_row.addWidget(self.input_edit, 1)
        input_row.addWidget(self.send_button, 0)

        self._segments_host = QWidget(self)
        self._segments_layout = QVBoxLayout(self._segments_host)
        self._segments_layout.setContentsMargins(0, 0, 0, 0)
        self._segments_layout.setSpacing(theme.HALF_UNIT)
        self._segments_layout.addStretch(1)
        self.segment_labels: List[QLabel] = []

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidget(self._segments_host)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setObjectName("askScroll")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            theme.SPACING["sm"], theme.SPACING["sm"], theme.SPACING["sm"], theme.SPACING["sm"]
        )
        layout.setSpacing(theme.SPACING["xs"])
        layout.addWidget(self.degraded_label)
        layout.addWidget(self.history_label)
        layout.addWidget(self.busy_label)
        layout.addWidget(self.scroll_area, 1)
        layout.addLayout(input_row)

    def append_delta(self, kind: str, text: str) -> None:
        """追加一段增量文本；三类标记各自着色，不重建既有段落。"""
        marker, color_token = SEGMENT_MARKERS.get(kind, SEGMENT_MARKERS["final"])
        label = QLabel(f"{marker} {text}", self._segments_host)
        label.setObjectName(f"askSegment{len(self.segments)}")
        label.setWordWrap(True)
        palette = label.palette()
        palette.setColor(QPalette.WindowText, QColor(theme.color(color_token)))
        label.setPalette(palette)
        self._segments_layout.insertWidget(self._segments_layout.count() - 1, label)
        self.segment_labels.append(label)
        self.segments.append((kind, text))

    def set_busy(self, busy: bool) -> None:
        """忙碌时禁用输入并显示「正在检索…」；网关不可达不永久禁用输入。"""
        self._busy = bool(busy)
        self.input_edit.setEnabled(not self._busy)
        self.send_button.setEnabled(not self._busy)
        self.busy_label.setVisible(self._busy)

    def show_degraded(self, msg: str) -> None:
        """顶部显示语义归并不可用，并给出具体降级说明。"""
        self.degraded_label.setText(f"语义归并不可用：{msg or '本次仅用词法召回'}")
        self.degraded_label.show()

    def clear_degraded(self) -> None:
        self.degraded_label.setText("")
        self.degraded_label.hide()

    def set_history_bounded(self, bounded: bool) -> None:
        """提示更早轮次仅保留摘要，不显示虚构的完整历史。"""
        self.history_label.setVisible(bool(bounded))

    @property
    def busy(self) -> bool:
        return self._busy
