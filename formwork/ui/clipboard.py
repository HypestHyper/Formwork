"""Copy and paste of pictures, shapes and blocks, within and between documents, through the system
clipboard under a type of our own (so other apps are not handed junk)."""

from __future__ import annotations

import json
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib  # noqa: E402

MIME = "application/x-formwork+json"
LIMIT = 8_000_000


def copy(kind: str, data: dict, text: str = "") -> None:
    payload = json.dumps({"kind": kind, "data": data}).encode()
    offers = [Gdk.ContentProvider.new_for_bytes(MIME, GLib.Bytes.new(payload))]
    if text.strip():
        offers.append(Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8", GLib.Bytes.new(text.encode())))
    Gdk.Display.get_default().get_clipboard().set_content(Gdk.ContentProvider.new_union(offers))


def holds_object() -> bool:
    return Gdk.Display.get_default().get_clipboard().get_formats().contain_mime_type(MIME)


def read(done: Callable[[str, dict], None]) -> None:
    """Call `done(kind, data)` with what was copied. The data is cleaned by whoever receives it."""
    def got(clipboard, result) -> None:
        try:
            stream, _mime = clipboard.read_finish(result)
        except GLib.Error:
            return
        sink = Gio.MemoryOutputStream.new_resizable()

        def collected(out, res) -> None:
            try:
                out.splice_finish(res)
                found = json.loads(bytes(sink.steal_as_bytes().get_data() or b"")[:LIMIT])
                kind, data = found["kind"], found["data"]
            except (GLib.Error, ValueError, KeyError, TypeError):
                return
            if isinstance(data, dict):
                done(kind, data)

        sink.splice_async(stream, Gio.OutputStreamSpliceFlags.CLOSE_SOURCE | Gio.OutputStreamSpliceFlags.CLOSE_TARGET,
                          GLib.PRIORITY_DEFAULT, None, collected)

    Gdk.Display.get_default().get_clipboard().read_async([MIME], GLib.PRIORITY_DEFAULT, None, got)
