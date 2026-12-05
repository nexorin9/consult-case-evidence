"""患者记录层的 SQLite FTS5 索引。

设计要点（与 spec 的「可复现召回」对齐）：

- 结构化元数据放普通表 ``records``，可回查的段落放 ``sections``，全文放 FTS5 虚表
  ``section_fts``；三者用 ``doc_id`` / ``fts_rowid`` 关联。
- 中文不依赖 FTS5 自带分词器：写入前用 :func:`consult_evidence.index.lexical.tokenize`
  切成二元组并以空格连接，查询端同样切词后逐词加引号做 AND，因此中文无空格也能命中，
  且同一查询的 bm25() 分值每次完全一致。
- 按 ``doc_id`` 去重：重复导入只替换内容，不新增条目。
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..types import NormalizedRecord, ParsedSection, RetrievalHit
from .filters import compile_predicate
from .lexical import tokenize


class IndexStore:
    """一个 SQLite 索引库；用完调用 :meth:`close`。"""

    def __init__(self, db_path: str | Path):
        path = str(db_path)
        if path != ":memory:":
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self._create_schema()
        row = self.conn.execute(
            'SELECT COALESCE(MAX(fts_rowid), 0) + 1 AS n FROM sections'
        ).fetchone()
        self._next_rowid = int(row["n"])

    # ---- 建表 ----
    def _create_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS records (
                doc_id       TEXT PRIMARY KEY,
                patient_ref  TEXT NOT NULL DEFAULT '',
                visit_no     TEXT NOT NULL DEFAULT '',
                source       TEXT NOT NULL DEFAULT '',
                source_type  TEXT NOT NULL DEFAULT '',
                time_value   TEXT NOT NULL DEFAULT '',
                time_basis   TEXT NOT NULL DEFAULT '',
                unit         TEXT NOT NULL DEFAULT '',
                department   TEXT NOT NULL DEFAULT '',
                "start"      INTEGER NOT NULL DEFAULT 0,
                "end"        INTEGER NOT NULL DEFAULT 0,
                title        TEXT NOT NULL DEFAULT '',
                created_at   REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_records_created ON records(created_at);

            CREATE TABLE IF NOT EXISTS sections (
                fts_rowid     INTEGER PRIMARY KEY,
                doc_id        TEXT NOT NULL,
                section_index INTEGER NOT NULL,
                text          TEXT NOT NULL DEFAULT '',
                "start"       INTEGER NOT NULL DEFAULT 0,
                "end"         INTEGER NOT NULL DEFAULT 0,
                source        TEXT NOT NULL DEFAULT '',
                title         TEXT NOT NULL DEFAULT '',
                unsplit       INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_sections_doc ON sections(doc_id);

            CREATE VIRTUAL TABLE IF NOT EXISTS section_fts USING fts5(
                tokens,
                content='',
                contentless_delete=1,
                columnsize=1,
                tokenize='unicode61'
            );
            """
        )
        self.conn.commit()

    # ---- 写入 ----
    @staticmethod
    def _sections_of(record: NormalizedRecord) -> List[ParsedSection]:
        if record.sections:
            return list(record.sections)
        # 没有切段结果时退化为单段整体，保证正文仍可被检索、可回查。
        text = record.body_text or ""
        return [
            ParsedSection(
                doc_id=record.doc_id,
                text=text,
                start=0,
                end=len(text),
                source=record.source,
                title=record.title,
                unsplit=True,
            )
        ]

    @staticmethod
    def _department_of(record: NormalizedRecord) -> str:
        fields = record.fields or {}
        return str(fields.get("department") or fields.get("dept") or "")

    def _delete_doc(self, doc_id: str) -> None:
        rows = self.conn.execute(
            "SELECT fts_rowid FROM sections WHERE doc_id = ?", (doc_id,)
        ).fetchall()
        for row in rows:
            self.conn.execute("DELETE FROM section_fts WHERE rowid = ?", (row["fts_rowid"],))
        self.conn.execute("DELETE FROM sections WHERE doc_id = ?", (doc_id,))
        self.conn.execute("DELETE FROM records WHERE doc_id = ?", (doc_id,))

    def upsert(self, records: Iterable[NormalizedRecord]) -> int:
        """增量写入；同一 doc_id 重复出现只保留第一条，重复导入不新增条目。

        返回本次实际写入（新增或整体替换）的不同 doc_id 数量。
        """
        now = time.time()
        written = 0
        seen: set[str] = set()
        self.conn.execute("BEGIN")
        try:
            for record in records:
                if record.doc_id in seen:
                    continue
                seen.add(record.doc_id)
                self._delete_doc(record.doc_id)

                sections = self._sections_of(record)
                first = sections[0]
                last = sections[-1]
                self.conn.execute(
                    """
                    INSERT INTO records
                        (doc_id, patient_ref, visit_no, source, source_type,
                         time_value, time_basis, unit, department,
                         "start", "end", title, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.doc_id,
                        record.patient_ref,
                        record.visit_no,
                        record.source,
                        record.source_type or record.source,
                        record.time.value if record.time is not None else "",
                        record.time.basis if record.time is not None else "",
                        record.unit,
                        self._department_of(record),
                        first.start,
                        last.end,
                        record.title,
                        now,
                    ),
                )
                for index, section in enumerate(sections):
                    rowid = self._next_rowid
                    self._next_rowid += 1
                    self.conn.execute(
                        """
                        INSERT INTO sections
                            (fts_rowid, doc_id, section_index, text, "start", "end",
                             source, title, unsplit)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rowid,
                            record.doc_id,
                            index,
                            section.text,
                            section.start,
                            section.end,
                            section.source or record.source,
                            section.title,
                            1 if section.unsplit else 0,
                        ),
                    )
                    tokens = " ".join(tokenize(section.text))
                    self.conn.execute(
                        "INSERT INTO section_fts(rowid, tokens) VALUES (?, ?)",
                        (rowid, tokens),
                    )
                written += 1
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return written

    def rebuild(self, records: Iterable[NormalizedRecord]) -> int:
        """清空后整体重建；查询语义与逐条 upsert 完全一致。"""
        self.conn.execute("BEGIN")
        try:
            self.conn.execute("DELETE FROM section_fts")
            self.conn.execute("DELETE FROM sections")
            self.conn.execute("DELETE FROM records")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        self._next_rowid = 1
        return self.upsert(records)

    # ---- 查询 ----
    def search(
        self,
        query: str,
        filters: Optional[Dict[str, Any]] = None,
        allowed_source_types: Optional[Sequence[str]] = None,
        top_k: int = 5,
    ) -> List[RetrievalHit]:
        """FTS5 bm25 召回；未知过滤维度/算子会 fail-closed 抛错。"""
        tokens = tokenize(query or "")
        if not tokens:
            return []
        match_expr = " ".join('"' + token.replace('"', "") + '"' for token in tokens if token)
        if not match_expr:
            return []

        predicate = compile_predicate(filters or {})
        source_sql = ""
        source_params: List[str] = []
        if allowed_source_types is not None:
            allowed = [str(s) for s in allowed_source_types]
            if not allowed:
                return []
            source_sql = " AND records.source_type IN ({})".format(
                ", ".join("?" for _ in allowed)
            )
            source_params = allowed

        sql = f"""
            SELECT records.doc_id, records.patient_ref, records.visit_no, records.source,
                   sections.text, sections."start", sections."end", sections.source AS sec_source,
                   sections.title, sections.unsplit, bm25(section_fts) AS bm25_score
            FROM section_fts
            JOIN sections ON sections.fts_rowid = section_fts.rowid
            JOIN records ON records.doc_id = sections.doc_id
            WHERE section_fts MATCH ? {predicate['sql']} {source_sql}
            ORDER BY bm25(section_fts) ASC, records.doc_id ASC, sections.section_index ASC
            LIMIT ?
        """
        params: List[Any] = [match_expr]
        params.extend(predicate["params"])
        params.extend(source_params)
        params.append(max(0, int(top_k)))

        rows = self.conn.execute(sql, params).fetchall()
        hits: List[RetrievalHit] = []
        for rank, row in enumerate(rows, start=1):
            score = -float(row["bm25_score"])  # FTS5 返回负值，越负越相关
            section = ParsedSection(
                doc_id=row["doc_id"],
                text=row["text"],
                start=int(row["start"]),
                end=int(row["end"]),
                source=row["sec_source"] or row["source"],
                title=row["title"],
                unsplit=bool(row["unsplit"]),
            )
            hits.append(
                RetrievalHit(
                    doc_id=row["doc_id"],
                    source=row["source"],
                    section=section,
                    score=score,
                    scores={"bm25": score},
                    patient_ref=row["patient_ref"],
                    visit_no=row["visit_no"],
                    rank=rank,
                )
            )
        return hits

    # ---- 生命周期 ----
    def ttl_cleanup(self, ttl_seconds: int, now: Optional[float] = None) -> int:
        """删除创建时间早于 ``now - ttl_seconds`` 的记录，返回删除条数。"""
        reference = time.time() if now is None else float(now)
        threshold = reference - float(ttl_seconds)
        rows = self.conn.execute(
            "SELECT doc_id FROM records WHERE created_at < ?", (threshold,)
        ).fetchall()
        if not rows:
            return 0
        self.conn.execute("BEGIN")
        try:
            for row in rows:
                self._delete_doc(row["doc_id"])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return len(rows)

    def count(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM records").fetchone()
        return int(row["n"])

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "IndexStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
