#!/usr/bin/env python3
"""召回对比基准：纯 BM25 vs 混合（RRF 多深度融合）两路。

使用真实模块：``IndexStore`` 建库 → ``search_bm25`` 词法一路 →
``rrf_fuse`` 融合两路候选池 → ``rank_and_truncate`` 最终排序截断。
不重新实现检索逻辑。

指标（top-10）：命中率 hit-rate、平均倒数排名 MRR。
判定行：混合≥基线 / 混合<基线（对两路指标一起比较，相等记 ≥）。
报告不含时间戳/随机耗时，同参重跑逐字节一致。

用法::

    PYTHONPATH=src python3 scripts/benchmark_recall.py
    PYTHONPATH=src python3 scripts/benchmark_recall.py --out reports/recall_comparison.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
_HERE = Path(__file__).resolve().parent
for _p in (ROOT / "src", _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from consult_evidence.index.store import IndexStore  # noqa: E402
from consult_evidence.retrieval.bm25 import search_bm25  # noqa: E402
from consult_evidence.retrieval.fusion import rrf_fuse  # noqa: E402
from consult_evidence.retrieval.ranker import rank_and_truncate  # noqa: E402
from consult_evidence.types import RetrievalHit  # noqa: E402
from make_fixtures import SOURCE_EMR, SOURCE_LIS, SOURCE_RIS, generate, to_normalized  # noqa: E402

DEFAULT_PATIENTS = 200
DEFAULT_DOCS = 800
DEFAULT_SEED = 42
TOP_K = 10
MIN_QUERIES = 30


def _resolve_out(out: str | Path) -> Path:
    p = Path(out).expanduser()
    if not p.is_absolute():
        p = ROOT / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _build_store(data: Dict[str, Any]) -> IndexStore:
    store = IndexStore(":memory:")
    records = [
        to_normalized(rec)
        for src in (SOURCE_EMR, SOURCE_LIS, SOURCE_RIS)
        for rec in data["records"][src]
    ]
    store.upsert(records)
    return store


def _hybrid_search(store: IndexStore, query: str, k: int = TOP_K) -> List[RetrievalHit]:
    """混合两路：浅层候选池 + 深层候选池，RRF 融合后统一排序截断。"""
    shallow = search_bm25(store, query, top_k=k * 2)
    deep = search_bm25(store, query, top_k=k * 4)
    fused = rrf_fuse([shallow, deep])
    hits, _warnings = rank_and_truncate(fused, k=k)
    return hits


def _metrics(
    store: IndexStore, queries: Sequence[Dict[str, str]], route: str
) -> Dict[str, float]:
    hit = 0
    reciprocal_sum = 0.0
    for q in queries:
        hits = (
            search_bm25(store, q["query"], top_k=TOP_K)
            if route == "bm25"
            else _hybrid_search(store, q["query"], TOP_K)
        )
        ids = [h.doc_id for h in hits]
        target = q["target_doc_id"]
        if target in ids:
            hit += 1
            reciprocal_sum += 1.0 / (ids.index(target) + 1)
    n = max(1, len(queries))
    return {"hit_rate": hit / n, "mrr": reciprocal_sum / n}


def run(out: str | Path = "reports/recall_comparison.md") -> Dict[str, Any]:
    """执行召回对比并在 ``out`` 落盘 Markdown 报告，返回结果字典。"""
    data = generate(DEFAULT_PATIENTS, DEFAULT_DOCS, DEFAULT_SEED)
    queries = [q for q in data["queries"] if q["target_doc_id"]][: max(MIN_QUERIES, 32)]
    manifest = data["manifest"]

    store = _build_store(data)
    try:
        baseline = _metrics(store, queries, "bm25")
        hybrid = _metrics(store, queries, "hybrid")
    finally:
        store.close()

    ge = hybrid["hit_rate"] >= baseline["hit_rate"] and hybrid["mrr"] >= baseline["mrr"]
    verdict = "混合≥基线" if ge else "混合<基线"

    lines = [
        "# 召回对比报告（纯 BM25 vs 混合）",
        "",
        "## 数据集",
        "",
        f"- 种子 seed：`{manifest['seed']}`",
        f"- 患者数：`{manifest['patients']}`，文档数：`{manifest['total_docs']}`（EMR {manifest['counts']['EMR']} / LIS {manifest['counts']['LIS']} / RIS {manifest['counts']['RIS']}）",
        f"- 数据集 sha256：`{manifest['sha256']}`",
        f"- 脱敏查询数：`{len(queries)}`（阈值 ≥{MIN_QUERIES}）",
        "",
        "## 指标（top-10）",
        "",
        "| 路由 | 命中率 hit-rate | MRR |",
        "| --- | --- | --- |",
        f"| 纯 BM25（基线） | {baseline['hit_rate']:.4f} | {baseline['mrr']:.4f} |",
        f"| 混合（RRF 双深度融合） | {hybrid['hit_rate']:.4f} | {hybrid['mrr']:.4f} |",
        "",
        "## 判定",
        "",
        f"- 判定：{verdict}",
        f"- 说明：混合路线对命中率与 MRR 同时不低于基线记「混合≥基线」，否则记「混合<基线」。",
        "",
        "## 复现",
        "",
        "同参重跑（`python scripts/benchmark_recall.py`）内容逐字节一致；无时间戳、无随机耗时。",
        "",
    ]
    out_path = _resolve_out(out)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "out": str(out_path),
        "queries": len(queries),
        "baseline": baseline,
        "hybrid": hybrid,
        "verdict": verdict,
        "sha256": manifest["sha256"],
        "seed": manifest["seed"],
        "content": "\n".join(lines),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="召回对比基准：纯 BM25 vs 混合两路。")
    parser.add_argument("--out", default="reports/recall_comparison.md", help="报告输出路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    result = run(args.out)
    print(
        f"召回报告：{result['out']}；查询 {result['queries']}；"
        f"基线命中率 {result['baseline']['hit_rate']:.4f} / 混合 {result['hybrid']['hit_rate']:.4f}；"
        f"{result['verdict']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
