"""状态呈现：加载 / 空 / 错三态、轻量 Toast 与破坏性操作二次确认。

文案纪律：空态给「下一步建议」，错态按可重试分叉，所有状态标记用颜色 +
几何符号 + 文字三件齐全的表达，不使用 emoji。
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme


class StatePanel(QWidget):
    """三态容器：同一块区域在 loading / empty / error 间切换。

    页面内容态由调用方自行管理；本部件只负责三种占位态的渲染与动作按钮。
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = "content"
        self._retry_cb: Optional[Callable[[], None]] = None

        self.message_label = QLabel(self)
        self.message_label.setObjectName("stateMessage")
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignHCenter)
        self.hint_label = QLabel(self)
        self.hint_label.setObjectName("stateHint")
        self.hint_label.setProperty("uiRole", "secondary")
        self.hint_label.setWordWrap(True)
        self.hint_label.setAlignment(Qt.AlignHCenter)
        self.action_button = QPushButton(self)
        self.action_button.setObjectName("stateAction")
        self.action_button.clicked.connect(self.trigger_action)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            theme.SPACING["md"], theme.SPACING["lg"], theme.SPACING["md"], theme.SPACING["lg"]
        )
        layout.setSpacing(theme.SPACING["xs"])
        layout.addStretch(1)
        layout.addWidget(self.message_label, 0, Qt.AlignHCenter)
        layout.addWidget(self.hint_label, 0, Qt.AlignHCenter)
        layout.addWidget(self.action_button, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        self.hide()

    def show_loading(self, msg: str) -> None:
        """加载态：显示进度说明，禁用动作按钮。"""
        self.state = "loading"
        self.message_label.setText(f"正在检索… {msg}")
        self.hint_label.setText("证据线会逐条出现，已取到的结果不会丢失。")
        self.action_button.setText("")
        self.action_button.setEnabled(False)
        self.action_button.hide()
        self._retry_cb = None
        self.show()

    def show_empty(self, suggestion: str) -> None:
        """空态：说明无结果并给出下一步建议。"""
        self.state = "empty"
        self.message_label.setText("这一批没有可用的证据条目")
        self.hint_label.setText(suggestion or "试着放宽时间窗，或先勾选取数源重新拉取。")
        self.action_button.setText("")
        self.action_button.setEnabled(False)
        self.action_button.hide()
        self._retry_cb = None
        self.show()

    def show_error(
        self,
        kind: str,
        reason: str,
        retryable: bool,
        retry_cb: Optional[Callable[[], None]] = None,
    ) -> None:
        """错态：写明失败类别与原因；按可重试分叉动作。"""
        self.state = "error"
        self.message_label.setText(f"取数中断：{kind or '未知错误'}")
        self.hint_label.setText(reason or "原因暂不可用，请保留现场并联系信息科。")
        self._retry_cb = retry_cb
        self.action_button.setText("重试" if retryable else "保留人工入口")
        self.action_button.setEnabled(True)
        self.action_button.show()
        self.retryable = bool(retryable)
        self.show()

    def trigger_action(self) -> None:
        """供测试与按钮共用：执行当前错态动作（无回调则空操作）。"""
        if self._retry_cb is not None:
            self._retry_cb()


class Toast(QWidget):
    """非阻塞提示：定时自动消失，也可手动关闭；停靠父窗口右下角不遮挡列表。"""

    def __init__(self, text: str = "", duration_ms: int = 3000, parent=None) -> None:
        super().__init__(parent)
        self._duration_ms = max(0, int(duration_ms))
        self._label = QLabel(text, self)
        self._label.setObjectName("toastText")
        self._label.setWordWrap(True)
        self._close_button = QPushButton("关闭", self)
        self._close_button.setObjectName("toastClose")
        self._close_button.clicked.connect(self.close_manually)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SPACING["xs"], theme.HALF_UNIT, theme.HALF_UNIT, theme.HALF_UNIT)
        layout.setSpacing(theme.SPACING["xs"])
        layout.addWidget(self._label, 1)
        layout.addWidget(self._close_button, 0)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setObjectName("toast")

    @property
    def duration_ms(self) -> int:
        return self._duration_ms

    def set_duration(self, duration_ms: int) -> None:
        self._duration_ms = max(0, int(duration_ms))

    def setText(self, text: str) -> None:  # noqa: N802
        self._label.setText(text)

    def text(self) -> str:
        return self._label.text()

    def show_toast(self, text: str = "", duration_ms: Optional[int] = None) -> None:
        """显示提示并启动自动消失计时；父窗口存在时停靠右下角。"""
        if text:
            self.setText(text)
        if duration_ms is not None:
            self.set_duration(duration_ms)
        parent = self.parentWidget()
        if parent is not None:
            parent_rect = parent.geometry()
            self.adjustSize()
            x = parent_rect.right() - self.width() - theme.SPACING["sm"]
            y = parent_rect.bottom() - self.height() - theme.SPACING["sm"]
            self.move(max(parent_rect.left(), x), max(parent_rect.top(), y))
        self.show()
        self.raise_()
        self._timer.start(self._duration_ms)

    def close_manually(self) -> None:
        """手动关闭：先停表，避免延时计时秒再次触发隐藏。"""
        self._timer.stop()
        self.hide()


def confirm_destructive(parent, title: str, what: str) -> bool:
    """破坏性操作二次确认；明确写出将丢失什么，未确认返回 False。

    本函数只负责确认与返回，不执行任何删除动作；调用方必须依据返回值决定是否继续。
    """
    detail = f"此操作将丢失：{what}\n该操作不可撤销，请确认后再继续。"
    answer = QMessageBox.question(
        parent,
        title,
        detail,
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return answer == QMessageBox.Yes
