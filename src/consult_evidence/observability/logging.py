"""运行可观测日志：层级名分组、只落指纹不落原文。

设计纪律（与 spec 的「只落指纹与脱敏摘要，不落患者可识别明细」对齐）：

- 每条日志按层级名 ``consult.evidence.<component>`` 分组；
- 固定字段：``who`` / ``when`` / ``query_hash`` / ``result_count`` /
  各路分值 ``scores`` / 耗时 ``elapsed_ms`` / ``warnings``；
- **任何自由文本**（query/正文/结论/说明/消息）只写成指纹，绝不原文落盘；
  只保留 ``doc_id`` 与引文指纹这类可回查但不含明文的标识；
- ``summary()`` 给出命中条数、召回路径构成、截断数、冲突数、降级标记；
- ``emit_json()`` 供 ``doctor --json`` 直接消费。

"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Sequence

from ..common import contains_patient_identifier, sha256_text
from ..types import Warning

#: 日志层级前缀
ROOT_LOGGER = "consult.evidence"

#: 降级类告警 code：出现在 warnings 里即置 summary.degraded=True
DEGRADED_CODES = frozenset(
    {"VECTOR_DISABLED", "DEGRADED", "MODEL_DEGRADED", "EMBEDDING_DISABLED"}
)

#: 明确视为「自由文本」的字段，一律指纹化
_TEXT_FIELDS = frozenset(
    {
        "query", "text", "body", "body_text", "claim", "raw", "raw_text",
        "message", "explanation", "summary", "note", "question", "answer",
        "prompt", "completion", "detail", "content",
    }
)

#: 明确视为「患者标识符」的字段，一律丢弃
_IDENTIFIER_FIELDS = frozenset(
    {"patient_ref", "patient_id", "patient_name", "name", "id_card", "phone"}
)

#: 允许原样落盘的标量/结构字段（非文本、非标识符）
_PASSTHROUGH_FIELDS = frozenset(
    {
        "result_count", "elapsed", "elapsed_ms", "scores", "warnings",
        "doc_ids", "quote_hashes", "route", "routes", "conflicts",
        "conflict_count", "truncated", "degraded", "rank", "seed",
    }
)


def logger_name(component: str) -> str:
    """层级名：consult.evidence.<component>。"""
    return f"{ROOT_LOGGER}.{component}"


class RunLogger:
    """一次运行的日志收集器。"""

    def __init__(self, *, who: str = "system"):
        self._who = self._safe_who(who)
        self._entries: List[Dict[str, Any]] = []

    @staticmethod
    def _safe_who(who: str) -> str:
        """操作者标识：命中患者明细则替换为短指纹，不落明文。"""
        text = str(who or "system")
        return sha256_text(text)[:12] if contains_patient_identifier(text) else text

    @staticmethod
    def _hash(value: Any) -> str:
        if isinstance(value, str):
            return sha256_text(value)
        try:
            canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            canonical = repr(value)
        return sha256_text(canonical)

    def _scrub_warnings(self, warnings: Any) -> List[Dict[str, Any]]:
        """告警只保留 code / dropped_count；消息指纹化，不落明文。"""
        out: List[Dict[str, Any]] = []
        if not isinstance(warnings, (list, tuple)):
            return out
        for item in warnings:
            if isinstance(item, Warning):
                code = item.code
                dropped = item.dropped_count
                message = item.message
            elif isinstance(item, Mapping):
                code = str(item.get("code", ""))
                dropped = int(item.get("dropped_count", 0) or 0)
                message = str(item.get("message", ""))
            else:
                code, dropped, message = str(item), 0, ""
            clean: Dict[str, Any] = {"code": code, "dropped_count": dropped}
            if message:
                clean["message_hash"] = sha256_text(message)
            out.append(clean)
        return out

    def _scrub_scores(self, scores: Any) -> Dict[str, float]:
        """各路分值：只允许数值，防止把文本塞进 scores 绕过脱敏。"""
        out: Dict[str, float] = {}
        if isinstance(scores, Mapping):
            for key, value in scores.items():
                if isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)):
                    out[str(key)] = float(value)
        return out

    def _scrub_field(self, key: str, value: Any, entry: Dict[str, Any]) -> None:
        """把单条字段安全地写入 entry。"""
        if key in _IDENTIFIER_FIELDS or "patient" in key.lower():
            return  # 患者标识符：直接丢弃
        if key in ("query", "query_text"):
            entry["query_hash"] = self._hash(value)
            return
        if key in _TEXT_FIELDS:
            entry[f"{key}_hash"] = self._hash(value)
            return
        if key in ("warnings",):
            entry["warnings"] = self._scrub_warnings(value)
            return
        if key in ("scores", "route_scores"):
            entry["scores"] = self._scrub_scores(value)
            return
        if key in ("elapsed", "elapsed_ms", "elapsed_s"):
            ms = float(value) * 1000.0 if key == "elapsed_s" else float(value)
            entry["elapsed_ms"] = round(ms, 3)
            return
        if key in ("conflicts", "conflict_count"):
            entry["conflict_count"] = int(value)
            return
        if key in ("doc_ids", "quote_hashes", "routes"):
            if isinstance(value, (list, tuple)):
                entry[key] = [str(v) for v in value]
            return
        if key in ("route", "who"):
            entry[key] = str(value)
            return
        if key in _PASSTHROUGH_FIELDS or isinstance(value, (int, float, bool)):
            entry[key] = value
            return
        # 其余未知字段：字符串/结构一律指纹化，绝不明文落盘
        entry[f"{key}_hash"] = self._hash(value)

    def log(self, component: str, **fields: Any) -> Dict[str, Any]:
        """追加一条日志，返回落盘的（已脱敏）条目副本。"""
        entry: Dict[str, Any] = {
            "logger": logger_name(component),
            "who": self._who,
            "when": datetime.now(timezone.utc).isoformat(),
            "query_hash": "",
            "result_count": 0,
            "scores": {},
            "elapsed_ms": 0.0,
            "warnings": [],
        }
        for key, value in fields.items():
            self._scrub_field(key, value, entry)
        # 统一整型计数
        try:
            entry["result_count"] = int(entry.get("result_count", 0))
        except (TypeError, ValueError):
            entry["result_count"] = 0
        self._entries.append(entry)
        return dict(entry)

    def entries(self) -> List[Dict[str, Any]]:
        """返回已脱敏日志条目的浅拷贝列表。"""
        return [dict(entry) for entry in self._entries]

    def summary(self) -> Dict[str, Any]:
        """汇总：命中条数、召回路径构成、截断数、冲突数、降级标记。"""
        hit_count = 0
        truncated = 0
        conflict_count = 0
        degraded = False
        route_composition: Dict[str, int] = {}

        for entry in self._entries:
            hit_count += int(entry.get("result_count", 0) or 0)
            conflict_count += int(entry.get("conflict_count", 0) or 0)
            truncated += int(entry.get("truncated", 0) or 0)
            for warning in entry.get("warnings", []):
                if not isinstance(warning, Mapping):
                    continue
                if warning.get("code") in DEGRADED_CODES:
                    degraded = True
                if warning.get("code") == "TRUNCATED":
                    truncated += int(warning.get("dropped_count", 0) or 0)
            if entry.get("degraded"):
                degraded = True

            routes = entry.get("routes")
            if routes:
                names = [str(r) for r in routes]
            elif entry.get("route"):
                names = [str(entry["route"])]
            else:
                # 退化：按带分值的路名归因，不重复计数
                names = [key for key, val in entry.get("scores", {}).items() if val > 0]
            for name in names:
                route_composition[name] = route_composition.get(name, 0) + 1

        return {
            "hit_count": hit_count,
            "route_composition": route_composition,
            "truncated": truncated,
            "conflict_count": conflict_count,
            "degraded": degraded,
        }

    def emit_json(self) -> str:
        """供 ``doctor --json`` 消费；只含摘要与脱敏后的日志条目。"""
        return json.dumps(
            {"summary": self.summary(), "entries": self.entries()},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )


__all__ = [
    "ROOT_LOGGER", "DEGRADED_CODES", "RunLogger", "logger_name",
]
