"""多跳取证工作流：工具调用 -> 执行 -> 回灌 -> 下一轮。

关键纪律（与 spec / 契约一致）：

- 工具清单里**没有提交动作**；一旦网关吐出提交意图，立即反向改写为
  「拟提交 + 等待人工确认」，**不发出任何出站请求**；
- 本模块只依赖注入进来的 gateway / registry / session，不 import 真实网关，
  也不 import 任何出站提交/回写客户端模块；
- 每一轮都产出可增量渲染的事件（ToolCallDelta / TextDelta）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..events import SessionStore, TextDelta, ToolCallDelta
from .tools import TOOL_SCHEMAS


@dataclass
class WorkflowResult:
    """工作流终止结果。"""

    summary: str
    events: List[Any] = field(default_factory=list)
    awaiting_human_confirmation: bool = False


class Workflow:
    """基于注入网关的多跳检索编排器。"""

    #: 被视为提交意图的工具名（大小写不敏感）。提交工具不在 TOOL_SCHEMAS 中。
    SUBMIT_INTENTS = {"submit_consult_request", "submit_consult", "submit_request"}

    def __init__(self, gateway: Any, registry: Any, session: SessionStore, max_iterations: int = 20):
        self.gateway = gateway
        self.registry = registry
        self.session = session
        self.max_iterations = max_iterations

    # ---- 主循环 ----
    def run(self, question: str, ctx: Dict[str, Any]) -> WorkflowResult:
        events: List[Any] = []
        messages: List[Dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "你是会诊证据检索助手。只能通过给定工具读取病历/检验/影像，"
                    "不得自行提交申请或改动院内状态；提交需交人工确认。"
                ),
            },
            {"role": "user", "content": question},
        ]
        tools: List[Dict[str, Any]] = list(TOOL_SCHEMAS.values())

        seen_doc_ids: set = set()
        sources: set = set()
        no_new_streak = 0
        awaiting = False
        final_text = ""

        for iteration in range(self.max_iterations):
            self.session.set("iterations", iteration + 1)
            try:
                result = self.gateway.tool_call(messages, tools, tool_choice="auto")
            except Exception as exc:  # noqa: BLE001 - 网关异常不使编排崩溃
                final_text = self._summary(sources, seen_doc_ids, reason=f"网关调用失败：{exc}")
                events.append(TextDelta("", segment_kind="final", text=final_text))
                break

            text, raw_calls, _meta = self._unpack(result)
            calls = self._normalize_tool_calls(raw_calls)

            # 提交反向改写：检测到任何提交意图，立刻停止，不执行任何工具/出站。
            submit_calls = [c for c in calls if self._is_submit(c["name"])]
            if submit_calls:
                awaiting = True
                final_text = self._summary(
                    sources,
                    seen_doc_ids,
                    proposed=True,
                )
                events.append(
                    ToolCallDelta(
                        "",
                        tool_name=submit_calls[0]["name"],
                        summary="提交意图已拦截，未执行任何出站请求",
                    )
                )
                events.append(TextDelta("", segment_kind="final", text=final_text))
                break

            # 早停一：网关未请求任何工具。
            if not calls:
                final_text = self._summary(sources, seen_doc_ids, gateway_text=text)
                events.append(TextDelta("", segment_kind="final", text=final_text))
                break

            round_new: set = set()
            for call in calls:
                name = call["name"]
                tool_args = call["args"]
                events.append(ToolCallDelta("", tool_name=name, summary=self._brief(tool_args)))

                outcome = self.registry.execute(
                    name,
                    tool_args,
                    ctx,
                    audit_sink=ctx.get("audit_sink"),
                    reader=ctx.get("reader"),
                )

                doc_ids = [str(x) for x in (outcome.get("doc_ids") or []) if x]
                new_ids = [d for d in doc_ids if d not in seen_doc_ids]
                for doc_id in new_ids:
                    seen_doc_ids.add(doc_id)
                    round_new.add(doc_id)
                if outcome.get("source"):
                    sources.add(str(outcome["source"]))

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or name,
                        "name": name,
                        "content": json.dumps(outcome, ensure_ascii=False),
                    }
                )
                events.append(
                    TextDelta("", segment_kind="hit_summary", text=self._hit_summary(name, outcome))
                )

            # 早停三：连续两轮没有新的 doc_id。
            if not round_new:
                no_new_streak += 1
            else:
                no_new_streak = 0
            if no_new_streak >= 2:
                final_text = self._summary(
                    sources, seen_doc_ids, reason="连续两轮无新增证据"
                )
                events.append(TextDelta("", segment_kind="final", text=final_text))
                break
        else:
            # 早停二：达到迭代上限。
            final_text = self._summary(sources, seen_doc_ids, reason="达到迭代上限")
            events.append(TextDelta("", segment_kind="final", text=final_text))

        if not final_text:
            final_text = self._summary(sources, seen_doc_ids)
        return WorkflowResult(
            summary=final_text, events=events, awaiting_human_confirmation=awaiting
        )

    # ---- 摘要构造：任何终止路径都点名「查了哪些源、拿到多少证据」 ----
    @staticmethod
    def _summary(
        sources: set,
        doc_ids: set,
        *,
        gateway_text: str = "",
        reason: str = "",
        proposed: bool = False,
    ) -> str:
        source_text = "、".join(sorted(sources)) if sources else "无"
        head = f"检索{'拟提交' if proposed else '完成'}：查询来源 {source_text}，获得证据 {len(doc_ids)} 条"
        parts = [head]
        if proposed:
            parts.append("已生成拟提交摘要，等待人工确认；未发出任何提交请求")
        if gateway_text:
            parts.append(f"模型结论：{gateway_text[:200]}")
        if reason:
            parts.append(reason)
        return "；".join(parts)

    @staticmethod
    def _brief(tool_args: Dict[str, Any]) -> str:
        try:
            return json.dumps(tool_args, ensure_ascii=False)[:120]
        except (TypeError, ValueError):
            return str(tool_args)[:120]

    @staticmethod
    def _hit_summary(name: str, outcome: Dict[str, Any]) -> str:
        if not isinstance(outcome, dict):
            return f"{name}：返回异常"
        if outcome.get("ok"):
            return f"{name}：{outcome.get('source', '本地')} 新增 {len(outcome.get('doc_ids') or [])} 条，共 {outcome.get('count', 0)} 条"
        return f"{name}：未取到数据（{outcome.get('error', '未知原因')}）"

    # ---- 网关结果归一化 ----
    @classmethod
    def _is_submit(cls, name: str) -> bool:
        lowered = str(name or "").lower()
        return lowered in cls.SUBMIT_INTENTS or "submit" in lowered

    @staticmethod
    def _unpack(result: Any) -> tuple:
        if isinstance(result, dict):
            return (
                result.get("text") or "",
                result.get("tool_calls") or [],
                result.get("meta") or {},
            )
        return (
            getattr(result, "text", "") or "",
            getattr(result, "tool_calls", []) or [],
            getattr(result, "meta", {}) or {},
        )

    @staticmethod
    def _normalize_tool_calls(raw: Any) -> List[Dict[str, Any]]:
        """兼容 OpenAI 风格与简化风格的工具调用，arguments 支持 JSON 字符串。"""
        calls: List[Dict[str, Any]] = []
        for item in raw or []:
            identifier = ""
            if isinstance(item, dict):
                fn = item.get("function") or item
                name = fn.get("name") or item.get("name") or ""
                arguments = fn.get("arguments", item.get("arguments", {}))
                identifier = item.get("id") or ""
            else:
                fn = getattr(item, "function", None)
                name = getattr(fn, "name", None) or getattr(item, "name", "") or ""
                arguments = getattr(fn, "arguments", None)
                if arguments is None:
                    arguments = getattr(item, "arguments", {}) or {}
                identifier = getattr(item, "id", "") or ""

            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except (ValueError, TypeError):
                    arguments = {"_raw": arguments}
            if not isinstance(arguments, dict):
                arguments = {}

            calls.append({"id": identifier, "name": str(name), "args": arguments})
        return calls


__all__ = ["WorkflowResult", "Workflow"]
