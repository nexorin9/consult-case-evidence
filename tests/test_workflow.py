"""F 组多跳工作流测试：回灌循环、三类早停、增量事件、摘要来源与证据数。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from consult_evidence.agent.tools import TOOL_SCHEMAS, ToolRegistry
from consult_evidence.agent.workflow import Workflow
from consult_evidence.events import SessionStore, TextDelta, ToolCallDelta


class FakeReader:
    def __init__(self, emr=None, lis=None):
        self.calls = []
        self.data = {"emr": emr or [], "lis": lis or []}

    def fetch_emr_documents(self, **kwargs):
        self.calls.append(("emr", kwargs))
        return SimpleNamespace(records=list(self.data["emr"]), source="EMR", time_window_specified=True, error="")

    def fetch_lis_results(self, **kwargs):
        self.calls.append(("lis", kwargs))
        return SimpleNamespace(records=list(self.data["lis"]), source="LIS", time_window_specified=True, error="")

    def fetch_ris_reports(self, **kwargs):
        self.calls.append(("ris", kwargs))
        return SimpleNamespace(records=[], source="RIS", time_window_specified=True, error="")


class ScriptedGateway:
    """按脚本逐轮返回 tool_call 结果，并记录传给它的工具清单。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def tool_call(self, messages, tools, tool_choice="auto"):
        self.calls.append({"messages": list(messages), "tools": list(tools), "tool_choice": tool_choice})
        idx = len(self.calls) - 1
        return self.script[min(idx, len(self.script) - 1)]


def result(tool_calls=None, text=""):
    return SimpleNamespace(text=text, tool_calls=tool_calls or [], meta={})


def call(name, args, cid="c1"):
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


def make_ctx(reader, audit=None):
    ctx = {"role": "consult_organizer", "operator_id": "u-1", "reader": reader}
    if audit is not None:
        ctx["audit_sink"] = audit
    return ctx


def test_multi_hop_roundtrip_feedback_and_summary():
    reader = FakeReader(
        emr=[{"doc_id": "E1", "title": "病程"}],
        lis=[{"result_id": "L1", "item_code": "WBC"}],
    )
    gateway = ScriptedGateway(
        [
            result(tool_calls=[call("pull_emr", {"visit_no": "V1"}, "c1")]),
            result(tool_calls=[call("pull_lis", {"patient_ref": "PAT-1"}, "c2")]),
            result(text="结论：白细胞正常"),
        ]
    )
    session = SessionStore(operator_id="u-1", operator_role="consult_organizer")
    workflow = Workflow(gateway, ToolRegistry(), session, max_iterations=20)

    outcome = workflow.run(question="请检索白细胞相关证据", ctx=make_ctx(reader, audit=[]))

    assert outcome.awaiting_human_confirmation is False
    assert "EMR" in outcome.summary and "LIS" in outcome.summary
    assert "证据 2 条" in outcome.summary
    assert len(gateway.calls) == 3
    # 第二轮消息里带有第一轮的工具回灌
    assert any(m.get("role") == "tool" for m in gateway.calls[1]["messages"])
    # 网关收到的工具清单固定，且不含提交工具
    tool_names = {t["name"] for t in gateway.calls[0]["tools"]}
    assert tool_names == set(TOOL_SCHEMAS)
    assert not any("submit" in n for n in tool_names)
    # 每类事件都出现
    assert any(isinstance(e, ToolCallDelta) for e in outcome.events)
    assert any(isinstance(e, TextDelta) and e.segment_kind == "hit_summary" for e in outcome.events)
    assert any(isinstance(e, TextDelta) and e.segment_kind == "final" for e in outcome.events)
    assert session.get("iterations") == 3
    assert [c[0] for c in reader.calls] == ["emr", "lis"]


def test_early_stop_after_two_rounds_without_new_doc_id():
    reader = FakeReader(emr=[])
    gateway = ScriptedGateway(
        [
            result(tool_calls=[call("pull_emr", {"visit_no": "V1"}, "c1")]),
            result(tool_calls=[call("pull_emr", {"visit_no": "V1"}, "c2")]),
            result(tool_calls=[call("pull_emr", {"visit_no": "V1"}, "c3")]),
        ]
    )
    session = SessionStore()
    workflow = Workflow(gateway, ToolRegistry(), session)

    outcome = workflow.run(question="空结果也会停", ctx=make_ctx(reader))

    assert len(gateway.calls) == 2  # 连续两轮无新增即停，不会进第三轮
    assert "连续两轮无新增证据" in outcome.summary
    assert "证据 0 条" in outcome.summary


def test_early_stop_at_max_iterations():
    class CyclingReader(FakeReader):
        """每轮返回一个新的 doc_id，确保不触发「无新增」早停。"""

        def __init__(self):
            super().__init__()
            self.n = 0

        def fetch_emr_documents(self, **kwargs):
            self.calls.append(("emr", kwargs))
            self.n += 1
            return SimpleNamespace(
                records=[{"doc_id": f"E{self.n}"}],
                source="EMR",
                time_window_specified=True,
                error="",
            )

    reader = CyclingReader()
    gateway = ScriptedGateway(
        [result(tool_calls=[call("pull_emr", {"visit_no": "V1"}, f"c{i}")]) for i in range(3)]
    )
    session = SessionStore()
    workflow = Workflow(gateway, ToolRegistry(), session, max_iterations=3)

    outcome = workflow.run(question="每轮都有新证据", ctx=make_ctx(reader))

    assert len(gateway.calls) == 3
    assert "达到迭代上限" in outcome.summary
    assert "证据 3 条" in outcome.summary


def test_gateway_can_use_simplified_tool_call_shape():
    reader = FakeReader(emr=[{"doc_id": "E1"}])
    gateway = ScriptedGateway(
        [
            result(tool_calls=[{"name": "pull_emr", "arguments": {"visit_no": "V1"}}]),
            result(text="完成"),
        ]
    )
    workflow = Workflow(gateway, ToolRegistry(), SessionStore())

    outcome = workflow.run(question="简化形状", ctx=make_ctx(reader))

    assert reader.calls[0][1]["visit_no"] == "V1"
    assert "证据 1 条" in outcome.summary
