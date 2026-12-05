"""F 组提交反向改写：submit 意图不产生任何出站，代码级禁止导入出站模块。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

from consult_evidence.agent.tools import TOOL_SCHEMAS, ToolRegistry
from consult_evidence.agent.workflow import Workflow
from consult_evidence.events import SessionStore, TextDelta


class OutboundSpy:
    """模拟提交客户端：所有出站调用都会被计数。"""

    def __init__(self):
        self.calls = []

    def post(self, *args, **kwargs):
        self.calls.append(("post", args, kwargs))
        return SimpleNamespace(status_code=200)

    def submit(self, *args, **kwargs):
        self.calls.append(("submit", args, kwargs))
        return SimpleNamespace(request_no="SHOULD-NOT-HAPPEN")


class FakeReader:
    def __init__(self):
        self.calls = []

    def fetch_emr_documents(self, **kwargs):
        self.calls.append(("emr", kwargs))
        return SimpleNamespace(records=[{"doc_id": "E1"}], source="EMR", time_window_specified=True, error="")

    def fetch_lis_results(self, **kwargs):
        self.calls.append(("lis", kwargs))
        return SimpleNamespace(records=[], source="LIS", time_window_specified=True, error="")

    def fetch_ris_reports(self, **kwargs):
        self.calls.append(("ris", kwargs))
        return SimpleNamespace(records=[], source="RIS", time_window_specified=True, error="")


class SpyGateway:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def tool_call(self, messages, tools, tool_choice="auto"):
        self.calls.append({"tools": list(tools)})
        idx = len(self.calls) - 1
        return self.script[min(idx, len(self.script) - 1)]


class SpyRegistry:
    def __init__(self, real):
        self.real = real
        self.calls = []

    def execute(self, name, *args, **kwargs):
        self.calls.append(name)
        return self.real.execute(name, *args, **kwargs)


def submit_call(args=None, name="submit_consult_request", cid="s1"):
    return {
        "id": cid,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(args or {"visit_no": "V1", "payload": {"items": []}}, ensure_ascii=False),
        },
    }


def test_submit_intent_is_rewritten_to_awaiting_confirmation_with_zero_outbound():
    reader = FakeReader()
    outbound = OutboundSpy()
    registry = SpyRegistry(ToolRegistry())
    gateway = SpyGateway(
        [SimpleNamespace(text="", tool_calls=[submit_call()], meta={})]
    )
    ctx = {
        "role": "consult_organizer",
        "operator_id": "u-1",
        "reader": reader,
        "outbound_client": outbound,
    }

    outcome = Workflow(gateway, registry, SessionStore(), max_iterations=20).run(
        question="帮我提交会诊申请", ctx=ctx
    )

    assert outcome.awaiting_human_confirmation is True
    assert "等待人工确认" in outcome.summary
    assert "未发出任何提交请求" in outcome.summary
    assert "拟提交" in outcome.summary
    # 没有任何出站：提交客户端、reader、工具执行都未被调用
    assert outbound.calls == []
    assert reader.calls == []
    assert registry.calls == []
    assert any(isinstance(e, TextDelta) and e.segment_kind == "final" for e in outcome.events)


def test_submit_tool_is_not_in_fixed_toolset():
    assert "submit_consult_request" not in TOOL_SCHEMAS
    assert not any("submit" in name for name in TOOL_SCHEMAS)
    gateway = SpyGateway([SimpleNamespace(text="", tool_calls=[], meta={})])
    Workflow(gateway, ToolRegistry(), SessionStore()).run("普通问题", {"role": "consult_organizer"})
    passed_names = [t["name"] for t in gateway.calls[0]["tools"]]
    assert "submit_consult_request" not in passed_names


def test_workflow_and_gateway_have_no_forbidden_imports():
    root = Path(__file__).resolve().parents[1]
    paths = [
        root / "src" / "consult_evidence" / "agent" / "workflow.py",
        root / "src" / "consult_evidence" / "model_gateway.py",
    ]
    forbidden_module = re.compile(r"(consult_client|writeback|(?:^|\.)submit\b)")
    checked = 0
    for path in paths:
        if not path.exists():
            continue  # model_gateway.py 由 E 组负责，可能尚未落盘
        checked += 1
        source = path.read_text(encoding="utf-8")
        import_lines = [
            line
            for line in source.splitlines()
            if re.match(r"^\s*(from|import)\s", line)
        ]
        for line in import_lines:
            assert not forbidden_module.search(line), f"{path.name} 含禁止导入：{line}"
    assert checked >= 1
