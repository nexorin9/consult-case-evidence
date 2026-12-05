"""追问面板：逐段追加、三类标记、忙碌禁用与降级提示测试。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from consult_evidence.gui.ask_panel import AskPanel, SEGMENT_MARKERS


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_append_delta_keeps_order_without_full_refresh(qapp):
    panel = AskPanel()
    panel.append_delta("tool_call", "拉取 LIS")
    first = panel.segment_labels[0]
    panel.append_delta("hit_summary", "命中 3 条")
    panel.append_delta("final", "肌酐升高，建议复核")
    assert panel.segments == [
        ("tool_call", "拉取 LIS"),
        ("hit_summary", "命中 3 条"),
        ("final", "肌酐升高，建议复核"),
    ]
    assert panel.segment_labels[0] is first
    assert len(panel.segment_labels) == 3
    assert "[工具]" in panel.segment_labels[0].text()
    assert "[命中]" in panel.segment_labels[1].text()
    assert "[结论]" in panel.segment_labels[2].text()


def test_three_segment_kinds_have_distinct_markers():
    assert set(SEGMENT_MARKERS) == {"tool_call", "hit_summary", "final"}
    markers = [value[0] for value in SEGMENT_MARKERS.values()]
    assert len(set(markers)) == 3


def test_busy_state_disables_input_and_shows_hint(qapp):
    panel = AskPanel()
    panel.set_busy(True)
    assert panel.busy is True
    assert not panel.input_edit.isEnabled()
    assert not panel.send_button.isEnabled()
    assert not panel.busy_label.isHidden()
    assert "正在检索" in panel.busy_label.text()
    panel.set_busy(False)
    assert panel.input_edit.isEnabled()


def test_input_recovers_after_unreachable_gateway(qapp):
    panel = AskPanel()
    panel.show_degraded("向量服务不可达")
    panel.set_busy(True)
    panel.set_busy(False)
    assert panel.input_edit.isEnabled(), "网关不可达不应永久禁用输入"


def test_degraded_and_bounded_history_hints(qapp):
    panel = AskPanel()
    assert panel.degraded_label.isHidden()
    panel.show_degraded("语义归并本次未启用")
    assert not panel.degraded_label.isHidden()
    assert "语义归并不可用" in panel.degraded_label.text()
    assert "语义归并本次未启用" in panel.degraded_label.text()
    panel.clear_degraded()
    assert panel.degraded_label.isHidden()

    assert panel.history_label.isHidden()
    panel.set_history_bounded(True)
    assert not panel.history_label.isHidden()
    assert "更早的轮次仅保留摘要" in panel.history_label.text()
    panel.set_history_bounded(False)
    assert panel.history_label.isHidden()
