"""提交闸门：结构化判定与按钮可见原因、loading 防重复测试。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtWidgets import QVBoxLayout, QWidget

from consult_evidence.gui.gate import GateButton, compute_gate_state


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_no_selection_is_disabled_with_actionable_reason():
    state = compute_gate_state([], {}, {})
    assert state["enabled"] is False
    assert len(state["reasons"]) == 1
    assert "勾选" in state["reasons"][0]


def test_unlocated_item_names_the_evidence():
    state = compute_gate_state(
        [{"doc_id": "doc-9"}],
        {"doc-9": False},
        {"doc-9": "证据 doc-9 未定位到原文，请重新勾选。"},
    )
    assert state["enabled"] is False
    assert any("doc-9" in reason and "未定位" in reason for reason in state["reasons"])


def test_missing_verify_result_blocks_submission():
    state = compute_gate_state([{"doc_id": "doc-1"}], {}, {})
    assert state["enabled"] is False
    assert any("doc-1" in reason for reason in state["reasons"])


def test_all_verified_enables_submission():
    state = compute_gate_state(
        [{"doc_id": "doc-1"}, {"doc_id": "doc-2"}],
        {"doc-1": True, "doc-2": True},
        {},
    )
    assert state["enabled"] is True
    assert state["reasons"] == []


def test_gate_button_shows_reason_in_tooltip_and_visible_label(qapp):
    host = QWidget()
    layout = QVBoxLayout(host)
    button = GateButton(parent=host)
    layout.addWidget(button)
    layout.addWidget(button.reason_label)
    host.show()

    state = compute_gate_state([], {}, {})
    button.apply(state)
    assert not button.isEnabled()
    assert "勾选" in button.toolTip()
    assert "勾选" in button.reason_label.text()
    assert not button.reason_label.isHidden()

    button.apply(compute_gate_state([{"doc_id": "d1"}], {"d1": True}, {}))
    assert button.isEnabled()
    assert button.reason_label.isHidden()


def test_gate_button_loading_blocks_repeat_click(qapp):
    button = GateButton()
    button.apply(compute_gate_state([{"doc_id": "d1"}], {"d1": True}, {}))
    assert button.isEnabled()
    button.start_loading()
    assert button.state == "loading"
    assert not button.isEnabled()
    button.finish_loading()
    assert button.isEnabled()
    assert button.state == "normal"
