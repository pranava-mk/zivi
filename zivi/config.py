"""Paths and defaults. Every value can be overridden with a ZIVI_* environment variable."""
import os
import subprocess
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "zivi"
RUN = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "zivi"     # private to this user
STATE = DATA / "state"
ENGINE = Path(os.environ.get("ZIVI_ENGINE", DATA / "engine"))
SERVER = ENGINE / "llama.cpp/build/bin/llama-server"
MODELS = DATA / "models"
LOGS = DATA / "logs"
LOG_DAYS = int(os.environ.get("ZIVI_LOG_DAYS", "14"))     # 0 keeps no log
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
LISTEN_MIN = int(os.environ.get("ZIVI_LISTEN_MIN", "30"))    # the microphone goes off after this long without a request
SOUND = os.environ.get("ZIVI_SOUND", "1") != "0"

# the ears: when somebody speaks, and who. The library is two wheels, unpacked into a folder of their own.
EARS = DATA / "ears"
PROFILE = DATA / "voice.json"      # numbers that describe your voice, not a recording
_PY = "https://files.pythonhosted.org/packages/"
_WHEEL = "sherpa_onnx-2.0.4-cp{0}-cp{0}-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"
EARS_WHEELS = {
    "3.12": (_PY + "43/73/eb35466015d61ef29a1e6f5c10fdc7ebf151108101e58e9082a5243d8f2c/" + _WHEEL.format(312),
             "7b36dccf08068325026bd5424213c531620a2439b0e3486d8846e21a024d7210"),
    "3.13": (_PY + "6a/ca/f4ddeaa7ac802ff2097fa5535149ece68765334f6dc707d8e6373fe7a36e/" + _WHEEL.format(313),
             "95bdde099e4dceb73d8579ee4a3840d0493522434345b80408f12cd1e2137079"),
    "3.14": (_PY + "d1/44/58b27ae47779c51bc4a4b530f8cfa4971dced655ebd5457fb15d9ec00df7/" + _WHEEL.format(314),
             "2995513aec4686ff2f47b50550a08455120543bf7093abdf69c0dc2aa13da901"),
}
EARS_CORE = (_PY + "eb/49/72fc824414b42d3f0729f9b6ed7f43c1c506b085b0f927f6217ebcbe6c02/"
             "sherpa_onnx_core-2.0.4-py3-none-manylinux2014_x86_64.whl",
             "085a997fd0d12f1b0dcc98c72dfeed8127be31d88399fb28122c524cb4585698")
_SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
VAD_MODEL = (_SHERPA + "asr-models/silero_vad.onnx", "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6")
VOICE_MODEL = (_SHERPA + "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
               "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b")
# hears the name on its own; a transcriber often writes nothing for one short word
NAME_MODEL = (_SHERPA + "kws-models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2",
              "68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6")
NAME = DATA / "name"
VAD, VOICES = (MODELS / m[0].rsplit("/", 1)[1] for m in (VAD_MODEL, VOICE_MODEL))


def version():
    """The commit that is running, for the log."""
    git = subprocess.run(["git", "-C", Path(__file__).parent, "log", "-1", "--format=%h %cs"], capture_output=True, text=True)
    return git.stdout.strip() or "unknown"
