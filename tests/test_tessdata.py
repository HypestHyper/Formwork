import hashlib
import io
import shutil
import urllib.error

import pytest

from formwork.ocr import OcrError, TesseractCli, tessdata
from formwork.ocr.tessdata import Language


class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


@pytest.fixture
def fake_lang(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    payload = b"traineddata-bytes" * 1000
    lang = Language("tst", "Testish", len(payload), hashlib.sha256(payload).hexdigest())
    monkeypatch.setitem(tessdata.LANGUAGES, "tst", lang)
    return payload


def test_pinned_download_list_is_well_formed():
    assert len(tessdata.COMMIT) == 40
    for code, l in tessdata.LANGUAGES.items():
        assert l.code == code and len(l.sha256) == 64 and 100_000 < l.size < 10_000_000
    assert {"ron", "eng"} <= set(tessdata.LANGUAGES)


def test_download_verifies_installs_atomically_and_reports_progress(fake_lang):
    seen, urls = [], []
    def opener(url, timeout):
        urls.append(url)
        return Resp(fake_lang)
    dest = tessdata.download("tst", lambda d, t: seen.append((d, t)), opener)
    assert dest.read_bytes() == fake_lang and tessdata.user_languages() == {"tst"}
    assert urls == [f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{tessdata.COMMIT}/tst.traineddata"]
    assert seen[-1][0] == len(fake_lang) and not list(dest.parent.glob(".*.part"))
    tessdata.remove("tst")
    assert tessdata.user_languages() == set()


def test_bad_downloads_are_rejected_and_leave_nothing_behind(fake_lang):
    with pytest.raises(OcrError, match="checksum"):
        tessdata.download("tst", opener=lambda url, timeout: Resp(b"x" * len(fake_lang)))
    with pytest.raises(OcrError, match="larger than expected"):
        tessdata.download("tst", opener=lambda url, timeout: Resp(fake_lang * 3))
    def offline(url, timeout): raise urllib.error.URLError("no route")
    with pytest.raises(OcrError, match="Can't reach the download server"):
        tessdata.download("tst", opener=offline)
    with pytest.raises(OcrError, match="isn't in the download list"):
        tessdata.download("../../etc/passwd")
    assert tessdata.user_languages() == set() and not list(tessdata.user_dir().glob("*"))


def test_distro_commands(monkeypatch):
    for ident, expect in (("arch", "sudo pacman -S tesseract-data-ron"), ("ubuntu debian", "sudo apt install tesseract-ocr-ron"),
                          ("fedora", "sudo dnf install tesseract-langpack-ron"), ("nixos", None)):
        monkeypatch.setattr(tessdata, "_os_ids", lambda ident=ident: ident)
        assert tessdata.distro_command("ron") == expect


@pytest.mark.skipif(not TesseractCli().available() or not TesseractCli().languages(), reason="needs tesseract with a language")
def test_a_language_from_our_folder_works_next_to_the_system_ones(tmp_path, monkeypatch):
    """Tesseract reads one tessdata folder, so ours is merged with the system's (configs included, for TSV output)."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    t = TesseractCli()
    system_lang = sorted(t.languages())[0]
    sys_dir = t._system_dir
    tessdata.user_dir().mkdir(parents=True)
    shutil.copy(sys_dir / f"{system_lang}.traineddata", tessdata.user_dir() / "zzz.traineddata")  # "a downloaded language"
    t.refresh()
    assert "zzz" in t.languages() and system_lang in t.languages()
    assert t.pick_languages("zzz+nope") == "zzz"
    import cairo
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, 900, 200)
    cr = cairo.Context(s); cr.set_source_rgb(1, 1, 1); cr.paint(); cr.set_source_rgb(0, 0, 0)
    cr.select_font_face("sans-serif"); cr.set_font_size(70); cr.move_to(30, 120); cr.show_text("2026 1234")
    b = io.BytesIO(); s.write_to_png(b)
    words = t.recognize_words(b.getvalue(), f"zzz+{system_lang}")           # one from each folder, TSV needs the merged configs
    assert any("2026" in w.text or "1234" in w.text for w in words)
    assert "2026" in t.recognize(b.getvalue(), "zzz") or "1234" in t.recognize(b.getvalue(), "zzz")
    assert t._dir_args(system_lang) == []                                     # system-only languages need no special folder
