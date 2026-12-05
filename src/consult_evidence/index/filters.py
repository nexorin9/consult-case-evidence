"""患者记录层的结构化过滤谓词编译（fail-closed）。

这是本项目对参考实现的一处**反向修正**：参考代码里未知的过滤条件会悄悄退化成
「不过滤」（fail-open），一旦维度名或算子名写错，检索范围会从「本次会诊的这位患者」
放大到「全院全部病历」——在院内场景这等于数据越权。

本模块一律 fail-closed：

- 维度名不认识 → 抛 :class:`UnknownFilterDimension`；
- 维度认识但算子不认识 → 同样抛错（把错误的上层调用暴露出来，而不是静默放开）；
- 维度、算子都认识但值匹配不到 → 正常返回空集（这是业务事实，不是错误）。

谓词编译成 SQLite 占位符形式，供 :class:`consult_evidence.index.store.IndexStore`
在 FTS5 查询里直接拼接；:func:`matches` 给出同一套语义的内存判定，供对照测试使用。
:func:`reference_fail_open` 保留参考实现的失败开放行为，专供对照测试证明
「同一个未知维度，参考版命中全量、本版抛错」。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..types import NormalizedRecord

#: 患者记录层支持的结构化过滤维度。
#:
#: 注意这里**没有** ``department``（正向科室集合），只有 ``exclude_department``：
#: 调用方不应被允许通过「列举一批科室」来扩大到全院，只能做排除式收窄。
SUPPORTED_DIMENSIONS: Tuple[str, ...] = (
    "visit_no",
    "source_type",
    "doc_id",
    "patient_ref",
    "time_from",
    "time_to",
    "exclude_department",
)

#: 算子到 SQL 片段的映射。``?`` 是 sqlite 占位符，值一律走 params，不拼进 SQL。
_OPERATOR_SQL: Dict[str, str] = {
    "eq": "= ?",
    "ne": "!= ?",
    "in": "IN ({})",
    "not_in": "NOT IN ({})",
    "gt": "> ?",
    "gte": ">= ?",
    "lt": "< ?",
    "lte": "<= ?",
    "contains": "LIKE ?",
}

#: 各维度在不显式指定算子时的默认算子。
_DIMENSION_DEFAULT_OP: Dict[str, str] = {
    "visit_no": "eq",
    "source_type": "eq",
    "doc_id": "eq",
    "patient_ref": "eq",
    "time_from": "gte",
    "time_to": "lte",
    "exclude_department": "ne",
}

#: 维度在 records 表里的列名（谓词统一带 ``records.`` 前缀，避免与 FTS 表同名字段混淆）。
_DIMENSION_COLUMN: Dict[str, str] = {
    "visit_no": "records.visit_no",
    "source_type": "records.source_type",
    "doc_id": "records.doc_id",
    "patient_ref": "records.patient_ref",
    "time_from": "records.time_value",
    "time_to": "records.time_value",
    "exclude_department": "records.department",
}


class UnknownFilterDimension(ValueError):
    """过滤维度／算子不认识：必须报错中止，不得当成「不过滤」。

    ``dimension`` 是出错的维度名；``supported`` 是本版支持的维度清单，
    异常消息点名维度名，便于上层把「谁写错了」直接回给调用方。
    """

    def __init__(self, dimension: str, supported: Sequence[str] = SUPPORTED_DIMENSIONS):
        self.dimension = dimension
        self.supported = tuple(supported)
        super().__init__(
            f"未知的过滤维度或算子 {dimension!r}；支持的维度：{'、'.join(self.supported)}。"
            "（本产品 fail-closed：不认识就中止召回，不放开成全院检索）"
        )


def _normalize_filter(dimension: str, raw: Any) -> Tuple[str, Any]:
    """把过滤值归一成 ``(算子, 值)``；未知算子直接抛错（fail-closed）。"""
    default_op = _DIMENSION_DEFAULT_OP.get(dimension)
    if default_op is None:
        raise UnknownFilterDimension(dimension)

    if isinstance(raw, dict):
        op = str(raw.get("op", default_op)).lower()
        if "value" in raw:
            value = raw["value"]
        else:
            value = {k: v for k, v in raw.items() if k != "op"}
    else:
        op = default_op
        value = raw

    if op not in _OPERATOR_SQL:
        # 消息点名「维度.算子」，让调用方能定位写错的是哪一层。
        raise UnknownFilterDimension(f"{dimension}.{op}")

    if op in ("in", "not_in"):
        if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set, frozenset)):
            raise UnknownFilterDimension(f"{dimension}.{op}")
        values = [str(v) for v in value]
        if not values:
            raise UnknownFilterDimension(f"{dimension}.{op}")
        return op, values

    if isinstance(value, (list, tuple, set, frozenset)):
        # 单值维度收到集合：拒绝而不是取第一个，避免「我以为只查一个」的错觉。
        raise UnknownFilterDimension(f"{dimension}.{op}")
    return op, str(value)


def _columns_and_params(dimension: str, op: str, value: Any) -> Tuple[str, List[str]]:
    column = _DIMENSION_COLUMN[dimension]
    base_sql = _OPERATOR_SQL[op]
    if op in ("in", "not_in"):
        placeholders = ", ".join("?" for _ in value)
        return f"{column} {base_sql.format(placeholders)}", list(value)
    if op == "contains":
        return f"{column} {base_sql}", [f"%{value}%"]
    return f"{column} {base_sql}", [str(value)]


def compile_predicate(
    filters: Dict[str, Any], *, audit_sink: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """把结构化条件编译成可拼到 WHERE 后的 SQLite 谓词。

    返回 ``{"sql": " AND ...", "params": [...]}``；无过滤时返回
    ``{"sql": "", "params": []}``。

    ``audit_sink`` 是可选的审计事件列表：请求被拒（未知维度/算子）时追加一条
    ``{"event": "filter_denied", "dimension": ..., "reason": ...}`` 后原样抛错，
    便于越权集合请求「既被拒、又留痕」。不传则不影响主流程。
    """
    clauses: List[str] = []
    params: List[str] = []
    try:
        for dimension, raw in (filters or {}).items():
            op, value = _normalize_filter(dimension, raw)
            sql_part, part_params = _columns_and_params(dimension, op, value)
            clauses.append(sql_part)
            params.extend(part_params)
    except UnknownFilterDimension as exc:
        if audit_sink is not None:
            audit_sink.append(
                {
                    "event": "filter_denied",
                    "dimension": exc.dimension,
                    "reason": "unknown_dimension_or_operator",
                }
            )
        raise
    return {"sql": (" AND " + " AND ".join(clauses)) if clauses else "", "params": params}


def _record_value(record: NormalizedRecord, dimension: str) -> str:
    if dimension == "visit_no":
        return record.visit_no
    if dimension == "source_type":
        return record.source_type or record.source
    if dimension == "doc_id":
        return record.doc_id
    if dimension == "patient_ref":
        return record.patient_ref
    if dimension in ("time_from", "time_to"):
        return record.time.value if record.time is not None else ""
    if dimension == "exclude_department":
        fields = record.fields or {}
        return str(fields.get("department") or fields.get("dept") or "")
    raise UnknownFilterDimension(dimension)  # pragma: no cover - 上游已校验


def _in_memory_op(op: str, actual: str, value: Any) -> bool:
    if op == "eq":
        return actual == value
    if op == "ne":
        return actual != value
    if op == "in":
        return actual in value
    if op == "not_in":
        return actual not in value
    if op == "gt":
        return actual > value
    if op == "gte":
        return actual >= value
    if op == "lt":
        return actual < value
    if op == "lte":
        return actual <= value
    if op == "contains":
        return str(value).strip("%") in actual
    raise UnknownFilterDimension(op)  # pragma: no cover - 上游已校验


def matches(record: NormalizedRecord, filters: Dict[str, Any]) -> bool:
    """内存判定：与 :func:`compile_predicate` 同一套语义，供对照测试与单元测试。"""
    for dimension, raw in (filters or {}).items():
        op, value = _normalize_filter(dimension, raw)
        if not _in_memory_op(op, _record_value(record, dimension), value):
            return False
    return True


def reference_fail_open(filters: Dict[str, Any]) -> bool:
    """模拟参考实现的失败开放：未知维度/算子一律返回 True（等价于「不过滤」）。

    仅供对照测试证明差异：同一个未知维度，参考版返回 True（命中全量），
    本版 :func:`compile_predicate` 抛 :class:`UnknownFilterDimension`。
    """
    try:
        for dimension, raw in (filters or {}).items():
            _normalize_filter(dimension, raw)
    except UnknownFilterDimension:
        return True  # 参考实现：不认识就当没这个条件，全量放行
    return False  # 全部认识：参考实现会真的过滤（本函数只表达「是否退化为不过滤」）
