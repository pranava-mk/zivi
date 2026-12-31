#!/usr/bin/env bash
# Build llama-server: official llama.cpp at a pinned commit + engine/llama.patch + engine/stream (vendored).
set -euo pipefail
tag=b13853
commit=12994e6f6b5456ad374b9f48846cbfe493cbae04
here=$(dirname "$(readlink -f "$0")")
src="${XDG_DATA_HOME:-$HOME/.local/share}/zivi/engine/llama.cpp"
if [[ ! -d $src/.git ]]; then
  git clone -q --depth 1 --branch "$tag" https://github.com/ggml-org/llama.cpp "$src"
fi
[[ $(git -C "$src" rev-parse HEAD) == "$commit" ]] || { echo "llama.cpp is not at $commit; delete $src and run again" >&2; exit 1; }
git -C "$src" reset -q --hard
git -C "$src" apply "$here/llama.patch"
harden="-D_FORTIFY_SOURCE=3 -fstack-protector-strong -fstack-clash-protection -fcf-protection"
link="-Wl,-z,relro,-z,now"
# No TLS, UI, RPC or downloads: the engine only ever answers on a private unix socket.
cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DGGML_RPC=OFF \
  -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF \
  -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DCMAKE_C_FLAGS="$harden" -DCMAKE_CXX_FLAGS="$harden" \
  -DCMAKE_EXE_LINKER_FLAGS="-pie $link" -DCMAKE_SHARED_LINKER_FLAGS="$link" -DMOE_STREAM_DIR="$here/stream" "$@"
cmake --build "$src/build" -j "$(nproc)" --target llama-server
echo "engine ready: $src/build/bin/llama-server"
