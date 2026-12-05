"""语料适配层：把 ``domain/corpus/`` 的官方文件读成统一的文档记录。

取数形态是**文件投递**（官方全文 + 旁置 ``.meta.json`` 落来源、文号、sha256），
不是数据库视图、也不是院内接口：本轮交付的是**制度依据层**的可核对检索，
患者记录层（EMR / LIS / RIS）由后续任务按 spec.md 的出站协议接入。

跳过规则（不静默丢文件，skip 原因逐条上报）：

- 正文含 U+FFFD 替换字符 → 抓取时编码已损坏（GBK 当 UTF-8 解），不可作依据；
- 没有同名 ``.meta.json`` → 拿不到文号与来源 URL，不可作依据。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

#: 抓取阶段编码损坏的判据：正文里的替换字符数量超过这个数就整份作废
CORRUPTION_THRESHOLD = 5


@dataclass(frozen=True)
class CorpusDocument:
    """一份官方文件的统一内部表示。"""

    doc_id: str
    doc_no: str
    title: str
    issuer: str
    year: Optional[int]
    category: str
    source_url: str
    fetched_at: str
    sha256_12: str
    rel_path: str
    text: str

    @property
    def citation(self) -> str:
        """人类可读的出处标签：有文号用文号，没有就退回标题。"""
        return self.doc_no or self.title


@dataclass(frozen=True)
class SkippedDocument:
    """被跳过的语料文件与原因（不静默丢）。"""

    rel_path: str
    reason: str


@dataclass(frozen=True)
class Corpus:
    """一次语料装载的结果。"""

    root: Path
    documents: Tuple[CorpusDocument, ...]
    skipped: Tuple[SkippedDocument, ...]

    @property
    def doc_ids(self) -> List[str]:
        return [doc.doc_id for doc in self.documents]

    def by_id(self, doc_id: str) -> Optional[CorpusDocument]:
        for doc in self.documents:
            if doc.doc_id == doc_id:
                return doc
        return None


def _read_text(path: Path) -> Optional[str]:
    """读文本文件；三种编码都试一遍，全失败返回 None。"""
    for encoding in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
        except OSError:
            return None
    return None


def _meta_path(text_path: Path) -> Path:
    return text_path.with_suffix(".meta.json")


def load_corpus(domain_root: Path) -> Corpus:
    """装载 ``<domain_root>/corpus`` 下全部 ``*.txt`` 官方正文。"""
    corpus_root = Path(domain_root) / "corpus"
    if not corpus_root.is_dir():
        raise FileNotFoundError(f"语料目录不存在：{corpus_root}")

    documents: List[CorpusDocument] = []
    skipped: List[SkippedDocument] = []

    for text_path in sorted(corpus_root.rglob("*.txt")):
        rel_path = text_path.relative_to(domain_root).as_posix()

        meta_path = _meta_path(text_path)
        if not meta_path.exists():
            skipped.append(SkippedDocument(rel_path, "缺少同名 .meta.json，拿不到文号与来源 URL"))
            continue

        text = _read_text(text_path)
        if text is None:
            skipped.append(SkippedDocument(rel_path, "正文无法按 utf-8 / gb18030 解码"))
            continue

        corrupt = text.count("�")
        if corrupt > CORRUPTION_THRESHOLD:
            skipped.append(
                SkippedDocument(rel_path, f"抓取时编码已损坏（{corrupt} 处替换字符），不可作制度依据")
            )
            continue

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        documents.append(
            CorpusDocument(
                doc_id=str(meta.get("id") or text_path.stem),
                doc_no=str(meta.get("doc_no") or ""),
                title=str(meta.get("title") or text_path.stem),
                issuer=str(meta.get("issuer") or ""),
                year=meta.get("year"),
                category=str(meta.get("category") or ""),
                source_url=str(meta.get("source_url") or ""),
                fetched_at=str(meta.get("fetched_at") or ""),
                sha256_12=str(meta.get("sha256_12") or ""),
                rel_path=rel_path,
                text=text,
            )
        )

    return Corpus(root=domain_root, documents=tuple(documents), skipped=tuple(skipped))


def corpus_stats(corpus: Corpus) -> Dict[str, int]:
    """语料规模统计，供 doctor 与产物元信息使用。"""
    return {
        "documents": len(corpus.documents),
        "skipped": len(corpus.skipped),
        "chars": sum(len(doc.text) for doc in corpus.documents),
    }
