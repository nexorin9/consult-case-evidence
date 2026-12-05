"""融合：RRF 手算基准、候选放大 10 倍、缺一路归一无零分。"""

from __future__ import annotations

import pytest

from consult_evidence.retrieval.fusion import (
    ALPHA_DEFAULT,
    CANDIDATE_MULTIPLIER,
    RRF_PENALTY,
    alpha_fuse,
    rrf_fuse,
)
from consult_evidence.types import ParsedSection, RetrievalHit


def _hit(doc_id: str, score: float) -> RetrievalHit:
    return RetrievalHit(
        doc_id=doc_id,
        source="EMR",
        section=ParsedSection(doc_id=doc_id, text=doc_id, start=0, end=len(doc_id)),
        score=score,
        scores={"bm25": score},
    )


def test_constants() -> None:
    assert (RRF_PENALTY, CANDIDATE_MULTIPLIER, ALPHA_DEFAULT) == (60, 10, 0.6)


def test_rrf_hand_computed_baseline() -> None:
    first = [_hit("A", 9.0), _hit("B", 8.0)]
    second = [_hit("B", 7.0), _hit("C", 6.0)]
    fused = rrf_fuse([first, second])
    assert [hit.doc_id for hit in fused] == ["B", "A", "C"]
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert fused[1].score == pytest.approx(1 / 61)
    assert fused[2].score == pytest.approx(1 / 62)
    assert [hit.rank for hit in fused] == [1, 2, 3]
    assert fused[0].scores["rrf"] == pytest.approx(fused[0].score)
    # 不修改入参
    assert first[0].scores == {"bm25": 9.0}


def test_rrf_tie_broken_by_doc_id() -> None:
    fused = rrf_fuse([[_hit("B", 1.0)], [_hit("A", 1.0)]])
    assert [hit.doc_id for hit in fused] == ["A", "B"]


def test_alpha_missing_route_normalizes_without_zero_items() -> None:
    structured = [_hit("A", 1.0), _hit("B", 1.0)]
    lexical = [_hit("A", 3.0), _hit("C", 1.0)]
    fused = alpha_fuse(structured, lexical, [])
    assert [hit.doc_id for hit in fused] == ["A", "B", "C"]
    assert [hit.score for hit in fused] == pytest.approx([0.625, 0.25, 0.125])
    assert all(hit.score > 0 for hit in fused)
    assert fused[0].scores["alpha_structured"] == pytest.approx(0.25)
    assert fused[0].scores["alpha_lexical"] == pytest.approx(0.375)


def test_candidate_multiplier_ten() -> None:
    structured = [_hit(f"D{i:02d}", float(26 - i)) for i in range(1, 26)]
    fused = alpha_fuse(structured, [], [], k=1)
    assert CANDIDATE_MULTIPLIER == 10
    assert len(fused) == 10
    assert [hit.doc_id for hit in fused] == [f"D{i:02d}" for i in range(1, 11)]
