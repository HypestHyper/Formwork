"""XDG-based locations. No hardcoded absolute paths (Flatpak/AppImage friendly)."""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR = "formwork"


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    base = Path(value) if value and os.path.isabs(value) else Path.home() / default
    return base / APP_DIR


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def cache_dir() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache")


def default_library_path() -> Path:
    return data_dir() / "library.db"
