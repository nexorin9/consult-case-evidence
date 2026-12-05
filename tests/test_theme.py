"""theme 令牌与 theme.qss 体检的单元测试。"""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from consult_evidence.gui import theme

HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF]"
)


def test_palette_covers_semantic_tokens():
    for name in (
        "bg", "panel", "text_primary", "text_secondary", "accent",
        "conflict", "danger", "success", "warning",
    ):
        assert name in theme.PALETTE
        assert HEX_RE.fullmatch(theme.PALETTE[name]), name


def test_color_lookup_fails_loud_on_unknown_token():
    assert theme.color("accent") == theme.ACCENT
    with pytest.raises(KeyError):
        theme.color("not_a_token")


def test_spacing_is_eight_pixel_grid():
    assert theme.GRID == 8
    assert theme.HALF_UNIT == 4
    for value in theme.SPACING.values():
        assert value % theme.GRID == 0


def test_font_sizes_and_radii():
    assert set(theme.FONT_SIZES.values()) >= {12, 13, 15}
    assert theme.RADIUS == {"sm": 4, "md": 6, "lg": 10}
    assert set(theme.DURATION_MS.values()) == {120, 180, 240, 320}


@pytest.mark.parametrize("state", ["normal", "hover", "active", "disabled", "loading"])
def test_style_key_for_each_state(state):
    key = theme.style_key("QPushButton", state)
    assert key == f"QPushButton--{state}"


def test_style_key_variant_and_invalid_state():
    assert theme.style_key("QPushButton", "loading", "primary") == "QPushButton--loading--primary"
    with pytest.raises(ValueError):
        theme.style_key("QPushButton", "unknown")


def test_status_markers_use_geometry_not_emoji():
    for marker, color_token in theme.STATUS_MARKERS.values():
        assert not EMOJI_RE.search(marker)
        assert color_token in theme.PALETTE


def test_qss_file_is_substantial_and_covers_widgets():
    text = theme.load_qss()
    assert len(text) > 1500
    classes = set(re.findall(r"\b(Q[A-Z][A-Za-z]+)", text)) - {"QSS", "QPropertyAnimation"}
    assert len(classes) >= 10
    for required in (
        "QWidget", "QPushButton", "QLineEdit", "QListWidget", "QTableWidget",
        "QTreeWidget", "QLabel", "QScrollBar", "QMenu", "QToolTip",
        "QCheckBox", "QStatusBar",
    ):
        assert required in classes


def test_qss_has_focus_reduced_motion_and_tabular_notes():
    text = theme.load_qss()
    assert re.search(r"focus(-visible)?", text, re.I)
    assert "prefers-reduced-motion" in text
    assert "tabular-nums" in text
    assert not re.search(r"outline\s*:\s*(none|0)", text, re.I)
    assert not re.search(r"font-size\s*:\s*\d+px", text, re.I)


def test_stylesheet_path_points_to_existing_file():
    assert theme.STYLESHEET_PATH.name == "theme.qss"
    assert Path(theme.STYLESHEET_PATH).is_file()
