"""事件契约：自建等价结构，字段按院内语义设计，不照抄参考实现。

事件是检索/编排过程中可在窗口增量渲染的最小单元。每类事件都带
``operator_id`` / ``session_id``（写审计时反查「谁在何时引用了哪段」），
但**不携带原文正文**——正文只以 doc_id + offset + 指纹出现。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .types import Conflict, SourceRef


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class Event:
    """所有事件的基类字段。"""

    kind: str = ""
    session_id: str = ""
    operator_id: str = ""
    ts: str = field(default_factory=_now)

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "session_id": self.session_id, "operator_id": self.operator_id, "ts": self.ts}


@dataclass
class RetrievalStarted(Event):
    visit_no: str = ""
    query_hash: str = ""

    def __post_init__(self) -> None:
        self.kind = "retrieval_started"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"visit_no": self.visit_no, "query_hash": self.query_hash})
        return d


@dataclass
class HitFound(Event):
    doc_id: str = ""
    source: str = ""
    start: int = 0
    end: int = 0
    score: float = 0.0

    def __post_init__(self) -> None:
        self.kind = "hit_found"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update(
            {
                "doc_id": self.doc_id,
                "source": self.source,
                "offset": {"start": self.start, "end": self.end},
                "score": self.score,
            }
        )
        return d


@dataclass
class EvidenceCandidate(Event):
    ref: Optional[SourceRef] = None
    claim: str = ""

    def __post_init__(self) -> None:
        self.kind = "evidence_candidate"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"ref": self.ref.to_dict() if self.ref else None, "claim": self.claim})
        return d


@dataclass
class ConflictDetected(Event):
    conflict: Optional[Conflict] = None

    def __post_init__(self) -> None:
        self.kind = "conflict_detected"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"conflict": self.conflict.to_dict() if self.conflict else None})
        return d


@dataclass
class StateTransition(Event):
    entity: str = ""
    from_state: str = ""
    to_state: str = ""

    def __post_init__(self) -> None:
        self.kind = "state_transition"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"entity": self.entity, "from": self.from_state, "to": self.to_state})
        return d


@dataclass
class SubmitReceipt(Event):
    request_no: str = ""
    accepted_at: str = ""
    status: str = ""

    def __post_init__(self) -> None:
        self.kind = "submit_receipt"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"request_no": self.request_no, "accepted_at": self.accepted_at, "status": self.status})
        return d


@dataclass
class ToolCallDelta(Event):
    """增量渲染：工具调用段。"""

    tool_name: str = ""
    summary: str = ""

    def __post_init__(self) -> None:
        self.kind = "tool_call"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"tool_name": self.tool_name, "summary": self.summary})
        return d


@dataclass
class TextDelta(Event):
    """增量渲染：文本段（命中摘要 / 最终回答）。"""

    segment_kind: str = "final"  # hit_summary / final
    text: str = ""

    def __post_init__(self) -> None:
        self.kind = "text_delta"

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d.update({"segment_kind": self.segment_kind, "text": self.text})
        return d


class SessionStore:
    """会话 store：语义参考 agent_context 的 store，键名换院内语义。

    承载当前病人 / 已勾选集合 / 追问历史 / 迭代计数 / 降级标记。
    换病人时 ``switch_patient`` 清空与之绑定的态，只保留全局配置。
    """

    GLOBAL_KEYS = ("operator_id", "operator_role")

    def __init__(self, operator_id: str = "", operator_role: str = "") -> None:
        self._store: Dict[str, Any] = {
            "current_patient": None,
            "selected": [],           # 已勾选证据（dict 列表）
            "ask_history": [],        # 追问历史
            "iterations": 0,
            "degraded": False,
            "operator_id": operator_id,
            "operator_role": operator_role,
        }
        self._turn_summaries: List[str] = []

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    @property
    def current_patient(self) -> Optional[str]:
        return self._store.get("current_patient")

    def switch_patient(self, patient_ref: Optional[str]) -> None:
        """换病人即隔离：清空已勾选、追问历史、迭代计数、降级标记。"""
        globals_ = {k: self._store.get(k) for k in self.GLOBAL_KEYS}
        self._store.clear()
        self._store.update(globals_)
        self._store.update(
            {
                "current_patient": patient_ref,
                "selected": [],
                "ask_history": [],
                "iterations": 0,
                "degraded": False,
            }
        )
        self._turn_summaries.clear()

    def add_turn(self, question: str, answer: str, keep: int = 3) -> None:
        """追问历史有界：超过 keep 轮的更早轮次只留摘要。"""
        history = self._store.setdefault("ask_history", [])
        history.append({"question": question, "answer": answer})
        while len(history) > keep:
            older = history.pop(0)
            self._turn_summaries.append(f"问:{older['question'][:20]} 答:{older['answer'][:20]}")

    def summaries(self) -> List[str]:
        return list(self._turn_summaries)

    def to_dict(self) -> Dict[str, Any]:
        """落盘视图：不含患者可识别明细（本 store 只放 doc_id 与指纹）。"""
        return {
            "current_patient": self.current_patient,
            "selected_count": len(self._store.get("selected", [])),
            "ask_turns": len(self._store.get("ask_history", [])),
            "iterations": self._store.get("iterations", 0),
            "degraded": self._store.get("degraded", False),
            "operator_id": self._store.get("operator_id", ""),
        }
