"""证据层：出处回查（offset / quote_hash）与要件判定。"""

from .quote import QuoteCheck, quote_hash, verify_quote
from .verdict import VERDICT_ADJACENT, VERDICT_BASIS, VERDICT_NOT_RELEVANT, Verdict, judge

__all__ = [
    "QuoteCheck",
    "quote_hash",
    "verify_quote",
    "VERDICT_ADJACENT",
    "VERDICT_BASIS",
    "VERDICT_NOT_RELEVANT",
    "Verdict",
    "judge",
]
