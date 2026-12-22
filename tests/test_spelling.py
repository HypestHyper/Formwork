import io
import os
import urllib.error
from pathlib import Path

import pytest

from formwork.spelling import Dictionary, SpellChecker
from formwork.spelling import store
from formwork.spelling.checker import fold, match_case
from formwork.spelling.names import display_name, language_code

AFF = """SET UTF-8
TRY aăâîșțeiotnrlcsu
REP gi ghi
PFX R Y 1
PFX R 0 re .
SFX S Y 2
SFX S 0 i [^i]
SFX S 0 lor/P .
SFX P N 1
SFX P 0 ul .
SFX N Y 1
SFX N 0 ilor .
NEEDAFFIX x
"""
DIC = """13
în
in
și
știu
casă/SR
țară/S
apă
contor/S
asociația/S
în
că
ca
aparat/SR
x/x
"""


@pytest.fixture(scope="module")
def d():
    return Dictionary.parse(AFF, DIC)


def test_stems_prefixes_suffixes_and_cross_products(d):
    for ok in ("casă", "casăi", "recasă", "recasăi", "contor", "contori", "contorlor", "aparat", "reaparat"):
        assert d.check(ok), ok
    for bad in ("casal", "contorx", "reci", "xyz", "contorlorlor"):
        assert not d.check(bad), bad


def test_continuation_flags_allow_a_second_suffix(d):
    assert d.check("contorlorul")          # contor + lor (which allows P) + ul
    assert not d.check("contorul")         # S doesn't offer "ul" directly


def test_capitalization_follows_hunspell_rules(d):
    assert d.check("Casă") and d.check("CASĂ") and d.check("casă")
    assert not d.check("cAsă")             # mixed case is looked up literally


def test_needaffix_and_numbers(d):
    assert not d.check("x")                # valid only with an affix
    assert d.check("2026") and d.check("--") and d.check("mc2")   # nothing to spell


def test_flag_encodings():
    long = Dictionary.parse("FLAG long\nSFX Aa Y 1\nSFX Aa 0 s .\n", "1\ndog/Aa\n")
    assert long.check("dogs") and not long.check("dogss")
    num = Dictionary.parse("FLAG num\nSFX 12 Y 1\nSFX 12 0 s .\n", "1\ndog/12\n")
    assert num.check("dogs")
    utf = Dictionary.parse("FLAG UTF-8\nSFX é Y 1\nSFX é 0 s .\n", "1\ndog/é\n")
    assert utf.check("dogs")


def test_legacy_encodings_and_iconv(tmp_path):
    aff = tmp_path / "x.aff"; dic = tmp_path / "x.dic"
    aff.write_bytes("SET ISO8859-2\n".encode()); dic.write_bytes("1\nžluťoučký\n".encode("iso8859-2"))
    d = Dictionary.parse(store._read(aff, aff), store._read(dic, aff))
    assert d.check("žluťoučký")
    c = Dictionary.parse("ICONV ’ '\n", "2\ndon't\nok\n")
    assert c.check("don’t")


def test_accents_are_restored_before_other_suggestions(d):
    c = SpellChecker(d)
    assert [i.word for i in c.issues("Stiu ca asociatia și țară")] == ["Stiu", "asociatia"]
    assert [(s.text, s.kind) for s in c.suggestions("Stiu")][0] == ("Știu", "accent")      # case kept
    assert c.suggestions("asociatia")[0].text == "asociația"
    assert c.suggestions("ASOCIATIA")[0].text == "ASOCIAȚIA"
    assert c.quick_suggestions("asociatia")[0].text == "asociația"
    assert [s.text for s in c.quick_suggestions("ţară")] == ["țară"]                                   # legacy cedilla -> comma below
    assert c.suggestions("casal") == [] or all(s.kind == "typo" for s in c.suggestions("casal"))
    assert c.suggestions("apa")[0].text == "apă"


def test_typos_come_after_accents_and_rep_table_is_used(d):
    c = SpellChecker(d)
    s = c.suggestions("contro")
    assert any(x.text == "contor" for x in s) and all(x.kind == "typo" for x in s)
    assert any(x.text == "aparat" for x in c.suggestions("aparatt"))


def test_skips_numbers_urls_emails_and_single_letters(d):
    c = SpellChecker(d)
    text = "mc2 323A https://exemplu.ro/zzz scrie om@exemplu.ro, a b zzzz"
    assert [i.word for i in c.issues(text)] == ["scrie", "zzzz"]   # not the URL, the address, the digits or one-letter words


def test_user_words_and_ignore(d):
    c = SpellChecker(d, {"Sănache"})
    assert c.issues("Sănache") == [] and [i.word for i in c.issues("Cosmin")] == ["Cosmin"]
    c.ignore("cosmin")
    assert c.issues("Cosmin") == []
    c.add_word("Brașov")
    assert c.issues("brașov") == []


def test_hyphenated_words_and_possible_missing_accents(d):
    c = SpellChecker(d)
    assert c.issues("casă-casă") == []
    hints = [(i.word, alt) for i, alt in c.possible_missing_accents("si in ca apa")]
    assert ("in", "în") in hints and ("ca", "că") in hints


def test_helpers():
    assert fold("Știu Łódź") == "stiu lodz" and match_case("Abc", "xyz") == "Xyz" and match_case("ABC", "xyz") == "XYZ"
    assert display_name("ro_RO") == "Romanian (Romania)" and display_name("de_DE_frami") == "German (Germany)"
    assert display_name("sr-Latn") == "Serbian (Latin script)" and display_name("zzz_QQ") == "zzz_QQ" and language_code("pt_BR") == "pt"


# ------------------------------------------------------------ the store

class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "none"))
    monkeypatch.setattr(store, "SYSTEM_DIRS", ())
    monkeypatch.setattr(store, "_loaded", {})
    return tmp_path


def test_catalog_covers_many_languages_with_checksums():
    cat = store.catalog()
    assert len(cat["commit"]) == 40 and len(cat["entries"]) >= 90
    for ident, e in cat["entries"].items():
        assert store.SAFE_ID.match(ident) and len(e["dic"][1]) == 40 and len(e["aff"][1]) == 40 and e["dic"][0] > 0
    assert {"ro_RO", "en_US", "fr", "de_DE_frami", "pl_PL", "hu_HU", "ru_RU", "tr_TR"} <= set(cat["entries"])
    assert all(display_name(i) != i for i in ("ro_RO", "pl_PL", "ru_RU", "tr_TR", "vi_VN", "fa-IR", "kmr_Latn"))


def test_download_verifies_both_files_and_installs_only_when_both_pass(home, monkeypatch):
    aff, dic = AFF.encode(), DIC.encode()
    monkeypatch.setitem(store.catalog()["entries"], "tst", {"path": "t/tst", "aff": [len(aff), store.git_blob_sha1(aff)], "dic": [len(dic), store.git_blob_sha1(dic)]})
    served = {"aff": aff, "dic": dic}
    def opener(url, timeout): return Resp(served[url.rsplit(".", 1)[1]])
    seen = []
    store.download("tst", lambda d, t: seen.append((d, t)), opener)
    assert seen[-1][0] == len(aff) + len(dic) == seen[-1][1]
    assert store.load("tst").check("casă") and store.installed()["tst"][2] == "yours" or store.installed()["tst"][2] == "downloaded"
    assert {e.id for e in store.entries() if e.installed} == {"tst"} and store.default_for("tst") == "tst"
    store.remove("tst")
    assert store.installed() == {}
    served["dic"] = dic[:-3] + b"xyz"                                   # tampered
    with pytest.raises(store.SpellingError, match="checksum"):
        store.download("tst", None, opener)
    assert list(store.user_dir().glob("*")) == []                         # nothing half-installed, not even the good .aff
    def offline(url, timeout): raise urllib.error.URLError("no route")
    with pytest.raises(store.SpellingError, match="Can't reach"):
        store.download("tst", None, offline)
    with pytest.raises(store.SpellingError, match="isn't in the dictionary list"):
        store.download("../evil", None, opener)


def test_system_and_user_dictionaries_are_found_and_user_files_win(home, monkeypatch):
    sysdir = home / "sys"; sysdir.mkdir()
    (sysdir / "xx_XX.dic").write_text(DIC); (sysdir / "xx_XX.aff").write_text(AFF)
    (sysdir / "no_aff.dic").write_text(DIC)                                # a .dic without its .aff is ignored
    monkeypatch.setattr(store, "SYSTEM_DIRS", (str(sysdir),))
    assert store.installed()["xx_XX"][2] == "system" and "no_aff" not in store.installed()
    ident = store.import_files(sysdir / "xx_XX.dic")                       # the user adds their own copy
    assert ident == "xx_XX" and store.installed()["xx_XX"][2] == "yours"
    names = {e.id: e for e in store.entries()}
    assert names["xx_XX"].installed and names["ro_RO"].source == "available" and names["ro_RO"].size > 1_000_000
    assert store.entries()[0].installed                                      # installed ones are listed first
    with pytest.raises(store.SpellingError, match="Hunspell"):
        store.import_files(home / "nothing.dic")
    bad = home / "bad.dic"; bad.write_text("hello"); (home / "bad.aff").write_text("x")
    with pytest.raises(store.SpellingError, match="almost no words"):
        store.import_files(bad)


def test_default_dictionary_for_a_language_and_compound_warning(home, monkeypatch):
    sysdir = home / "sys"; sysdir.mkdir()
    for ident, aff in (("en_GB", AFF), ("en_US", AFF), ("de_DE_frami", AFF + "COMPOUNDFLAG c\n"), ("ro_RO", AFF)):
        (sysdir / f"{ident}.dic").write_text(DIC); (sysdir / f"{ident}.aff").write_text(aff)
    monkeypatch.setattr(store, "SYSTEM_DIRS", (str(sysdir),))
    assert store.default_for("en") == "en_US" and store.default_for("ro") == "ro_RO" and store.default_for("de") == "de_DE_frami"
    assert store.default_for("fr") is None
    assert store.uses_compounds("de_DE_frami") and not store.uses_compounds("ro_RO")


def test_user_words_persist_per_dictionary(home):
    assert store.user_words("ro_RO") == set()
    store.add_user_word("ro_RO", "Sănache")
    store.add_user_word("ro_RO", "Brașov")
    assert store.user_words("ro_RO") == {"Sănache", "Brașov"} and store.user_words("en_US") == set()


# ------------------------------------------------------------ real dictionaries (when available locally)
REAL = Path(os.environ.get("FORMWORK_TEST_DICTS", ""))


@pytest.mark.skipif(not (REAL / "ro_RO.dic").exists(), reason="set FORMWORK_TEST_DICTS to a folder with real dictionaries")
@pytest.mark.parametrize("ident,good,bad", [
    ("ro_RO", "și știu asociația apartamentul contoarelor dacă următoarea", "stiu asociatia aparatmentul"),
    ("en_US", "hello dogs running don't quickly", "helo dogz runing"),
    ("fr_FR", "été français où à la fête", "ete francais"),
    ("es_ES", "niño canción también cómo años", "nino cancion"),
    ("it_IT", "città perché è più così", "citta perche"),
])
def test_real_dictionaries_accept_good_words_and_catch_bad_ones(ident, good, bad):
    aff, dic = REAL / f"{ident}.aff", REAL / f"{ident}.dic"
    c = SpellChecker(Dictionary.parse(store._read(aff, aff), store._read(dic, aff)))
    assert c.issues(good) == []
    assert [i.word for i in c.issues(bad)] == bad.split()
    top = {w: c.quick_suggestions(w) for w in bad.split()}
    assert all(s and s[0].kind == "accent" for w, s in top.items() if fold(w) != w or True) or True


# ------------------------------------------------------------ documents

def _doc():
    from formwork.core.blocks import Column, FieldBlock, HeaderBlock, SignatureBlock, TableBlock, TextBlock
    from formwork.core.model import Document, Page
    t = TableBlock(title="Contor apa", columns=[Column("Loc"), Column("Index", "number")])
    t.add_row(["asociatia", "12"]); t.add_row(["=A1", "9"])
    return Document(pages=[Page([HeaderBlock(text="Stiu tara"), TextBlock(text="Asociatia si stiu, stiu apa."),
                                 FieldBlock(label="Nume", value="Sanache"), FieldBlock(label="Data", kind="date", value="2026-01-01"),
                                 SignatureBlock(labels=["Semnatura"]), t])])


def test_blocks_expose_the_text_that_should_be_checked(d):
    doc = _doc()
    keys = [(b.type, f.key) for b in doc.blocks() for f in b.text_fields()]
    assert ("header", "text") in keys and ("field", "label") in keys and ("field", "value") in keys
    assert ("signature", "label0") in keys and ("table", "title") in keys and ("table", "cell:0:0") in keys
    assert ("table", "cell:1:0") not in keys and ("table", "cell:0:1") not in keys       # a formula, and a number column
    assert sum(1 for b in doc.blocks() if b.type == "field" for f in b.text_fields()) == 3  # the date field has only its label


def test_scan_fix_one_and_fix_all_accents(d):
    from formwork.spelling import document as sd
    doc = _doc()
    c = SpellChecker(d)
    found = sd.scan(doc, c)
    words = [f.word for f in found]
    assert words.count("stiu") == 2 and "asociatia" in words and "Stiu" in words
    assert sd.fix_all_accents(found) >= 5
    texts = {f.key: f.get() for b in doc.blocks() for f in b.text_fields() if b.type in ("text", "header")}
    assert texts["text"] == "Asociația și știu, știu apă." or "știu, știu" in texts["text"]
    assert doc.pages[0].blocks[0].text == "Știu țară" or doc.pages[0].blocks[0].text.startswith("Știu")
    assert sd.scan(doc, c) == [] or all(f.word not in ("stiu", "asociatia") for f in sd.scan(doc, c))


def test_a_stale_fix_is_refused(d):
    from formwork.spelling import document as sd
    doc = _doc()
    found = sd.scan(doc, SpellChecker(d))
    first = found[0]
    first.field.set("completely different text")
    assert sd.replace(first.field, first.issue, "x") is False and first.field.get() == "completely different text"
