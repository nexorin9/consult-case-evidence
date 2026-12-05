"""F 组工具注册表测试：固定工具集、结构化错误、越权审计、reader 注入计数。"""

from __future__ import annotations

from types import SimpleNamespace

from consult_evidence.agent.tools import TOOL_SCHEMAS, ToolRegistry

EXPECTED_TOOLS = {"pull_emr", "pull_lis", "pull_ris", "extract_section", "check_conflicts"}
ORGANIZER_CTX = {"role": "consult_organizer", "operator_id": "u-1"}


class FakeReader:
    """ingest.readers 的测试替身：记录每次出站调用。"""

    def __init__(self, emr=None, lis=None, ris=None):
        self.calls = []
        self.data = {
            "emr": emr if emr is not None else [{"doc_id": "EMR-1", "title": "病程", "body_text": "略"}],
            "lis": lis if lis is not None else [{"result_id": "LIS-1", "item_code": "WBC", "value": "7", "unit": "10^9/L"}],
            "ris": ris if ris is not None else [{"report_id": "RIS-1", "modality": "CT", "body_text": "未见异常"}],
        }

    def fetch_emr_documents(self, **kwargs):
        self.calls.append(("emr", kwargs))
        return SimpleNamespace(records=list(self.data["emr"]), source="EMR", time_window_specified=True, error="")

    def fetch_lis_results(self, **kwargs):
        self.calls.append(("lis", kwargs))
        return SimpleNamespace(records=list(self.data["lis"]), source="LIS", time_window_specified=True, error="")

    def fetch_ris_reports(self, **kwargs):
        self.calls.append(("ris", kwargs))
        return SimpleNamespace(records=list(self.data["ris"]), source="RIS", time_window_specified=True, error="")


def test_tool_schemas_has_five_tools_with_required_fields():
    assert set(TOOL_SCHEMAS) == EXPECTED_TOOLS
    for name, spec in TOOL_SCHEMAS.items():
        assert spec["name"] == name
        assert isinstance(spec["input_schema"], dict), name
        assert spec["readonly"] is True, name
        assert spec["cost"] in {"low", "high"}, name


def test_unknown_tool_returns_structured_error_without_crash():
    result = ToolRegistry().execute("no_such_tool", {}, ORGANIZER_CTX)
    assert result["ok"] is False
    assert "error" in result and result["error"]


def test_unauthorized_pull_rejected_and_one_audit_event():
    reader = FakeReader()
    audit = []
    result = ToolRegistry().execute(
        "pull_lis",
        {"patient_ref": "PAT-1"},
        {"role": "participant", "operator_id": "nurse-2"},
        audit_sink=audit,
        reader=reader,
    )

    assert result["ok"] is False
    assert result["rejected"] is True
    assert result["source"] == "LIS"
    assert len(audit) == 1
    event = audit[0]
    assert event["who"] == "nurse-2"
    assert event["role"] == "participant"
    assert event["source_type"] == "LIS"
    assert event["action"] == "deny"
    assert "when" in event
    # 审计事件不含条数，只含集合标识
    assert "count" not in event and "条" not in str(event)
    assert reader.calls == []  # 越权在出站前被拦截


def test_missing_role_is_least_privilege():
    audit = []
    result = ToolRegistry().execute(
        "pull_emr", {"visit_no": "V1"}, {}, audit_sink=audit, reader=FakeReader()
    )
    assert result["ok"] is False
    assert len(audit) == 1
    assert audit[0]["role"] == "(缺失)"


def test_pull_emr_goes_through_reader_with_params():
    reader = FakeReader()
    result = ToolRegistry().execute(
        "pull_emr",
        {"visit_no": "V-9", "base_url": "http://emr.local", "token": "T", "from_": "2026-01-01"},
        ORGANIZER_CTX,
        reader=reader,
    )

    assert len(reader.calls) == 1
    kind, kwargs = reader.calls[0]
    assert kind == "emr"
    assert kwargs["visit_no"] == "V-9"
    assert kwargs["base_url"] == "http://emr.local"
    assert kwargs["token"] == "T"
    assert kwargs["from_"] == "2026-01-01"
    assert result["ok"] is True
    assert result["source"] == "EMR"
    assert result["doc_ids"] == ["EMR-1"]
    assert result["count"] == 1
    assert result["time_window_specified"] is True


def test_pull_lis_and_ris_go_through_reader():
    registry = ToolRegistry()
    reader = FakeReader()

    lis = registry.execute("pull_lis", {"patient_ref": "PAT-1"}, ORGANIZER_CTX, reader=reader)
    ris = registry.execute("pull_ris", {"patient_ref": "PAT-1"}, ORGANIZER_CTX, reader=reader)

    assert [c[0] for c in reader.calls] == ["lis", "ris"]
    assert lis["doc_ids"] == ["LIS-1"] and lis["source"] == "LIS"
    assert ris["doc_ids"] == ["RIS-1"] and ris["source"] == "RIS"
    assert reader.calls[0][1]["patient_ref"] == "PAT-1"
    assert reader.calls[1][1]["patient_ref"] == "PAT-1"


def test_local_tools_do_not_call_reader():
    reader = FakeReader()
    registry = ToolRegistry()
    ctx = {"role": "consult_organizer", "documents": {"D1": "第一行\n第二行关键词\n第三行"}}

    sections = registry.execute(
        "extract_section", {"doc_id": "D1", "keyword": "关键词"}, ctx, reader=reader
    )
    conflicts = registry.execute(
        "check_conflicts",
        {
            "values": [
                {"item_code": "Hb", "unit": "g/L", "value": "120"},
                {"item_code": "Hb", "unit": "mg/dL", "value": "12"},
            ]
        },
        ctx,
        reader=reader,
    )

    assert reader.calls == []
    assert sections["ok"] is True
    assert len(sections["sections"]) == 1
    sec = sections["sections"][0]
    assert sec["text"] == "第二行关键词" and sec["end"] > sec["start"]
    assert conflicts["ok"] is True
    assert conflicts["count"] == 1
    assert conflicts["conflicts"][0]["kind"] == "unit_mismatch"
