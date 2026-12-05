"""取数适配层：把不同形态的来源读成统一的内部结构。

本轮实现的是**文件投递**形态（``domain/corpus/`` 的官方全文 + ``.meta.json``）。
院内 EMR / LIS / RIS 的出站读按 spec.md 的协议在后续任务接入。
"""

from .corpus import Corpus, CorpusDocument, SkippedDocument, load_corpus
from .parsing import Clause, ParsedDocument, parse_document, resolve_offset

__all__ = [
    "Corpus",
    "CorpusDocument",
    "SkippedDocument",
    "load_corpus",
    "Clause",
    "ParsedDocument",
    "parse_document",
    "resolve_offset",
]
