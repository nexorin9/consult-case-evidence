"""主窗口冒烟测试：默认尺寸、装配、后台取数不阻塞、headless 提示。"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QEventLoop, QTimer

from consult_evidence.gui import app as app_mod


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_main_window_default_size(qapp):
    window = app_mod.MainWindow()
    assert window.width() == 1280
    assert window.height() == 768
    assert "会诊" in window.windowTitle()


def test_main_window_has_required_panels(qapp):
    window = app_mod.MainWindow()
    for name in (
        "visit_field", "fetch_button", "gate_button", "evidence_list",
        "timeline", "quote_panel", "ask_panel", "status",
    ):
        assert getattr(window, name, None) is not None


def test_headless_fallback_reason(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    reason = app_mod.headless_fallback_reason()
    assert reason and "无图形环境" in reason
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
    monkeypatch.setenv("DISPLAY", ":0")
    assert app_mod.headless_fallback_reason() == ""


def test_fetch_runs_in_background_and_updates_timeline(qapp):
    window = app_mod.MainWindow()
    entries = []

    def slow_fetch(visit_no: str):
        time.sleep(0.2)
        from consult_evidence.types import SourceRef, TimelineEntry

        return [
            TimelineEntry(
                time="2026-01-01T08:00:00", time_basis="sampled", raw_time="2026-01-01 08:00",
                sources=[SourceRef("LIS", "doc-lis-1", (0, 5))], summary="肌酐 1.2",
            )
        ]

    started = time.perf_counter()
    worker = window.fetch_evidence("ZY001", slow_fetch)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.1, f"取数阻塞了主线程：{elapsed:.3f}s"

    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    worker.signals.finished.connect(lambda _result: loop.quit())
    timer.start(3000)
    loop.exec()
    timer.stop()

    assert len(window.timeline.entries) == 1
    assert window.timeline.entries[0].summary == "肌酐 1.2"
    assert "取数完成" in window.status.currentMessage()


def test_gate_refresh_updates_button(qapp):
    window = app_mod.MainWindow()
    state = window.refresh_gate([], {}, {})
    assert state["enabled"] is False
    assert window.gate_button.reasons
    assert not window.gate_button.isEnabled()
    state = window.refresh_gate([{"doc_id": "d1"}], {"d1": True}, {})
    assert state["enabled"] is True
    assert window.gate_button.isEnabled()


def test_app_has_tray_and_menu(qapp):
    instance = app_mod.App(qapp)
    assert instance.tray is not None
    labels = [action.text() for action in instance.menu.actions()]
    for expected in ("打开窗口", "待会诊场次", "清理索引", "退出"):
        assert expected in labels
    assert instance.window.app is instance


def test_close_hides_to_tray(qapp):
    instance = app_mod.App(qapp)
    instance.window.show()
    instance.window.close()
    assert instance.window.isHidden()
