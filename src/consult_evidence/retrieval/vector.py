"""向量语义召回：OpenAI 兼容 /embeddings + 内存余弦相似度重排。

未配置端点时**显式降级**为纯词法召回并返回 VECTOR_DISABLED 告警，绝不静默地把
「只有词法结果」包装成「混合检索结果」；结果逐条等于输入 hits，便于上层审计。
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from ..types import RetrievalHit, Warning


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """余弦相似度；零向量或维度不一致返回 0.0，不抛异常。"""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    norm_l = math.sqrt(sum(float(a) * float(a) for a in left))
    norm_r = math.sqrt(sum(float(b) * float(b) for b in right))
    if not norm_l or not norm_r:
        return 0.0
    return dot / (norm_l * norm_r)


class VectorRecall:
    """一路向量召回器。

    ``endpoint`` 形如 ``{"base_url": ..., "api_key": ..., "model": ..., "timeout": ...}``。
    """

    def __init__(self, endpoint: Optional[Dict[str, Any]], *, client: Optional[httpx.Client] = None):
        endpoint = endpoint or {}
        self.base_url = str(endpoint.get("base_url") or "").rstrip("/")
        self.api_key = str(endpoint.get("api_key") or "")
        self.model = str(endpoint.get("model") or "")
        self.timeout = float(endpoint.get("timeout") or 10.0)
        self.enabled = bool(self.base_url and self.model)
        self._client = client
        self._owns_client = False
        if self.enabled and self._client is None:
            self._client = httpx.Client(timeout=self.timeout)
            self._owns_client = True

    def recall(
        self, query: str, hits: List[RetrievalHit]
    ) -> Tuple[List[RetrievalHit], List[Warning]]:
        """按查询与命中段落的语义相似度重排；返回 ``(结果, 告警)``。"""
        incoming = list(hits)
        if not incoming:
            return incoming, []
        if not self.enabled:
            return incoming, [
                Warning(
                    code="VECTOR_DISABLED",
                    message="向量一路未启用，本次为纯词法召回",
                )
            ]

        texts = [query] + [hit.section.text for hit in incoming]
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {"model": self.model, "input": texts}
        try:
            response = self._client.post(
                f"{self.base_url}/embeddings", json=payload, headers=headers
            )
            response.raise_for_status()
            data = response.json()["data"]
            vectors = [
                item["embedding"]
                for item in sorted(data, key=lambda item: int(item.get("index", 0)))
            ]
            if len(vectors) != len(texts):
                raise ValueError("embeddings 返回条数与请求不一致")
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            return incoming, [
                Warning(
                    code="VECTOR_ERROR",
                    message=f"向量一路调用失败（{type(exc).__name__}），本次回退为纯词法召回",
                )
            ]

        query_vector = vectors[0]
        scored: List[Tuple[RetrievalHit, float]] = []
        for hit, vector in zip(incoming, vectors[1:]):
            similarity = cosine_similarity(query_vector, vector)
            new_hit = copy.copy(hit)
            new_hit.scores = dict(hit.scores)
            new_hit.scores["vector"] = similarity
            new_hit.score = similarity
            scored.append((new_hit, similarity))
        scored.sort(key=lambda pair: (-pair[1], pair[0].doc_id))
        result: List[RetrievalHit] = []
        for rank, (hit, _) in enumerate(scored, start=1):
            hit.rank = rank
            result.append(hit)
        return result, []

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._owns_client = False
