"""全局共享数据类型。

所有模块只依赖本文件里的结构，避免彼此 import 形成环。字段设计与 spec.md
的「最小数据格式与字段要求」「输出闭环」逐项对齐：

- 每条证据都能回查到原文（source / doc_id / offset / quote_hash）；
- 时间口径逐条留痕（value / basis / raw），不把不同口径的时间混成一个数；
- 只落指纹与脱敏摘要，不落患者可识别明细。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# ---- 时间口径 ----
BASIS_SAMPLED = "sampled"    # 采样时间（LIS）
BASIS_REPORTED = "reported"  # 报告时间（RIS）
BASIS_NARRATED = "narrated"  # 叙述时间（EMR）
TIME_BASES = (BASIS_SAMPLED, BASIS_REPORTED, BASIS_NARRATED)

# ---- 数据源 ----
SOURCE_EMR = "EMR"
SOURCE_LIS = "LIS"
SOURCE_RIS = "RIS"
SOURCES = (SOURCE_EMR, SOURCE_LIS, SOURCE_RIS)

# ---- 证据状态 ----
STATUS_PENDING = "pending_review"
STATUS_CONFIRMED = "confirmed"
STATUS_SUBMITTED = "submitted"
EVIDENCE_STATUSES = (STATUS_PENDING, STATUS_CONFIRMED, STATUS_SUBMITTED)

# ---- 申请状态机 ----
APP_DRAFT = "draft"
APP_SUBMITTED = "submitted"
APP_ACCEPTED = "accepted"
APP_REJECTED = "rejected"
APP_STATES = (APP_DRAFT, APP_SUBMITTED, APP_ACCEPTED, APP_REJECTED)
VALID_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    APP_DRAFT: (APP_SUBMITTED,),
    APP_SUBMITTED: (APP_ACCEPTED, APP_REJECTED),
    APP_ACCEPTED: (),
    APP_REJECTED: (),
}


@dataclass
class TimePoint:
    """一个时间点：归一后的值 + 口径标记 + 原始值。"""

    value: str                       # 归一后的 ISO-like 字符串，用于排序
    basis: str = BASIS_NARRATED      # sampled / reported / narrated
    raw: str = ""                    # 院内返回的原始时间
    source: str = ""                 # EMR / LIS / RIS


@dataclass
class SourceRef:
    """一处可回查的原文出处。"""

    source: str
    doc_id: str
    offset: Tuple[int, int]
    quote_hash: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "doc_id": self.doc_id,
            "offset": {"start": self.offset[0], "end": self.offset[1]},
            "quote_hash": self.quote_hash,
        }


@dataclass
class ParsedSection:
    """标准段落 + 原文绝对字符 offset。"""

    doc_id: str
    text: str
    start: int
    end: int
    source: str = ""
    title: str = ""
    unsplit: bool = False  # 无法切段时降级为单段整体


@dataclass
class NormalizedRecord:
    """三源归一后的统一内部结构。一律透传院内原值，不推断位义。"""

    doc_id: str
    patient_ref: str
    visit_no: str
    source: str
    source_type: str = ""
    time: Optional[TimePoint] = None
    unit: str = ""
    value: str = ""
    item_code: str = ""
    title: str = ""
    body_text: str = ""
    sections: List[ParsedSection] = field(default_factory=list)
    fields: Dict[str, Any] = field(default_factory=dict)
    missing_fields: List[str] = field(default_factory=list)


@dataclass
class RetrievalHit:
    """一路召回的命中条目。"""

    doc_id: str
    source: str
    section: ParsedSection
    score: float = 0.0
    scores: Dict[str, float] = field(default_factory=dict)  # 各路分值
    patient_ref: str = ""
    visit_no: str = ""
    rank: int = 0


@dataclass
class Warning:
    """结构化告警，GUI 与审计层直接消费，不拼自由文本。"""

    code: str
    message: str
    dropped_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message, "dropped_count": self.dropped_count}


@dataclass
class Conflict:
    """一处跨源口径/时间打架的事实差异。只陈述差异，不下临床判断。"""

    kind: str                      # unit_mismatch / time_field / narrated_vs_sampled / needs_review
    left: Dict[str, Any]
    right: Dict[str, Any]
    explanation: str
    sources: List[SourceRef] = field(default_factory=list)
    needs_review: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "left": self.left,
            "right": self.right,
            "explanation": self.explanation,
            "sources": [s.to_dict() for s in self.sources],
            "needs_review": self.needs_review,
        }


@dataclass
class MergedEvent:
    """归并后的一条事件，保留每个源的出处。"""

    event_key: str
    time: str = ""
    time_basis: str = BASIS_NARRATED
    sources: List[SourceRef] = field(default_factory=list)
    values: List[Dict[str, Any]] = field(default_factory=list)
    conflicts: List[Conflict] = field(default_factory=list)
    summary: str = ""
    tags: List[str] = field(default_factory=list)  # unmerged / one_to_many 等


@dataclass
class TimelineEntry:
    """时间轴条目：按统一口径升序，逐条保留原始时间与口径。"""

    time: str
    time_basis: str
    raw_time: str
    sources: List[SourceRef] = field(default_factory=list)
    summary: str = ""
    conflicts: List[Conflict] = field(default_factory=list)
    blank: bool = False            # 单源失败显式留白
    blank_reason: str = ""
    source: str = ""
    selectable: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "time": self.time,
            "time_basis": self.time_basis,
            "raw_time": self.raw_time,
            "sources": [s.to_dict() for s in self.sources],
            "summary": self.summary,
            "conflicts": [c.to_dict() for c in self.conflicts],
            "blank": self.blank,
            "blank_reason": self.blank_reason,
            "source": self.source,
            "selectable": self.selectable,
        }


@dataclass
class EvidenceItem:
    """证据条目：结构上强制带 source / doc_id / offset / quote_hash。"""

    claim: str
    source: str
    doc_id: str
    offset: Dict[str, int]
    quote_hash: str
    confidence: float = 0.0
    conflicts: List[Conflict] = field(default_factory=list)
    status: str = STATUS_PENDING
    selectable: bool = True
    reason: str = ""
    time: str = ""
    time_basis: str = BASIS_NARRATED
    draft: bool = True  # 模型草稿标记，人工确认后置 False

    def ref(self) -> SourceRef:
        return SourceRef(
            source=self.source,
            doc_id=self.doc_id,
            offset=(self.offset.get("start", 0), self.offset.get("end", 0)),
            quote_hash=self.quote_hash,
        )

    def structurally_valid(self) -> bool:
        """缺 offset 或 quote_hash 的条目不允许进入可勾选集合。"""
        return (
            self.offset.get("start") is not None
            and self.offset.get("end") is not None
            and self.offset.get("end", 0) > self.offset.get("start", -1)
            and bool(self.quote_hash)
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claim": self.claim,
            "source": self.source,
            "doc_id": self.doc_id,
            "offset": dict(self.offset),
            "quote_hash": self.quote_hash,
            "confidence": self.confidence,
            "conflicts": [c.to_dict() for c in self.conflicts],
            "status": self.status,
            "selectable": self.selectable,
            "reason": self.reason,
            "time": self.time,
            "time_basis": self.time_basis,
            "draft": self.draft,
        }
