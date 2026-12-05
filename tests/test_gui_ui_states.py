"""三态面板、Toast 自动消失与破坏性确认测试。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from consult_evidence.gui.states import StatePanel, Toast, confirm_destructive


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_state_panel_three_states(qapp):
    panel = StatePanel()
    panel.show_loading("拉取 HIS 只读视图")
    assert panel.state == "loading"
    assert "正在检索" in panel.message_label.text()
    assert not panel.action_button.isVisible()

    panel.show_empty("试着放宽时间窗后重新取数")
    assert panel.state == "empty"
    assert "放宽时间窗" in panel.hint_label.text()

    panel.show_error("连接超时", "已重试 2 次，已完成结果已落盘", True)
    assert panel.state == "error"
    assert "连接超时" in panel.message_label.text()
    assert "已重试 2 次" in panel.hint_label.text()


def test_error_action_forks_on_retryable(qapp):
    panel = StatePanel()
    calls = []
    panel.show_error("连接超时", "可重试", True, lambda: calls.append("retry"))
    assert panel.action_button.text() == "重试"
    panel.trigger_action()
    assert calls == ["retry"]

    panel.show_error("源已下线", "保留人工入口", False, lambda: calls.append("manual"))
    assert panel.action_button.text() == "保留人工入口"
    panel.trigger_action()
    assert calls == ["retry", "manual"]


def test_toast_auto_dismisses(qapp):
    toast = Toast("已加入待提交", duration_ms=10)
    toast.show_toast()
    assert not toast.isHidden()
    QTest.qWait(80)
    assert toast.isHidden()


def test_toast_manual_close_stops_timer(qapp):
    toast = Toast("提示", duration_ms=5000)
    toast.show_toast()
    assert not toast.isHidden()
    toast.close_manually()
    assert toast.isHidden()
    assert not toast._timer.isActive()


def test_confirm_destructive_requires_confirmation(qapp, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.No)
    assert confirm_destructive(None, "清理索引", "所有过期索引记录") is False

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Yes)
    assert confirm_destructive(None, "清理索引", "所有过期索引记录") is True


def test_confirm_destructive_mentions_what_is_lost(qapp, monkeypatch):
    captured = {}

    def fake_question(parent, title, text, *args, **kwargs):
        captured["title"] = title
        captured["text"] = text
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", fake_question)
    assert confirm_destructive(None, "清理索引", "所有过期索引记录") is False
    assert "所有过期索引记录" in captured["text"]
    assert "不可撤销" in captured["text"]
