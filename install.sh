#!/usr/bin/env bash
# zivi installer for Arch and Omarchy. Asks before it installs or downloads anything.
set -euo pipefail
repo=${ZIVI_REPO:-https://github.com/pranava-mk/zivi}
dest=${ZIVI_HOME:-$HOME/.local/share/zivi/app}
deps=(python python-gobject gtk4 gtk4-layer-shell git cmake gcc make curl grim wtype tesseract tesseract-data-eng pipewire pipewire-audio python-numpy)

ask() {    # works when piped from curl too; no terminal means no
  local a=
  if [[ ${ZIVI_YES:-} == 1 ]]; then return 0; fi
  { read -rp "$1 [y/N] " a </dev/tty; } 2>/dev/null || return 1
  [[ $a == [yY]* ]]
}
die() { echo "zivi: $*" >&2; exit 1; }

[[ $EUID -ne 0 ]] || die "run this as your normal user, not root"
[[ $(uname -m) == x86_64 ]] || die "only tested on x86_64"
command -v pacman >/dev/null || die "this installer is for Arch based systems. See the README for the others."

mapfile -t need < <(pacman -T "${deps[@]}" || true)
if ((${#need[@]})); then
  echo "Missing packages: ${need[*]}"
  ask "Install them with sudo pacman?" || die "stopped, nothing was changed"
  sudo pacman -S --needed --noconfirm "${need[@]}"
fi

if [[ -d $dest/.git ]]; then git -C "$dest" pull -q --ff-only; else git clone -q "$repo" "$dest"; fi
mkdir -p "$HOME/.local/bin"
ln -sfn "$dest/bin/zivi" "$HOME/.local/bin/zivi"
echo "zivi is in $dest, linked from ~/.local/bin/zivi"

free=$(df -Pk "$HOME" | awk 'NR==2 {print int($4 / 1048576)}')
((free >= 30)) || die "the models need about 30 GB of free disk, you have $free GB. Free some space, then run: zivi setup"
if ask "Build the engine and download the models now? (24 GB)"; then
  "$dest/bin/zivi" setup
else
  echo "Later: ~/.local/bin/zivi setup"
fi
echo 'Try: zivi ask "open the browser and set volume to 30"'
