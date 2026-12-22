"""User settings: a small JSON file in the XDG config dir. No GTK."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from . import paths

DEFAULT_SEED = "53dbb0"
SCHEMES = ("system", "light", "dark")
SIZES = ("compact", "default", "large")


@dataclass
class Settings:
    seed: str = DEFAULT_SEED  # accent colour, six hex digits
    scheme: str = "system"  # system | light | dark
    palette: str = "generated"  # "generated" from the accent, or a colour scheme in ui/theme.PRESETS
    size: str = "default"  # compact | default | large
    reduce_motion: str = ""  # "1" turns animations off
    locale: str = "en"  # default locale for new documents
    ui_language: str = ""  # interface language: "" = the system's, else a code of i18n.LANGUAGES
    ocr_langs: str = "ron+eng"  # Tesseract languages, "+"-joined
    guides: str = ""  # "0" hides the margin, hole and fold guides on screen
    ocr_quality: str = "standard"  # "standard" or "best" (large language files)
    ocr_mode: str = "auto"  # how to read: "auto", "mixed" (all of ocr_langs), or one language code
    open_docs: str = ""  # ids of the documents open in tabs, comma-separated (restored at start)
    active_doc: str = ""  # the tab that was selected
    closed_folders: str = ""  # ids of collapsed folders in the library panel, comma-separated
    sidebar_hidden: str = ""  # "0" when the library panel is shown (hidden by default, like Office)
    sidebar_width: str = ""  # pixels, set by dragging the library panel's edge
    panel_width: str = ""  # the same for the preview / spelling panel

    @classmethod
    def path(cls) -> Path:
        return paths.config_dir() / "settings.json"

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        try:
            data = json.loads((path or cls.path()).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        known = cls.__dataclass_fields__
        s = cls(**{k: v for k, v in data.items() if k in known and isinstance(v, str)})
        if s.scheme not in SCHEMES:
            s.scheme = "system"
        if s.size not in SIZES:
            s.size = "default"
        return s

    def save(self, path: Path | None = None) -> None:
        p = path or self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")  # write then rename, so a crash can't leave half a file
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(p)
