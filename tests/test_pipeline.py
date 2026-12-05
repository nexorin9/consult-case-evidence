"""主干竖切：一条命令跑通「真实语料 → 依据判定 → 可打开产物」。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from consult_evidence.config import load_config
from consult_evidence.evidence.quote import quote_hash, verify_quote
from consult_evidence.ingest.corpus import load_corpus
from consult_evidence.pipeline import run_evidence_line, write_outputs


@pytest.fixture(scope="module")
def corpus():
    config = load_config()
    return load_corpus(config.require_domain_root())


@pytest.fixture(scope="module")
def payload(corpus):
    return run_evidence_line("consult_time_limit", top_k=5, corpus=corpus)


def test_evidence_line_has_basis_with_citation(payload) -> None:
    assert payload["verdict_summary"]["basis"] >= 1
    basis = [h for h in payload["hits"] if h["verdict"] == "basis"]
    hit = basis[0]
    assert hit["source"]["doc_no"] == "国卫医发〔2018〕8号"
    assert "会诊" in hit["clause_text"]
    assert hit["quote_hash"]
    assert hit["quote_check"]["ok"] is True


def test_every_hit_offset_resolves_to_original_text(payload, corpus) -> None:
    """每条命中的字符偏移都要能回查原文，并对上指纹。"""
    for hit in payload["hits"]:
        doc = corpus.by_id(hit["source"]["doc_id"])
        assert doc is not None
        fragment = doc.text[hit["offset"]["start"] : hit["offset"]["end"]]
        assert fragment.strip() == hit["clause_text"].strip()
        assert quote_hash(fragment) == hit["quote_hash"]


def test_coverage_table_is_filled(payload) -> None:
    assert payload["coverage"]
    assert all(item["covered"] for item in payload["coverage"])


def test_products_are_written(payload, tmp_path) -> None:
    json_path, md_path = write_outputs(payload, tmp_path / "out")
    assert json_path.exists() and md_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["topic"]["id"] == "consult_time_limit"
    assert data["hits"]
    text = md_path.read_text(encoding="utf-8")
    assert "# 制度依据判定 · 会诊时限" in text
    assert "国卫医发〔2018〕8号" in text
    assert "sha256:" in text


def test_quote_check_detects_tampering(corpus) -> None:
    """把偏移改坏，指纹校验必须报错（依据指不回原文就不能用）。"""
    doc = corpus.by_id("core_systems_18")
    assert doc is not None
    digest = quote_hash(doc.text[100:160])
    ok = verify_quote(doc.text, 100, 160, digest, expected_text=doc.text[100:160])
    assert ok.ok
    bad = verify_quote(doc.text, 100, 160, quote_hash("别的条款"), expected_text=doc.text[100:160])
    assert not bad.ok
    out_of_range = verify_quote(doc.text, 10, len(doc.text) + 100, digest)
    assert not out_of_range.ok


def test_no_evidence_topic_yields_zero_basis(corpus) -> None:
    """病历书写时限：依据文件编码损坏被判跳过，本轮应判不出依据。"""
    payload = run_evidence_line("record_timing", top_k=5, corpus=corpus)
    assert payload["verdict_summary"]["basis"] == 0


def test_structured_filter_narrows_to_governing_document(corpus) -> None:
    """带结构化过滤跑一遍：只应命中指定文号与章节，依据仍能判出来。"""
    payload = run_evidence_line(
        "consult_record",
        filters={"doc_no": "国卫医发〔2018〕8号", "section": "会诊制度"},
        top_k=3,
        corpus=corpus,
    )
    assert payload["hits"], "加了过滤条件却一条都没命中"
    assert payload["verdict_summary"]["basis"] >= 1
    for hit in payload["hits"]:
        assert hit["source"]["doc_no"] == "国卫医发〔2018〕8号"
        assert any("会诊制度" in head for head in hit["locator"].split(" / "))
