"""Spelling dictionaries: every Hunspell dictionary in the LibreOffice collection (downloaded on request and
verified), the ones already installed on the system, and any .dic/.aff pair the user adds."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import paths
from ..ocr.backend import OcrError
from .hunspell import Dictionary
from .names import display_name, language_code

CATALOG_FILE = Path(__file__).parent / "data" / "catalog.json"
RAW = "https://raw.githubusercontent.com/{repo}/{commit}/{path}.{ext}"
CHUNK = 64 * 1024
SYSTEM_DIRS = ("/usr/share/hunspell", "/usr/share/myspell", "/usr/share/myspell/dicts", "/usr/local/share/hunspell",
               "/app/share/hunspell", "/run/host/usr/share/hunspell")
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$")
PREFERRED = {"en": "en_US", "pt": "pt_BR", "es": "es_ES", "de": "de_DE_frami", "fr": "fr", "nl": "nl_NL", "ro": "ro_RO"}


class SpellingError(OcrError):
    """Something the user can act on; the message is shown as it is."""


@dataclass(frozen=True)
class DictEntry:
    id: str
    name: str
    source: str            # "downloaded" | "system" | "yours" | "available"
    size: int              # bytes on disk, or bytes to download
    dic: Path | None = None
    aff: Path | None = None

    @property
    def installed(self) -> bool:
        return self.dic is not None


_catalog_cache: dict | None = None


def catalog() -> dict:
    global _catalog_cache
    if _catalog_cache is None:
        _catalog_cache = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    return _catalog_cache


def user_dir() -> Path:
    return paths.data_dir() / "dictionaries"


def system_dirs() -> list[Path]:
    extra = [Path(d) / "hunspell" for d in os.environ.get("XDG_DATA_DIRS", "").split(":") if d]
    return [p for p in dict.fromkeys([*map(Path, SYSTEM_DIRS), *extra]) if p.is_dir()]


def _pairs(directory: Path) -> dict[str, tuple[Path, Path]]:
    out = {}
    if directory.is_dir():
        for dic in sorted(directory.glob("*.dic")):
            aff = dic.with_suffix(".aff")
            if aff.exists() and SAFE_ID.match(dic.stem):
                out[dic.stem] = (dic, aff)
    return out


def installed() -> dict[str, tuple[Path, Path, str]]:
    """id -> (dic, aff, source). Dictionaries the user added or downloaded win over system ones."""
    found: dict[str, tuple[Path, Path, str]] = {}
    for d in system_dirs():
        for ident, (dic, aff) in _pairs(d).items():
            found.setdefault(ident, (dic, aff, "system"))
    cat = catalog()["entries"]
    for ident, (dic, aff) in _pairs(user_dir()).items():
        found[ident] = (dic, aff, "downloaded" if ident in cat else "yours")
    return found


def entries() -> list[DictEntry]:
    """Everything the user could use: installed first (any source), then what can be downloaded."""
    have = installed()
    out = [DictEntry(i, display_name(i), src, dic.stat().st_size + aff.stat().st_size, dic, aff)
           for i, (dic, aff, src) in have.items()]
    for ident, e in catalog()["entries"].items():
        if ident not in have:
            out.append(DictEntry(ident, display_name(ident), "available", e["dic"][0] + e["aff"][0]))
    return sorted(out, key=lambda e: (not e.installed, e.name.lower(), e.id))


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def download(ident: str, progress: Callable[[int, int], None] | None = None,
             opener: Callable[..., object] = urllib.request.urlopen) -> None:
    """Fetch one dictionary from the pinned LibreOffice repo, check both files against their git hashes, install."""
    cat = catalog()
    e = cat["entries"].get(ident)
    if e is None:
        raise SpellingError(f"“{ident}” isn't in the dictionary list.")
    total = e["dic"][0] + e["aff"][0]
    done = 0
    dest = user_dir()
    dest.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Path, Path]] = []
    try:
        for ext in ("aff", "dic"):
            size, sha = e[ext]
            tmp, final = dest / f".{ident}.{ext}.part", dest / f"{ident}.{ext}"
            chunks = []
            with opener(RAW.format(repo=cat["repo"], commit=cat["commit"], path=e["path"], ext=ext), timeout=30) as resp:  # type: ignore[attr-defined]
                while chunk := resp.read(CHUNK):
                    chunks.append(chunk)
                    done += len(chunk)
                    if sum(map(len, chunks)) > size * 1.2 + 1024:
                        raise SpellingError("The download is larger than expected, so it was stopped.")
                    if progress:
                        progress(min(done, total), total)
            data = b"".join(chunks)
            if git_blob_sha1(data) != sha:
                raise SpellingError(f"The downloaded {display_name(ident)} dictionary didn't match its checksum, so it was discarded.")
            tmp.write_bytes(data)
            staged.append((tmp, final))
        for tmp, final in staged:  # only now that both files verified
            os.replace(tmp, final)
    except urllib.error.URLError as err:
        raise SpellingError(f"Can't reach the download server ({getattr(err, 'reason', err)}). Check your connection.") from None
    except OSError as err:
        raise SpellingError(f"Can't save the dictionary: {err.strerror or err}") from None
    finally:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        for p in dest.glob(f".{ident}.*.part"):
            p.unlink(missing_ok=True)
    _loaded.pop(ident, None)


def import_files(dic: Path, aff: Path | None = None) -> str:
    """Add a dictionary the user has: a .dic and its .aff (looked for next to it when not given)."""
    dic = Path(dic)
    aff = Path(aff) if aff else dic.with_suffix(".aff")
    if not dic.is_file() or not aff.is_file():
        raise SpellingError("Choose a Hunspell dictionary: a .dic file with its .aff file next to it.")
    ident = re.sub(r"[^A-Za-z0-9_-]", "_", dic.stem)[:40] or "custom"
    if not SAFE_ID.match(ident):
        ident = "x" + ident
    try:
        d = Dictionary.parse(_read(aff, aff), _read(dic, aff))
    except Exception as e:  # noqa: BLE001 - a malformed file; say so plainly
        raise SpellingError(f"That doesn't look like a Hunspell dictionary ({e}).") from None
    if len(d.stems) < 10:
        raise SpellingError("That dictionary has almost no words in it.")
    user_dir().mkdir(parents=True, exist_ok=True)
    shutil.copy(dic, user_dir() / f"{ident}.dic")
    shutil.copy(aff, user_dir() / f"{ident}.aff")
    _loaded.pop(ident, None)
    return ident


def remove(ident: str) -> None:
    for ext in ("dic", "aff"):
        (user_dir() / f"{ident}.{ext}").unlink(missing_ok=True)
    _loaded.pop(ident, None)


def _read(path: Path, aff: Path) -> str:
    """Decode with the encoding the .aff declares (SET), since older dictionaries aren't UTF-8."""
    enc = "utf-8"
    try:
        for line in aff.read_bytes()[:4096].decode("latin-1").splitlines():
            if line.startswith("SET "):
                enc = line.split()[1]
                break
        return path.read_bytes().decode(enc.replace("ISO8859", "iso8859"), errors="replace")
    except LookupError:
        return path.read_bytes().decode("utf-8", errors="replace")


_loaded: dict[str, Dictionary] = {}


def load(ident: str) -> Dictionary:
    """The parsed dictionary (cached). Raises SpellingError when it isn't installed."""
    if ident in _loaded:
        return _loaded[ident]
    have = installed().get(ident)
    if have is None:
        raise SpellingError(f"The {display_name(ident)} dictionary isn't installed.")
    dic, aff, _ = have
    d = Dictionary.parse(_read(aff, aff), _read(dic, aff))
    _loaded[ident] = d
    return d


def uses_compounds(ident: str) -> bool:
    """True when the dictionary relies on compound-word rules, which Formwork doesn't evaluate (it may flag valid words)."""
    have = installed().get(ident)
    if have is None:
        return False
    return bool(re.search(r"^COMPOUND(?:RULE|FLAG|BEGIN|MIDDLE|END)\b", _read(have[1], have[1]), re.M))


def default_for(language: str) -> str | None:
    """The installed dictionary to use for a language code like "ro" or "en"."""
    have = installed()
    pref = PREFERRED.get(language)
    if pref in have:
        return pref
    if language in have:
        return language
    return next((i for i in sorted(have) if language_code(i) == language), None)


# user words (added by the person) --------------------------------------------------------------------------------
def words_file(ident: str) -> Path:
    return paths.data_dir() / "spelling" / f"words-{ident}.txt"


def user_words(ident: str) -> set[str]:
    try:
        return {w.strip() for w in words_file(ident).read_text(encoding="utf-8").splitlines() if w.strip()}
    except OSError:
        return set()


def add_user_word(ident: str, word: str) -> None:
    f = words_file(ident)
    f.parent.mkdir(parents=True, exist_ok=True)
    words = user_words(ident) | {word}
    tmp = f.with_suffix(".tmp")
    tmp.write_text("\n".join(sorted(words)) + "\n", encoding="utf-8")
    os.replace(tmp, f)
