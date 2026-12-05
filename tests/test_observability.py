"""RunLogger：层级分组、条数真实、摘要字段、无原文/患者标识、emit_json。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from consult_evidence.common import contains_patient_identifier  # noqa: E402
from consult_evidence.observability.logging import (  # noqa: E402
    ROOT_LOGGER,
    RunLogger,
    logger_name,
)
from consult_evidence.types import Warning  # noqa: E402


def test_hierarchical_names_and_fixed_fields() -> None:
    logger = RunLogger(who="operator-1")
    entry = logger.log(
        "retrieval",
        query="持续性头痛 q0000",
        result_count=3,
        scores={"bm25": 1.2, "rrf": 0.8},
        elapsed_ms=1.5,
        route="hybrid",
        warnings=[Warning("TRUNCATED", "结果超限", 2)],
    )
    assert entry["logger"] == "consult.evidence.retrieval"
    assert logger_name("merge") == "consult.evidence.merge"
    assert ROOT_LOGGER == "consult.evidence"
    for key in ("who", "when", "query_hash", "result_count", "scores", "elapsed_ms", "warnings"):
        assert key in entry
    assert entry["result_count"] == 3
    assert entry["scores"] == {"bm25": 1.2, "rrf": 0.8}
    assert entry["warnings"][0]["code"] == "TRUNCATED"


def test_summary_counts_and_route_composition() -> None:
    logger = RunLogger()
    logger.log(
        "retrieval",
        result_count=2,
        route="bm25",
        warnings=[Warning("TRUNCATED", "超限", 1)],
    )
    logger.log("retrieval", result_count=1, routes=["bm25", "vector"])
    logger.log("conflicts", result_count=0, conflicts=2, degraded=True)

    summary = logger.summary()
    assert summary["hit_count"] == 3
    assert summary["truncated"] == 1
    assert summary["conflict_count"] == 2
    assert summary["degraded"] is True
    assert summary["route_composition"] == {"bm25": 2, "vector": 1}


def test_logs_contain_no_raw_text_or_patient_identifiers() -> None:
    logger = RunLogger()
    logger.log(
        "evidence",
        query="患者张三主诉持续性头痛",
        text="这是原始病历正文片段不可落盘",
        claim="模型草稿结论明文",
        patient_ref="PAT-0001",
        doc_ids=["EMR-00001"],
        result_count=1,
    )
    blob = logger.emit_json()
    for token in ("张三", "头痛", "原始病历正文", "模型草稿结论", "PAT-0001"):
        assert token not in blob
    assert not contains_patient_identifier(blob)
    # doc_id 可回查标识允许保留
    assert "EMR-00001" in blob
    # 自由文本只以 _hash 形式出现
    assert "query_hash" in blob and "text_hash" in blob and "claim_hash" in blob


def test_emit_json_valid_and_degraded_via_warning_code() -> None:
    logger = RunLogger()
    logger.log("retrieval", result_count=1, warnings=[Warning("VECTOR_DISABLED", "向量一路未启用")])
    parsed = json.loads(logger.emit_json())
    assert set(parsed) == {"summary", "entries"}
    assert isinstance(parsed["entries"], list)
    assert parsed["summary"]["degraded"] is True


def test_who_with_identifier_is_hashed() -> None:
    logger = RunLogger(who="患者姓名：李四")
    entry = logger.log("test", result_count=0)
    assert "李四" not in entry["who"]
    assert entry["who"] and entry["who"] != "患者姓名：李四"
