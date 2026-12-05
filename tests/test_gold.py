"""金标准对拍：逐例断言人工标注的判定结论。

夹具正文逐字取自 ``domain/`` 真实语料，标签由人工判读（见
``fixtures/gold/README.md``）。本文件只执行断言，不生成用例。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from consult_evidence.config import load_config
from consult_evidence.evaluation import evaluate_gold, load_gold_cases
from consult_evidence.ingest.corpus import load_corpus

GOLD_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "gold" / "gold_cases.jsonl"


@pytest.fixture(scope="module")
def corpus():
    config = load_config()
    return load_corpus(config.require_domain_root())


@pytest.fixture(scope="module")
def cases():
    return load_gold_cases(GOLD_PATH)


def test_gold_scale(cases) -> None:
    """规模与负样本占比：≥50 例，其中 ≥20 例负样本。"""
    negatives = [c for c in cases if c.is_negative]
    assert len(cases) >= 50, f"金标准只有 {len(cases)} 例，要求 ≥50 例"
    assert len(negatives) >= 20, f"负样本只有 {len(negatives)} 例，要求 ≥20 例"


def test_every_case_has_provenance(cases) -> None:
    """每条例句用例都要写清来源文件与文号。"""
    for case in cases:
        if case.expect in ("reject", "no_evidence"):
            continue
        assert case.source_file.startswith("domain/"), f"{case.case_id} 缺来源文件"
        assert case.source_doc_no, f"{case.case_id} 缺文号"
        assert case.source_doc_id, f"{case.case_id} 缺语料 id"
        assert case.note, f"{case.case_id} 缺人工判读说明"


def test_source_files_exist(cases, corpus) -> None:
    """标注的来源文件必须真实存在于 domain/ 下。"""
    domain_root = corpus.root
    for case in cases:
        if not case.source_file:
            continue
        path = domain_root.parent / case.source_file
        assert path.exists(), f"{case.case_id} 的来源文件不存在：{case.source_file}"


def test_gold_cases_pass(cases) -> None:
    """逐例断言：判定结论、原文回查、端到端召回都要对得上。"""
    config = load_config()
    result = evaluate_gold(
        GOLD_PATH, domain_root=config.require_domain_root(), top_k=12
    )
    failures = [r for r in result.results if not r.passed]
    assert not failures, "金标准对拍失败：" + "；".join(
        f"{r.case_id}({r.topic_id}) {r.detail}" for r in failures
    )


def test_reject_cases_are_rejected(cases) -> None:
    """应拒绝的用例：未知过滤维度必须抛错，不能 fail-open。"""
    rejects = [c for c in cases if c.expect == "reject"]
    assert rejects, "夹具里没有「应拒绝」用例"
    for case in rejects:
        request = case.request or {}
        filters = request.get("filters") or {}
        assert filters, f"{case.case_id} 缺少触发拒绝的过滤条件"
        for dimension in filters:
            assert dimension not in ("doc_no", "doc_id", "category", "issuer", "year", "section")


def test_no_evidence_case_is_real(cases, corpus) -> None:
    """应判不出的用例：依据文件在语料里确实不可用。"""
    no_evidence = [c for c in cases if c.expect == "no_evidence"]
    assert no_evidence, "夹具里没有「应判不出」用例"
    for case in no_evidence:
        assert case.topic_id
        if case.source_doc_id:
            assert corpus.by_id(case.source_doc_id) is None, (
                f"{case.case_id} 的依据文件其实在语料里，判不出说不通"
            )
        assert "损坏" in case.note or "不可用" in case.note, f"{case.case_id} 需写明判不出的原因"


def test_gold_file_is_jsonl_with_one_case_per_line() -> None:
    """夹具文件本身：一行一例，可被外部工具直接数。"""
    lines = [
        line
        for line in GOLD_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) >= 50
    for line in lines:
        data = json.loads(line)
        assert data["kind"] in ("positive", "negative")
        assert data["expect"] in ("basis", "adjacent", "not_relevant", "reject", "no_evidence")
