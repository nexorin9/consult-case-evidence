"""引文指纹与出处回查。

``quote_hash`` 是条款正文的 sha256 指纹：判定通过后，把「文号 + 条款 + 指纹」
一起交出去，对方可按原文重算指纹核对这段引文有没有被改写、有没有张冠李戴。
这是「每条结论点得回原文」这条产品承诺的落地形式。
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass


def normalize_text(text: str) -> str:
    """归一化：Unicode NFC + 去首尾空白。指纹只对归一化后的正文计算。"""
    return unicodedata.normalize("NFC", text).strip()


def quote_hash(text: str) -> str:
    """条款正文的 sha256 指纹（十六进制）。"""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class QuoteCheck:
    """一次出处回查的结果。"""

    ok: bool
    reason: str


def verify_quote(
    doc_text: str,
    start: int,
    end: int,
    expected_hash: str,
    *,
    expected_text: str = "",
) -> QuoteCheck:
    """按字符偏移回查原文，并核对指纹。

    偏移越界、切片为空、指纹对不上，都判为不可勾选——依据必须真的指回原文。
    """
    if start < 0 or end > len(doc_text) or start >= end:
        return QuoteCheck(False, f"偏移区间 [{start}, {end}) 超出原文长度 {len(doc_text)}")
    fragment = doc_text[start:end]
    if not fragment.strip():
        return QuoteCheck(False, f"偏移区间 [{start}, {end}) 指向空白内容")
    actual = quote_hash(fragment)
    if expected_text and normalize_text(fragment) != normalize_text(expected_text):
        return QuoteCheck(False, "偏移区间回查到的原文与引文正文不一致")
    if actual != expected_hash:
        return QuoteCheck(False, f"指纹不一致：回查 {actual[:16]}… ≠ 记录 {expected_hash[:16]}…")
    return QuoteCheck(True, "出处回查通过")
