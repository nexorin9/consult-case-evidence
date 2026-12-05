"""多路召回融合：RRF 与 alpha 加权。

RRF 按名次打分而与原始分值量纲无关；alpha 融合先在各路内部按分值归一，
再按权重相加，缺一路时把权重分给剩余路，因此不会产生「零分项」。
"""

from __future__ import annotations

import copy
from typing import Dict, List, Optional, Sequence

from ..types import RetrievalHit

#: RRF 名次惩罚常数
RRF_PENALTY = 60
#: 每路候选放大倍数（先多取候选，再统一排序截断）
CANDIDATE_MULTIPLIER = 10
#: alpha 默认值：词法侧（结构化 + 词法各半）对语义侧的配比
ALPHA_DEFAULT = 0.6


def rrf_fuse(
    ranked_lists: Sequence[Sequence[RetrievalHit]], penalty: int = RRF_PENALTY
) -> List[RetrievalHit]:
    """Reciprocal Rank Fusion：``score = sum(1 / (rank + penalty))``，rank 从 1 起。

    同一 doc_id 在多路出现时分值相加，保留首次出现的命中条目作为载体；
    ``scores["rrf"]`` 写入融合分，最终按分数降序、doc_id 升序稳定排序。
    """
    buckets: Dict[str, List[Any]] = {}
    for ranked in ranked_lists:
        for rank, hit in enumerate(ranked, start=1):
            contribution = 1.0 / (rank + float(penalty))
            if hit.doc_id in buckets:
                buckets[hit.doc_id][1] += contribution
            else:
                buckets[hit.doc_id] = [hit, contribution]

    fused: List[RetrievalHit] = []
    for _, (hit, total) in buckets.items():
        new_hit = copy.copy(hit)
        new_hit.scores = dict(hit.scores)
        new_hit.scores["rrf"] = total
        new_hit.score = total
        fused.append(new_hit)
    fused.sort(key=lambda item: (-item.score, item.doc_id))
    for rank, hit in enumerate(fused, start=1):
        hit.rank = rank
    return fused


def alpha_fuse(
    structured: Sequence[RetrievalHit],
    lexical: Sequence[RetrievalHit],
    vector: Sequence[RetrievalHit],
    alpha: float = ALPHA_DEFAULT,
    *,
    k: int = 5,
    weights: Optional[Dict[str, float]] = None,
) -> List[RetrievalHit]:
    """三路加权融合。

    权重默认 ``structured=alpha/2, lexical=alpha/2, vector=1-alpha``；
    ``alpha`` 决定词法侧与语义侧的配比。缺一路时只对**存在且带正分**的几路归一，
    因此不会给缺失路补零分、也不会产出总分零的条目。
    """
    route_weights: Dict[str, float] = dict(
        weights
        if weights is not None
        else {
            "structured": float(alpha) / 2.0,
            "lexical": float(alpha) / 2.0,
            "vector": 1.0 - float(alpha),
        }
    )
    routes = (
        ("structured", list(structured)),
        ("lexical", list(lexical)),
        ("vector", list(vector)),
    )
    candidate_limit = max(0, int(CANDIDATE_MULTIPLIER * k))

    normalized: Dict[str, List[RetrievalHit]] = {}
    active_weights: Dict[str, float] = {}
    for name, hits in routes:
        candidates = sorted(hits, key=lambda h: (-h.score, h.doc_id))[:candidate_limit]
        positive = [hit for hit in candidates if hit.score > 0]
        total = sum(hit.score for hit in positive)
        if not positive or total <= 0:
            continue
        normalized[name] = [
            _with_route_score(hit, name, hit.score / total) for hit in positive
        ]
        active_weights[name] = route_weights.get(name, 0.0)

    weight_sum = sum(active_weights.values())
    if weight_sum <= 0:
        return []

    buckets: Dict[str, List[Any]] = {}
    for name, hits in normalized.items():
        share = active_weights[name] / weight_sum
        for hit in hits:
            contribution = share * float(hit.scores[f"alpha_{name}"])
            if hit.doc_id in buckets:
                buckets[hit.doc_id][1] += contribution
                buckets[hit.doc_id][0].scores[f"alpha_{name}"] = contribution
            else:
                new_hit = copy.copy(hit)
                new_hit.scores = dict(hit.scores)
                new_hit.scores[f"alpha_{name}"] = contribution
                buckets[hit.doc_id] = [new_hit, contribution]

    fused: List[RetrievalHit] = []
    for _, (hit, total) in buckets.items():
        if total <= 0:
            continue
        new_hit = copy.copy(hit)
        new_hit.scores = dict(hit.scores)
        new_hit.score = total
        fused.append(new_hit)
    fused.sort(key=lambda item: (-item.score, item.doc_id))
    for rank, hit in enumerate(fused, start=1):
        hit.rank = rank
    return fused


def _with_route_score(hit: RetrievalHit, route: str, value: float) -> RetrievalHit:
    new_hit = copy.copy(hit)
    new_hit.scores = dict(hit.scores)
    new_hit.scores[f"alpha_{route}"] = value
    return new_hit
