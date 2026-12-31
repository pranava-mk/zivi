FROM fedora:latest
RUN dnf install -yq python3 python3-gobject git cmake gcc-c++ make curl sway foot grim wtype xorg-x11-server-Xvfb openbox xterm wmctrl xdotool xprop scrot xdg-utils xdg-user-dirs dejavu-sans-mono-fonts >/dev/null
