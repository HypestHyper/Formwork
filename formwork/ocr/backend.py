"""OCR backends. The default calls the `tesseract` command line tool (no Python dependency)."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from ..i18n import _


class OcrError(Exception):
    """A problem the user can act on (message is shown as-is)."""


@dataclass
class OcrWord:
    """One recognized word with its box in the image the backend was given (pixels, top-left origin)."""

    text: str
    x: int
    y: int
    w: int
    h: int
    conf: float = 100.0
    block: int = 0
    par: int = 0
    line: int = 0

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


class OcrBackend(Protocol):
    def available(self) -> bool: ...
    def pick_languages(self, wanted: str) -> str: ...
    def recognize(self, image: bytes, langs: str) -> str: ...
    def recognize_words(self, image: bytes, langs: str) -> list[OcrWord]: ...


INSTALL_HINT = (
    _("Open Preferences and use “Download” next to the language, or install it with your package manager, e.g. "
    "tesseract-data-ron (Arch), tesseract-ocr-ron (Debian/Ubuntu), tesseract-langpack-ron (Fedora).")
)


class TesseractCli:
    def __init__(self, binary: str = "tesseract", timeout: float = 180.0) -> None:
        self.binary, self.timeout = binary, timeout
        self._langs: set[str] | None = None
        self._system: set[str] = set()
        self._system_dir: Path | None = None
        self.best = False  # prefer the large, more accurate language files where they are installed

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def refresh(self) -> None:
        """Forget what's installed (after downloading or removing a language)."""
        self._langs = None

    def languages(self) -> set[str]:
        """Installed recognition languages: the system's plus the ones downloaded into Formwork's folder."""
        if self._langs is None:
            if not self.available():
                raise OcrError(_("Tesseract isn't installed. Install the `tesseract` package to read scans."))
            r = subprocess.run([self.binary, "--list-langs"], capture_output=True, text=True, timeout=30)
            text = r.stdout or r.stderr
            head, *lines = text.splitlines()
            m = re.search(r'"([^"]+)"', head)  # 'List of available languages in "/usr/share/tessdata/" (2):'
            self._system_dir = Path(m.group(1)) if m else None
            self._system = {l.strip() for l in lines if l.strip() and l.strip() != "osd"}
            from .tessdata import user_languages

            from .tessdata import BEST

            self._langs = self._system | user_languages() | user_languages(BEST)
        return self._langs

    def _dir_args(self, langs: str) -> list[str]:
        """`--tessdata-dir` only when a needed language lives in one of Formwork's own folders."""
        codes = [c for c in langs.split("+") if c]
        self.languages()
        from .tessdata import BEST, merged_dir, user_languages

        large = self.best and bool(set(codes) & user_languages(BEST))
        if not large and all(c in self._system for c in codes):
            return []
        return ["--tessdata-dir", str(merged_dir(codes, self._system_dir, large))]

    def pick_languages(self, wanted: str) -> str:
        """Keep the wanted languages ('ron+eng') that are installed. Raises if none are."""
        have = self.languages()
        want = [l for l in wanted.split("+") if l]
        use = [l for l in want if l in have]
        if not use:
            raise OcrError(_("No OCR language data for “{wanted}”. {INSTALL_HINT}").format(wanted=wanted, INSTALL_HINT=INSTALL_HINT))
        return "+".join(use)

    def recognize(self, image: bytes, langs: str) -> str:
        try:
            r = subprocess.run([self.binary, "stdin", "stdout", *self._dir_args(langs), "-l", langs], input=image,
                               capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise OcrError(_("Reading the scan took too long and was stopped.")) from None
        except OSError as e:
            raise OcrError(_("Can't run Tesseract: {strerror}").format(strerror=e.strerror)) from None
        if r.returncode != 0:
            detail = r.stderr.decode("utf-8", "replace").strip().splitlines()
            raise OcrError(_("Tesseract failed") + (f": {detail[0]}" if detail else "."))
        return _letters(r.stdout.decode("utf-8", "replace"), langs)

    def recognize_words(self, image: bytes, langs: str) -> list[OcrWord]:
        """Words with positions (Tesseract's TSV output): what turning a picture into a form needs."""
        try:
            r = subprocess.run([self.binary, "stdin", "stdout", *self._dir_args(langs), "-l", langs, "--psm", "3", "tsv"],
                               input=image, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise OcrError(_("Reading the picture took too long and was stopped.")) from None
        except OSError as e:
            raise OcrError(_("Can't run Tesseract: {strerror}").format(strerror=e.strerror)) from None
        if r.returncode != 0:
            detail = r.stderr.decode("utf-8", "replace").strip().splitlines()
            raise OcrError(_("Tesseract failed") + (f": {detail[0]}" if detail else "."))
        return parse_tsv(_letters(r.stdout.decode("utf-8", "replace"), langs))


_ROMANIAN = str.maketrans("şţŞŢ", "șțȘȚ")


def _letters(text: str, langs: str) -> str:
    """Tesseract's Romanian data gives s and t with a cedilla; Romanian writes them with a comma below."""
    return text.translate(_ROMANIAN) if "ron" in langs.split("+") else text


def parse_tsv(tsv: str) -> list[OcrWord]:
    words = []
    for row in tsv.splitlines()[1:]:
        parts = row.split("\t")
        if len(parts) < 12 or parts[0] != "5":  # level 5 = word
            continue
        text = parts[11].strip()
        try:
            conf = float(parts[10])
            if not text or conf < 0:
                continue
            words.append(OcrWord(text, int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9]), conf,
                                 int(parts[2]), int(parts[3]), int(parts[4])))
        except ValueError:
            continue
    return words
