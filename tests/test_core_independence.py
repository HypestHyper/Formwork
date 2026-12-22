"""core must never import GTK or any higher layer."""
import subprocess
import sys


def test_core_imports_nothing_above():
    code = (
        "import sys, formwork.core, formwork.core.library, formwork.core.modes;"
        "bad=[m for m in sys.modules if m.startswith(('gi','formwork.ui','formwork.render','formwork.index','formwork.ocr'))];"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
