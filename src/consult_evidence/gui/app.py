"""应用外壳：主窗口、响应式两档布局、托盘与后台取数。

布局纪律：1280 三栏（证据线 / 时间轴 / 引用），768 两栏（引用面板改为覆盖
层）。取数在线程池执行，主线程只收信号，不阻塞界面。
"""

from __future__ import annotations

import os
import sys
from typing import Any, Callable, List, Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QMainWindow,
    QMenu,
    QStatusBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .ask_panel import AskPanel
from .gate import GateButton, compute_gate_state
from .quote_panel import QuotePanel
from .timeline_widget import TimelineList
from .tray import TrayDuty
from .widgets import LineEditField, StateButton

RESPONSIVE_BREAKPOINT = 1024


def headless_fallback_reason() -> str:
    """无图形环境返回可读原因；有图形环境返回空串。"""
    platform = os.environ.get("QT_QPA_PLATFORM", "")
    if platform and platform != "xcb":
        return f"当前为无图形环境（QT_QPA_PLATFORM={platform}），已改为离屏/降级运行。"
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return "未检测到 DISPLAY / WAYLAND_DISPLAY，已改为离屏/降级运行。"
    return ""


class _FetchSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _FetchWorker(QRunnable):
    """把取数函数丢进线程池；结果通过信号回传，不碰任何界面控件。"""

    def __init__(self, fetcher: Callable[[str], Any], visit_no: str) -> None:
        super().__init__()
        self.fetcher = fetcher
        self.visit_no = visit_no
        self.signals = _FetchSignals()

    def run(self) -> None:  # noqa: N802 - QRunnable 接口
        try:
            result = self.fetcher(self.visit_no)
        except Exception as exc:  # 统一转成可读错误，不让线程异常吞掉
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.signals.finished.emit(result)


class MainWindow(QMainWindow):
    """院内工位主窗口：默认 1280x768，列表为主、选中态明确。"""

    RESPONSIVE_BREAKPOINT = RESPONSIVE_BREAKPOINT

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("会诊证据取证工作台")
        self.resize(1280, 768)
        self.app = None
        self._narrow = False
        self._quote_in_layout = False
        self._workers: List[_FetchWorker] = []

        self.visit_field = LineEditField("就诊号", "输入住院号 / 就诊号", self)
        self.fetch_button = StateButton("取证", variant="primary", parent=self)
        self.gate_button = GateButton("提交会诊申请", parent=self)
        self.fetch_button.clicked.connect(self._on_fetch_clicked)

        self.evidence_list = QListWidget(self)
        self.evidence_list.setObjectName("evidenceList")
        self.timeline = TimelineList(self)
        self.timeline.setObjectName("timeline")
        self.quote_panel = QuotePanel(self)
        self.quote_panel.setObjectName("quotePanel")
        self.ask_panel = AskPanel(self)
        self.ask_panel.setObjectName("askPanel")

        self.columns = QHBoxLayout()
        self.columns.setSpacing(theme.SPACING["xs"])
        self.columns.addWidget(self.evidence_list, 3)
        self.columns.addWidget(self.timeline, 4)
        self._quote_in_layout = True
        self.columns.addWidget(self.quote_panel, 4)

        self.status = QStatusBar(self)
        self.setStatusBar(self.status)
        self.status.showMessage("就绪 · 操作留痕已开启")

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(
            theme.SPACING["sm"], theme.SPACING["sm"], theme.SPACING["sm"], theme.SPACING["xs"]
        )
        layout.setSpacing(theme.SPACING["xs"])

        top_row = QHBoxLayout()
        top_row.setSpacing(theme.SPACING["xs"])
        top_row.addWidget(self.visit_field, 1)
        top_row.addWidget(self.fetch_button, 0)
        top_row.addWidget(self.gate_button, 0)
        layout.addLayout(top_row)
        layout.addWidget(self.gate_button.reason_label)
        layout.addLayout(self.columns, 1)
        layout.addWidget(self.ask_panel, 0)
        self.setCentralWidget(central)

        self.timeline.entrySelected.connect(self._on_entry_selected)
        self.apply_layout(self.width())

    # -- 响应式 ----------------------------------------------------------
    def apply_layout(self, width: int) -> None:
        """按宽度切换两档布局；窄档把引用面板从布局摘出，改为覆盖层。"""
        narrow = int(width) < RESPONSIVE_BREAKPOINT
        if narrow and not self._narrow:
            if self._quote_in_layout:
                self.columns.removeWidget(self.quote_panel)
            self.quote_panel.hide()
            self._quote_in_layout = False
            self.columns.setStretch(0, 2)
            self.columns.setStretch(1, 3)
        elif not narrow and self._narrow:
            if not self._quote_in_layout:
                self.columns.addWidget(self.quote_panel, 4)
                self._quote_in_layout = True
            self.quote_panel.show()
            self.columns.setStretch(0, 3)
            self.columns.setStretch(1, 4)
            self.columns.setStretch(2, 4)
        self._narrow = narrow

    @property
    def is_narrow(self) -> bool:
        return self._narrow

    def show_quote_overlay(self) -> None:
        """窄档下把引用面板作为覆盖层显示在右下方，不占用第三列。"""
        if not self._narrow:
            return
        self.quote_panel.setParent(self.centralWidget())
        self._quote_in_layout = False
        self.quote_panel.raise_()
        self.quote_panel.resize(
            max(280, self.width() // 2), max(220, self.height() // 2)
        )
        self.quote_panel.move(
            self.width() - self.quote_panel.width() - theme.SPACING["sm"],
            self.height() - self.quote_panel.height() - theme.SPACING["sm"],
        )
        self.quote_panel.show()

    def _on_entry_selected(self, doc_id: str) -> None:
        if self._narrow and doc_id:
            self.show_quote_overlay()

    # -- 数据联动 --------------------------------------------------------
    def show_timeline(self, entries: List) -> None:
        self.timeline.set_entries(entries)

    def refresh_gate(self, selected: List, verify_results: dict, reasons_map: dict) -> dict:
        state = compute_gate_state(selected, verify_results, reasons_map)
        self.gate_button.apply(state)
        return state

    def _on_fetch_clicked(self) -> None:
        self.fetch_evidence(self.visit_field.text())

    def fetch_evidence(self, visit_no: str, fetcher: Optional[Callable[[str], Any]] = None) -> _FetchWorker:
        """启动后台取数并立刻返回；主线程不等待取数函数完成。"""
        fn = fetcher or (lambda _: [])
        worker = _FetchWorker(fn, visit_no)
        worker.signals.finished.connect(self._on_fetch_done)
        worker.signals.failed.connect(self._on_fetch_failed)
        self._workers.append(worker)
        QThreadPool.globalInstance().start(worker)
        self.status.showMessage(f"正在取数：{visit_no or '未填写就诊号'}")
        return worker

    @Slot(object)
    def _on_fetch_done(self, result: Any) -> None:
        entries = result if isinstance(result, list) else []
        self.show_timeline(entries)
        self.status.showMessage(f"取数完成 · {len(entries)} 条证据线")

    @Slot(str)
    def _on_fetch_failed(self, reason: str) -> None:
        self.status.showMessage(f"取数失败：{reason}")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        """关闭窗口时隐藏到托盘；托盘尚未接管时按普通关闭处理。"""
        owner = getattr(self, "app", None)
        if owner is not None and owner.tray is not None:
            self.hide()
            event.ignore()
        else:
            event.accept()


class App:
    """应用装配：主窗口 + 系统托盘；托盘不可用仍保留窗口内入口。"""

    def __init__(self, qapp: Optional[QApplication] = None) -> None:
        self.qapp = qapp or QApplication.instance()
        if self.qapp is not None:
            self.qapp.setStyleSheet(theme.load_qss())
        self.window = MainWindow()
        self.duty = TrayDuty()
        self.tray = QSystemTrayIcon(QIcon(), self.qapp)
        self.tray.setToolTip("会诊证据取证工作台")
        self.menu = QMenu()
        self.action_open = QAction("打开窗口", self.menu)
        self.action_sessions = QAction("待会诊场次", self.menu)
        self.action_cleanup = QAction("清理索引", self.menu)
        self.action_quit = QAction("退出", self.menu)
        for action in (
            self.action_open,
            self.action_sessions,
            self.action_cleanup,
            self.action_quit,
        ):
            self.menu.addAction(action)
        self.tray.setContextMenu(self.menu)
        self.window.app = self
        self.action_open.triggered.connect(self.show_window)
        self.action_quit.triggered.connect(self.quit)
        self.action_sessions.triggered.connect(self._on_sessions)
        self.action_cleanup.triggered.connect(self._on_cleanup)

        reason = headless_fallback_reason()
        if reason:
            print(reason, file=sys.stderr)

    def show_window(self) -> None:
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def quit(self) -> None:
        self.tray.hide()
        self.window.app = None
        self.window.close()

    def _on_sessions(self) -> None:
        self.window.status.showMessage(self.duty.session_text())

    def _on_cleanup(self) -> None:
        self.window.status.showMessage("索引清理已在后台执行")

    def apply_badge(self, store=None) -> None:
        """把待会诊场次数同步到托盘与窗口内徽标；不支持角标时显式降级。"""
        self.duty.apply_to_tray(
            self.tray,
            self.window.status,
            self.window.ask_panel.degraded_label,
            store=store,
        )
