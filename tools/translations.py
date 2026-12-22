#!/usr/bin/env python3
"""Interface translations (GNU gettext tools).

    tools/translations.py update    collect the strings into po/formwork.pot and merge them into po/<code>.po
    tools/translations.py compile   po/<code>.po -> formwork/locale/<code>/LC_MESSAGES/formwork.mo (checked)
    tools/translations.py status    how much of each language is translated

Strings are marked in the code with _("..."), ngettext("...", "...", n) and, in core, N_("...").
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PO = ROOT / "po"
POT = PO / "formwork.pot"
LOCALE = ROOT / "formwork" / "locale"
LANGS = ("ro", "fr", "de", "es")


def run(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=ROOT).stdout


def update() -> None:
    files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "formwork").rglob("*.py"))
    PO.mkdir(exist_ok=True)
    run("xgettext", "--language=Python", "--from-code=UTF-8", "--keyword=_", "--keyword=N_", "--keyword=ngettext:1,2",
        "--add-comments=TRANSLATORS:", "--package-name=Formwork", "--msgid-bugs-address=https://github.com/HypestHyper/Formwork/issues",
        "--sort-by-file", "-o", str(POT), *files)
    for code in LANGS:
        po = PO / f"{code}.po"
        if po.exists():
            run("msgmerge", "--quiet", "--update", "--backup=none", "--no-fuzzy-matching", str(po), str(POT))
        else:
            run("msginit", "--no-translator", f"--locale={code}.UTF-8", "-i", str(POT), "-o", str(po))


def compile_all() -> None:
    for code in LANGS:
        po = PO / f"{code}.po"
        if not po.exists():
            continue
        out = LOCALE / code / "LC_MESSAGES" / "formwork.mo"
        out.parent.mkdir(parents=True, exist_ok=True)
        run("msgfmt", "--check", "-o", str(out), str(po))


def status() -> None:
    for code in LANGS:
        po = PO / f"{code}.po"
        if po.exists():
            r = subprocess.run(["msgfmt", "--statistics", "-o", "/dev/null", str(po)], capture_output=True, text=True)
            print(code, r.stderr.strip())


if __name__ == "__main__":
    {"update": update, "compile": compile_all, "status": status}[sys.argv[1] if len(sys.argv) > 1 else "status"]()
