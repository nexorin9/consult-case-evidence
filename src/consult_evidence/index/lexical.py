"""本地倒排索引与 BM25 打分（中文按二元组切词）。

为什么要自己写而不是上向量库：本轮判定内核要的是**可复现、可解释**的召回——
同一份语料、同一组参数，命中顺序必须每次一致，出了错能回头查是哪一段文本命中了哪个词。
向量召回留到后续任务与本索引做 RRF 融合（spec.md 的混合召回）。
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

#: 中文连续字串
_CJK_RUN = re.compile(r"[一-鿿]+")
#: 英文与数字词
_WORD = re.compile(r"[a-z0-9]+")

BM25_K1 = 1.5
BM25_B = 0.75


def tokenize(text: str) -> List[str]:
    """切词：中文二元组 + 英文数字词。

    中文按二元组切是中文全文检索的常规做法（「会诊制度」→ 会诊 / 诊制 / 制度），
    命中项可以逐条打印出来核对，不存在向量空间里「说不清为什么命中」的问题。
    """
    lowered = text.lower()
    tokens: List[str] = []
    for run in _CJK_RUN.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
            continue
        for i in range(len(run) - 1):
            tokens.append(run[i : i + 2])
    tokens.extend(_WORD.findall(lowered))
    return tokens


@dataclass
class BM25Index:
    """倒排索引 + BM25 打分器。"""

    postings: Dict[str, List[Tuple[int, int]]]
    doc_lengths: List[int]
    avgdl: float
    total_docs: int

    @classmethod
    def build(cls, token_lists: Sequence[Sequence[str]]) -> "BM25Index":
        postings: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
        doc_lengths: List[int] = []
        for doc_idx, tokens in enumerate(token_lists):
            doc_lengths.append(len(tokens))
            freqs: Dict[str, int] = defaultdict(int)
            for tok in tokens:
                freqs[tok] += 1
            for term, tf in freqs.items():
                postings[term].append((doc_idx, tf))
        avgdl = (sum(doc_lengths) / len(doc_lengths)) if doc_lengths else 0.0
        return cls(
            postings={k: v for k, v in postings.items()},
            doc_lengths=doc_lengths,
            avgdl=avgdl,
            total_docs=len(doc_lengths),
        )

    def idf(self, term: str) -> float:
        df = len(self.postings.get(term, ()))
        if df == 0:
            return 0.0
        return math.log(1.0 + (self.total_docs - df + 0.5) / (df + 0.5))

    def score(self, doc_idx: int, query_tokens: Sequence[str]) -> Tuple[float, List[str]]:
        """给一篇文档打分，同时回传命中的词（证据要能说清「凭哪几个词命中」）。"""
        length = self.doc_lengths[doc_idx]
        norm = BM25_K1 * (1 - BM25_B + BM25_B * (length / self.avgdl if self.avgdl else 1.0))
        total = 0.0
        matched: List[str] = []
        for term in query_tokens:
            for idx, tf in self.postings.get(term, ()):
                if idx != doc_idx:
                    continue
                total += self.idf(term) * (tf * (BM25_K1 + 1)) / (tf + norm)
                matched.append(term)
                break
        return total, sorted(set(matched))

    def rank(self, query_tokens: Sequence[str], *, limit: int = 0) -> List[Tuple[int, float, List[str]]]:
        """对全库打分排序，返回 ``(doc_idx, score, 命中词)``。"""
        candidates: Dict[int, float] = defaultdict(float)
        matched: Dict[int, set] = defaultdict(set)
        for term in set(query_tokens):
            for idx, tf in self.postings.get(term, ()):
                length = self.doc_lengths[idx]
                norm = BM25_K1 * (1 - BM25_B + BM25_B * (length / self.avgdl if self.avgdl else 1.0))
                candidates[idx] += self.idf(term) * (tf * (BM25_K1 + 1)) / (tf + norm)
                matched[idx].add(term)
        ranked = [(idx, score, sorted(matched[idx])) for idx, score in candidates.items() if score > 0]
        ranked.sort(key=lambda item: (-item[1], item[0]))
        if limit:
            return ranked[:limit]
        return ranked
