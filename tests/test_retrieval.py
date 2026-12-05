"""结构化过滤必须 fail-closed：维度不认识就报错中止，不放开成全库检索。"""

from __future__ import annotations

import pytest

from consult_evidence.config import load_config
from consult_evidence.ingest.corpus import load_corpus
from consult_evidence.ingest.parsing import parse_document
from consult_evidence.retrieval.filters import (
    SUPPORTED_DIMENSIONS,
    UnknownFilterDimension,
    apply_filters,
    bind_clauses,
)
from consult_evidence.retrieval.recall import Retriever


@pytest.fixture(scope="module")
def retriever():
    config = load_config()
    corpus = load_corpus(config.require_domain_root())
    parsed = [parse_document(doc) for doc in corpus.documents]
    return Retriever(bind_clauses(corpus.documents, parsed))


def test_unknown_dimension_raises(retriever) -> None:
    with pytest.raises(UnknownFilterDimension) as excinfo:
        retriever.search("会诊", filters={"ward": "心内科"})
    message = str(excinfo.value)
    assert "ward" in message
    for dimension in SUPPORTED_DIMENSIONS:
        assert dimension in message


def test_known_dimension_with_no_match_returns_empty(retriever) -> None:
    """维度认识但值匹配不到：返回空集是业务事实，不是错误。"""
    hits = retriever.search("会诊", filters={"doc_no": "不存在的文号"}, top_k=5)
    assert hits == []


def test_doc_no_filter_narrows_result(retriever) -> None:
    hits = retriever.search(
        "会诊", filters={"doc_no": "国卫医发〔2018〕8号"}, top_k=50
    )
    assert hits
    assert all(hit.ref.doc.doc_no == "国卫医发〔2018〕8号" for hit in hits)


def test_section_filter_matches_heading_path(retriever) -> None:
    hits = retriever.search("会诊", filters={"section": "会诊制度"}, top_k=50)
    assert hits
    for hit in hits:
        assert any("会诊制度" in head for head in hit.ref.clause.heading_path)


def test_filters_are_applied_before_scoring(retriever) -> None:
    """过滤维度不认识时，必须在召回之前就报错（不能先召回再丢弃）。"""
    with pytest.raises(UnknownFilterDimension):
        apply_filters(retriever.refs, {"unknown_dim": "x"})
