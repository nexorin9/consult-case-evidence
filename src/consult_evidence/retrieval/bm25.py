"""词法召回薄封装：把 IndexStore 的 FTS5 检索收成一个统一入口。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..index.store import IndexStore
from ..types import RetrievalHit


def search_bm25(
    store: IndexStore,
    query: str,
    *,
    filters: Optional[Dict[str, Any]] = None,
    top_k: int = 5,
) -> List[RetrievalHit]:
    """纯词法一路召回。

    空查询直接返回空集；中文短查询由 store 内置的二元组切词命中；生僻字切词后
    可能得不到任何 token，同样返回空集而不是抛异常（绝不因一个字符炸掉整轮检索）。
    """
    if not query or not query.strip():
        return []
    return store.search(query, filters=filters, top_k=top_k)
