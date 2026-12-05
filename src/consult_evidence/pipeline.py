"""主干竖切：制度要件 → 依据判定 → 可打开的证据线产物。

一条命令跑完的事：

1. 装载 ``domain/corpus/`` 的官方全文（文件投递形态，带文号与来源 URL）；
2. 切成带字符 offset 的条款段；
3. 按结构化条件过滤（维度不认识就报错中止）；
4. BM25 召回 top-k；
5. 逐条做**要件判定**（确定性规则，见 ``rules/topics.py``）；
6. 落 ``out/evidence_line.json`` 与 ``out/evidence_line.md``——两份产物都带
   文号、条款原文、字符偏移与 sha256 指纹，可回查、可核对。

本轮这条主路径作用在**制度依据层**：患者记录层（EMR / LIS / RIS）按 spec.md 的
出站协议在后续任务接入，此处不假装已经接通院内接口。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .evidence.quote import quote_hash, verify_quote
from .evidence.verdict import VERDICT_BASIS, VERDICT_NOT_RELEVANT, Verdict, judge
from .ingest.corpus import Corpus, CorpusDocument, load_corpus
from .ingest.parsing import ParsedDocument, parse_document
from .retrieval.filters import bind_clauses
from .retrieval.recall import Hit, Retriever
from .rules.topics import Topic, get_topic

DEFAULT_TOP_K = 5
DEFAULT_OUT_DIR = "out"

#: 要件的官方出处已知，出处文件里的同主题条款优先作为依据候选；
#: 其他文件里的同主题条款仍会进候选，但排在后面（标注为「全库检索」）。
SOURCE_DOC_BOOST = 1.5
#: 候选池倍数：先多召回一些，再按加权分排序截断
CANDIDATE_POOL = 5


@dataclass
class EvidenceHit:
    """一条召回命中的判定结果。"""

    rank: int
    score: float
    matched_terms: List[str]
    doc: CorpusDocument
    clause_text: str
    locator: str
    start: int
    end: int
    quote_hash: str
    verdict: Verdict
    quote_ok: bool
    quote_reason: str
    stage: str = "全库检索"

    def to_dict(self) -> Dict[str, object]:
        return {
            "rank": self.rank,
            "score": round(self.score, 4),
            "stage": self.stage,
            "matched_terms": self.matched_terms,
            "verdict": self.verdict.verdict,
            "verdict_label": self.verdict.label,
            "reason": self.verdict.reason,
            "matched_elements": self.verdict.matched,
            "missing_elements": list(self.verdict.missing),
            "excluded_by": self.verdict.excluded_by,
            "source": {
                "doc_id": self.doc.doc_id,
                "doc_no": self.doc.doc_no,
                "title": self.doc.title,
                "issuer": self.doc.issuer,
                "category": self.doc.category,
                "source_url": self.doc.source_url,
                "fetched_at": self.doc.fetched_at,
                "corpus_path": self.doc.rel_path,
            },
            "locator": self.locator,
            "clause_text": self.clause_text,
            "offset": {"start": self.start, "end": self.end},
            "quote_hash": self.quote_hash,
            "quote_check": {"ok": self.quote_ok, "reason": self.quote_reason},
        }


def build_query(topic: Topic, query: Optional[str] = None) -> str:
    """检索词：没指定就用要件自带的候选词。"""
    if query and query.strip():
        return query.strip()
    return " ".join(topic.query_terms)


def retrieve_for_topic(
    retriever: Retriever,
    topic: Topic,
    query: str,
    *,
    filters: Optional[Dict[str, str]] = None,
    top_k: int = DEFAULT_TOP_K,
) -> List[Hit]:
    """按要件召回候选条款：出处文件优先，其余文件补充。

    要件的官方出处是已知的（``topic.source_doc_id``），所以先给出处文件里的条款
    加权，再统一排序截断——这样「谁家的文件说了算」在召回阶段就有体现，
    而不是等判定阶段再解释。出处文件之外的同主题条款不会被丢掉，
    命中后在产物里标注为「全库检索」。
    """
    pool = retriever.search(
        query, filters=filters or {}, top_k=max(top_k * CANDIDATE_POOL, 20)
    )
    weighted = [
        (hit.score * (SOURCE_DOC_BOOST if hit.ref.doc_id == topic.source_doc_id else 1.0), hit)
        for hit in pool
    ]
    weighted.sort(key=lambda item: (-item[0], item[1].ref.doc_id, item[1].ref.clause.index))
    return [hit for _, hit in weighted[:top_k]]


def hit_stage(topic: Topic, hit: Hit) -> str:
    """命中来源阶段：要件出处文件 / 全库检索。"""
    return "要件出处文件" if hit.ref.doc_id == topic.source_doc_id else "全库检索"


def run_evidence_line(
    topic_id: str,
    *,
    query: Optional[str] = None,
    filters: Optional[Dict[str, str]] = None,
    top_k: int = DEFAULT_TOP_K,
    corpus: Optional[Corpus] = None,
    domain_root: Optional[Path] = None,
) -> Dict[str, object]:
    """跑一次依据判定，返回可落盘的结构。"""
    topic = get_topic(topic_id)
    if corpus is None:
        if domain_root is None:
            raise ValueError("需要 domain_root 或已装载的 corpus")
        corpus = load_corpus(domain_root)

    parsed: List[ParsedDocument] = [parse_document(doc) for doc in corpus.documents]
    refs = bind_clauses(corpus.documents, parsed)
    retriever = Retriever(refs)

    effective_query = build_query(topic, query)
    hits = retrieve_for_topic(
        retriever, topic, effective_query, filters=filters, top_k=top_k
    )

    evidence_hits: List[EvidenceHit] = []
    for rank, hit in enumerate(hits, start=1):
        evidence_hits.append(_to_evidence_hit(rank, hit, topic))

    basis = [h for h in evidence_hits if h.verdict.verdict == VERDICT_BASIS]
    adjacent = [h for h in evidence_hits if h.verdict.verdict not in (VERDICT_BASIS, VERDICT_NOT_RELEVANT)]
    not_relevant = [h for h in evidence_hits if h.verdict.verdict == VERDICT_NOT_RELEVANT]

    coverage = []
    for element in topic.elements:
        covering = [h for h in basis if element.key in h.verdict.matched]
        coverage.append(
            {
                "element": element.label,
                "key": element.key,
                "covered": bool(covering),
                "covered_by": [
                    {"doc_no": h.doc.doc_no, "locator": h.locator, "quote_hash": h.quote_hash}
                    for h in covering
                ],
            }
        )

    payload: Dict[str, object] = {
        "generated_by": "consult-evidence（会诊病例证据检索系统）",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "topic": {
            "id": topic.id,
            "name": topic.name,
            "citation": topic.citation,
            "source_quote": topic.source_quote,
            "note": topic.note,
        },
        "query": effective_query,
        "filters": filters or {},
        "top_k": top_k,
        "corpus": {
            "root": str(corpus.root),
            "documents": len(corpus.documents),
            "clauses": len(refs),
            "skipped": [
                {"path": s.rel_path, "reason": s.reason} for s in corpus.skipped
            ],
        },
        "verdict_summary": {
            "basis": len(basis),
            "adjacent": len(adjacent),
            "not_relevant": len(not_relevant),
            "covered_elements": sum(1 for c in coverage if c["covered"]),
            "total_elements": len(coverage),
        },
        "coverage": coverage,
        "hits": [h.to_dict() for h in evidence_hits],
    }
    payload["_hits"] = evidence_hits  # 内部对象，落盘前去掉
    return payload


def _to_evidence_hit(rank: int, hit: Hit, topic: Topic) -> EvidenceHit:
    clause = hit.ref.clause
    doc = hit.ref.doc
    digest = quote_hash(clause.text)
    check = verify_quote(doc.text, clause.start, clause.end, digest, expected_text=clause.text)
    return EvidenceHit(
        rank=rank,
        score=hit.score,
        matched_terms=list(hit.matched_terms),
        doc=doc,
        clause_text=clause.text,
        locator=clause.locator,
        start=clause.start,
        end=clause.end,
        quote_hash=digest,
        verdict=judge(topic, clause.text),
        quote_ok=check.ok,
        quote_reason=check.reason,
        stage=hit_stage(topic, hit),
    )


def render_markdown(payload: Dict[str, object]) -> str:
    """把判定结果渲染成人能读的证据线报告。"""
    topic = payload["topic"]
    summary = payload["verdict_summary"]
    hits = payload["hits"]
    corpus = payload["corpus"]

    lines: List[str] = []
    lines.append(f"# 制度依据判定 · {topic['name']}")
    lines.append("")
    lines.append(f"- 生成时间：{payload['generated_at']}")
    lines.append(f"- 制度要件：`{topic['id']}`（{topic['name']}）")
    lines.append(f"- 要件出处：{topic['citation']}")
    lines.append(f"- 检索词：{payload['query']}")
    lines.append(
        f"- 语料：{corpus['root']} · {corpus['documents']} 份官方文件 · {corpus['clauses']} 条条款段"
    )
    filters = payload["filters"]
    if filters:
        lines.append("- 结构化过滤：" + "、".join(f"{k}={v}" for k, v in filters.items()))
    lines.append("")

    lines.append("## 判定结论")
    lines.append("")
    lines.append(
        f"构成依据 {summary['basis']} 条；同主题但非依据 {summary['adjacent']} 条；"
        f"不相关 {summary['not_relevant']} 条。"
    )
    lines.append(
        f"要件要素覆盖 {summary['covered_elements']}/{summary['total_elements']}。"
    )
    lines.append("")

    lines.append("## 依据")
    lines.append("")
    basis = [h for h in hits if h["verdict"] == "basis"]
    if not basis:
        lines.append("本轮语料里没有找到构成依据的条款（见「未覆盖要素」与「语料来源」）。")
        lines.append("")
    for hit in basis:
        source = hit["source"]
        lines.append(f"### {hit['rank']}. {source['doc_no']} · {hit['locator']}")
        lines.append("")
        lines.append(f"- 原文：{hit['clause_text']}")
        lines.append(
            f"- 出处：`{source['corpus_path']}` [{hit['offset']['start']}, {hit['offset']['end']})"
        )
        lines.append(f"- 命中来源：{hit['stage']}")
        lines.append(f"- 指纹：`sha256:{hit['quote_hash']}`")
        lines.append(f"- 回查：{hit['quote_check']['reason']}")
        lines.append(
            "- 命中要素：" + "；".join(f"{k}={v}" for k, v in hit["matched_elements"].items())
        )
        lines.append(f"- 判定理由：{hit['reason']}")
        lines.append("")

    lines.append("## 边界条款（同主题但不能当依据）")
    lines.append("")
    adjacent = [h for h in hits if h["verdict"] == "adjacent"]
    if not adjacent:
        lines.append("无。")
        lines.append("")
    else:
        lines.append("| 文号 | 条款 | 判定理由 |")
        lines.append("|---|---|---|")
        for hit in adjacent:
            text = hit["clause_text"].replace("|", "｜")
            lines.append(f"| {hit['source']['doc_no']} | {text} | {hit['reason']} |")
        lines.append("")

    lines.append("## 要件覆盖")
    lines.append("")
    lines.append("| 要素 | 是否覆盖 | 覆盖依据 |")
    lines.append("|---|---|---|")
    for cov in payload["coverage"]:
        covered_by = "、".join(
            f"{item['doc_no']} {item['locator']}" for item in cov["covered_by"]
        )
        lines.append(f"| {cov['element']} | {'是' if cov['covered'] else '否'} | {covered_by or '—'} |")
    lines.append("")

    lines.append("## 语料来源")
    lines.append("")
    seen = set()
    for hit in hits:
        if hit["verdict"] == "not_relevant":
            continue
        source = hit["source"]
        if source["doc_id"] in seen:
            continue
        seen.add(source["doc_id"])
        lines.append(
            f"- `{source['corpus_path']}` · {source['doc_no']} · {source['issuer']}"
            f"（抓取于 {source['fetched_at']}）"
        )
        if source["source_url"]:
            lines.append(f"  - 来源 URL：{source['source_url']}")
    skipped = corpus.get("skipped") or []
    if skipped:
        lines.append("")
        lines.append("已跳过（不作为依据）：")
        for item in skipped:
            lines.append(f"- `{item['path']}`：{item['reason']}")
    lines.append("")
    return "\n".join(lines)


def write_outputs(payload: Dict[str, object], out_dir: Path) -> Tuple[Path, Path]:
    """落两份产物：JSON（机器核对）+ Markdown（人读）。返回两个路径。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    clean = {k: v for k, v in payload.items() if not k.startswith("_")}
    json_path = out_dir / "evidence_line.json"
    md_path = out_dir / "evidence_line.md"
    json_path.write_text(
        json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(render_markdown(clean), encoding="utf-8")
    return json_path, md_path


def summarize(payload: Dict[str, object]) -> List[str]:
    """命令行回显用的关键行。"""
    topic = payload["topic"]
    summary = payload["verdict_summary"]
    hits = payload["hits"]
    lines = [
        f"制度要件：{topic['name']}（{topic['id']}）",
        f"要件出处：{topic['citation']}",
        f"检索词：{payload['query']}",
        f"判定：构成依据 {summary['basis']} 条 / 同主题但非依据 {summary['adjacent']} 条 / 不相关 {summary['not_relevant']} 条",
        f"要素覆盖：{summary['covered_elements']}/{summary['total_elements']}",
    ]
    for hit in hits:
        if hit["verdict"] != "basis":
            continue
        lines.append(
            f"依据 {hit['rank']}. {hit['source']['doc_no']} · {hit['locator']}"
            f"｜sha256:{hit['quote_hash'][:16]}…｜回查{'通过' if hit['quote_check']['ok'] else '失败'}"
        )
        lines.append(f"    原文：{hit['clause_text']}")
    return lines
