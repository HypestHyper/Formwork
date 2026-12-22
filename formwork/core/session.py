"""Editing session: one open document with undo/redo, structure operations and dirty tracking.

GTK-free. Editors mutate blocks in place and call ``changed(key)``; structural operations
(add/remove/move blocks and pages) go through this class. Undo works on whole-document
snapshots, which is simple and robust for documents of this size.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from .blocks import GroupBlock
from .library import Library, SavedBlock
from .model import Block, Document, Page, block_from_dict, new_id

Listener = Callable[[str], None]  # kind: "content" (edited in place) | "structure" (rebuild views)


class EditSession:
    def __init__(
        self,
        doc: Document,
        *,
        library: Library | None = None,
        clock: Callable[[], float] = time.monotonic,
        coalesce_s: float = 1.0,
        max_undo: int = 200,
    ) -> None:
        self.doc = doc
        self.library = library
        self.dirty = False
        self._clock = clock
        self._coalesce_s = coalesce_s
        self._max_undo = max_undo
        self._undo: list[dict[str, Any]] = []
        self._redo: list[dict[str, Any]] = []
        self._last = doc.to_dict()
        self._last_key: str | None = None
        self._last_t = float("-inf")
        self._listeners: list[Listener] = []

    # ------------------------------------------------------------ events
    def subscribe(self, fn: Listener) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def _notify(self, kind: str) -> None:
        for fn in list(self._listeners):
            fn(kind)

    # ------------------------------------------------------------ recording
    def _record(self, key: str | None) -> bool:
        snap = self.doc.to_dict()
        if snap == self._last:
            return False
        now = self._clock()
        merge = key is not None and key == self._last_key and now - self._last_t < self._coalesce_s
        if not merge:
            self._undo.append(self._last)
            del self._undo[: -self._max_undo]
            self._redo.clear()
        self._last, self._last_key, self._last_t = snap, key, now
        self.dirty = True
        return True

    def changed(self, key: str | None = None) -> None:
        """Call after editing the document in place. Edits with the same `key` in quick
        succession (typing in one field) become one undo step."""
        if self._record(key):
            self._notify("content")

    def _structural(self) -> None:
        self._record(None)
        self._notify("structure")

    # ------------------------------------------------------------ undo / redo
    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def _restore(self, snap: dict[str, Any]) -> None:
        self.doc = Document.from_dict(snap)
        self._last, self._last_key, self._last_t = snap, None, float("-inf")
        self.dirty = True
        self._notify("structure")

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._last)
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._last)
        self._restore(self._redo.pop())
        return True

    def replace_document(self, other: Document) -> None:
        """Take on another state of this document (a version from history), as one undo step."""
        other.id = self.doc.id
        self.doc = other
        self._structural()

    # ------------------------------------------------------------ structure
    def locate(self, block: Block) -> tuple[int, int]:
        for pi, page in enumerate(self.doc.pages):
            for bi, b in enumerate(page.blocks):
                if b is block or b.id == block.id:
                    return pi, bi
        raise KeyError(block.id)

    def add_block(self, block: Block, page: int = -1, index: int | None = None) -> Block:
        pg = self.doc.pages[page]
        pg.blocks.insert(len(pg.blocks) if index is None else index, block)
        self._structural()
        return block

    def insert_after(self, anchor: Block, block: Block) -> Block:
        pi, bi = self.locate(anchor)
        self.doc.pages[pi].blocks.insert(bi + 1, block)
        self._structural()
        return block

    def replace_block(self, old: Block, new: Block) -> Block:
        """Put `new` where `old` is (a paragraph turned into a heading, say), as one undo step."""
        pi, bi = self.locate(old)
        self.doc.pages[pi].blocks[bi] = new
        self._structural()
        return new

    def remove_block(self, block: Block) -> None:
        pi, bi = self.locate(block)
        del self.doc.pages[pi].blocks[bi]
        self._structural()

    def move_block(self, block: Block, delta: int) -> bool:
        """Move within its page. Returns False at the edge."""
        pi, bi = self.locate(block)
        blocks = self.doc.pages[pi].blocks
        nj = bi + delta
        if not 0 <= nj < len(blocks):
            return False
        blocks[bi], blocks[nj] = blocks[nj], blocks[bi]
        self._structural()
        return True

    def duplicate_block(self, block: Block) -> Block:
        copy = block_from_dict(block.to_dict())
        copy.id = new_id()
        return self.insert_after(block, copy)

    def add_page(self, after: int | None = None) -> Page:
        page = Page()
        idx = len(self.doc.pages) if after is None else after + 1
        self.doc.pages.insert(idx, page)
        self._structural()
        return page

    def page_break(self, block: Block, at: int | None = None, filler: Block | None = None) -> Block | None:
        """Word's page break (Ctrl+Enter): what follows `block` starts a new page. With `at`, a paragraph is
        cut at that character first and its second half starts the new page. Returns the first block of the
        new page; when nothing follows, `filler` (an empty paragraph, say) or None and an empty page."""
        pi, bi = self.locate(block)
        blocks = self.doc.pages[pi].blocks
        text = getattr(block, "text", None)
        if at is not None and isinstance(text, str) and isinstance(getattr(block, "runs", None), list) and 0 < at < len(text):
            second = block_from_dict(block.to_dict())
            second.id = new_id()
            head, tail = text[:at].rstrip("\n "), text[at:]  # the break takes the line end / space at the cut
            runs = block.runs
            block.text, block.runs = head, [[s, min(e, len(head)), k] for s, e, k in runs if s < len(head)]
            cut = at + (len(tail) - len(tail.lstrip("\n ")))
            second.text = tail.lstrip("\n ")
            second.runs = [[max(0, s - cut), e - cut, k] for s, e, k in runs if e > cut]
            blocks.insert(bi + 1, second)
        rest = blocks[bi + 1:] or ([filler] if filler is not None else [])
        del blocks[bi + 1:]
        self.doc.pages.insert(pi + 1, Page(rest))
        self._structural()
        return rest[0] if rest else None

    def remove_page(self, index: int, sheets: tuple[int, int] | None = None) -> bool:
        """`sheets` = (first printed sheet, how many) of that page, when the view knows them: what was put on
        those sheets goes too, and what is on later ones moves up."""
        if len(self.doc.pages) <= 1:
            return False
        del self.doc.pages[index]
        if sheets:
            first, count = sheets
            gone = range(first, first + count)
            self.doc.pictures = [{**p, "sheet": p["sheet"] - count if p["sheet"] >= first + count else p["sheet"]}
                                 for p in self.doc.pictures if p["sheet"] not in gone]
            layout = self.doc.layout
            layout.pages = {(k if k == "all" or int(k) < first else str(int(k) - count)): v
                            for k, v in layout.pages.items() if k == "all" or int(k) not in gone}
            layout.unnumbered = [n if n < first else n - count for n in layout.unnumbered if n not in gone]
        self._structural()
        return True

    # ------------------------------------------------------------ saving
    def save(self) -> None:
        if self.library is not None and self.dirty:
            self.library.save_document(self.doc)
        self.dirty = False


class BlockSession(EditSession):
    """Edits a saved block on a page of its own. Saving writes the block, not a document."""

    def __init__(self, saved: SavedBlock | None, library: Library, name: str = "New block", locale: str = "en") -> None:
        block = saved.block if saved else None
        parts = [] if block is None else block.parts() if isinstance(block, GroupBlock) else [block]
        doc = Document(title=saved.name if saved else name, pages=[Page(parts)], locale=locale)
        super().__init__(doc, library=library)
        self.saved_id = saved.id if saved else new_id()
        self.tags = list(saved.tags) if saved else []
        self.deleted = False

    def save(self) -> None:
        blocks = list(self.doc.blocks())
        if self.library is not None and self.dirty and blocks and not self.deleted:  # nothing yet: nothing to keep
            block = blocks[0] if len(blocks) == 1 else GroupBlock(blocks=[b.to_dict() for b in blocks])
            self.library.save_block(SavedBlock(self.doc.title, block, self.tags, self.saved_id))
        self.dirty = False
