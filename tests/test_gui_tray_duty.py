"""托盘职责：场次计数、角标降级与 TTL 后台清理测试。"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtWidgets import QLabel, QSystemTrayIcon

from consult_evidence.gui.tray import UNAVAILABLE_TEXT, TrayDuty


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


class _Store:
    def __init__(self, value):
        self.value = value

    def pending_session_count(self):
        return self.value


class _SlowStore:
    def ttl_cleanup(self, ttl):
        time.sleep(0.15)
        return 5


def test_session_count_unavailable_never_fakes_number():
    duty = TrayDuty()
    assert duty.session_count() is None
    assert duty.session_text() == UNAVAILABLE_TEXT
    assert duty.session_count("not-a-store") is None


def test_session_count_accepts_store_shapes():
    duty = TrayDuty()
    assert duty.session_count(_Store(3)) == 3
    assert duty.session_count({"pending_sessions": 2}) == 2
    assert duty.session_count([1, 2, 4]) == 3
    assert duty.session_count(-5) == 0
    assert duty.session_count({"pending_sessions": "bad"}) is None
    assert duty.session_text({"pending_sessions": 4}) == "4 场待开会诊"


def test_badge_capability_override():
    assert TrayDuty(badge_supported=False).badge_supported() is False
    assert TrayDuty(badge_supported=True).badge_supported() is True


def test_no_badge_degrades_to_window_label_and_explicit_hint(qapp):
    duty = TrayDuty(badge_supported=False)
    tray = QSystemTrayIcon()
    badge = QLabel()
    degrade = QLabel()
    text = duty.apply_to_tray(tray, badge, degrade, {"pending_sessions": 2})
    assert text == "2 场待开会诊"
    assert tray.toolTip() == text
    assert "窗口内徽标" in badge.text()
    assert not degrade.isHidden()
    assert "降级" in degrade.text()


def test_badge_supported_uses_count_directly(qapp):
    duty = TrayDuty(badge_supported=True)
    tray = QSystemTrayIcon()
    badge = QLabel()
    degrade = QLabel()
    text = duty.apply_to_tray(tray, badge, degrade, _Store(1))
    assert text == "1 场待开会诊"
    assert badge.text() == text
    assert degrade.isHidden()


def test_cleanup_expired_runs_in_background(qapp):
    duty = TrayDuty()
    started = time.perf_counter()
    handle = duty.cleanup_expired(_SlowStore(), 10)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.08, f"清理阻塞了前台：{elapsed:.3f}s"
    assert handle.result(3000) == 5
    assert handle.done


def test_cleanup_expired_supports_dict_store(qapp):
    duty = TrayDuty()
    store = {"fresh": 999, "expired": 1}
    handle = duty.cleanup_expired(store, 100)
    assert handle.result(3000) == 1
    assert "expired" not in store
    assert "fresh" in store
