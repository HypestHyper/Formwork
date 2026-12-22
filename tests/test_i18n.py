import ast
import gettext
import shutil
import string
import subprocess
from pathlib import Path

import pytest

import formwork
from formwork import i18n

PACKAGE = Path(formwork.__file__).parent
ROOT = PACKAGE.parent
LANGS = [code for code in i18n.LANGUAGES if code != "en"]


def catalog(code: str) -> gettext.GNUTranslations:
    return gettext.translation(i18n.DOMAIN, i18n.LOCALE_DIR, languages=[code])


def fields(text: str) -> set[str]:
    return {name for _t, name, _f, _c in string.Formatter().parse(text) if name is not None}


@pytest.mark.parametrize("code", LANGS)
def test_every_translation_keeps_the_placeholders(code):
    cat = catalog(code)
    for key, text in cat._catalog.items():
        if not key:
            continue
        msgid = key[0] if isinstance(key, tuple) else key
        if isinstance(key, tuple):  # a plural form: compare with the plural msgid too
            plural = next((k for k in cat._catalog if isinstance(k, tuple) and k[0] == msgid and k[1] == 1), None)
            assert fields(text) <= fields(msgid) | fields(cat._catalog.get(plural, "")) | {"n"}, (code, msgid, text)
        else:
            assert fields(text) == fields(msgid), (code, msgid, text)


@pytest.mark.skipif(not shutil.which("xgettext"), reason="needs GNU gettext")
def test_every_interface_string_is_translated(tmp_path):
    files = sorted(str(p.relative_to(ROOT)) for p in PACKAGE.rglob("*.py"))
    pot = tmp_path / "all.pot"
    subprocess.run(["xgettext", "--language=Python", "--from-code=UTF-8", "--keyword=_", "--keyword=N_",
                    "--keyword=ngettext:1,2", "-o", str(pot), *files], check=True, cwd=ROOT)
    wanted = {e for e in _msgids(pot.read_text(encoding="utf-8")) if e}
    for code in LANGS:
        have = {k[0] if isinstance(k, tuple) else k for k in catalog(code)._catalog}
        missing = sorted(wanted - have)
        assert not missing, f"{code}: run tools/translations.py update, translate, compile: {missing[:5]}"


def _msgids(pot: str) -> list[str]:
    out = []
    for block in pot.split("\n\n"):
        lines = block.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("msgid "):
                parts = [line[6:]]
                for more in lines[i + 1:]:
                    if not more.startswith('"'):
                        break
                    parts.append(more)
                out.append("".join(ast.literal_eval(p) for p in parts))
    return out


def test_no_function_hides_the_translator():
    """`for _ in ...` or `x, _ = ...` in a function that also calls _("...") makes that call fail at run time."""
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.Module)
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for scope in ast.walk(tree):
            if not isinstance(scope, scopes):
                continue
            binds = calls = False
            if not isinstance(scope, ast.Module):
                a = scope.args
                binds = any(x is not None and x.arg == "_" for x in [*a.args, *a.kwonlyargs, *a.posonlyargs, a.vararg, a.kwarg])
            stack = list(ast.iter_child_nodes(scope))
            while stack:
                n = stack.pop()
                if isinstance(n, (*scopes, ast.ClassDef, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                    continue  # its own scope
                if isinstance(n, ast.Name) and n.id == "_" and isinstance(n.ctx, ast.Store):
                    binds = True
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_":
                    calls = True
                stack.extend(ast.iter_child_nodes(n))
            assert not (binds and calls), f"{path.name}:{getattr(scope, 'lineno', 1)} binds _ and also calls _()"


def test_a_chosen_language_is_used(monkeypatch):
    try:
        assert i18n.setup("ro") == "ro"
        assert i18n._("Save") == "Salvează"
        assert i18n.ngettext("{n} page", "{n} pages", 5).format(n=5) == "5 pagini"
        assert i18n.ngettext("{n} page", "{n} pages", 25).format(n=25) == "25 de pagini"
        assert i18n.setup("de") == "de" and i18n._("Save") == "Speichern"
    finally:
        i18n.setup("en")
    assert i18n._("Save") == "Save"


def test_core_labels_are_marked_not_translated():
    from formwork.core.templates import builtin

    assert builtin("letterhead").name == "Letterhead"  # core stays English; the interface translates
    assert builtin("letterhead", str.upper).name == "LETTERHEAD"
