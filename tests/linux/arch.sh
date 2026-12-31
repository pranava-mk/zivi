#!/bin/bash
[ "$1" = mouse ] || bash /t/run.sh
export HOME=/root XDG_RUNTIME_DIR=/run/zm; mkdir -p -m700 $XDG_RUNTIME_DIR; unset DISPLAY WAYLAND_DISPLAY SWAYSOCK
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman GSK_RENDERER=cairo; echo 'xwayland disable' > /tmp/sway; sway -c /tmp/sway >/tmp/sway2.log 2>&1 & sleep 3
export WAYLAND_DISPLAY=$(ls $XDG_RUNTIME_DIR | grep -E '^wayland-[0-9]+$' | head -1) SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1)
echo "--- mouse"; timeout 60 python3 /t/mouse.py 2>&1 | grep -v Warning
