"""提交闸门：把勾选、回查结果翻译成可解释的按钮状态。

闸门只做结构化判定，不下临床判断；所有原因口语化并点名具体条目，便于
医生在工位上直接看懂「为什么现在不能提交」。颜色与样式全部走主题令牌。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

from PySide6.QtWidgets import QLabel

from .widgets import StateButton


def _key_of(item: Any) -> str:
    """兼容 EvidenceItem 对象与 dict，取可点名的条目标识。"""
    if isinstance(item, Mapping):
        for key in ("doc_id", "key", "claim", "id"):
            value = item.get(key)
            if value:
                return str(value)
        return ""
    for attr in ("doc_id", "key", "claim"):
        value = getattr(item, attr, "")
        if value:
            return str(value)
    return str(item)


def compute_gate_state(
    selected: Iterable[Any],
    verify_results: Optional[Mapping[str, bool]],
    reasons_map: Optional[Mapping[str, str]],
) -> Dict[str, Any]:
    """计算提交按钮状态。

    规则：
    1. 一条都没勾选 -> 禁用并说明；
    2. 任一勾选条目回查为 False（或缺失结果）-> 禁用并点名该条；
    3. 全部通过 -> 启用，reasons 为空。

    ``reasons_map`` 提供逐条口语化原因；缺省时用统一可懂的占位说明。
    """
    reasons: List[str] = []
    selected = list(selected or [])
    verify_results = dict(verify_results or {})
    reasons_map = dict(reasons_map or {})

    if not selected:
        reasons.append("还没有勾选证据，请先勾选要提交的证据。")

    keys = {_key_of(item) for item in selected if _key_of(item)}
    for key in keys:
        if key not in verify_results:
            reasons.append(f"证据 {key} 尚未回查原文，确认定位后再提交。")
            continue
        if not verify_results[key]:
            reason = reasons_map.get(key)
            if not reason:
                reason = f"证据 {key} 未定位到原文，请重新选择或放弃该条。"
            if reason not in reasons:
                reasons.append(reason)

    # 兼容调用方把「未定位」只写进 reasons_map 的情况（值显式为 False）。
    for key, reason in reasons_map.items():
        if verify_results.get(key) is False and reason not in reasons:
            reasons.append(reason)

    return {"enabled": not reasons, "reasons": reasons}


class GateButton(StateButton):
    """提交按钮：置灰时 tooltip 列出原因，并配一个界面可见的 QLabel。

    ``reason_label`` 由本类持有，调用方把它加入布局即可在窗口内直接看到不可
    提交的原因；loading 态通过 :meth:`set_loading` 禁用重复点击。
    """

    def __init__(self, text: str = "提交会诊申请", parent=None) -> None:
        super().__init__(text, variant="primary", parent=parent)
        self._reasons: List[str] = []
        self._gate_enabled = False
        self._reason_label = QLabel(parent)
        self._reason_label.setObjectName("gateReasonLabel")
        self._reason_label.setProperty("uiRole", "warning")
        self._reason_label.setWordWrap(True)
        self._reason_label.hide()

    @property
    def reason_label(self) -> QLabel:
        return self._reason_label

    @property
    def reasons(self) -> List[str]:
        return list(self._reasons)

    def apply(self, gate: Mapping[str, Any]) -> None:
        """应用 :func:`compute_gate_state` 的结果。"""
        self._reasons = [str(r) for r in gate.get("reasons", [])]
        self._gate_enabled = bool(gate.get("enabled"))
        self.set_enabled(self._gate_enabled and not self._loading)

        if self._reasons:
            detail = "；".join(self._reasons)
            self.setToolTip("暂不可提交：" + detail)
            self._reason_label.setText("不可提交：" + detail)
            self._reason_label.show()
        else:
            self.setToolTip("提交已勾选且回查通过的证据")
            self._reason_label.setText("")
            self._reason_label.hide()

    def start_loading(self) -> None:
        """进入提交中：禁用按钮，避免重复点击产生第二笔申请。"""
        self.set_loading(True)

    def finish_loading(self) -> None:
        """结束提交中，恢复闸门此前判定的启用状态。"""
        self.set_loading(False)
        self.set_enabled(self._gate_enabled)

