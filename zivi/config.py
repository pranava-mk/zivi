"""Paths and defaults. Every value can be overridden with a ZIVI_* environment variable."""
import os
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "zivi"
RUN = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "zivi"
STATE = DATA / "state"
ENGINE = Path(os.environ.get("ZIVI_ENGINE", DATA / "engine"))
SERVER = ENGINE / "llama.cpp/build/bin/llama-server"
MODEL_URL = ("https://huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF/resolve/main/"
             "Qwen3-30B-A3B-Instruct-2507-Q4_K_M.gguf")
MODEL = Path(os.environ.get("ZIVI_MODEL", DATA / "models" / MODEL_URL.rsplit("/", 1)[1]))
PORT = int(os.environ.get("ZIVI_PORT", "8439"))
MEM = os.environ.get("ZIVI_MEM", "8G")          # hard memory cap for the engine
CTX = int(os.environ.get("ZIVI_CTX", "4096"))
THREADS = int(os.environ.get("ZIVI_THREADS", "4"))
IO_THREADS = int(os.environ.get("ZIVI_IO_THREADS", "4"))
IDLE_S = int(os.environ.get("ZIVI_IDLE", "600"))  # free the memory after this long unused
UNIT = "zivi-engine"
