"""最终排序与截断：分数优先、同分 doc_id 升序、超限告警带计数。"""

from __future__ import annotations

from consult_evidence.retrieval.ranker import DEFAULT_MAX_RESULTS, rank_and_truncate
from consult_evidence.types import ParsedSection, RetrievalHit


def _hit(doc_id: str, score: float) -> RetrievalHit:
    return RetrievalHit(
        doc_id=doc_id,
        source="EMR",
        section=ParsedSection(doc_id=doc_id, text=doc_id, start=0, end=len(doc_id)),
        score=score,
    )


def test_default_max_results() -> None:
    assert DEFAULT_MAX_RESULTS == 50


def test_sorted_by_score_then_doc_id() -> None:
    hits = [_hit("C", 1.0), _hit("B", 1.0), _hit("A", 2.0)]
    ranked, warnings = rank_and_truncate(hits, k=5)
    assert [hit.doc_id for hit in ranked] == ["A", "B", "C"]
    assert [hit.rank for hit in ranked] == [1, 2, 3]
    assert warnings == []


def test_truncation_warning_counts_dropped() -> None:
    hits = [_hit(f"D{i}", float(10 - i)) for i in range(8)]
    ranked, warnings = rank_and_truncate(hits, k=3)
    assert [hit.doc_id for hit in ranked] == ["D0", "D1", "D2"]
    assert len(warnings) == 1
    assert warnings[0].code == "TRUNCATED"
    assert warnings[0].dropped_count == 5
    assert "3" in warnings[0].message


def test_max_results_caps_below_k() -> None:
    hits = [_hit(f"D{i}", float(10 - i)) for i in range(6)]
    ranked, warnings = rank_and_truncate(hits, k=5, max_results=2)
    assert [hit.doc_id for hit in ranked] == ["D0", "D1"]
    assert warnings[0].dropped_count == 4


def test_no_truncation_when_within_limit() -> None:
    hits = [_hit("A", 2.0), _hit("B", 1.0)]
    ranked, warnings = rank_and_truncate(hits, k=5)
    assert len(ranked) == 2
    assert warnings == []
