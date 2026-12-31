FROM archlinux:latest
RUN pacman -Syu --noconfirm --needed python python-gobject gtk4 gtk4-layer-shell git cmake gcc make curl sway foot grim wtype xorg-server-xvfb openbox xterm wmctrl xdotool xorg-xprop scrot xdg-utils xdg-user-dirs ttf-dejavu tesseract tesseract-data-eng jq
