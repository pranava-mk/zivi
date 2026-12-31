"""Start, stop and query the streaming engine (llama-server with an expert cache)."""
import hashlib
import json
import subprocess
import time
import urllib.error
import urllib.request

from . import config as c

# MOE_PREDICT_MIN_BATCH comes from engine/short-prompts.patch
ENV = {"MOE_CACHE_SLOTS": "auto", "MOE_IO_THREADS": str(c.IO_THREADS), "MOE_PREDICT_MIN_BATCH": "64"}
URL = f"http://127.0.0.1:{c.PORT}"


def healthy(timeout=1.0):
    try:
        with urllib.request.urlopen(f"{URL}/health", timeout=timeout) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def command():
    """The systemd-run command: a memory cap, no swap (the cache must not go to zram)."""
    env = ENV
    cmd = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={c.UNIT}",
           "-p", f"MemoryMax={c.MEM}", "-p", "MemorySwapMax=0"]
    cmd += [f"--setenv={k}={v}" for k, v in env.items()]
    return cmd + [str(c.SERVER), "-m", str(c.MODEL), "--host", "127.0.0.1", "--port", str(c.PORT),
                  "-c", str(c.CTX), "-np", "1", "-t", str(c.THREADS), "-tb", "8", "-lzm", "on", "--jinja",
                  "--slot-save-path", str(c.STATE)]


def slot(action):
    """Save or restore the prompt cache, so a restarted engine does not read the instructions again."""
    from .agent import GRAMMAR, SYSTEM
    tag = hashlib.sha256((SYSTEM + GRAMMAR).encode()).hexdigest()[:8]
    name = f"prompt-{c.CTX}-{tag}.kv"
    req = urllib.request.Request(f"{URL}/slots/0?action={action}", json.dumps({"filename": name}).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError):
        return None


def start(wait=180):
    if healthy():
        return 0.0
    c.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in (c.SERVER, c.MODEL):
        if not path.exists():
            raise SystemExit(f"zivi: missing {path}. Run: zivi setup")
    t0 = time.monotonic()
    active = subprocess.run(["systemctl", "--user", "is-active", "--quiet", c.UNIT]).returncode == 0
    if not active:
        subprocess.run(command(), check=True)
    while time.monotonic() - t0 < wait:
        if healthy():
            return time.monotonic() - t0
        if subprocess.run(["systemctl", "--user", "is-active", "--quiet", c.UNIT]).returncode != 0:
            break
        time.sleep(0.2)
    raise SystemExit(f"zivi: the engine did not start. See: journalctl --user -u {c.UNIT}")


def stop():
    subprocess.run(["systemctl", "--user", "stop", c.UNIT], stderr=subprocess.DEVNULL)


def chat(messages, max_tokens=200, on_text=None, url=URL, extra=None):
    """Stream one reply. Returns (text, stats); on_text gets each piece as it arrives."""
    body = {"messages": messages, "stream": True, "temperature": 0, "max_tokens": max_tokens,
            "cache_prompt": True, "timings_per_token": False, **(extra or {})}
    req = urllib.request.Request(f"{url}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    t0, first, out, timings = time.monotonic(), None, [], {}
    with urllib.request.urlopen(req, timeout=1800) as r:
        for raw in r:
            if not raw.startswith(b"data: ") or raw.strip() == b"data: [DONE]":
                continue
            d = json.loads(raw[6:])
            timings = d.get("timings") or timings
            for ch in d.get("choices", []):
                piece = ch.get("delta", {}).get("content")
                if piece:
                    first = first or time.monotonic() - t0
                    out.append(piece)
                    if on_text:
                        on_text(piece)
    return "".join(out), {"first_s": first, "total_s": time.monotonic() - t0, **timings}
