"""基础控件：四态按钮、输入字段、列表项与状态标记。

所有颜色只经 :mod:`consult_evidence.gui.theme` 的语义令牌取用；状态一律通过
``theme.style_key`` 生成的 ``uiState`` / ``uiVariant`` 属性分发给 theme.qss。
本模块不出现十六进制色值，也不使用 emoji 图标。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme


class StateButton(QPushButton):
    """四态按钮：normal / hover / active / disabled / loading。

    鼠标进入与按下由本类显式记录到 ``uiState`` 属性；``disabled`` 与
    ``loading`` 为强制态，优先级高于指针态。loading 态同时禁用点击，防止
    取数或提交被重复触发。
    """

    def __init__(self, text: str = "", *, variant: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self._base_text = text
        self._variant = variant
        self._loading = False
        self._hovered = False
        self._pressed = False
        self._state = "normal"
        self.setProperty("uiVariant", variant)
        self._refresh_state()

    # -- 状态 ------------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def variant(self) -> str:
        return self._variant

    def style_key_for(self, state: str) -> str:
        """取该控件在指定状态下的规范样式键（取自 theme.style_key）。"""
        return theme.style_key("QPushButton", state, self._variant)

    def _refresh_state(self) -> None:
        if self._loading:
            state = "loading"
        elif not super().isEnabled():
            state = "disabled"
        elif self._pressed:
            state = "active"
        elif self._hovered:
            state = "hover"
        else:
            state = "normal"
        self._state = state
        self.setProperty("uiState", state)
        self.style().polish(self)
        self.update()

    def set_loading(self, loading: bool) -> None:
        """切换 loading 态；进入时禁用按钮，退出后恢复原文本与可用性。"""
        self._loading = bool(loading)
        if self._loading:
            super().setEnabled(False)
            self.setText("处理中…")
        else:
            super().setEnabled(True)
            self.setText(self._base_text)
        self._refresh_state()

    def set_enabled(self, enabled: bool) -> None:
        """显式设置启用态，与 loading 态互相独立。"""
        super().setEnabled(bool(enabled))
        self._refresh_state()

    # -- Qt 事件：记录 hover / active -----------------------------------
    def enterEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        self._hovered = True
        self._refresh_state()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._pressed = False
        self._refresh_state()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = True
        self._refresh_state()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._pressed = False
        self._refresh_state()
        super().mouseReleaseEvent(event)


class LineEditField(QWidget):
    """带标题的输入字段：标题 + 输入框，统一间距与焦点样式。"""

    textChanged = Signal(str)

    def __init__(self, label: str = "", placeholder: str = "", parent=None) -> None:
        super().__init__(parent)
        self._label = QLabel(label, self)
        self._label.setProperty("uiRole", "secondary")
        self._edit = QLineEdit(self)
        self._edit.setPlaceholderText(placeholder)
        self._edit.setClearButtonEnabled(False)
        self._edit.textChanged.connect(self.textChanged.emit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.HALF_UNIT)
        layout.addWidget(self._label)
        layout.addWidget(self._edit)

    @property
    def edit(self) -> QLineEdit:
        return self._edit

    @property
    def label(self) -> QLabel:
        return self._label

    def text(self) -> str:
        return self._edit.text()

    def setText(self, text: str) -> None:  # noqa: N802
        self._edit.setText(text)

    def set_enabled(self, enabled: bool) -> None:
        self._edit.setEnabled(bool(enabled))
        self._label.setEnabled(bool(enabled))


class StatusTag(QLabel):
    """状态标记：颜色 + 几何符号 + 文字，三件齐全，不用 emoji。"""

    def __init__(self, text: str = "", kind: str = "neutral", parent=None) -> None:
        super().__init__(parent)
        self._kind = ""
        self.set_status(kind, text)
        self.setWordWrap(False)

    def set_status(self, kind: str, text: str) -> None:
        """按语义类别设置标记；未知类别回落到 neutral，绝不静默用裸色。"""
        if kind not in theme.STATUS_MARKERS:
            kind = "neutral"
        marker, color_token = theme.STATUS_MARKERS[kind]
        self._kind = kind
        self.setText(f"{marker} {text}".strip())
        palette = self.palette()
        palette.setColor(QPalette.WindowText, QColor(theme.color(color_token)))
        self.setPalette(palette)
        self.setProperty("uiStatus", kind)
        self.setToolTip(text)

    @property
    def kind(self) -> str:
        return self._kind


class ListItemWidget(QWidget):
    """证据线列表项：上行为时间/口径/来源，下行为摘要与状态标记。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.meta_label = QLabel(self)
        self.meta_label.setProperty("uiRole", "muted")
        self.summary_label = QLabel(self)
        self.summary_label.setWordWrap(True)
        self.status_tag = StatusTag("", "neutral", self)
        self.detail_label = QLabel(self)
        self.detail_label.setObjectName("itemDetail")
        self.detail_label.setProperty("uiRole", "secondary")
        self.detail_label.setWordWrap(True)
        self.detail_label.hide()

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(theme.HALF_UNIT)
        header.addWidget(self.meta_label, 0, Qt.AlignLeft)
        header.addStretch(1)
        header.addWidget(self.status_tag, 0, Qt.AlignRight)

        body = QVBoxLayout(self)
        body.setContentsMargins(theme.HALF_UNIT, theme.HALF_UNIT, theme.HALF_UNIT, theme.HALF_UNIT)
        body.setSpacing(theme.HALF_UNIT)
        body.addLayout(header)
        body.addWidget(self.summary_label)
        body.addWidget(self.detail_label)

    def set_data(self, *, meta: str, summary: str, kind: str = "neutral", tag: str = "") -> None:
        """填充一行：meta 为时间/口径/来源的拼接串，summary 为摘要。"""
        self.meta_label.setText(meta)
        self.summary_label.setText(summary)
        self.status_tag.set_status(kind, tag)

    def set_selected(self, selected: bool) -> None:
        """同步选中态到 QSS 属性，供列表项高亮规则命中。"""
        self.setProperty("uiSelected", "true" if selected else "false")
        self.style().polish(self)
        self.update()

    def set_detail(self, text: str) -> None:
        """展开/收起明细区；空文本收起，非空文本显示两侧取值与出处。"""
        self.detail_label.setText(text)
        self.detail_label.setVisible(bool(text))
