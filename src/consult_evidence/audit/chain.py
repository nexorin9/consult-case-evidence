"""只增不改的检索审计链。

与 spec.md「安全审计」对齐的硬约束：

- 每次检索一条 ``AuditEntry``：记 who / when / 查询与命中片段**指纹** /
  **真实命中条数** / 告警；``result_count`` 由调用方写入真实命中数，
  链本身不做「有响应记 1」的失真换算；
- 落盘只写指纹与脱敏摘要：``to_dict`` 统一过 ``redact``，
  任何患者可识别明细都在序列化前被替换；
- ``append`` 只追加一行、写前先完整序列化，失败则整条不落盘（无部分行）；
- ``export`` 导出行数恒等于链上条目数，供 ``python -m consult_evidence export`` 消费。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Union

from ..common import contains_patient_identifier, redact, sha256_text

__all__ = ["AuditEntry", "AuditChain"]


def _warning_text(warning: Any) -> str:
    """把告警规整成可落盘的脱敏文本（支持 Warning 对象 / dict / 裸字符串）。"""
    if isinstance(warning, str):
        return warning
    to_dict = getattr(warning, "to_dict", None)
    if callable(to_dict):
        try:
            return json.dumps(to_dict(), ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            pass
    if isinstance(warning, dict):
        return json.dumps(warning, ensure_ascii=False, sort_keys=True)
    return str(warning)


@dataclass
class AuditEntry:
    """一条检索审计记录。只存指纹与脱敏摘要，不存原文正文。"""

    who: str
    when: str
    query_hash: str
    hit_hashes: List[str] = field(default_factory=list)
    result_count: int = 0
    warnings: List[str] = field(default_factory=list)
    detail: str = ""

    def __post_init__(self) -> None:
        # 入参即做一次脱敏，保证内存对象也不残留可识别明细。
        self.who = redact(str(self.who))
        self.query_hash = redact(str(self.query_hash))
        self.hit_hashes = [redact(str(h)) for h in self.hit_hashes]
        self.warnings = [redact(_warning_text(w)) for w in self.warnings]
        self.detail = redact(str(self.detail))
        self.result_count = int(self.result_count)

    def to_dict(self) -> Dict[str, Any]:
        """序列化为 JSONL 行对象：再次兜底脱敏，字段稳定排序。"""
        return {
            "who": redact(self.who),
            "when": self.when,
            "query_hash": redact(self.query_hash),
            "hit_hashes": [redact(h) for h in self.hit_hashes],
            "result_count": int(self.result_count),
            "warnings": [redact(w) for w in self.warnings],
            "detail": redact(self.detail),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AuditEntry":
        """从 JSONL 行对象还原（缺字段按默认值）。"""
        return cls(
            who=str(data.get("who", "")),
            when=str(data.get("when", "")),
            query_hash=str(data.get("query_hash", "")),
            hit_hashes=list(data.get("hit_hashes") or []),
            result_count=int(data.get("result_count") or 0),
            warnings=list(data.get("warnings") or []),
            detail=str(data.get("detail") or ""),
        )


class AuditChain:
    """本地 JSONL 审计链。只追加、不改写既有行。"""

    def __init__(self, path: Union[str, Path]) -> None:
        self.path = Path(path)
        # 落盘目录（reports/ 或 data/）可能尚未建立；建目录本身不写任何条目。
        self.path.parent.mkdir(parents=True, exist_ok=True)

    # ---- 只增不改 ----
    def append(self, entry: Union[AuditEntry, Dict[str, Any]]) -> str:
        """追加一条审计记录，返回该行的内容指纹。

        先完成 ``to_dict`` + ``json.dumps`` 全量序列化，再一次性写入；
        任何序列化异常都发生在开文件之前，因此不会留下半行。
        """
        if isinstance(entry, dict):
            entry = AuditEntry.from_dict(entry)
        line = json.dumps(entry.to_dict(), ensure_ascii=False, sort_keys=True)
        line_hash = sha256_text(line)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")  # 单次 write，整条原子可见
        return line_hash

    def entries(self) -> List[AuditEntry]:
        """按落盘顺序读出全部条目；文件不存在或为空时返回空列表。"""
        if not self.path.exists():
            return []
        result: List[AuditEntry] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                result.append(AuditEntry.from_dict(json.loads(line)))
        return result

    def export(self, path: Union[str, Path]) -> int:
        """导出只含指纹与脱敏摘要的审计包，返回导出行数。

        每行都是一条链上记录的脱敏视图（与链上条目一一对应），
        因此返回行数恒等于 ``len(self.entries())``。
        """
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        rows = [entry.to_dict() for entry in self.entries()]
        with out.open("w", encoding="utf-8") as handle:
            for row in rows:
                line = json.dumps(row, ensure_ascii=False, sort_keys=True)
                # 双保险：即便调用方绕过 AuditEntry 直接塞了明细，导出也不外泄。
                if contains_patient_identifier(line):
                    line = redact(line)
                handle.write(line + "\n")
        return len(rows)

    def summary(self) -> Dict[str, int]:
        """链摘要：条目数、真实命中总数、不同查询数、告警总数。"""
        items = self.entries()
        return {
            "entries": len(items),
            "total_hits": sum(item.result_count for item in items),
            "distinct_queries": len({item.query_hash for item in items}),
            "warnings": sum(len(item.warnings) for item in items),
        }
