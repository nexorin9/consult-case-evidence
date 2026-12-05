"""托盘职责：场次数、角标降级与后台清理。

计数拿不到就显示「场次不可用」，绝不编造数字；托盘不支持角标时，把计数放
到窗口内徽标并给出显式降级提示。TTL 清理走线程池，不阻塞前台。
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QEventLoop, QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import QLabel, QSystemTrayIcon

UNAVAILABLE_TEXT = "场次不可用"


class _CleanupSignals(QObject):
    finished = Signal(int)


class _CleanupWorker(QRunnable):
    def __init__(self, store: Any, ttl: int, signals: _CleanupSignals) -> None:
        super().__init__()
        self.store = store
        self.ttl = ttl
        self.signals = signals

    def run(self) -> None:  # noqa: N802
        count = 0
        try:
            if hasattr(self.store, "ttl_cleanup"):
                count = self.store.ttl_cleanup(self.ttl)
            elif hasattr(self.store, "cleanup_expired"):
                count = self.store.cleanup_expired(self.ttl)
            elif isinstance(self.store, dict):
                expired = [
                    key for key, value in self.store.items()
                    if isinstance(value, (int, float)) and value < self.ttl
                ]
                for key in expired:
                    self.store.pop(key, None)
                count = len(expired)
        except Exception:
            count = 0
        self.signals.finished.emit(max(0, int(count or 0)))


class CleanupHandle(QObject):
    """后台清理句柄：调用方可选等待结果，前台不必阻塞。"""

    finished = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self._result: Optional[int] = None
        self.signals = _CleanupSignals()

    @property
    def done(self) -> bool:
        return self._result is not None

    def result(self, timeout_ms: int = 3000) -> int:
        """需要结果时再等待；前台默认路径不会调用此方法。"""
        if self._result is None and timeout_ms > 0:
            loop = QEventLoop()
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            self.finished.connect(lambda _value: loop.quit())
            timer.start(timeout_ms)
            loop.exec()
            timer.stop()
        return self._result or 0

    def _set_result(self, value: int) -> None:
        self._result = max(0, int(value))
        self.finished.emit(self._result)


class TrayDuty:
    """托盘相关业务：场次计数、角标能力探测、TTL 清理。"""

    def __init__(self, *, badge_supported: Optional[bool] = None) -> None:
        self._badge_override = badge_supported

    def session_count(self, store: Any = None) -> Optional[int]:
        """返回待会诊场次数；来源不可用返回 None，不造假数字。"""
        if store is None:
            return None
        try:
            if hasattr(store, "pending_session_count"):
                value = store.pending_session_count()
            elif hasattr(store, "get"):
                value = store.get("pending_sessions")
            elif isinstance(store, (list, tuple, set)):
                value = len(store)
            elif isinstance(store, int):
                value = store
            else:
                return None
        except Exception:
            return None
        if value is None:
            return None
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return None

    def session_text(self, store: Any = None) -> str:
        """托盘/徽标文案：不可用时明确说不可用。"""
        count = self.session_count(store)
        return UNAVAILABLE_TEXT if count is None else f"{count} 场待开会诊"

    def badge_supported(self) -> bool:
        """探测系统托盘角标能力；测试可显式覆盖。"""
        if self._badge_override is not None:
            return bool(self._badge_override)
        try:
            return bool(QSystemTrayIcon.isSystemTrayAvailable())
        except Exception:
            return False

    def apply_to_tray(
        self,
        tray: QSystemTrayIcon,
        badge_label: QLabel,
        degrade_label: QLabel,
        store: Any = None,
    ) -> str:
        """把场次数写进 tooltip；不支持角标时补窗口内徽标与降级说明。"""
        text = self.session_text(store)
        tray.setToolTip(text)
        supported = self.badge_supported()
        if supported:
            badge_label.setText(text)
            badge_label.show()
            degrade_label.setText("")
            degrade_label.hide()
        else:
            badge_label.setText(f"窗口内徽标：{text}")
            badge_label.show()
            degrade_label.setText("系统托盘不支持角标，已在窗口内显示计数（功能降级）")
            degrade_label.show()
        return text

    def cleanup_expired(self, store: Any, ttl: int, *, on_done=None) -> CleanupHandle:
        """在线程池执行过期索引清理，立即返回句柄；不阻塞前台。"""
        handle = CleanupHandle()
        worker = _CleanupWorker(store, ttl, handle.signals)
        handle._worker = worker  # 保活，避免线程池执行前被 GC
        handle.signals.finished.connect(handle._set_result)
        if on_done is not None:
            handle.finished.connect(on_done)
        QThreadPool.globalInstance().start(worker)
        return handle
