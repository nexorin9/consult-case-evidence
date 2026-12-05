"""引用面板：结论区 + 等宽原文高亮 + 出处与回查结果。

回查失败时只显示「未定位到原文」，绝不回退成整段原文展示——避免医生误把
整段文本当成被引用的证据。所有颜色取自 theme 令牌。
"""

from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .widgets import StatusTag


class QuotePanel(QWidget):
    """单条证据的引用详情面板。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = "empty"
        self.original = ""
        self.highlighted_text = ""
        self.highlight_start = -1
        self.highlight_end = -1
        self._item = None

        self.draft_tag = StatusTag("模型草稿，需人工复核", "warning", self)
        self.claim_label = QLabel(self)
        self.claim_label.setObjectName("quoteClaim")
        self.claim_label.setWordWrap(True)
        self.claim_label.setProperty("uiRole", "title")

        self.quote_edit = QTextEdit(self)
        self.quote_edit.setObjectName("quoteOriginal")
        self.quote_edit.setReadOnly(True)
        self.quote_edit.setLineWrapMode(QTextEdit.NoWrap)
        self.quote_edit.setPlainText("尚未选择证据。")

        self.source_label = QLabel(self)
        self.source_label.setObjectName("quoteSource")
        self.source_label.setProperty("uiRole", "mono")
        self.source_label.setWordWrap(True)
        self.verify_tag = StatusTag("", "neutral", self)

        top = QVBoxLayout()
        top.setSpacing(theme.HALF_UNIT)
        top.addWidget(self.draft_tag, 0, Qt.AlignLeft)
        top.addWidget(self.claim_label)

        meta = QVBoxLayout()
        meta.setSpacing(theme.HALF_UNIT)
        meta.addWidget(self.source_label)
        meta.addWidget(self.verify_tag, 0, Qt.AlignLeft)

        scroll = QScrollArea(self)
        scroll.setWidget(self.quote_edit)
        scroll.setWidgetResizable(True)
        scroll.setObjectName("quoteScroll")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            theme.SPACING["sm"], theme.SPACING["sm"], theme.SPACING["sm"], theme.SPACING["sm"]
        )
        layout.setSpacing(theme.SPACING["xs"])
        layout.addLayout(top)
        layout.addWidget(scroll, 1)
        layout.addLayout(meta)

    @staticmethod
    def _short_hash(value: str) -> str:
        return (value or "")[:8] or "无"

    def _render_failure(self) -> None:
        """回查失败：只放提示，不放原文，避免整段回退。"""
        self.state = "not_found"
        self.quote_edit.setPlainText("未定位到原文，无法展示引用片段。")
        self.highlighted_text = ""
        self.highlight_start = -1
        self.highlight_end = -1
        self.verify_tag.set_status("danger", "未定位到原文")

    def show_item(self, item, original: str, verify_ok: Optional[bool] = None) -> None:
        """渲染一条证据；``verify_ok`` 为回查结论，缺省时按 offset 与 reason 推断。"""
        self._item = item
        self.original = original or ""
        start = int(item.offset.get("start", -1)) if item.offset else -1
        end = int(item.offset.get("end", -1)) if item.offset else -1
        in_range = 0 <= start < end <= len(self.original)

        if verify_ok is None:
            failed = (not in_range) or ("未定位" in (item.reason or ""))
        else:
            failed = not verify_ok

        if item.draft:
            self.draft_tag.set_status("warning", "模型草稿，需人工复核")
            self.draft_tag.show()
        else:
            self.draft_tag.set_status("success", "已人工复核")
            self.draft_tag.show()
        self.claim_label.setText(item.claim or "（无结论文本）")

        self.source_label.setText(
            f"{item.source} / {item.doc_id} / [{start}:{end}] / "
            f"#{self._short_hash(item.quote_hash)}"
        )

        if failed:
            self._render_failure()
            return

        self.state = "ok"
        self.highlight_start = start
        self.highlight_end = end
        self.highlighted_text = self.original[start:end]
        bg = theme.color("accent_soft")
        fg = theme.color("text_primary")
        prefix = html.escape(self.original[:start])
        hit = html.escape(self.highlighted_text)
        suffix = html.escape(self.original[end:])
        markup = (
            f'<pre style="color:{fg};white-space:pre-wrap;">'
            f"{prefix}"
            f'<span style="background-color:{bg};color:{fg};">{hit}</span>'
            f"{suffix}</pre>"
        )
        self.quote_edit.setHtml(markup)
        self.verify_tag.set_status("success", "已回查定位到原文")

    @property
    def item(self):
        return self._item
