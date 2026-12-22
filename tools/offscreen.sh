#!/bin/sh
# Run a GUI command on a private virtual display, so tests and screenshots never put windows on your desktop.
#   tools/offscreen.sh .venv/bin/python -m pytest
#   FW_SIZE=700x800 tools/offscreen.sh .venv/bin/python -m pytest
# Needs kwin_wayland. Without it the command runs on the current display.
if ! command -v kwin_wayland >/dev/null; then exec "$@"; fi
size=${FW_SIZE:-1280x800}
sock=fw-offscreen-$$
env -u DISPLAY kwin_wayland --virtual --width "${size%x*}" --height "${size#*x}" --socket "$sock" \
    --no-lockscreen --no-global-shortcuts >/dev/null 2>&1 &
kwin=$!
trap 'kill $kwin 2>/dev/null' EXIT INT TERM
i=0
while [ ! -S "$XDG_RUNTIME_DIR/$sock" ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i + 1)); done
env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY="$sock" GDK_BACKEND=wayland "$@"
