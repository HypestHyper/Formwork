#!/usr/bin/env python3
"""Write the Flatpak module with Formwork's Python libraries, pinned as in uv.lock.

    tools/flatpak-python-deps.py cp314 > packaging/flatpak/python-deps.json

`cp314` is the Python of the GNOME runtime (`flatpak run --command=python3 org.gnome.Sdk//51 -V`). Pure Python
packages use their universal wheel; compiled ones the manylinux wheel for each architecture, so nothing is built.
"""
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHES = {"x86_64": "x86_64", "aarch64": "aarch64"}
SKIP = {"brotlicffi"}  # (only for PyPy)


def wanted() -> list[str]:
    names = []
    for line in (ROOT / "packaging/requirements.txt").read_text().splitlines():
        m = re.match(r"([A-Za-z0-9_.-]+)==", line)
        if m and m.group(1).lower() not in SKIP:
            names.append(m.group(1).lower())
    return names


def pick(package: dict, tag: str, arch: str) -> dict | None:
    wheels = package.get("wheels", [])
    universal = [w for w in wheels if w["url"].endswith("-py3-none-any.whl") or w["url"].endswith("-py2.py3-none-any.whl")]
    if universal:
        return universal[0]
    version = int(tag[2:])
    for w in wheels:
        name = w["url"].rsplit("/", 1)[1]
        m = re.search(r"-cp(\d+)-(cp\d+t?|abi3|none)-([^/]+)\.whl$", name)
        if not m or "manylinux" not in m.group(3) or arch not in m.group(3) or "musllinux" in m.group(3):
            continue
        built_for, abi = int(m.group(1)), m.group(2)
        if (abi == f"cp{version}" and built_for == version) or (abi == "abi3" and built_for <= version):
            return w
    return None


def main() -> None:
    tag = sys.argv[1] if len(sys.argv) > 1 else "cp313"
    lock = {p["name"]: p for p in tomllib.loads((ROOT / "uv.lock").read_text())["package"]}
    sources, names = [], []
    for name in wanted():
        package = lock[name]
        names.append(f"{name}=={package['version']}")
        universal = pick(package, tag, "x86_64")
        if universal is not None and "none-any" in universal["url"]:
            sources.append({"type": "file", "url": universal["url"], "sha256": universal["hash"].split(":", 1)[1]})
            continue
        for arch in ARCHES:
            w = pick(package, tag, arch)
            if w is None:
                sys.exit(f"no {tag} wheel of {name} for {arch}")
            sources.append({"type": "file", "url": w["url"], "sha256": w["hash"].split(":", 1)[1],
                            "only-arches": [arch]})
    module = {
        "name": "python-deps",
        "buildsystem": "simple",
        "build-commands": ["pip3 install --no-index --find-links=. --prefix=${FLATPAK_DEST} --no-build-isolation "
                           + " ".join(names)],
        "sources": sources,
    }
    json.dump(module, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
