"""取数策略门控：按岗位限定可访问的数据源集合。

设计要点（与 spec.md「策略门控」「安全审计」逐项对齐）：

- 角色 → 可访问 source_type 集合集中在 ``ROLE_SETS``，单一来源；
  ``agent.tools`` 优先复用本表的定义，避免两处漂移；
- 角色缺失 / 未知角色一律按**最小权限**拒绝（返回空集合），不做任何兜底放开；
- 越权在**出站前**拦截，记**恰好一条**审计事件，事件只含
  who / when / 集合标识（source_type、角色）与动作，**不含任何条数**——
  条数属于命中结果信息，不能借审计通道泄漏。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from ..types import SOURCE_EMR, SOURCE_LIS, SOURCE_RIS

__all__ = ["ROLE_SETS", "PolicyEngine", "policy_denied_event"]


#: 各岗位可访问的 source_type 集合。
#:
#: - 会诊组织岗：统筹三源，拿全量证据线排期（验收故事 1）；
#: - 主诊医师：提前读懂近三年记录，同样需要三源；
#: - 参与科室医师：只读按时序浏览证据线，不接触原始检验明细（LIS）。
#:   即 spec.md「主诊看不到非本科室的会诊材料」的最小化落地：按源收口。
ROLE_SETS: Dict[str, Set[str]] = {
    "consult_organizer": {SOURCE_EMR, SOURCE_LIS, SOURCE_RIS},
    "attending": {SOURCE_EMR, SOURCE_LIS, SOURCE_RIS},
    "participant": {SOURCE_EMR},
}


def _now() -> str:
    """审计事件时间戳（本地时区，秒精度）。"""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def policy_denied_event(role: str, source_type: str) -> Dict[str, Any]:
    """构造一条**越权拒绝**审计事件。

    字段只覆盖 who / when / 集合标识 / 动作 / 可读原因：

    - ``who``：发起者（此处即岗位标识，``enforce`` 接口不带 operator_id）；
    - ``when``：事件时间；
    - ``role`` / ``source_type``：岗位与被拒的集合标识；
    - ``action``：固定 ``deny``；
    - ``detail``：固定短语，不写命中条数、不写原文。

    ``agent.tools`` 的越权审计事件采用同一组键名，便于审计层统一归并。
    """
    return {
        "who": role or "anonymous",
        "when": _now(),
        "role": role or "(缺失)",
        "source_type": source_type,
        "action": "deny",
        "detail": "越权访问被拒",
    }


class PolicyEngine:
    """最小权限的策略判定器。无状态，可安全复用。"""

    def allowed(self, role: str, source_type: str) -> bool:
        """岗位是否有权访问该数据源。

        角色缺失（空串 / None）或不在 ``ROLE_SETS`` 中 → 空集合 → ``False``；
        这是 fail-closed 的最小权限语义，绝不退化成「全量放行」。
        """
        if not role:
            return False
        return source_type in ROLE_SETS.get(role, set())

    def enforce(
        self,
        role: str,
        source_type: str,
        audit_sink: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """判定并在越权时记一条审计，返回是否放行。

        放行：返回 ``True``，不写审计（审计只记被拒事件，避免噪声）。
        越权：向 ``audit_sink`` 追加**恰好一条**事件后返回 ``False``；
        ``audit_sink`` 为 ``None`` 时只做判定，不抛异常。
        """
        if self.allowed(role, source_type):
            return True
        if audit_sink is not None:
            audit_sink.append(policy_denied_event(role, source_type))
        return False
