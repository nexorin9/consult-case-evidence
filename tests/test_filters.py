"""患者记录层过滤器：未知维度/算子 fail-closed，与参考实现对照。"""

from __future__ import annotations

import sqlite3

import pytest

from consult_evidence.index.filters import (
    SUPPORTED_DIMENSIONS,
    UnknownFilterDimension,
    compile_predicate,
    matches,
    reference_fail_open,
)
from consult_evidence.types import NormalizedRecord, TimePoint


def _record(**kwargs) -> NormalizedRecord:
    return NormalizedRecord(
        doc_id=kwargs.get("doc_id", "D1"),
        patient_ref=kwargs.get("patient_ref", "P001"),
        visit_no=kwargs.get("visit_no", "V001"),
        source="EMR",
        source_type=kwargs.get("source_type", "EMR"),
        time=TimePoint(value=kwargs.get("time", "2024-03-01T00:00:00"), basis="narrated"),
        fields=kwargs.get("fields", {}),
    )


def _memory_table():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE records (
            doc_id TEXT, patient_ref TEXT, visit_no TEXT, source_type TEXT,
            time_value TEXT, department TEXT
        )
        """
    )
    rows = [
        ("D1", "P001", "V001", "EMR", "2024-03-01T00:00:00", "心内科"),
        ("D2", "P001", "V002", "LIS", "2024-05-01T00:00:00", "检验科"),
        ("D3", "P002", "V002", "RIS", "2024-07-01T00:00:00", "放射科"),
    ]
    conn.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)", rows)
    return conn


def test_unknown_dimension_raises_and_names_it() -> None:
    with pytest.raises(UnknownFilterDimension) as excinfo:
        compile_predicate({"department": "心内科"})
    exc = excinfo.value
    assert exc.dimension == "department"
    assert exc.supported == SUPPORTED_DIMENSIONS
    assert "department" in str(exc)
    for dim in SUPPORTED_DIMENSIONS:
        assert dim in str(exc)


def test_unknown_operator_raises_fail_closed() -> None:
    with pytest.raises(UnknownFilterDimension) as excinfo:
        compile_predicate({"visit_no": {"op": "regex", "value": "V.*"}})
    assert excinfo.value.dimension == "visit_no.regex"


def test_compile_predicate_sql_predicate_and_hit_count() -> None:
    predicate = compile_predicate(
        {"visit_no": "V002", "source_type": {"op": "in", "value": ["LIS", "RIS"]}}
    )
    assert predicate["sql"].startswith(" AND ")
    assert predicate["sql"].count("?") == 3
    assert predicate["params"] == ["V002", "LIS", "RIS"]

    conn = _memory_table()
    try:
        rows = conn.execute(
            "SELECT doc_id FROM records WHERE 1=1" + predicate["sql"] + " ORDER BY doc_id",
            predicate["params"],
        ).fetchall()
    finally:
        conn.close()
    assert [row[0] for row in rows] == ["D2", "D3"]


def test_in_memory_matches_agrees_with_sql() -> None:
    filters = {"patient_ref": "P001", "time_from": "2024-04-01T00:00:00"}
    predicate = compile_predicate(filters)
    conn = _memory_table()
    try:
        rows = conn.execute(
            "SELECT doc_id FROM records WHERE 1=1" + predicate["sql"], predicate["params"]
        ).fetchall()
    finally:
        conn.close()
    sql_ids = {row[0] for row in rows}
    memory_ids = {
        record.doc_id
        for record in [
            _record(doc_id="D1", patient_ref="P001", time="2024-03-01T00:00:00"),
            _record(doc_id="D2", patient_ref="P001", time="2024-05-01T00:00:00"),
            _record(doc_id="D3", patient_ref="P002", time="2024-07-01T00:00:00"),
        ]
        if matches(record, filters)
    }
    assert sql_ids == memory_ids == {"D2"}


def test_reference_fail_open_contrast() -> None:
    filters = {"ward": "心内科"}
    assert reference_fail_open(filters) is True  # 参考实现：未知维度当成不过滤 → 命中全量
    with pytest.raises(UnknownFilterDimension):
        compile_predicate(filters)  # 本版：fail-closed


def test_unauthorized_set_request_denied_and_audited() -> None:
    """越权集合请求（列举科室集合放大到全院）被拒，并留一条审计。"""
    audit_sink = []
    request = {"department": {"op": "in", "value": ["心内科", "呼吸科", "放射科"]}}
    with pytest.raises(UnknownFilterDimension) as excinfo:
        compile_predicate(request, audit_sink=audit_sink)
    assert excinfo.value.dimension == "department"
    assert len(audit_sink) == 1
    assert audit_sink[0]["event"] == "filter_denied"
    assert audit_sink[0]["dimension"] == "department"
