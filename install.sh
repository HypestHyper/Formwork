#!/bin/sh
# Install Formwork for the current user, from this source folder.
#
#   ./install.sh              system libraries (asks first), then the app in ~/.local
#   ./install.sh --no-system  skip the system libraries (you installed them yourself)
#   ./install.sh --uninstall  remove the app (your documents in ~/.local/share/formwork stay)
#
# What goes where:
#   ~/.local/share/formwork-app/   the app and its Python libraries (a private virtual environment)
#   ~/.local/bin/formwork          the command
#   ~/.local/share/applications/   menu entry; ~/.local/share/icons/ the icon; ~/.local/share/metainfo/
set -eu

APP_ID=io.github.HypestHyper.Formwork
SRC=$(cd "$(dirname "$0")" && pwd)
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
PREFIX=$DATA/formwork-app
BIN=$HOME/.local/bin

say() { printf '%s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

uninstall() {
    rm -rf "$PREFIX"
    rm -f "$BIN/formwork" "$DATA/applications/$APP_ID.desktop" "$DATA/metainfo/$APP_ID.metainfo.xml" \
          "$DATA/icons/hicolor/scalable/apps/$APP_ID.svg" "$DATA/icons/hicolor/symbolic/apps/$APP_ID-symbolic.svg"
    command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" 2>/dev/null || true
    say "Formwork removed. Your documents are still in $DATA/formwork."
}

system_packages() {
    # GTK 4, Libadwaita (1.5 or newer), Poppler and PyGObject come from the distribution; Tesseract reads scans.
    if command -v pacman >/dev/null; then
        cmd="sudo pacman -S --needed python python-gobject python-cairo gtk4 libadwaita poppler-glib pango tesseract tesseract-data-eng"
    elif command -v apt-get >/dev/null; then
        cmd="sudo apt-get install -y python3 python3-venv python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-poppler-0.18 libpango-1.0-0 libpangoft2-1.0-0 tesseract-ocr tesseract-ocr-eng"
    elif command -v dnf >/dev/null; then
        cmd="sudo dnf install -y python3 python3-gobject python3-cairo gtk4 libadwaita poppler-glib pango tesseract tesseract-langpack-eng"
    elif command -v zypper >/dev/null; then
        cmd="sudo zypper install -y python3 python3-gobject python3-gobject-cairo python3-pycairo typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-Poppler-0_18 pango tesseract-ocr tesseract-ocr-traineddata-english"
    else
        say "Unknown distribution: install GTK 4, Libadwaita 1.5+, Poppler (GObject introspection), PyGObject,"
        say "pycairo, Pango and Tesseract yourself, then run: $0 --no-system"
        exit 1
    fi
    say "Formwork needs these system packages:"
    say "  $cmd"
    printf 'Install them now? [y/N] '
    read -r answer
    case $answer in
        [yY]*) sh -c "$cmd" ;;
        *) say "Skipped. Run '$0 --no-system' once they are installed."; exit 1 ;;
    esac
}

check_system() {
    python3 - <<'EOF' || die "a system library is missing (see above); install it or run without --no-system"
import sys
if sys.version_info < (3, 11):
    sys.exit("Python 3.11 or newer is needed")
import gi
for name, version in (("Gtk", "4.0"), ("Adw", "1"), ("Poppler", "0.18")):
    try:
        gi.require_version(name, version)
    except ValueError:
        sys.exit(f"missing: {name} {version} (GObject introspection)")
from gi.repository import Adw
if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 5):
    sys.exit("Libadwaita 1.5 or newer is needed")
import cairo  # noqa: F401
EOF
}

[ "${1:-}" = "--uninstall" ] && { uninstall; exit 0; }
[ -f "$SRC/pyproject.toml" ] || die "run this from the Formwork source folder"
[ "${1:-}" = "--no-system" ] || system_packages
check_system

say "Installing Formwork in $PREFIX ..."
rm -rf "$PREFIX"
# --system-site-packages: GTK's Python bindings (gi) come from the system
python3 -m venv --system-site-packages "$PREFIX"
"$PREFIX/bin/pip" install --quiet --disable-pip-version-check --require-hashes -r "$SRC/packaging/requirements.txt"
"$PREFIX/bin/pip" install --quiet --disable-pip-version-check --no-deps "$SRC"

mkdir -p "$BIN" "$DATA/applications" "$DATA/metainfo" "$DATA/icons/hicolor/scalable/apps" "$DATA/icons/hicolor/symbolic/apps"
ln -sf "$PREFIX/bin/formwork" "$BIN/formwork"
sed "s|^Exec=formwork|Exec=$PREFIX/bin/formwork|" "$SRC/data/$APP_ID.desktop" > "$DATA/applications/$APP_ID.desktop"
cp "$SRC/data/$APP_ID.metainfo.xml" "$DATA/metainfo/"
cp "$SRC/data/icons/hicolor/scalable/apps/$APP_ID.svg" "$DATA/icons/hicolor/scalable/apps/"
cp "$SRC/data/icons/hicolor/symbolic/apps/$APP_ID-symbolic.svg" "$DATA/icons/hicolor/symbolic/apps/"
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" 2>/dev/null || true
command -v gtk4-update-icon-cache >/dev/null && gtk4-update-icon-cache -q -t "$DATA/icons/hicolor" 2>/dev/null || true

say "Done. Start Formwork from your applications menu, or run: formwork"
case ":$PATH:" in *":$BIN:"*) ;; *) say "(Add $BIN to your PATH to use the 'formwork' command.)" ;; esac
