"""检索层：结构化过滤（fail-closed）+ BM25 召回。"""

from .filters import SUPPORTED_DIMENSIONS, ClauseRef, UnknownFilterDimension, apply_filters, bind_clauses
from .recall import Hit, Retriever

__all__ = [
    "SUPPORTED_DIMENSIONS",
    "ClauseRef",
    "UnknownFilterDimension",
    "apply_filters",
    "bind_clauses",
    "Hit",
    "Retriever",
]
