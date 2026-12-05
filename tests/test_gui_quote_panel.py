"""引用面板：高亮位置、草稿标注、两态渲染与失败不回退测试。"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from consult_evidence.gui.quote_panel import QuotePanel
from consult_evidence.types import EvidenceItem


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


@pytest.fixture
def sample():
    original = "abcd肌酐升高efgh"
    item = EvidenceItem(
        claim="肌酐升高需复核", source="LIS", doc_id="doc-1",
        offset={"start": 4, "end": 8}, quote_hash="abcdef1234567890", draft=True,
    )
    return item, original


def test_highlight_position_and_html(qapp, sample):
    item, original = sample
    panel = QuotePanel()
    panel.show_item(item, original, verify_ok=True)
    assert panel.state == "ok"
    assert panel.highlight_start == 4 and panel.highlight_end == 8
    assert panel.highlighted_text == "肌酐升高"
    markup = panel.quote_edit.toHtml()
    assert "background-color:" in markup
    assert "肌酐升高" in markup
    assert "abcd" in markup and "efgh" in markup


def test_draft_marker_toggles_on_review(qapp, sample):
    item, original = sample
    panel = QuotePanel()
    panel.show_item(item, original, verify_ok=True)
    assert "模型草稿，需人工复核" in panel.draft_tag.text()
    item.draft = False
    panel.show_item(item, original, verify_ok=True)
    assert "已人工复核" in panel.draft_tag.text()


def test_source_area_shows_ref_and_hash(qapp, sample):
    item, original = sample
    panel = QuotePanel()
    panel.show_item(item, original, verify_ok=True)
    text = panel.source_label.text()
    for fragment in ("LIS", "doc-1", "[4:8]", "#abcdef12"):
        assert fragment in text
    assert panel.verify_tag.kind == "success"


def test_verify_failure_does_not_fall_back_to_whole_original(qapp, sample):
    item, original = sample
    panel = QuotePanel()
    panel.show_item(item, original, verify_ok=False)
    assert panel.state == "not_found"
    shown = panel.quote_edit.toPlainText()
    assert "未定位到原文" in shown
    assert original not in shown
    assert panel.verify_tag.kind == "danger"


def test_out_of_range_offset_is_treated_as_not_found(qapp, sample):
    item, original = sample
    item.offset = {"start": 999, "end": 1005}
    panel = QuotePanel()
    panel.show_item(item, original)
    assert panel.state == "not_found"
    assert original not in panel.quote_edit.toPlainText()


def test_reason_indicating_not_located_also_fails(qapp, sample):
    item, original = sample
    item.reason = "回查未定位到原文"
    panel = QuotePanel()
    panel.show_item(item, original)
    assert panel.state == "not_found"
