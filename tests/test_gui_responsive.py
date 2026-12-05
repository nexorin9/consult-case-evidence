"""响应式两档布局：三栏/两栏几何非重叠与覆盖层断言。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtWidgets import QApplication

from consult_evidence.gui.app import RESPONSIVE_BREAKPOINT, MainWindow


@pytest.fixture(scope="session")
def qapp():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def _overlap(a, b) -> bool:
    """严格相交判定（仅共享边界不算重叠）。"""
    return (
        a.left() < b.right() and b.left() < a.right()
        and a.top() < b.bottom() and b.top() < a.bottom()
    )


def test_breakpoint_constant(qapp):
    assert RESPONSIVE_BREAKPOINT == 1024
    assert MainWindow.RESPONSIVE_BREAKPOINT == 1024


def test_wide_layout_has_three_non_overlapping_columns(qapp):
    window = MainWindow()
    window.resize(1280, 768)
    window.apply_layout(1280)
    window.show()
    QApplication.processEvents()

    assert window.is_narrow is False
    rects = [
        window.evidence_list.geometry(),
        window.timeline.geometry(),
        window.quote_panel.geometry(),
    ]
    assert all(r.width() > 0 and r.height() > 0 for r in rects)
    assert not _overlap(rects[0], rects[1])
    assert not _overlap(rects[1], rects[2])
    assert not _overlap(rects[0], rects[2])


def test_narrow_layout_has_two_non_overlapping_columns(qapp):
    window = MainWindow()
    window.resize(768, 768)
    window.apply_layout(768)
    window.show()
    QApplication.processEvents()

    assert window.is_narrow is True
    assert window._quote_in_layout is False
    assert window.quote_panel.isHidden()
    left = window.evidence_list.geometry()
    right = window.timeline.geometry()
    assert left.width() > 0 and right.width() > 0
    assert not _overlap(left, right)


def test_narrow_quote_overlay_is_within_window(qapp):
    window = MainWindow()
    window.resize(768, 768)
    window.apply_layout(768)
    window.show()
    QApplication.processEvents()

    window.show_quote_overlay()
    assert not window.quote_panel.isHidden()
    rect = window.quote_panel.geometry()
    assert rect.left() >= 0 and rect.top() >= 0
    assert rect.right() <= window.width() + 2
    assert rect.bottom() <= window.height() + 2


def test_layout_roundtrip_restores_third_column(qapp):
    window = MainWindow()
    window.apply_layout(768)
    assert window.is_narrow
    window.apply_layout(1280)
    assert not window.is_narrow
    assert window._quote_in_layout is True
    assert not window.quote_panel.isHidden()
