"""策略门控：三角色集合、越权拒绝+审计、被拒响应不含条数、角色缺失最小权限。"""

from __future__ import annotations

from consult_evidence.audit.policy import ROLE_SETS, PolicyEngine, policy_denied_event
from consult_evidence.types import SOURCE_EMR, SOURCE_LIS, SOURCE_RIS


def _engine() -> PolicyEngine:
    return PolicyEngine()


# ---- 三角色：各自集合内放行，集合外拒绝 ----

def test_three_roles_allow_their_own_sources() -> None:
    engine = _engine()
    # 会诊组织岗与主诊医师覆盖三源
    for role in ("consult_organizer", "attending"):
        for source in (SOURCE_EMR, SOURCE_LIS, SOURCE_RIS):
            assert engine.allowed(role, source) is True, f"{role} 应可访问 {source}"
    # 参与科室医师只读 EMR
    assert engine.allowed("participant", SOURCE_EMR) is True


def test_ro_sets_are_declared_for_all_three_roles() -> None:
    assert set(ROLE_SETS) == {"consult_organizer", "attending", "participant"}
    assert ROLE_SETS["consult_organizer"] >= {SOURCE_EMR, SOURCE_LIS, SOURCE_RIS}
    assert ROLE_SETS["attending"] >= {SOURCE_EMR, SOURCE_LIS, SOURCE_RIS}
    assert SOURCE_EMR in ROLE_SETS["participant"]
    assert SOURCE_LIS not in ROLE_SETS["participant"], "参与科室不应拿到检验明细 LIS"


def test_out_of_set_source_is_denied_for_every_declared_role() -> None:
    engine = _engine()
    unknown_source = "HIS"  # 不在任何岗位集合内的越权集合
    for role in ROLE_SETS:
        assert engine.allowed(role, unknown_source) is False


def test_participant_denied_lis_and_ris() -> None:
    engine = _engine()
    assert engine.allowed("participant", SOURCE_LIS) is False
    assert engine.allowed("participant", SOURCE_RIS) is False


# ---- 最小权限：角色缺失 / 未知 ----

def test_missing_role_is_minimal_privilege() -> None:
    engine = _engine()
    for missing in ("", None):  # type: ignore[arg-type]
        assert engine.allowed(missing, SOURCE_EMR) is False
        sink: list = []
        assert engine.enforce(missing, SOURCE_EMR, sink) is False
        assert len(sink) == 1


def test_unknown_role_is_minimal_privilege() -> None:
    engine = _engine()
    assert engine.allowed("non_existent_role", SOURCE_EMR) is False
    sink: list = []
    assert engine.enforce("non_existent_role", SOURCE_EMR, sink) is False
    assert len(sink) == 1


# ---- enforce：放行不写审计，越权恰好一条 ----

def test_enforce_allowed_returns_true_without_audit() -> None:
    engine = _engine()
    sink: list = []
    assert engine.enforce("consult_organizer", SOURCE_LIS, sink) is True
    assert sink == [], "放行不应产生越权审计噪声"


def test_enforce_denied_records_exactly_one_event() -> None:
    engine = _engine()
    sink: list = []
    assert engine.enforce("participant", SOURCE_RIS, sink) is False
    assert len(sink) == 1, "越权必须且只能记一条审计"
    event = sink[0]
    assert event["who"] == "participant"
    assert event["role"] == "participant"
    assert event["source_type"] == SOURCE_RIS
    assert event["action"] == "deny"
    assert event["when"], "事件必须带时间"
    assert event["detail"], "事件必须带可读原因"


def test_enforce_denied_without_sink_does_not_raise() -> None:
    engine = _engine()
    assert engine.enforce("participant", SOURCE_LIS) is False


# ---- 被拒响应 / 审计事件不含条数 ----

def test_denied_event_contains_no_count_field_or_numeric_value() -> None:
    event = policy_denied_event("participant", SOURCE_LIS)
    # 字段名不得出现条数语义
    for key in event:
        lower = key.lower()
        assert "count" not in lower and "num" not in lower and "total" not in lower, (
            f"审计事件不应含条数字段：{key}"
        )
    # 值不得是代表条数的整数
    for value in event.values():
        assert not isinstance(value, int), f"审计事件不应含条数值：{value!r}"
    assert "len(" not in str(event) and "条" not in event["detail"]


def test_multiple_denials_append_one_event_each() -> None:
    engine = _engine()
    sink: list = []
    engine.enforce("participant", SOURCE_LIS, sink)
    engine.enforce("participant", SOURCE_RIS, sink)
    engine.enforce("participant", SOURCE_LIS, sink)
    assert len(sink) == 3, "三次越权 = 三条审计，逐条独立"
