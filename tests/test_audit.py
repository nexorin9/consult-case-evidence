"""审计链：只增不改、真实命中条数、无患者明细、导出行数一致、追加原子性。"""

from __future__ import annotations

import json

import pytest

from consult_evidence.audit.chain import AuditChain, AuditEntry
from consult_evidence.common import contains_patient_identifier, sha256_text


def _entry(**overrides) -> AuditEntry:
    fields = dict(
        who="organizer-01",
        when="2026-11-09T10:00:00+08:00",
        query_hash="q-" + "a" * 12,
        hit_hashes=["h-" + "b" * 12, "h-" + "c" * 12],
        result_count=2,
        warnings=["TRUNCATED"],
        detail="两条命中已纳入证据线",
    )
    fields.update(overrides)
    return AuditEntry(**fields)


# ---- 只增不改 ----

def test_append_is_append_only_and_ordered(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    h1 = chain.append(_entry(detail="第一条"))
    h2 = chain.append(_entry(detail="第二条", query_hash="q2"))

    entries = chain.entries()
    assert len(entries) == 2
    assert entries[0].detail == "第一条"
    assert entries[1].detail == "第二条"
    assert h1 != h2, "不同内容应得不同行指纹"

    # 追加后改动入参对象，不应回写已落盘的行
    first = _entry(detail="第一条")
    c2 = AuditChain(tmp_path / "audit2.jsonl")
    c2.append(first)
    first.detail = "被篡改"
    assert c2.entries()[0].detail == "第一条"


def test_append_returns_hash_of_written_line(tmp_path) -> None:
    path = tmp_path / "audit.jsonl"
    chain = AuditChain(path)
    entry = _entry()
    h = chain.append(entry)
    line = path.read_text(encoding="utf-8").strip()
    assert h == sha256_text(line)
    assert len(h) == 64


# ---- result_count = 真实条数 ----

def test_result_count_is_real_hit_count_not_has_response(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    chain.append(_entry(result_count=7, hit_hashes=[f"h{i}" for i in range(7)]))
    entry = chain.entries()[0]
    assert entry.result_count == 7
    assert entry.result_count != 1, "不能把「有响应」记成 1 条"
    assert len(entry.hit_hashes) == 7
    assert chain.summary()["total_hits"] == 7


def test_summary_counts_entries_hits_queries_warnings(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    chain.append(_entry(query_hash="q1", result_count=2, warnings=["A"]))
    chain.append(_entry(query_hash="q2", result_count=3, warnings=["B", "C"]))
    assert chain.summary() == {
        "entries": 2,
        "total_hits": 5,
        "distinct_queries": 2,
        "warnings": 3,
    }


def test_entries_on_missing_file_returns_empty(tmp_path) -> None:
    chain = AuditChain(tmp_path / "not-yet.jsonl")
    assert chain.entries() == []
    assert chain.summary()["entries"] == 0


# ---- 无患者明细 ----

def test_chain_and_export_contain_no_patient_identifiers(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    chain.append(
        _entry(
            who="会诊组织岗 张三",
            detail="患者姓名：李四，手机 13800138000 已定位证据",
            warnings=["患者姓名：王伟"],
        )
    )
    raw = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert contains_patient_identifier(raw) is False, "链文件不得含患者可识别明细"

    out = tmp_path / "export.jsonl"
    chain.export(out)
    exported = out.read_text(encoding="utf-8")
    assert contains_patient_identifier(exported) is False, "导出包不得含患者可识别明细"
    assert "[已脱敏]" in exported, "明细应被替换为脱敏占位"


def test_export_only_fingerprints_and_redacted_summary(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    chain.append(_entry())
    out = tmp_path / "export.jsonl"
    chain.export(out)
    row = json.loads(out.read_text(encoding="utf-8").strip())
    assert set(row) == {
        "who", "when", "query_hash", "hit_hashes", "result_count", "warnings", "detail"
    }
    assert row["query_hash"].startswith("q-")
    assert row["hit_hashes"] == ["h-" + "b" * 12, "h-" + "c" * 12]
    assert "原文" not in row["detail"], "摘要不应复制大段原文"


# ---- 导出行数一致 ----

def test_export_line_count_equals_entries(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    for i in range(4):
        chain.append(_entry(detail=f"第{i}条"))
    out = tmp_path / "export.jsonl"
    written = chain.export(out)
    assert written == len(chain.entries()) == 4
    assert len(out.read_text(encoding="utf-8").strip().splitlines()) == 4


def test_export_empty_chain_returns_zero_lines(tmp_path) -> None:
    chain = AuditChain(tmp_path / "audit.jsonl")
    out = tmp_path / "empty.jsonl"
    assert chain.export(out) == 0
    assert out.read_text(encoding="utf-8") == ""


# ---- 追加失败整条失败、不部分写 ----

def test_append_failure_leaves_chain_unchanged(tmp_path, monkeypatch) -> None:
    path = tmp_path / "audit.jsonl"
    chain = AuditChain(path)
    chain.append(_entry(detail="原始条目"))
    before = path.read_text(encoding="utf-8")

    def boom(*args, **kwargs):  # 序列化阶段就失败，开文件之前
        raise ValueError("serialize failed")

    monkeypatch.setattr("consult_evidence.audit.chain.json.dumps", boom)
    with pytest.raises(ValueError):
        chain.append(_entry(detail="不应落盘"))

    assert path.read_text(encoding="utf-8") == before
    assert len(chain.entries()) == 1
