"""结构化过滤：维度不认识就报错中止，不静默放开成全库检索。

这是本项目对参考实现的一处**反向修正**：参考代码里未知的过滤条件会退化成
「不过滤」（fail-open），一旦维度名写错，检索范围会悄悄放大到全院。
本模块一律 fail-closed：

- 维度名不认识 → 抛 ``UnknownFilterDimension``，并列出支持的维度；
- 维度认识但值匹配不到 → 正常返回空集（这是业务事实，不是错误）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

from ..ingest.corpus import CorpusDocument
from ..ingest.parsing import Clause, ParsedDocument

#: 支持的结构化过滤维度
SUPPORTED_DIMENSIONS: Tuple[str, ...] = (
    "doc_no",  # 文号，如 国卫医发〔2018〕8号
    "doc_id",  # 语料 id，如 core_systems_18
    "category",  # 语料分类，如 records / regulation
    "issuer",  # 发文机关
    "year",  # 年份
    "section",  # 章节标题（命中标题路径任一段）
)


class UnknownFilterDimension(ValueError):
    """过滤维度不认识：必须报错中止，不得当成「不过滤」。"""

    def __init__(self, dimension: str, supported: Sequence[str] = SUPPORTED_DIMENSIONS):
        self.dimension = dimension
        self.supported = tuple(supported)
        super().__init__(
            f"未知的过滤维度 {dimension!r}；支持的维度：{'、'.join(self.supported)}。"
            "（本产品 fail-closed：维度不认识就中止召回，不放开成全库检索）"
        )


@dataclass(frozen=True)
class ClauseRef:
    """条款段 + 所属文档的绑定。"""

    clause: Clause
    doc: CorpusDocument

    @property
    def doc_id(self) -> str:
        return self.doc.doc_id


def _split_values(raw: str) -> List[str]:
    return [part.strip() for part in raw.replace("，", ",").split(",") if part.strip()]


def _match(ref: ClauseRef, dimension: str, values: Sequence[str]) -> bool:
    doc = ref.doc
    if dimension == "doc_no":
        return any(doc.doc_no == v for v in values)
    if dimension == "doc_id":
        return any(doc.doc_id == v for v in values)
    if dimension == "category":
        return any(doc.category == v for v in values)
    if dimension == "issuer":
        return any(doc.issuer == v for v in values)
    if dimension == "year":
        return any(str(doc.year) == v for v in values)
    if dimension == "section":
        return any(any(v in head for head in ref.clause.heading_path) for v in values)
    raise UnknownFilterDimension(dimension)  # pragma: no cover - 上游已校验


def apply_filters(refs: Sequence[ClauseRef], filters: Dict[str, str]) -> List[ClauseRef]:
    """按结构化条件过滤条款段。

    ``filters`` 的键必须是 :data:`SUPPORTED_DIMENSIONS` 里的维度；
    同一个维度的多个值之间是「或」，不同维度之间是「且」。
    """
    for dimension in filters:
        if dimension not in SUPPORTED_DIMENSIONS:
            raise UnknownFilterDimension(dimension)

    if not filters:
        return list(refs)

    out: List[ClauseRef] = []
    for ref in refs:
        if all(_match(ref, dimension, _split_values(values)) for dimension, values in filters.items()):
            out.append(ref)
    return out


def bind_clauses(
    documents: Iterable[CorpusDocument], parsed: Iterable[ParsedDocument]
) -> List[ClauseRef]:
    """把解析结果与文档按 doc_id 绑定成可过滤的条款列表。"""
    by_id = {doc.doc_id: doc for doc in documents}
    refs: List[ClauseRef] = []
    for pdoc in parsed:
        doc = by_id.get(pdoc.doc_id)
        if doc is None:
            continue
        for clause in pdoc.clauses:
            refs.append(ClauseRef(clause=clause, doc=doc))
    return refs
