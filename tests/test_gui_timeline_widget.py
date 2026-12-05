"""时间轴控件：顺序、冲突标记、留白原因与选择信号测试。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import Qt

from consult_evidence.gui import timeline_widget
from consult_evidence.gui.widgets import ListItemWidget
from consult_evidence.types import Conflict, SourceRef, TimelineEntry


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


@pytest.fixture
def entries():
    conflict = Conflict(
        kind="unit_mismatch",
        left={"value": "1.2", "unit": "mg/dL"},
        right={"value": "120", "unit": "umol/L"},
        explanation="同指标不同单位",
        sources=[SourceRef("LIS", "doc-lis-1", (10, 20)), SourceRef("EMR", "doc-emr-2", (30, 40))],
    )
    return [
        TimelineEntry(
            time="2026-01-01T08:00:00", time_basis="sampled", raw_time="2026-01-01 08:00",
            sources=[SourceRef("LIS", "doc-lis-1", (0, 5))], summary="肌酐 1.2",
        ),
        TimelineEntry(
            time="2026-01-02T09:00:00", time_basis="reported", raw_time="2026-01-02 09:00",
            sources=[SourceRef("RIS", "doc-ris-1", (0, 9))], summary="肌酐单位不一致",
            conflicts=[conflict], source="RIS",
        ),
        TimelineEntry(
            time="", time_basis="narrated", raw_time="", summary="",
            blank=True, blank_reason="LIS 接口超时", source="LIS", selectable=False,
        ),
    ]


def test_entries_render_in_given_order(qapp, entries):
    widget = timeline_widget.TimelineList()
    widget.set_entries(entries)
    assert widget.count() == 3
    assert [widget.entry_at(i).summary for i in range(3)] == [
        "肌酐 1.2", "肌酐单位不一致", "",
    ]
    first = widget.itemWidget(widget.item(0))
    assert "采样" in first.meta_label.text()
    assert "LIS" in first.meta_label.text()


def test_conflict_entry_has_marker_and_expands_detail(qapp, entries):
    widget = timeline_widget.TimelineList()
    widget.set_entries(entries)
    item = widget.item(1)
    row = widget.itemWidget(item)
    assert isinstance(row, ListItemWidget)
    assert row.status_tag.kind == "conflict"
    assert row.property("uiConflict") == "true"
    assert "unit_mismatch" in row.status_tag.text()

    widget.itemClicked.emit(item)
    detail = row.detail_label.text()
    assert not row.detail_label.isHidden()
    assert "unit_mismatch" in detail
    assert "mg/dL" in detail and "umol/L" in detail
    assert "doc-lis-1" in detail and "doc-emr-2" in detail

    widget.itemClicked.emit(item)
    assert row.detail_label.isHidden()


def test_blank_entry_shows_reason_and_is_not_selectable(qapp, entries):
    widget = timeline_widget.TimelineList()
    widget.set_entries(entries)
    item = widget.item(2)
    row = widget.itemWidget(item)
    assert row.property("uiBlank") == "true"
    assert "LIS 接口超时" in row.summary_label.text()
    assert not (item.flags() & Qt.ItemIsEnabled)

    seen = []
    widget.entrySelected.connect(seen.append)
    widget.itemClicked.emit(item)
    assert seen == ["blank"]


def test_click_emits_doc_id(qapp, entries):
    widget = timeline_widget.TimelineList()
    widget.set_entries(entries)
    seen = []
    widget.entrySelected.connect(seen.append)
    widget.itemClicked.emit(widget.item(0))
    assert seen == ["doc-lis-1"]


def test_repeated_set_entries_replaces_previous_rows(qapp, entries):
    widget = timeline_widget.TimelineList()
    widget.set_entries(entries)
    widget.set_entries(entries[:1])
    assert widget.count() == 1
    assert widget.entry_at(0).summary == "肌酐 1.2"
