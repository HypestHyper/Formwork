"""Tiny synchronous event bus. Core emits; index/preview/UI subscribe."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

Handler = Callable[..., None]

# Event names used by the core.
DOCUMENT_SAVED = "document-saved"
DOCUMENT_DELETED = "document-deleted"
BLOCK_SAVED = "block-saved"
BLOCK_DELETED = "block-deleted"
LETTERHEAD_SAVED = "letterhead-saved"
LETTERHEAD_DELETED = "letterhead-deleted"


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event: str, handler: Handler) -> Callable[[], None]:
        """Register handler; returns an unsubscribe function."""
        self._handlers[event].append(handler)

        def unsubscribe() -> None:
            if handler in self._handlers[event]:
                self._handlers[event].remove(handler)

        return unsubscribe

    def emit(self, event: str, **payload: Any) -> None:
        for handler in list(self._handlers[event]):
            handler(**payload)
SCAN_SAVED = "scan-saved"
SCAN_DELETED = "scan-deleted"
