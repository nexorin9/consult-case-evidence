"""IndexStore：去重、FTS5 命中、分值可复现、TTL 计数。"""

from __future__ import annotations

import pytest

from consult_evidence.index.filters import UnknownFilterDimension
from consult_evidence.index.store import IndexStore
from consult_evidence.types import NormalizedRecord, ParsedSection, TimePoint


def _record(doc_id: str, text: str, **kwargs) -> NormalizedRecord:
    return NormalizedRecord(
        doc_id=doc_id,
        patient_ref=kwargs.get("patient_ref", "P001"),
        visit_no=kwargs.get("visit_no", "V001"),
        source=kwargs.get("source", "EMR"),
        source_type=kwargs.get("source_type", kwargs.get("source", "EMR")),
        time=TimePoint(value=kwargs.get("time", "2024-03-01T00:00:00"), basis="narrated"),
        title=kwargs.get("title", ""),
        body_text=text,
        sections=[
            ParsedSection(
                doc_id=doc_id,
                text=text,
                start=kwargs.get("start", 0),
                end=kwargs.get("end", len(text)),
                source=kwargs.get("source", "EMR"),
                title=kwargs.get("title", ""),
            )
        ],
        fields=kwargs.get("fields", {}),
    )


@pytest.fixture()
def store():
    instance = IndexStore(":memory:")
    instance.upsert(
        [
            _record("D1", "患者主诉头痛，既往高血压病史。", visit_no="V001"),
            _record("D2", "检验报告血红蛋白 120 g/L，会诊制度执行情况良好。", source="LIS", visit_no="V002"),
            _record("D3", "影像描述：右肺上叶结节，建议会诊。", source="RIS", visit_no="V002"),
        ]
    )
    yield instance
    instance.close()


def test_upsert_dedups_by_doc_id(store: IndexStore) -> None:
    assert store.count() == 3
    assert store.upsert([_record("D1", "another body")]) == 1
    assert store.count() == 3  # 同 doc_id 替换，不新增
    hits = store.search("another", top_k=5)
    assert [hit.doc_id for hit in hits] == ["D1"]
    assert not store.search("主诉", top_k=5)  # 旧文本已被替换


def test_rebuild_equals_incremental() -> None:
    records = [
        _record("R1", "会诊制度需要逐条留痕。"),
        _record("R2", "高血压患者血压控制良好。"),
    ]
    incremental = IndexStore(":memory:")
    incremental.upsert(records)
    incremental_hits = incremental.search("会诊", top_k=5)
    incremental.close()

    rebuilt = IndexStore(":memory:")
    assert rebuilt.rebuild(records) == 2
    rebuilt_hits = rebuilt.search("会诊", top_k=5)
    rebuilt.close()
    assert [hit.doc_id for hit in incremental_hits] == [hit.doc_id for hit in rebuilt_hits]
    assert [round(hit.score, 9) for hit in incremental_hits] == [
        round(hit.score, 9) for hit in rebuilt_hits
    ]


def test_fts5_chinese_hit_and_offsets(store: IndexStore) -> None:
    hits = store.search("会诊制度", top_k=5)
    assert [hit.doc_id for hit in hits] == ["D2"]
    hit = hits[0]
    assert hit.section.start == 0
    assert hit.section.end == len("检验报告血红蛋白 120 g/L，会诊制度执行情况良好。")
    assert hit.scores["bm25"] == pytest.approx(hit.score)


def test_bm25_scores_reproducible(store: IndexStore) -> None:
    first = store.search("会诊", top_k=5)
    second = store.search("会诊", top_k=5)
    assert [hit.doc_id for hit in first] == [hit.doc_id for hit in second]
    assert [hit.score for hit in first] == [hit.score for hit in second]
    assert [hit.rank for hit in first] == [1, 2]


def test_filter_and_allowed_source_types(store: IndexStore) -> None:
    assert [hit.doc_id for hit in store.search("会诊", filters={"visit_no": "V001"})] == []
    assert sorted(hit.doc_id for hit in store.search("会诊", filters={"visit_no": "V002"})) == ["D2", "D3"]
    assert [hit.doc_id for hit in store.search("会诊", allowed_source_types=["RIS"])] == ["D3"]
    with pytest.raises(UnknownFilterDimension):
        store.search("会诊", filters={"ward": "心内科"})


def test_ttl_cleanup_returns_count(store: IndexStore) -> None:
    assert store.ttl_cleanup(86400, now=1e12) == 3
    assert store.count() == 0
    assert store.search("会诊") == []
    assert store.ttl_cleanup(86400, now=1e12) == 0
