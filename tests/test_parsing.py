"""正文解析：字符偏移必须能逐字回查，标题层级不能串。"""

from __future__ import annotations

from pathlib import Path

import pytest

from consult_evidence.config import load_config
from consult_evidence.ingest.corpus import load_corpus
from consult_evidence.ingest.parsing import parse_document, resolve_offset


@pytest.fixture(scope="module")
def corpus():
    config = load_config()
    return load_corpus(config.require_domain_root())


def test_every_clause_offset_round_trips(corpus) -> None:
    """条款段的 start/end 必须精确切回原文（一个字符都不能差）。"""
    checked = 0
    for doc in corpus.documents:
        parsed = parse_document(doc)
        for clause in parsed.clauses:
            fragment = resolve_offset(doc.text, clause.start, clause.end)
            assert fragment.strip() == clause.text.strip(), (
                f"{doc.doc_id} 第{clause.index}段偏移回查不一致："
                f"{fragment[:40]!r} != {clause.text[:40]!r}"
            )
            checked += 1
    assert checked > 1000, f"只校验了 {checked} 段，语料规模不对"


def test_section_headings_are_kept(corpus) -> None:
    """制度要点体：会诊条款的标题路径要带「三、会诊制度」。"""
    doc = corpus.by_id("core_systems_18")
    assert doc is not None
    parsed = parse_document(doc)
    consult = [c for c in parsed.clauses if "会诊" in c.text and "24小时" in c.text]
    assert consult, "没找到会诊时限条款"
    assert any("三、会诊制度" in head for head in consult[0].heading_path), (
        f"标题路径丢了章标题：{consult[0].heading_path}"
    )


def test_article_heading_keeps_body(corpus) -> None:
    """条例体：第 X 条的标题与正文同行时，正文不能被当成标题丢掉。"""
    doc = corpus.by_id("regulation_735")
    assert doc is not None
    parsed = parse_document(doc)
    bodies = [c for c in parsed.clauses if "医疗保障基金使用监督管理条例" in c.text and len(c.text) > 40]
    assert bodies, "条例正文被解析丢了"


def test_boilerplate_is_dropped(corpus) -> None:
    """网页导航残渣不进条款段，但仍留痕。"""
    doc = corpus.by_id("core_systems_18")
    assert doc is not None
    parsed = parse_document(doc)
    assert parsed.boilerplate, "导航残渣没有记录"
    assert all("首页" not in c.text for c in parsed.clauses)


def test_corrupted_files_are_skipped(corpus) -> None:
    """编码损坏的语料必须被跳过并说明原因，不能当依据。"""
    assert corpus.skipped, "没有跳过任何语料，编码损坏的文件没被识别"
    reasons = " ".join(s.reason for s in corpus.skipped)
    assert "编码" in reasons or "损坏" in reasons
    for skipped in corpus.skipped:
        assert corpus.by_id(Path(skipped.rel_path).stem) is None
