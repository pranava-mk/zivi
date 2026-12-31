#!/usr/bin/env bash
# Build the streaming engine: moe-stream (MIT, github.com/Wok3b/moe-stream) at a pinned commit.
set -euo pipefail
pin=b4d3679f1a255a6208bc243ebd53d4c8f6a165da
dir="${XDG_DATA_HOME:-$HOME/.local/share}/zivi/engine"
if [[ ! -d $dir/.git ]]; then
  git clone -q https://github.com/Wok3b/moe-stream "$dir"
fi
git -C "$dir" fetch -q origin
[[ $(git -C "$dir" rev-parse HEAD) == "$pin" ]] || git -C "$dir" checkout -q "$pin"
patch="$(dirname "$(readlink -f "$0")")/short-prompts.patch"
git -C "$dir" apply --reverse --check "$patch" 2>/dev/null || git -C "$dir" apply "$patch"
git -C "$dir" submodule update --init --depth 1
cd "$dir"
# The web UI is off: it is fetched from the network at build time and zivi does not use it.
./build.sh -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF
echo "engine ready: $dir/llama.cpp/build/bin/llama-server"
