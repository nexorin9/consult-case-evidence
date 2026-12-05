"""召回：结构化过滤 → BM25 全文打分 → top-k。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from ..index.lexical import BM25Index, tokenize
from .filters import ClauseRef, apply_filters


@dataclass(frozen=True)
class Hit:
    """一条召回命中的条款段。"""

    ref: ClauseRef
    score: float
    matched_terms: List[str]


class Retriever:
    """可复用的召回器：索引建一次，之后按过滤条件筛子集再打分。

    过滤在打分之前做，因此过滤维度不认识时**在任何召回之前**就报错中止，
    不会先召回再丢弃——避免「报错之前已经把全库读进内存」的假象。
    """

    def __init__(self, refs: Sequence[ClauseRef]):
        self.refs = list(refs)
        self.index = BM25Index.build([tokenize(ref.clause.text) for ref in self.refs])

    def search(
        self,
        query: str,
        *,
        filters: Optional[Dict[str, str]] = None,
        top_k: int = 5,
        allowed_doc_ids: Optional[Sequence[str]] = None,
    ) -> List[Hit]:
        """按查询词与结构化条件召回。"""
        refs = self.refs
        if allowed_doc_ids is not None:
            allowed = set(allowed_doc_ids)
            refs = [ref for ref in refs if ref.doc_id in allowed]
        refs = apply_filters(refs, filters or {})

        local_index = BM25Index.build([tokenize(ref.clause.text) for ref in refs]) if refs else None
        if local_index is None:
            return []

        ranked = local_index.rank(tokenize(query))
        hits: List[Hit] = []
        for doc_idx, score, terms in ranked[:top_k]:
            hits.append(Hit(ref=refs[doc_idx], score=score, matched_terms=terms))
        return hits

    def search_text(
        self,
        query: str,
        *,
        filters: Optional[Dict[str, str]] = None,
        top_k: int = 5,
    ) -> List[Hit]:
        """同 :meth:`search`，但不建全局索引（用于子集打分）。"""
        return self.search(query, filters=filters, top_k=top_k)
