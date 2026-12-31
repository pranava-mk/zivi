#!/bin/bash
export HOME=/root XDG_RUNTIME_DIR=/run/zt; mkdir -p -m700 $XDG_RUNTIME_DIR
. /etc/os-release; echo "=== $PRETTY_NAME, $(python3 --version)"
cp -r /src /zivi; cd /zivi && python3 -m unittest discover -s tests 2>&1 | tail -4
echo "--- X11"
Xvfb :7 -screen 0 1280x720x24 >/dev/null 2>&1 & sleep 1
export DISPLAY=:7; openbox >/dev/null 2>&1 & sleep 1; wmctrl -n 4 2>/dev/null
python3 /t/live.py; x=$?; unset DISPLAY
echo "--- Sway"
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman; echo 'xwayland disable' > /tmp/sway
sway -c /tmp/sway >/tmp/sway.log 2>&1 & sleep 3
export WAYLAND_DISPLAY=$(ls $XDG_RUNTIME_DIR | grep -E '^wayland-[0-9]+$' | head -1) SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1)
python3 /t/live.py; s=$?; [ $s = 0 ] || tail -5 /tmp/sway.log
echo "result x11=$x sway=$s"
