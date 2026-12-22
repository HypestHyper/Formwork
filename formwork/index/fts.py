"""SQLite FTS5 search index, stored in the library database and driven by events."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from ..core import events
from ..core.library import Library

# Snippet highlight markers (control chars). UI replaces them with markup.
MARK_START, MARK_END = "\x02", "\x03"

KIND_DOCUMENT, KIND_BLOCK, KIND_LETTERHEAD, KIND_SCAN = "document", "block", "letterhead", "scan"


@dataclass
class Hit:
    kind: str
    ref: str
    title: str
    snippet: str
    rank: float


class SearchIndex(Protocol):
    def upsert(self, kind: str, ref: str, title: str, body: str) -> None: ...
    def remove(self, kind: str, ref: str) -> None: ...
    def search(self, query: str, kinds: list[str] | None = None, limit: int = 50) -> list[Hit]: ...


def build_match(query: str) -> str | None:
    """Turn free user text into a safe FTS5 expression: all words required, last is a prefix."""
    words = re.findall(r"\w+", query)
    if not words:
        return None
    terms = [f'"{w}"' for w in words]
    terms[-1] += "*"
    return " ".join(terms)


class SqliteFtsIndex:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        with conn:
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS search_idx USING fts5("
                "kind UNINDEXED, ref UNINDEXED, title, body, tokenize='unicode61 remove_diacritics 2')"
            )

    def upsert(self, kind: str, ref: str, title: str, body: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM search_idx WHERE kind=? AND ref=?", (kind, ref))
            self.conn.execute("INSERT INTO search_idx(kind,ref,title,body) VALUES(?,?,?,?)", (kind, ref, title, body))

    def remove(self, kind: str, ref: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM search_idx WHERE kind=? AND ref=?", (kind, ref))

    def clear(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM search_idx")

    def search(self, query: str, kinds: list[str] | None = None, limit: int = 50) -> list[Hit]:
        match = build_match(query)
        if match is None:
            return []
        sql = (
            f"SELECT kind, ref, title, snippet(search_idx, 3, '{MARK_START}', '{MARK_END}', '…', 12) AS snip, "
            "bm25(search_idx, 0, 0, 5.0, 1.0) AS rank FROM search_idx WHERE search_idx MATCH ?"
        )
        args: list = [match]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        sql += " ORDER BY rank LIMIT ?"
        args.append(limit)
        return [Hit(r["kind"], r["ref"], r["title"], r["snip"], r["rank"]) for r in self.conn.execute(sql, args)]

    def rebuild(self, library: Library) -> None:
        """Reindex everything from the library (e.g. after import or schema change)."""
        self.clear()
        for info in library.list_documents():
            doc = library.load_document(info.id)
            self.upsert(KIND_DOCUMENT, doc.id, doc.title, doc.search_text())
        for s in library.list_blocks():
            self.upsert(KIND_BLOCK, s.id, s.name, s.search_text())
        for lh in library.list_letterheads():
            self.upsert(KIND_LETTERHEAD, lh.id, lh.name, lh.search_text())
        for sc in library.list_scans():
            self.upsert(KIND_SCAN, sc.id, sc.title, sc.search_text())

    def count(self) -> int:
        return self.conn.execute("SELECT count(*) FROM search_idx").fetchone()[0]

    def rebuild_if_stale(self, library: Library) -> bool:
        """Rebuild only when the number of indexed items differs from the library's. Cheap startup check."""
        c = library.conn
        expected = sum(c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                       for t in ("documents", "saved_blocks", "letterheads", "scans"))
        if self.count() == expected:
            return False
        self.rebuild(library)
        return True


def attach(library: Library, index: SearchIndex | None = None) -> SqliteFtsIndex | SearchIndex:
    """Keep `index` in sync with `library` via its event bus. Creates an FTS index if none given."""
    index = index or SqliteFtsIndex(library.conn)
    bus = library.bus
    bus.subscribe(events.DOCUMENT_SAVED, lambda document: index.upsert(KIND_DOCUMENT, document.id, document.title, document.search_text()))
    bus.subscribe(events.DOCUMENT_DELETED, lambda id: index.remove(KIND_DOCUMENT, id))
    bus.subscribe(events.BLOCK_SAVED, lambda saved: index.upsert(KIND_BLOCK, saved.id, saved.name, saved.search_text()))
    bus.subscribe(events.BLOCK_DELETED, lambda id: index.remove(KIND_BLOCK, id))
    bus.subscribe(events.LETTERHEAD_SAVED, lambda letterhead: index.upsert(KIND_LETTERHEAD, letterhead.id, letterhead.name, letterhead.search_text()))
    bus.subscribe(events.LETTERHEAD_DELETED, lambda id: index.remove(KIND_LETTERHEAD, id))
    bus.subscribe(events.SCAN_SAVED, lambda scan: index.upsert(KIND_SCAN, scan.id, scan.title, scan.search_text()))
    bus.subscribe(events.SCAN_DELETED, lambda id: index.remove(KIND_SCAN, id))
    return index
