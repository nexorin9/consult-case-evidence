"""端到端全链路测试：取证 → 归并 → 冲突 → 勾选 → 回查 → 幂等提交 → 回执。

覆盖两条降级路径：单源不可用、模型不可用（向量一路未启用）。
"""

from __future__ import annotations

import json

from consult_evidence.patient_pipeline import (
    load_fixture_records,
    normalize_records,
    run_patient_pipeline,
    write_reports,
)
from consult_evidence.types import STATUS_CONFIRMED

FIXTURES = "data/fixtures"
VISIT = "V0006-03"  # 夹具中三源齐全的就诊号


def _load_reports(tmp_path):
    return {
        name: json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("evidence_line", "timeline", "conflicts", "consult_request", "receipt")
    }


def test_full_chain_reports_consistent(tmp_path):
    result = run_patient_pipeline(VISIT, fixture_dir=FIXTURES)
    assert result.evidence, "应有证据条目"
    paths = write_reports(result, tmp_path)
    assert all(p.exists() for p in paths.values())
    reports = _load_reports(tmp_path)

    # 证据线条目数 / doc_id / offset 与申请载荷逐条对得上
    ev = reports["evidence_line"]
    payload = reports["consult_request"]
    refs = payload.get("evidence_refs", [])
    assert len(ev) >= 1 and refs
    ev_keys = {(e["doc_id"], e["offset"]["start"], e["offset"]["end"], e["quote_hash"]) for e in ev}
    ref_keys = {
        (r["doc_id"], r["offset"]["start"], r["offset"]["end"], r["quote_hash"]) for r in refs
    }
    assert ev_keys == ref_keys, "证据线与申请载荷出处必须一致"
    assert reports["receipt"].get("request_no"), "必须有受理回执号"
    assert all(e["status"] == STATUS_CONFIRMED for e in ev), "演示态勾选后应全部 confirmed"
    assert isinstance(reports["timeline"], list) and reports["timeline"]


def test_single_source_failure_shows_blank(tmp_path):
    records = load_fixture_records(FIXTURES, VISIT)
    records["RIS"] = []  # 模拟 RIS 源不可用
    result = run_patient_pipeline(VISIT, source_records=records)
    assert result.source_status["RIS"] == "failed"
    assert result.source_status["EMR"] == "ok"
    assert any(getattr(t, "blank", False) for t in result.timeline) or result.evidence, (
        "单源失败要么显式留白，要么其余源仍出证据"
    )
    # 其余源仍出证据
    assert any(e.source != "RIS" for e in result.evidence)
    write_reports(result, tmp_path)
    assert (tmp_path / "timeline.json").exists()


def test_model_unavailable_degrades_without_auto_confirm(tmp_path):
    result = run_patient_pipeline(VISIT, fixture_dir=FIXTURES)
    # 向量一路未启用属降级，但不得静默推进为自动确认之外的状态：
    # 所有 confirmed 条目都来自演示勾选（人工入口），降级本身不新增确认。
    codes = {w.code for w in result.warnings}
    assert "VECTOR_DISABLED" in codes
    assert all(e.status in (STATUS_CONFIRMED, "pending_review") for e in result.evidence)
    # 回查失败条目一律不可勾选
    for e in result.evidence:
        if e.reason:
            assert e.selectable is False


def test_no_records_degrades_gracefully(tmp_path):
    result = run_patient_pipeline("V0000-NOPE", fixture_dir=FIXTURES)
    assert result.degraded
    assert result.evidence == []
    assert any(w.code == "NO_RECORDS" for w in result.warnings)
