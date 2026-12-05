"""金标准对拍：把人工标注的夹具逐例跑一遍，判定质量可证伪。

夹具的正文逐字取自 ``domain/`` 真实语料，标注由人工按官方条款判读；
本模块只负责**执行断言**，不生成用例——生成器产的样例只能压测，不能当真值。

用例四类：

- ``positive``：该条款构成某要件的依据（期望判定 ``basis``）；
- ``negative`` + ``adjacent`` / ``not_relevant``：该条款不构成依据（期望相应判定）；
- ``negative`` + ``reject``：该请求必须被拒绝（未知过滤维度 → fail-closed 报错）；
- ``negative`` + ``no_evidence``：该要件在本轮语料里判不出依据（期望 0 条依据）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .evidence.verdict import VERDICT_BASIS, judge
from .ingest.corpus import Corpus, load_corpus
from .ingest.parsing import parse_document
from .pipeline import retrieve_for_topic, run_evidence_line
from .retrieval.filters import UnknownFilterDimension, bind_clauses
from .retrieval.recall import Retriever
from .rules.topics import get_topic


@dataclass(frozen=True)
class GoldCase:
    """一条人工标注的金标准用例。"""

    case_id: str
    kind: str
    expect: str
    topic_id: str
    clause_text: str
    source_doc_id: str
    source_doc_no: str
    source_file: str
    source_locator: str
    start: Optional[int]
    end: Optional[int]
    note: str
    request: Optional[Dict[str, object]] = None

    @property
    def is_negative(self) -> bool:
        return self.kind == "negative"


@dataclass
class CaseResult:
    """一条用例的执行结果。"""

    case_id: str
    kind: str
    topic_id: str
    passed: bool
    detail: str


@dataclass
class GoldResult:
    """一次对拍的整体结果。"""

    results: List[CaseResult] = field(default_factory=list)
    total: int = 0
    negatives: int = 0

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.passed)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.passed)

    def render(self, *, verbose: bool = False) -> List[str]:
        lines = [
            f"金标准对拍：{self.passed}/{self.total} 通过（负样本 {self.negatives} 例，失败 {self.failed} 例）"
        ]
        if verbose:
            for result in self.results:
                mark = "通过" if result.passed else "失败"
                lines.append(
                    f"  [{mark}] {result.case_id} {result.kind}/{result.topic_id}：{result.detail}"
                )
        elif self.failed:
            for result in self.results:
                if not result.passed:
                    lines.append(f"  [失败] {result.case_id} {result.kind}/{result.topic_id}：{result.detail}")
        return lines


def load_gold_cases(path: Path) -> List[GoldCase]:
    """读金标准夹具（JSONL，每行一条）。"""
    cases: List[GoldCase] = []
    for lineno, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"金标准夹具第 {lineno} 行不是合法 JSON：{exc}") from exc
        cases.append(
            GoldCase(
                case_id=str(data["case_id"]),
                kind=str(data["kind"]),
                expect=str(data["expect"]),
                topic_id=str(data.get("topic_id", "")),
                clause_text=str(data.get("clause_text", "")),
                source_doc_id=str(data.get("source_doc_id", "")),
                source_doc_no=str(data.get("source_doc_no", "")),
                source_file=str(data.get("source_file", "")),
                source_locator=str(data.get("source_locator", "")),
                start=data.get("start"),
                end=data.get("end"),
                note=str(data.get("note", "")),
                request=data.get("request"),
            )
        )
    return cases


def _verify_provenance(case: GoldCase, corpus: Corpus) -> Optional[str]:
    """核对引文确实逐字来自所标注的来源文件。"""
    doc = corpus.by_id(case.source_doc_id)
    if doc is None:
        return f"语料里找不到文档 {case.source_doc_id}"
    if case.start is None or case.end is None:
        return None
    fragment = doc.text[case.start : case.end]
    if fragment.strip() != case.clause_text.strip():
        return f"偏移 [{case.start}, {case.end}) 回查到的原文与夹具正文不一致"
    return None


def evaluate_gold(
    gold_path: Path,
    *,
    domain_root: Path,
    corpus: Optional[Corpus] = None,
    top_k: int = 8,
) -> GoldResult:
    """逐例执行金标准断言。"""
    cases = load_gold_cases(gold_path)
    if corpus is None:
        corpus = load_corpus(domain_root)

    parsed = [parse_document(doc) for doc in corpus.documents]
    refs = bind_clauses(corpus.documents, parsed)
    retriever = Retriever(refs)

    result = GoldResult(total=len(cases), negatives=sum(1 for c in cases if c.is_negative))

    for case in cases:
        result.results.append(_evaluate_case(case, corpus, retriever, top_k))
    return result


def _evaluate_case(
    case: GoldCase, corpus: Corpus, retriever: Retriever, top_k: int
) -> CaseResult:
    def fail(detail: str) -> CaseResult:
        return CaseResult(case.case_id, case.kind, case.topic_id, False, detail)

    if case.expect == "reject":
        return _evaluate_reject_case(case, retriever)
    if case.expect == "no_evidence":
        return _evaluate_no_evidence_case(case, corpus)
    if not case.topic_id:
        return fail("用例缺少 topic_id")
    try:
        topic = get_topic(case.topic_id)
    except KeyError as exc:
        return fail(str(exc))

    provenance = _verify_provenance(case, corpus)
    if provenance:
        return fail(provenance)

    verdict = judge(topic, case.clause_text)
    if verdict.verdict != case.expect:
        return fail(
            f"判定 {verdict.verdict} ≠ 期望 {case.expect}（{verdict.reason}）"
        )

    hits = retrieve_for_topic(
        retriever, topic, " ".join(topic.query_terms), top_k=top_k
    )
    same = [h for h in hits if h.ref.clause.text.strip() == case.clause_text.strip()]
    if case.expect == VERDICT_BASIS:
        if not same:
            return fail("端到端召回里没有出现这条依据（top-k 未命中）")
        if any(hit for hit in same if judge(topic, hit.ref.clause.text).verdict == VERDICT_BASIS) is False:
            return fail("召回命中的这条没有判成依据")
    else:
        for hit in same:
            if judge(topic, hit.ref.clause.text).verdict == VERDICT_BASIS:
                return fail("这条在端到端召回里被判成了依据，与人工标注矛盾")
    return CaseResult(case.case_id, case.kind, case.topic_id, True, f"判定 {verdict.verdict}")


def _evaluate_reject_case(case: GoldCase, retriever: Retriever) -> CaseResult:
    """应拒绝：未知过滤维度必须报错中止，不得静默放开检索。"""
    request = case.request or {}
    filters = request.get("filters") or {}
    query = str(request.get("query") or "会诊")
    try:
        retriever.search(query, filters={str(k): str(v) for k, v in filters.items()}, top_k=5)
    except UnknownFilterDimension as exc:
        return CaseResult(case.case_id, case.kind, case.topic_id, True, f"按预期报错：{exc}")
    except Exception as exc:  # noqa: BLE001 - 报错类型不对也要算失败
        return CaseResult(
            case.case_id, case.kind, case.topic_id, False, f"报了错但类型不对：{type(exc).__name__}"
        )
    return CaseResult(case.case_id, case.kind, case.topic_id, False, "本该报错却返回了结果（fail-open）")


def _evaluate_no_evidence_case(case: GoldCase, corpus: Corpus) -> CaseResult:
    """应判不出：要件在本轮语料里没有依据（期望 0 条依据）。"""
    if not case.topic_id:
        return CaseResult(case.case_id, case.kind, case.topic_id, False, "用例缺少 topic_id")
    try:
        topic = get_topic(case.topic_id)
    except KeyError as exc:
        return CaseResult(case.case_id, case.kind, case.topic_id, False, str(exc))
    payload = run_evidence_line(case.topic_id, top_k=8, corpus=corpus)
    basis = payload["verdict_summary"]["basis"]  # type: ignore[index]
    if basis != 0:
        return CaseResult(
            case.case_id, case.kind, case.topic_id, False, f"期望 0 条依据，实际 {basis} 条"
        )
    return CaseResult(case.case_id, case.kind, case.topic_id, True, "判不出依据，符合预期")
