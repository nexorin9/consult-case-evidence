"""确定性公共工具：指纹、幂等键、时间归一、脱敏扫描。

这些活全部是确定性的，按 spec.md「确定性先行」绝不交给模型。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from .types import TimePoint


def sha256_text(text: str) -> str:
    """文本 sha256（NFC 归一后），十六进制。"""
    return hashlib.sha256(unicodedata.normalize("NFC", text).encode("utf-8")).hexdigest()


def idempotency_key(visit_no: str, mdt_slot: str, chief_complaint: str) -> str:
    """幂等键：sha256(visit_no|mdt_slot|chief_complaint)。

    与时间戳、重试次数、内容顺序之外的因素无关：同样的三个入参永远同键。
    """
    return sha256_text(f"{visit_no}|{mdt_slot}|{chief_complaint}")


# ---- 时间归一 ----
_TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d",
)


def normalize_time(raw: str) -> str:
    """把院内多种时间写法归一成可排序的 ISO-like 字符串。

    无法解析时返回原字符串（stripped），不编造时间。调用方据此保留原始值。
    """
    if not raw:
        return ""
    text = raw.strip()
    for fmt in _TIME_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
            return dt.strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    return text


def make_timepoint(raw: str, basis: str, source: str = "") -> TimePoint:
    return TimePoint(value=normalize_time(raw), basis=basis, raw=raw, source=source)


# ---- 脱敏扫描 ----
# 审计/日志/报告自动扫描：命中即说明混入了患者可识别明细，测试据此断言。
_PATIENTS_PATTERNS: Iterable[re.Pattern] = (
    re.compile(r"张(?:三|四|五|六)"),           # 示例姓名
    re.compile(r"李(?:雷|娜|明|强)"),
    re.compile(r"王(?:伟|芳|磊|娜)"),
    re.compile(r"(?:患者姓名|病人姓名)\s*[:：]\s*\S+"),
    re.compile(r"\b1[3-9]\d{9}\b"),             # 手机号
    re.compile(r"\b\d{17}[\dXx]\b"),            # 身份证
)


def contains_patient_identifier(text: str) -> bool:
    """粗粒度扫描文本是否含患者可识别明细。审计与测试共用。"""
    return any(p.search(text) for p in _PATIENTS_PATTERNS)


def redact(text: str) -> str:
    """把命中的可识别明细替换成占位（用于脱敏摘要，不用于原文引用）。"""
    out = text
    for p in _PATIENTS_PATTERNS:
        out = p.sub("[已脱敏]", out)
    return out


def trace_id(*parts: str) -> str:
    """稳定的短指纹，用于日志/审计关联。"""
    return sha256_text("|".join(parts))[:12]
