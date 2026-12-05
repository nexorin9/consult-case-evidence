"""向量一路：未配置降级、已配置请求协议与余弦重排。"""

from __future__ import annotations

import json

import httpx
import pytest

from consult_evidence.retrieval.vector import VectorRecall, cosine_similarity
from consult_evidence.types import ParsedSection, RetrievalHit


def _hit(doc_id: str, text: str, score: float) -> RetrievalHit:
    return RetrievalHit(
        doc_id=doc_id,
        source="EMR",
        section=ParsedSection(doc_id=doc_id, text=text, start=0, end=len(text)),
        score=score,
        scores={"bm25": score},
        rank=1 if doc_id == "D1" else 2,
    )


def test_disabled_degrades_with_warning_and_identical_hits() -> None:
    hits = [_hit("D1", "出血", 2.0), _hit("D2", "高血压", 1.0)]
    recall = VectorRecall(None)
    assert recall.enabled is False
    result, warnings = recall.recall("出血", hits)
    assert result == hits
    assert all(a is b for a, b in zip(result, hits))
    assert len(warnings) == 1
    assert warnings[0].code == "VECTOR_DISABLED"
    assert "向量一路未启用，本次为纯词法召回" in warnings[0].message


def test_enabled_embeddings_request_and_cosine_rerank(httpx_mock) -> None:
    url = "https://vec.example.com/v1/embeddings"
    httpx_mock.add_response(
        url=url,
        json={
            "data": [
                {"index": 0, "embedding": [1.0, 0.0]},
                {"index": 1, "embedding": [0.0, 1.0]},
                {"index": 2, "embedding": [1.0, 0.0]},
            ]
        },
    )
    recall = VectorRecall(
        {"base_url": "https://vec.example.com/v1", "api_key": "sk-test", "model": "embed-1", "timeout": 3.0}
    )
    assert recall.enabled is True
    hits = [_hit("D1", "出血", 2.0), _hit("D2", "高血压", 1.0)]
    result, warnings = recall.recall("出血", hits)
    recall.close()

    assert warnings == []
    assert [hit.doc_id for hit in result] == ["D2", "D1"]  # D2 向量与查询完全相同
    assert [hit.rank for hit in result] == [1, 2]
    assert result[0].score == 1.0
    assert result[0].scores["vector"] == 1.0

    request = httpx_mock.get_request()
    assert request is not None
    assert request.headers["Authorization"] == "Bearer sk-test"
    body = json.loads(request.content)
    assert body["model"] == "embed-1"
    assert body["input"] == ["出血", "出血", "高血压"]


def test_empty_hits_make_no_request(httpx_mock) -> None:
    recall = VectorRecall({"base_url": "https://vec.example.com/v1", "model": "embed-1"})
    result, warnings = recall.recall("出血", [])
    recall.close()
    assert result == []
    assert warnings == []
    assert httpx_mock.get_requests() == []


def test_cosine_zero_vector_is_zero() -> None:
    assert cosine_similarity([1.0, 0.0], [0.0, 0.0]) == 0.0
    assert cosine_similarity([1.0, 0.0], [1.0, 1.0]) == pytest.approx(2**-0.5)
