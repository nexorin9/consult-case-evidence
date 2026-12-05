"""上下文管理：对 SessionStore 的薄封装，负责换病人隔离与有界追问历史。

落盘视图直接取 ``SessionStore.to_dict()``——其中只有计数、指纹与角色，
不含患者可识别明细，也不含追问原文。
"""

from __future__ import annotations

from typing import Any, Dict, List

from ..events import SessionStore


class ContextManager:
    """会话上下文入口，所有状态改动都委派给 SessionStore。"""

    def __init__(self, store: SessionStore):
        self.store = store

    def switch_patient(self, patient_ref: str) -> None:
        """换病人即清空与之绑定的所有态（选中、历史、迭代、降级标记）。"""
        self.store.switch_patient(patient_ref)

    def append_turn(self, question: str, answer: str, keep: int = 3) -> None:
        """追加一轮追问；超过 keep 轮的更早轮次只留摘要。"""
        self.store.add_turn(question, answer, keep=keep)

    def summaries(self) -> List[str]:
        """被压缩掉的更早轮次摘要（只读副本）。"""
        return self.store.summaries()

    def snapshot(self) -> Dict[str, Any]:
        """落盘视图：不含患者明细与原文。"""
        return self.store.to_dict()


__all__ = ["ContextManager"]
