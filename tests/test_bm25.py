"""bm25 一路召回的边界行为。"""

from __future__ import annotations

import pytest

from consult_evidence.index.filters import UnknownFilterDimension
from consult_evidence.index.store import IndexStore
from consult_evidence.retrieval.bm25 import search_bm25
from consult_evidence.types import NormalizedRecord, ParsedSection


def _record(doc_id: str, text: str, visit_no: str = "V001") -> NormalizedRecord:
    return NormalizedRecord(
        doc_id=doc_id,
        patient_ref="P001",
        visit_no=visit_no,
        source="EMR",
        source_type="EMR",
        body_text=text,
        sections=[ParsedSection(doc_id=doc_id, text=text, start=0, end=len(text))],
    )


@pytest.fixture()
def store():
    instance = IndexStore(":memory:")
    instance.upsert(
        [
            _record("D1", "会诊制度：按会诊范围组织内科会诊。"),
            _record("D2", "头痛患者血压测量 130/80 mmHg。", "V002"),
        ]
    )
    yield instance
    instance.close()


def test_empty_query_returns_empty(store: IndexStore) -> None:
    assert search_bm25(store, "") == []
    assert search_bm25(store, "   ") == []


def test_short_chinese_query_hits(store: IndexStore) -> None:
    hits = search_bm25(store, "会诊", top_k=5)
    assert [hit.doc_id for hit in hits] == ["D1"]
    assert hits[0].score > 0


def test_rare_character_does_not_crash(store: IndexStore) -> None:
    assert search_bm25(store, "𠀀", top_k=5) == []
    assert [hit.doc_id for hit in search_bm25(store, "会诊", top_k=5)] == ["D1"]


def test_wrapper_forwards_filters_and_matches_store(store: IndexStore) -> None:
    filtered = search_bm25(store, "会诊", filters={"visit_no": "V002"}, top_k=5)
    assert filtered == []
    direct = store.search("会诊", filters={"visit_no": "V001"}, top_k=5)
    assert search_bm25(store, "会诊", filters={"visit_no": "V001"}, top_k=5) == direct
    with pytest.raises(UnknownFilterDimension):
        search_bm25(store, "会诊", filters={"not_a_dimension": "x"})
