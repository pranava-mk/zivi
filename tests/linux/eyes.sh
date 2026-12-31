export HOME=/root XDG_RUNTIME_DIR=/run/zm; mkdir -p -m700 $XDG_RUNTIME_DIR; cp -r /src /zivi
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman GSK_RENDERER=cairo; echo 'xwayland disable' > /tmp/sway; sway -c /tmp/sway >/tmp/sway2.log 2>&1 & sleep 3
export WAYLAND_DISPLAY=$(ls $XDG_RUNTIME_DIR | grep -E '^wayland-[0-9]+$' | head -1) SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1)
timeout 60 python3 /t/mouse.py; rm -f /tmp/where /tmp/events; timeout 60 python3 /t/eyes.py
