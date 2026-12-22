"""Copies of the whole library, made automatically, and getting documents back out of them."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .library import Library

KEEP = 14
NAME = "library-%Y-%m-%d-%H%M%S.db"


def list_backups(folder: Path) -> list[Path]:
    """Newest first."""
    return sorted(folder.glob("library-*.db"), reverse=True) if folder.is_dir() else []


def back_up(library: Library, folder: Path, keep: int = KEEP, now: float | None = None) -> Path:
    """A consistent copy, even while the app is writing."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime(NAME, time.localtime(now))
    partial = path.with_suffix(".part")
    target = sqlite3.connect(str(partial))
    try:
        library.conn.backup(target)
    finally:
        target.close()
    partial.replace(path)
    days: dict[str, int] = {}
    for old in list_backups(folder):  # newest first: up to `keep` days, and a few of each day
        day = old.stem[len("library-"):len("library-") + 10]
        days[day] = days.get(day, 0) + 1
        if list(days).index(day) >= keep or days[day] > 3:
            old.unlink(missing_ok=True)
    return path


def back_up_if_due(library: Library, folder: Path, hours: float = 20.0) -> Path | None:
    """Once a day or so, and only when there is something to keep."""
    if not (library.list_documents() or library.list_letterheads() or library.list_blocks()
            or library.list_scans(with_text=False) or library.list_signatures()):
        return None
    newest = next(iter(list_backups(folder)), None)
    if newest is not None and time.time() - newest.stat().st_mtime < hours * 3600:
        return None
    return back_up(library, folder)


def documents_in(path: Path) -> list[tuple[str, str, float]]:
    """(id, title, when changed) of the documents in a backup."""
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return list(conn.execute("SELECT id,title,updated FROM documents ORDER BY updated DESC"))
    finally:
        conn.close()


def recover(library: Library, path: Path, doc_id: str) -> str:
    """Bring one document back as a new copy, so nothing present is overwritten. Returns its id."""
    import json

    from .model import Document, new_id

    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT data FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row is None:
            raise KeyError(doc_id)
        doc = Document.from_dict(json.loads(row[0]))
        doc.id = new_id()
        doc.title = f"{doc.title} (recovered)"
        if doc.letterhead_id:
            try:
                library.load_letterhead(doc.letterhead_id)
            except KeyError:
                found = conn.execute("SELECT data FROM letterheads WHERE id=?", (doc.letterhead_id,)).fetchone()
                if found:
                    from .model import Letterhead

                    template = Letterhead.from_dict(json.loads(found[0]))
                    for asset in template.assets():
                        stored = conn.execute("SELECT name,mime,data FROM assets WHERE id=?", (asset,)).fetchone()
                        if stored:
                            library.put_asset(asset, *stored)
                    library.save_letterhead(template)
    finally:
        conn.close()
    library.save_document(doc)
    return doc.id
