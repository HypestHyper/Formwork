"""Tesseract language data the user can download without root: kept in Formwork's own data folder.

Two grades: "standard" (tesseract-ocr/tessdata_fast, small) and "best" (tessdata_best, 3-5 times larger and
noticeably more accurate). Files come from those repositories at a pinned commit and are checked against
SHA-256 checksums, so what gets installed is exactly what was reviewed. Works inside Flatpak too.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import paths
from .backend import OcrError
from ..i18n import _

COMMIT = "87416418657359cb625c412a48b6e1d6d41c29bd"
URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{commit}/{code}.traineddata"
BEST_COMMIT = "e12c65a915945e4c28e237a9b52bc4a8f39a0cec"
BEST_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/{commit}/{code}.traineddata"
STANDARD, BEST = "standard", "best"
CHUNK = 64 * 1024


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    size: int      # bytes
    sha256: str


LANGUAGES: dict[str, Language] = {l.code: l for l in (
    Language("ron", _("Romanian"), 2376323, "9adfde6b51ba4b97efd10ea37c3070fd3fc2bad7815e81f5c3c198cd96216cc9"),
    Language("eng", _("English"), 4113088, "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    Language("fra", _("French"), 1130365, "ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca"),
    Language("deu", _("German"), 1525436, "19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d"),
    Language("hun", _("Hungarian"), 5296273, "35067e7cfe102dcdc953f9a758fdfaa6296b17a1ee6d874ee780fa306430b9fb"),
    Language("spa", _("Spanish"), 2294433, "6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464"),
    Language("ita", _("Italian"), 2701314, "b8f89e1e785118dac4d51ae042c029a64edb5c3ee42ef73027a6d412748d8827"),
    Language("pol", _("Polish"), 4765518, "c4476cdbc0e33d898d32345122b7be1cbf85ace15f920f06c7714756e1ef79b2"),
)}


# code -> (bytes, sha256) of the large files
BEST_FILES: dict[str, tuple[int, str]] = {
    "ron": (9595755, "93588d7e59a28fad7920db07767345438ee5eeefa3c5f20541dfb9ad083a6d2e"),
    "eng": (15400601, "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba"),
    "fra": (3972885, "907743d98915c91a3906dfbf6e48b97598346698fe53aaa797e1a064ffcac913"),
    "deu": (8628461, "8407331d6aa0229dc927685c01a7938fc5a641d1a9524f74838cdac599f0d06e"),
    "hun": (12350405, "08786ad5fe25d502d1cfcdf606ba215f320409a1630109582fa1a38d93b3e32d"),
    "spa": (13570187, "e2c1ffdad8b30f26c45d4017a9183d3a7f9aa69e59918be4f88b126fac99ab2c"),
    "ita": (8863635, "8df9c89176fb93f56bf4b2d4ede04c01c1f31d4b7697fbd76cc336df700f3f38"),
    "pol": (11978867, "e80cc4cefbdface06e9223f43f089556b9dcf104020fbc0a200f6863c57d4405"),
}


def user_dir(quality: str = STANDARD) -> Path:
    return paths.data_dir() / ("tessdata-best" if quality == BEST else "tessdata")


def user_languages(quality: str = STANDARD) -> set[str]:
    d = user_dir(quality)
    return {p.stem for p in d.glob("*.traineddata")} if d.is_dir() else set()


def _os_ids() -> str:
    ident = ""
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith(("ID=", "ID_LIKE=")):
                ident += " " + line.split("=", 1)[1].strip('"').lower()
    except OSError:
        pass
    return ident


def distro_command(code: str) -> str | None:
    """The package-manager command for this language on the user's distribution, if we know it."""
    ident = _os_ids()
    if "arch" in ident:
        return f"sudo pacman -S tesseract-data-{code}"
    if "debian" in ident or "ubuntu" in ident:
        return f"sudo apt install tesseract-ocr-{code}"
    if "fedora" in ident or "rhel" in ident:
        return f"sudo dnf install tesseract-langpack-{code}"
    return None


def download(
    code: str,
    progress: Callable[[int, int], None] | None = None,
    opener: Callable[..., object] = urllib.request.urlopen,
    quality: str = STANDARD,
) -> Path:
    """Fetch one language into the user folder (atomically) and verify it. Raises OcrError with a plain message."""
    lang = LANGUAGES.get(code)
    if lang is None:
        raise OcrError(_("“{code}” isn't in the download list.").format(code=code))
    size, checksum, url = lang.size, lang.sha256, URL.format(commit=COMMIT, code=code)
    if quality == BEST:
        if code not in BEST_FILES:
            raise OcrError(_("There is no best-quality file for “{code}” in the download list.").format(code=code))
        (size, checksum), url = BEST_FILES[code], BEST_URL.format(commit=BEST_COMMIT, code=code)
    dest_dir = user_dir(quality)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, tmp = dest_dir / f"{code}.traineddata", dest_dir / f".{code}.traineddata.part"
    digest, done = hashlib.sha256(), 0
    try:
        with opener(url, timeout=30) as resp, open(tmp, "wb") as out:  # type: ignore[attr-defined]
            while chunk := resp.read(CHUNK):
                digest.update(chunk)
                out.write(chunk)
                done += len(chunk)
                if done > size * 1.5:
                    raise OcrError(_("The download is larger than expected, so it was stopped."))
                if progress:
                    progress(done, size)
        if digest.hexdigest() != checksum:
            raise OcrError(_("The downloaded {name} data didn't match its checksum, so it was discarded.").format(name=lang.name))
        os.replace(tmp, dest)
    except urllib.error.URLError as e:
        raise OcrError(_("Can't reach the download server ({value}). Check your connection, or install the language with your package manager.").format(value=getattr(e, 'reason', e))) from None
    except OSError as e:
        raise OcrError(_("Can't save {name}: {value}").format(name=lang.name, value=e.strerror or e)) from None
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def remove(code: str) -> None:
    for quality in (STANDARD, BEST):
        (user_dir(quality) / f"{code}.traineddata").unlink(missing_ok=True)


_merge_lock = threading.Lock()


def merged_dir(codes: list[str], system_dir: Path | None, best: bool = False) -> Path:
    """A folder holding every needed language (from the system's tessdata and ours), plus Tesseract's configs,
    for `--tessdata-dir`. Tesseract can only look in one folder, so we symlink the pieces together."""
    # one folder per set of languages, built aside and moved into place: two readings may run at once
    tag = "-".join(sorted(codes))[:80] + ("-best" if best else "")
    out = paths.cache_dir() / f"tessdata-{tag}"
    out.parent.mkdir(parents=True, exist_ok=True)
    building = Path(tempfile.mkdtemp(prefix="tessdata-new-", dir=out.parent))
    first = (user_dir(BEST),) if best else ()  # then the standard ones for languages without a large file
    sources = [d for d in (*first, user_dir(), system_dir) if d is not None and d.is_dir()]
    for name in [f"{c}.traineddata" for c in [*codes, "osd"]] + ["configs", "tessconfigs"]:
        for d in sources:
            src = d / name
            if src.exists():
                (building / name).symlink_to(src.resolve())
                break
    with _merge_lock:
        old = out.with_name(out.name + ".old")
        shutil.rmtree(old, ignore_errors=True)
        if out.exists() and sorted(p.name for p in out.iterdir()) == sorted(p.name for p in building.iterdir()) \
                and all((out / p.name).resolve() == p.resolve() for p in building.iterdir()):
            shutil.rmtree(building, ignore_errors=True)  # already as wanted: leave it for whoever is using it
        else:
            if out.exists():
                out.rename(old)
            building.rename(out)
            shutil.rmtree(old, ignore_errors=True)
    return out
