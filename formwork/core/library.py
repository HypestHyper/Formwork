"""SQLite-backed library: documents, saved blocks, letterheads, assets.

One database file. The search index (formwork.index) lives in the same file but is
kept in sync purely through events, so the library does not know about it.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import events
from .events import EventBus
from .model import Block, Document, Letterhead, block_from_dict, new_id

BUNDLE_VERSION = 1

def _add_folder_parent(c: sqlite3.Connection) -> None:
    if "parent" not in [r[1] for r in c.execute("PRAGMA table_info(folders)")]:  # may re-run after a crash
        c.execute("ALTER TABLE folders ADD COLUMN parent TEXT")


# _migrations[n] upgrades the DB from user_version n to n+1.
_migrations: list[Callable[[sqlite3.Connection], None]] = [
    lambda c: c.executescript(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS saved_blocks (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
            data TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]', updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS letterheads (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL);
        """
    ),
    lambda c: c.executescript(
        """
        CREATE TABLE IF NOT EXISTS scans (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, asset_id TEXT NOT NULL, text TEXT NOT NULL,
            langs TEXT NOT NULL DEFAULT '', pages INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL);
        """
    ),
    lambda c: c.executescript(
        """
        CREATE TABLE IF NOT EXISTS signatures (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL, created REAL NOT NULL);
        """
    ),
    lambda c: c.executescript(
        """
        CREATE TABLE IF NOT EXISTS versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL, saved REAL NOT NULL, data TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS versions_doc ON versions(doc_id, saved);
        CREATE TABLE IF NOT EXISTS counters (series TEXT PRIMARY KEY, value INTEGER NOT NULL);
        """
    ),
    lambda c: c.executescript(
        """
        CREATE TABLE IF NOT EXISTS folders (id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS filed (item TEXT PRIMARY KEY, folder TEXT NOT NULL);
        """
    ),
    _add_folder_parent,
    # a PDF opened for editing keeps what was done to it (core/pdfedits.py) next to the untouched original
    lambda c: "edits" in [r[1] for r in c.execute("PRAGMA table_info(scans)")]
    or c.execute("ALTER TABLE scans ADD COLUMN edits TEXT NOT NULL DEFAULT ''"),
]

VERSION_GAP = 300      # seconds between kept versions while you keep working
VERSIONS_KEPT = 40


@dataclass
class Scan:
    """A scanned document: the original file (an asset) plus its recognized, editable text."""

    title: str
    asset_id: str
    text: str = ""
    langs: str = ""
    pages: int = 1
    created: float = field(default_factory=time.time)
    id: str = field(default_factory=new_id)
    edits: str = ""  # PdfEdits as JSON, for a PDF opened in the PDF editor

    def search_text(self) -> str:
        return self.text


@dataclass
class SavedBlock:
    """A reusable block ("Insert" tab). Stores the block with its data."""

    name: str
    block: Block
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=new_id)

    def instantiate(self, empty: bool = False) -> Block:
        """Fresh copy for inserting into a document, with a new id."""
        b = self.block.cleared() if empty else block_from_dict(self.block.to_dict())
        b.id = new_id()
        return b

    def instantiate_all(self, empty: bool = False) -> list[Block]:
        """The block or blocks to put on a page."""
        made = self.instantiate(empty)
        parts = made.parts() if hasattr(made, "parts") else [made]
        for part in parts:
            part.id = new_id()
        return parts

    def search_text(self) -> str:
        return "\n".join([self.name, " ".join(self.tags), self.block.search_text()])


@dataclass
class DocumentInfo:
    id: str
    title: str
    updated: float
    tags: tuple[str, ...] = ()


def clean_tags(raw: Any) -> tuple[str, ...]:
    """Tags as typed or loaded: trimmed, no repeats, a sensible number of them."""
    out: dict[str, str] = {}
    for tag in raw if isinstance(raw, (list, tuple)) else []:
        if isinstance(tag, str) and tag.strip():
            out.setdefault(tag.strip().casefold(), tag.strip()[:30])
    return tuple(out.values())[:12]


def _tags(stored: str | None) -> tuple[str, ...]:
    try:
        return clean_tags(json.loads(stored)) if stored else ()
    except (ValueError, TypeError):
        return ()


class Library:
    def __init__(self, path: str | Path = ":memory:", bus: EventBus | None = None) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.bus = bus or EventBus()
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(_migrations):
            raise RuntimeError("library was created by a newer Formwork version")
        for n in range(version, len(_migrations)):
            with self.conn:
                _migrations[n](self.conn)
                self.conn.execute(f"PRAGMA user_version = {n + 1}")

    def close(self) -> None:
        self.conn.close()

    # ---------------------------------------------------------- documents
    def save_document(self, doc: Document) -> None:
        with self.conn:
            self._keep_version(doc.id)
            self.conn.execute(
                "INSERT INTO documents(id,title,data,updated) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title,data=excluded.data,updated=excluded.updated",
                (doc.id, doc.title, json.dumps(doc.to_dict(), ensure_ascii=False), time.time()),
            )
        self.bus.emit(events.DOCUMENT_SAVED, document=doc)

    def keep_version(self, doc_id: str) -> None:
        """Keep the stored state now (before something replaces it, like restoring an old version)."""
        with self.conn:
            self._keep_version(doc_id, force=True)

    def _keep_version(self, doc_id: str, force: bool = False) -> None:
        """Before a document is overwritten, keep what it was, if the last kept state is old enough."""
        row = self.conn.execute("SELECT data, updated FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row is None:
            return
        last = self.conn.execute("SELECT saved, data FROM versions WHERE doc_id=? ORDER BY saved DESC, id DESC LIMIT 1",
                                 (doc_id,)).fetchone()
        if last is not None and (last["data"] == row["data"] or not force and row["updated"] - last["saved"] < VERSION_GAP):
            return
        self.conn.execute("INSERT INTO versions(doc_id,saved,data) VALUES(?,?,?)", (doc_id, row["updated"], row["data"]))
        self.conn.execute(
            "DELETE FROM versions WHERE doc_id=? AND id NOT IN "
            "(SELECT id FROM versions WHERE doc_id=? ORDER BY saved DESC, id DESC LIMIT ?)", (doc_id, doc_id, VERSIONS_KEPT))

    def list_versions(self, doc_id: str) -> list[tuple[int, float]]:
        """(version, when it was saved), newest first."""
        rows = self.conn.execute("SELECT id,saved FROM versions WHERE doc_id=? ORDER BY saved DESC, id DESC", (doc_id,))
        return [(r["id"], r["saved"]) for r in rows]

    def load_version(self, version: int) -> Document:
        row = self.conn.execute("SELECT data FROM versions WHERE id=?", (version,)).fetchone()
        if row is None:
            raise KeyError(version)
        return Document.from_dict(json.loads(row["data"]))

    def next_number(self, series: str) -> int:
        """The next automatic document number in a series; each is given out once."""
        with self.conn:
            self.conn.execute("INSERT INTO counters VALUES(?,1) ON CONFLICT(series) DO UPDATE SET value=value+1", (series,))
            return self.conn.execute("SELECT value FROM counters WHERE series=?", (series,)).fetchone()["value"]

    def load_document(self, doc_id: str) -> Document:
        row = self.conn.execute("SELECT data FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row is None:
            raise KeyError(doc_id)
        return Document.from_dict(json.loads(row["data"]))

    def list_documents(self) -> list[DocumentInfo]:
        rows = self.conn.execute(
            "SELECT id,title,updated,CASE WHEN json_valid(data) THEN json_extract(data,'$.meta.tags') END AS tags "
            "FROM documents ORDER BY updated DESC")
        return [DocumentInfo(r["id"], r["title"], r["updated"], _tags(r["tags"])) for r in rows]

    def delete_document(self, doc_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
            self.conn.execute("DELETE FROM versions WHERE doc_id=?", (doc_id,))
        self.bus.emit(events.DOCUMENT_DELETED, id=doc_id)

    # ---------------------------------------------------------- saved blocks
    def save_block(self, saved: SavedBlock) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO saved_blocks(id,name,type,data,tags,updated) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name,type=excluded.type,"
                "data=excluded.data,tags=excluded.tags,updated=excluded.updated",
                (saved.id, saved.name, saved.block.type, json.dumps(saved.block.to_dict(), ensure_ascii=False),
                 json.dumps(saved.tags, ensure_ascii=False), time.time()),
            )
        self.bus.emit(events.BLOCK_SAVED, saved=saved)

    @staticmethod
    def _saved(row: sqlite3.Row) -> SavedBlock:
        return SavedBlock(row["name"], block_from_dict(json.loads(row["data"])), json.loads(row["tags"]), row["id"])

    def load_block(self, block_id: str) -> SavedBlock:
        row = self.conn.execute("SELECT * FROM saved_blocks WHERE id=?", (block_id,)).fetchone()
        if row is None:
            raise KeyError(block_id)
        return self._saved(row)

    def list_blocks(self, block_type: str | None = None) -> list[SavedBlock]:
        q, args = "SELECT * FROM saved_blocks", ()
        if block_type:
            q, args = q + " WHERE type=?", (block_type,)
        return [self._saved(r) for r in self.conn.execute(q + " ORDER BY name COLLATE NOCASE", args)]

    def delete_block(self, block_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM saved_blocks WHERE id=?", (block_id,))
        self.bus.emit(events.BLOCK_DELETED, id=block_id)

    # ---------------------------------------------------------- letterheads
    def save_letterhead(self, lh: Letterhead) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO letterheads(id,name,data,updated) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name,data=excluded.data,updated=excluded.updated",
                (lh.id, lh.name, json.dumps(lh.to_dict(), ensure_ascii=False), time.time()),
            )
        self.bus.emit(events.LETTERHEAD_SAVED, letterhead=lh)

    def load_letterhead(self, lh_id: str) -> Letterhead:
        row = self.conn.execute("SELECT data FROM letterheads WHERE id=?", (lh_id,)).fetchone()
        if row is None:
            raise KeyError(lh_id)
        return Letterhead.from_dict(json.loads(row["data"]))

    def list_letterheads(self) -> list[Letterhead]:
        rows = self.conn.execute("SELECT data FROM letterheads ORDER BY name COLLATE NOCASE")
        return [Letterhead.from_dict(json.loads(r["data"])) for r in rows]

    def delete_letterhead(self, lh_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM letterheads WHERE id=?", (lh_id,))
        self.bus.emit(events.LETTERHEAD_DELETED, id=lh_id)

    # ---------------------------------------------------------- scans
    def save_scan(self, scan: Scan) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO scans(id,title,asset_id,text,langs,pages,created,edits) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title,text=excluded.text,langs=excluded.langs,pages=excluded.pages,"
                "edits=excluded.edits",
                (scan.id, scan.title, scan.asset_id, scan.text, scan.langs, scan.pages, scan.created, scan.edits),
            )
        self.bus.emit(events.SCAN_SAVED, scan=scan)

    @staticmethod
    def _scan(r: sqlite3.Row) -> Scan:
        return Scan(r["title"], r["asset_id"], r["text"], r["langs"], r["pages"], r["created"], r["id"],
                    r["edits"] if "edits" in r.keys() else "")

    def save_scan_edits(self, scan_id: str, edits: str) -> None:
        """Keep a PDF's edits (often: every few seconds while working); the search index is not touched."""
        with self.conn:
            self.conn.execute("UPDATE scans SET edits=? WHERE id=?", (edits, scan_id))

    def load_scan(self, scan_id: str) -> Scan:
        row = self.conn.execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
        if row is None:
            raise KeyError(scan_id)
        return self._scan(row)

    def list_scans(self, with_text: bool = True) -> list[Scan]:
        """`with_text=False` skips the (large) recognized text, for lists that only show titles."""
        cols = "*" if with_text else "id, title, asset_id, '' AS text, langs, pages, created, edits"
        return [self._scan(r) for r in self.conn.execute(f"SELECT {cols} FROM scans ORDER BY created DESC")]

    def delete_scan(self, scan_id: str) -> None:
        """Remove the scan and its stored original."""
        from .pdfedits import PdfEdits

        scan = self.load_scan(scan_id)
        extra = PdfEdits.from_json(scan.edits).sources() if scan.edits else set()
        with self.conn:
            self.conn.execute("DELETE FROM scans WHERE id=?", (scan_id,))
            for asset in {scan.asset_id, *extra}:  # merged-in PDFs belong to this one
                self.conn.execute("DELETE FROM assets WHERE id=?", (asset,))
        self.bus.emit(events.SCAN_DELETED, id=scan_id)

    # ---------------------------------------------------------- saved signatures
    # ------------------------------------------------------------ folders (of any kind of item)
    def folders(self, kind: str) -> dict[str, tuple[str, str | None]]:
        """{folder id: (name, parent folder id or None)}."""
        rows = self.conn.execute("SELECT id, name, parent FROM folders WHERE kind = ?", (kind,))
        return {r[0]: (r[1], r[2]) for r in rows}

    def list_folders(self, kind: str) -> list[tuple[str, str]]:
        """(id, "Outer / Inner"), in the order the tree reads."""
        every = self.folders(kind)

        def path(ident: str) -> list[str]:
            names, seen = [], set()
            while ident in every and ident not in seen:
                seen.add(ident)
                name, ident = every[ident]
                names.append(name)
            return names[::-1]

        paths = sorted(((i, path(i)) for i in every), key=lambda p: [n.lower() for n in p[1]])
        return [(i, " / ".join(names)) for i, names in paths]

    def add_folder(self, kind: str, name: str, parent: str | None = None) -> str:
        ident = new_id()
        with self.conn:
            self.conn.execute("INSERT INTO folders (id, kind, name, parent) VALUES (?, ?, ?, ?)",
                              (ident, kind, name.strip()[:80] or "Folder", parent))
        return ident

    def move_folder(self, ident: str, parent: str | None) -> bool:
        """Put a folder inside another (None: top level). Refuses to put it inside itself."""
        rows = {r[0]: (r[1], r[2]) for r in self.conn.execute("SELECT id, kind, parent FROM folders")}
        if ident not in rows or parent and (parent not in rows or rows[parent][0] != rows[ident][0]):
            return False
        at, seen = parent, set()
        while at in rows and at not in seen:
            if at == ident:
                return False
            seen.add(at)
            at = rows[at][1]
        with self.conn:
            self.conn.execute("UPDATE folders SET parent = ? WHERE id = ?", (parent, ident))
        return True

    def rename_folder(self, ident: str, name: str) -> None:
        with self.conn:
            self.conn.execute("UPDATE folders SET name = ? WHERE id = ?", (name.strip()[:80] or "Folder", ident))

    def delete_folder(self, ident: str) -> None:
        """What was in it moves up to the folder around it, or the top level."""
        row = self.conn.execute("SELECT parent FROM folders WHERE id = ?", (ident,)).fetchone()
        parent = row[0] if row else None
        with self.conn:
            if parent:
                self.conn.execute("UPDATE filed SET folder = ? WHERE folder = ?", (parent, ident))
            else:
                self.conn.execute("DELETE FROM filed WHERE folder = ?", (ident,))
            self.conn.execute("UPDATE folders SET parent = ? WHERE parent = ?", (parent, ident))
            self.conn.execute("DELETE FROM folders WHERE id = ?", (ident,))

    def move_to_folder(self, items: list[str], folder: str | None) -> None:
        with self.conn:
            for item in items:
                self.conn.execute("DELETE FROM filed WHERE item = ?", (item,))
                if folder:
                    self.conn.execute("INSERT INTO filed VALUES (?, ?)", (item, folder))

    def filing(self) -> dict[str, str]:
        """{item id: folder id}."""
        return {r[0]: r[1] for r in self.conn.execute("SELECT item, folder FROM filed")}

    def add_signature(self, name: str, mime: str, data: bytes) -> str:
        ident = new_id()
        with self.conn:
            self.conn.execute("INSERT INTO signatures VALUES(?,?,?,?,?)", (ident, name, mime, data, time.time()))
        return ident

    def list_signatures(self) -> list[tuple[str, str, str, bytes]]:
        """(id, name, mime, data), newest first."""
        rows = self.conn.execute("SELECT id,name,mime,data FROM signatures ORDER BY created DESC, rowid DESC")
        return [(r["id"], r["name"], r["mime"], bytes(r["data"])) for r in rows]

    def delete_signature(self, ident: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM signatures WHERE id=?", (ident,))

    # ---------------------------------------------------------- assets (logos, scans)
    def add_asset(self, name: str, mime: str, data: bytes) -> str:
        asset_id = new_id()
        with self.conn:
            self.conn.execute("INSERT INTO assets VALUES(?,?,?,?)", (asset_id, name, mime, data))
        return asset_id

    def put_asset(self, asset_id: str, name: str, mime: str, data: bytes) -> None:
        """Store an asset under a given id (used when importing a bundle)."""
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO assets VALUES(?,?,?,?)", (asset_id, name, mime, data))

    def get_asset(self, asset_id: str) -> tuple[str, str, bytes]:
        row = self.conn.execute("SELECT name,mime,data FROM assets WHERE id=?", (asset_id,)).fetchone()
        if row is None:
            raise KeyError(asset_id)
        return row["name"], row["mime"], bytes(row["data"])

    def delete_asset(self, asset_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM assets WHERE id=?", (asset_id,))

    # ---------------------------------------------------------- JSON import / export
    def export_bundle(self) -> dict[str, Any]:
        return {
            "formwork_bundle": BUNDLE_VERSION,
            "documents": [self.load_document(i.id).to_dict() for i in self.list_documents()],
            "blocks": [
                {"id": s.id, "name": s.name, "tags": s.tags, "block": s.block.to_dict()}
                for s in self.list_blocks()
            ],
            "letterheads": [lh.to_dict() for lh in self.list_letterheads()],
            "assets": self._bundle_assets(),
            "folders": [dict(zip(("id", "kind", "name", "parent"), r))
                        for r in self.conn.execute("SELECT id, kind, name, parent FROM folders")],
            "filed": self.filing(),
        }  # scans hold large binary originals and are not part of the JSON bundle

    def _bundle_assets(self) -> list[dict[str, str]]:
        """Letterhead logos travel with the bundle, so an imported letterhead keeps its logo."""
        import base64

        out = []
        for asset in dict.fromkeys(a for lh in self.list_letterheads() for a in lh.assets()):
            try:
                name, mime, data = self.get_asset(asset)
            except KeyError:
                continue
            out.append({"id": asset, "name": name, "mime": mime, "data": base64.b64encode(data).decode("ascii")})
        return out

    def import_bundle(self, data: dict[str, Any]) -> int:
        """Upsert everything in the bundle (same id replaces). Returns number of items."""
        if not isinstance(data, dict) or not isinstance(data.get("formwork_bundle"), int):
            raise ValueError("this is not a Formwork export")
        if data["formwork_bundle"] > BUNDLE_VERSION:
            raise ValueError("bundle was created by a newer Formwork version")

        def items(key: str) -> list:
            v = data.get(key, [])
            return v if isinstance(v, list) else []

        import base64

        for a in items("assets"):  # before letterheads, which refer to them
            try:
                if isinstance(a["id"], str) and a["mime"] in ("image/png", "image/jpeg", "image/svg+xml", "image/webp"):
                    self.put_asset(a["id"], str(a.get("name", "logo")), a["mime"], base64.b64decode(a["data"], validate=True))
            except (KeyError, TypeError, ValueError):
                continue
        n = 0
        for d in items("documents"):
            try:
                self.save_document(Document.from_dict(d))
            except (ValueError, TypeError, AttributeError):
                continue  # skip a damaged item, keep the rest
            n += 1
        for b in items("blocks"):
            try:
                tags = b.get("tags", [])
                name = b["name"] if isinstance(b["name"], str) and b["name"] else "Imported block"
                ident = b.get("id") if isinstance(b.get("id"), str) and b.get("id") else new_id()
                self.save_block(SavedBlock(name, block_from_dict(b["block"]),
                                           [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else [], ident))
            except (ValueError, TypeError, AttributeError, KeyError):
                continue
            n += 1
        for lh in items("letterheads"):
            try:
                self.save_letterhead(Letterhead.from_dict(lh))
            except (ValueError, TypeError, AttributeError):
                continue
            n += 1
        inside: dict[str, str] = {}
        with self.conn:
            for f in items("folders"):
                try:
                    ident, kind, name, parent = f["id"], f["kind"], f["name"], f.get("parent")
                except (KeyError, TypeError, AttributeError):
                    continue
                if not all(isinstance(v, str) and v for v in (ident, kind, name)):
                    continue
                self.conn.execute("INSERT OR REPLACE INTO folders (id, kind, name) VALUES (?, ?, ?)",
                                  (ident, kind, name[:80]))
                if isinstance(parent, str):
                    inside[ident] = parent
        for ident, parent in inside.items():  # once all exist; move_folder refuses loops
            self.move_folder(ident, parent)
        filed = data.get("filed")
        for item, folder in (filed.items() if isinstance(filed, dict) else []):
            if isinstance(folder, str) and self.conn.execute("SELECT 1 FROM folders WHERE id = ?", (folder,)).fetchone():
                self.move_to_folder([item], folder)
        return n

    def export_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.export_bundle(), ensure_ascii=False, indent=2), encoding="utf-8")

    def import_json(self, path: str | Path) -> int:
        return self.import_bundle(json.loads(Path(path).read_text(encoding="utf-8")))
