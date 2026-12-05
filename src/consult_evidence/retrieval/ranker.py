"""最终排序与截断：融合分优先，同分按 doc_id 升序稳定；超限显式告警。"""

from __future__ import annotations

from typing import List, Tuple

from ..types import RetrievalHit, Warning

#: 默认最大结果数
DEFAULT_MAX_RESULTS = 50


def rank_and_truncate(
    hits: List[RetrievalHit], k: int = 5, max_results: int = DEFAULT_MAX_RESULTS
) -> Tuple[List[RetrievalHit], List[Warning]]:
    """按融合分降序排序，同分按 doc_id 升序；保留前 ``min(k, max_results)`` 条。

    被裁掉的条数写入 ``TRUNCATED`` 告警的 ``dropped_count``，不静默丢结果。
    """
    ordered = sorted(hits, key=lambda hit: (-float(hit.score), hit.doc_id))
    limit = max(0, min(int(k), int(max_results)))
    dropped = len(ordered) - limit
    warnings: List[Warning] = []
    if dropped > 0:
        warnings.append(
            Warning(
                code="TRUNCATED",
                message=f"结果超过上限，仅保留前 {limit} 条",
                dropped_count=dropped,
            )
        )
    result = ordered[:limit]
    for rank, hit in enumerate(result, start=1):
        hit.rank = rank
    return result, warnings
