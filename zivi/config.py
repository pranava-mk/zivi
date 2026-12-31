"""Paths and defaults. Every value can be overridden with a ZIVI_* environment variable."""
import os
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "zivi"
RUN = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "zivi"     # private to this user
STATE = DATA / "state"
ENGINE = Path(os.environ.get("ZIVI_ENGINE", DATA / "engine"))
SERVER = ENGINE / "llama.cpp/build/bin/llama-server"
MODELS = DATA / "models"
# (url, sha256): setup refuses a file that does not match
BIG_MODEL = ("https://huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF/resolve/main/"
             "Qwen3-30B-A3B-Instruct-2507-Q4_K_M.gguf",
             "6c997b8af17debdfb01d890214400ccbab00db6acc0ba8da5de1cc906c4774d0")
SMALL_MODEL = ("https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/resolve/main/gemma-4-E2B_q4_0-it.gguf",
               "fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634")
# the eyes: finds icons on a screenshot
_QWEN = "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/main/"
EYES_MODEL = (_QWEN + "Qwen3VL-2B-Instruct-Q4_K_M.gguf", "089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae")
EYES_VISION = (_QWEN + "mmproj-Qwen3VL-2B-Instruct-F16.gguf",
               "c3d5afbef5287953acd57b4043d2269456e5761a4eaccb3b71b062996970aea5")
EYES, VISION = (MODELS / m[0].rsplit("/", 1)[1] for m in (EYES_MODEL, EYES_VISION))
MODEL = MODELS / BIG_MODEL[0].rsplit("/", 1)[1]
SMALL = MODELS / SMALL_MODEL[0].rsplit("/", 1)[1]
MEM_GB = float(os.environ.get("ZIVI_MEM", "8"))     # hard memory cap for the 30B engine
CTX = int(os.environ.get("ZIVI_CTX", "4096"))
THREADS = int(os.environ.get("ZIVI_THREADS", "4"))
IO_THREADS = int(os.environ.get("ZIVI_IO_THREADS", "4"))
IDLE_S = int(os.environ.get("ZIVI_IDLE", "600"))        # stop the small engine after this long unused
BIG_IDLE_S = int(os.environ.get("ZIVI_BIG_IDLE", "180"))  # and the big one
