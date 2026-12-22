#!/usr/bin/env python3
"""Rebuild formwork/spelling/data/catalog.json: every Hunspell dictionary in the LibreOffice dictionaries repo at a
pinned commit, with the git blob SHA-1 of each file so downloads can be verified.

Usage: tools/build-dictionary-catalog.py [COMMIT]     (needs `gh` or network access to api.github.com)
"""
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = "LibreOffice/dictionaries"
DEFAULT_COMMIT = "79195b017e6d70151337856c59e7d13d311d6630"
OUT = Path(__file__).resolve().parent.parent / "formwork" / "spelling" / "data" / "catalog.json"


def tree(commit: str) -> dict:
    url = f"repos/{REPO}/git/trees/{commit}?recursive=1"
    try:
        return json.loads(subprocess.run(["gh", "api", url], capture_output=True, text=True, check=True).stdout)
    except (OSError, subprocess.CalledProcessError):
        with urllib.request.urlopen(f"https://api.github.com/{url}", timeout=60) as r:
            return json.load(r)


def main() -> None:
    commit = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_COMMIT
    t = tree(commit)
    if t.get("truncated"):
        sys.exit("the repository tree was truncated; cannot build a complete catalog")
    files = {e["path"]: e for e in t["tree"] if e["type"] == "blob"}
    entries, seen = {}, {}
    for p in sorted(files):
        if not p.endswith(".dic") or re.search(r"(^|/)(hyph_|th_)", p) or p[:-4] + ".aff" not in files:
            continue
        ident = p.rsplit("/", 1)[-1][:-4]
        if ident in seen:
            sys.exit(f"duplicate dictionary id {ident!r}: {seen[ident]} and {p}")
        seen[ident] = p
        dic, aff = files[p], files[p[:-4] + ".aff"]
        entries[ident] = {"path": p[:-4], "dic": [dic["size"], dic["sha"]], "aff": [aff["size"], aff["sha"]]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"repo": REPO, "commit": commit, "entries": entries}, indent=1, sort_keys=True) + "\n")
    print(f"{len(entries)} dictionaries at {commit[:8]} -> {OUT}")


if __name__ == "__main__":
    main()
