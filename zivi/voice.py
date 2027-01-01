"""Push to talk: press once to record, press again to send. Speech to text runs locally in Hex."""
import os
import signal
import subprocess
import threading
import time

from . import config as c

WAV = c.RUN / "ask.wav"
PID = c.RUN / "record.pid"
ONE = threading.Lock()
MAX_S = 30          # the overlay stops a forgotten recording after this long


def recording():
    """The recorder's pid if it is really still running."""
    try:
        pid = int(PID.read_text())
        with open(f"/proc/{pid}/comm") as f:
            return pid if f.read().strip().startswith("pw-") else None
    except (OSError, ValueError):
        return None


def start():
    c.RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
    WAV.unlink(missing_ok=True)
    p = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1", str(WAV)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    PID.write_text(str(p.pid))
    return p


def stop():
    pid = recording()
    PID.unlink(missing_ok=True)
    if pid:
        os.kill(pid, signal.SIGINT)
        for _ in range(40):
            if not os.path.exists(f"/proc/{pid}"):
                break
            time.sleep(0.025)


def transcribe(path=WAV):
    """Hex keeps its model loaded, so a short sentence takes about 0.2 s. It takes one at a time and refuses a second."""
    try:
        with ONE:
            for _ in range(20):
                p = subprocess.run(["hex", "transcribe", str(path)], capture_output=True, text=True, timeout=60)
                if not p.returncode or "busy" not in p.stderr:
                    break
                time.sleep(0.1)                  # somebody else is using Hex
    finally:
        path.unlink(missing_ok=True)         # the recording is not kept
    if "no speech" in p.stderr:
        return ""
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[:200] or "transcription failed")
    return p.stdout.strip()
