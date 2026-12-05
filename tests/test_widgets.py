"""基础控件四态、输入字段与状态标记的单元测试。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import Qt

from consult_evidence.gui import theme, widgets


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.mark.parametrize("state", ["normal", "hover", "active", "disabled", "loading"])
def test_state_button_style_keys_available(qapp, state):
    button = widgets.StateButton("取证")
    assert button.style_key_for(state) == f"QPushButton--{state}"
    for other in ("normal", "hover", "active", "disabled", "loading"):
        assert button.style_key_for(other)


def test_state_button_variant_key(qapp):
    button = widgets.StateButton("取证", variant="primary")
    assert button.style_key_for("loading") == "QPushButton--loading--primary"
    assert button.property("uiVariant") == "primary"


def test_state_button_loading_locks_repeat_click(qapp):
    button = widgets.StateButton("提交")
    button.set_loading(True)
    assert button.state == "loading"
    assert button.property("uiState") == "loading"
    assert not button.isEnabled()
    assert "处理中" in button.text()
    button.set_loading(False)
    assert button.state == "normal"
    assert button.isEnabled()
    assert button.text() == "提交"


def test_state_button_disabled_state(qapp):
    button = widgets.StateButton("取证")
    button.set_enabled(False)
    assert button.state == "disabled"
    assert button.property("uiState") == "disabled"
    button.set_enabled(True)
    assert button.state == "normal"


def test_state_button_hover_and_active_tracked(qapp):
    button = widgets.StateButton("取证")
    from PySide6.QtGui import QEnterEvent, QMouseEvent
    from PySide6.QtCore import QEvent, QPoint, QPointF

    enter = QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1))
    button.enterEvent(enter)
    assert button.state == "hover"
    press = QMouseEvent(QEvent.MouseButtonPress, QPointF(1, 1), QPointF(1, 1), QPointF(1, 1),
                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    button.mousePressEvent(press)
    assert button.state == "active"
    release = QMouseEvent(QEvent.MouseButtonRelease, QPointF(1, 1), QPointF(1, 1), QPointF(1, 1),
                          Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    button.mouseReleaseEvent(release)
    assert button.state == "hover"


def test_line_edit_field_roundtrip_and_signal(qapp):
    field = widgets.LineEditField("就诊号", "输入住院号")
    seen = []
    field.textChanged.connect(seen.append)
    field.setText("ZY001")
    assert field.text() == "ZY001"
    assert field.edit.placeholderText() == "输入住院号"
    assert seen == ["ZY001"]
    field.set_enabled(False)
    assert not field.edit.isEnabled()


def test_status_tag_uses_marker_and_token(qapp):
    tag = widgets.StatusTag("违规", "danger")
    assert tag.kind == "danger"
    assert "违规" in tag.text()
    assert any(marker in tag.text() for marker, _ in [theme.STATUS_MARKERS["danger"]])
    tag.set_status("unknown_kind", "未知")
    assert tag.kind == "neutral"


def test_list_item_widget_detail_toggle(qapp):
    item = widgets.ListItemWidget()
    item.set_data(meta="2026-01-01 · 采样 · LIS", summary="肌酐 1.2", kind="conflict", tag="冲突·unit_mismatch")
    assert "肌酐 1.2" in item.summary_label.text()
    assert item.status_tag.kind == "conflict"
    assert item.detail_label.isHidden()
    item.set_detail("左：1.2 mg/dL / 右：120 umol/L")
    assert not item.detail_label.isHidden()
    assert "mg/dL" in item.detail_label.text()
    item.set_detail("")
    assert item.detail_label.isHidden()
