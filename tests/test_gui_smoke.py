"""GUI 整体冒烟与静态纪律：统一 QApplication、令牌取色、零裸色零 emoji。"""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtWidgets import QApplication

from consult_evidence.gui import (
    ask_panel,
    gate,
    quote_panel,
    states,
    theme,
    timeline_widget,
    tray,
    widgets,
)
from consult_evidence.gui.app import App, MainWindow

HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF]"
)


@pytest.fixture(scope="session")
def qapp():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_single_qapplication_for_session(qapp):
    assert QApplication.instance() is qapp


def test_all_widget_classes_construct(qapp):
    instances = [
        widgets.StateButton("取证"),
        widgets.LineEditField("就诊号"),
        widgets.StatusTag("待复核", "warning"),
        widgets.ListItemWidget(),
        gate.GateButton(),
        states.StatePanel(),
        states.Toast("提示"),
        timeline_widget.TimelineList(),
        quote_panel.QuotePanel(),
        ask_panel.AskPanel(),
        tray.TrayDuty(),
        MainWindow(),
    ]
    assert all(item is not None for item in instances)


def test_qss_applies_without_error(qapp):
    sheet = theme.load_qss()
    qapp.setStyleSheet(sheet)
    assert qapp.styleSheet() == sheet
    button = widgets.StateButton("取证")
    assert button.property("uiState") == "normal"


def test_non_theme_gui_python_has_zero_bare_hex():
    gui_dir = Path(theme.__file__).parent
    offenders = []
    for path in gui_dir.glob("*.py"):
        if path.name == "theme.py":
            continue
        matches = HEX_RE.findall(path.read_text(encoding="utf-8"))
        if matches:
            offenders.append((path.name, len(matches)))
    assert offenders == []


def test_gui_code_and_qss_have_zero_emoji():
    gui_dir = Path(theme.__file__).parent
    offenders = []
    for path in list(gui_dir.glob("*.py")) + list(gui_dir.glob("*.qss")):
        matches = EMOJI_RE.findall(path.read_text(encoding="utf-8"))
        if matches:
            offenders.append((path.name, len(matches)))
    assert offenders == []


def test_qss_covers_at_least_ten_qt_classes():
    sheet = theme.load_qss()
    classes = set(re.findall(r"\b(Q[A-Z][A-Za-z]+)", sheet)) - {"QSS", "QPropertyAnimation"}
    assert len(classes) >= 10


def test_app_constructs_with_tray(qapp):
    instance = App(qapp)
    assert instance.window is not None
    assert instance.tray is not None
    assert instance.duty is not None
