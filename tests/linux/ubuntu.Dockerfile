FROM ubuntu:24.04
RUN apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends python3 python3-gi git cmake g++ make curl ca-certificates sway foot grim wtype xvfb openbox xterm wmctrl xdotool x11-utils scrot xdg-utils xdg-user-dirs fonts-dejavu-core >/dev/null
