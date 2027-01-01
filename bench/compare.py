"""Same model, same requests, same memory cap: FreeDive's offline engine flags against zivi's.

FreeDive (nng-tsp/FreeDive, src/freedive/local_runtime.py) runs stock llama-server, which memory-maps
the model. Here it gets the same binary with the expert cache off, so only the streaming differs.
Nothing is executed on the desktop: actions are recorded, not performed.

    python3 bench/compare.py [8G ...] [--only zivi|freedive]
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from zivi import agent, config as c, engine, fast, log  # noqa: E402

log.c.LOG_DAYS = 0

REQUESTS = [
    "open spotify", "set the volume to 40",
    "open the browser and turn the volume down",
    "remind me in 25 minutes to check the oven and pause the music",
    "go to youtube and search for lofi beats",
    "what is the difference between TCP and UDP",
    "take a screenshot, then go to workspace 3 and open the terminal",
    "find my resume",
]


def evict(path):
    fd = os.open(path, os.O_RDONLY)
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    os.close(fd)


def freedive(mem):
    """FreeDive's flags on zivi's build, with streaming off."""
    return engine.Engine("freedive", c.MODEL, mem, [
        "--threads", "4", "--threads-batch", "8", "--batch-size", "1024", "--ubatch-size", "512", "--flash-attn", "auto",
        "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--cache-reuse", "256", "--ctx-size", str(c.CTX),
        "--no-repack"])      # added: without it the kernel kills the server while loading


def measure(kind, mem):
    engines = [freedive(mem)] if kind == "freedive" else [engine.SMALL, engine.BIG]
    for e in engines:
        e.stop()
        evict(e.model)
        e.start(600)
        e.chat([*agent.prompt(), {"role": "user", "content": "hi"}], max_tokens=1)
    rows = []

    def do(verb, arg, _confirm, _tainted=False):
        did.append(f"{verb} {arg}".strip())
        return "~/Documents/resume.pdf" if verb == "find" else "ok"

    matcher = fast.match
    if kind == "freedive":
        fast.match = lambda text: None
    try:
        for text in REQUESTS:
            did = []
            kw = {"small": lambda *a, **k: ("", {}), "big": engines[0].chat} if kind == "freedive" else {}
            t0 = time.monotonic()
            r = agent.Agent(show=lambda t: did.append(f"say {t}") if t != "ok" else None, do=do, **kw).handle(text)
            rows.append({"text": text, "route": r["route"], "first_action_s": r["first_action_s"],
                         "total_s": time.monotonic() - t0, "did": did})
            print(f"  {kind:8} {r['route']:8}{r['first_action_s'] or 0:7.2f}s first {rows[-1]['total_s']:7.2f}s total  "
                  f"{text!r} -> {did}", flush=True)
    finally:
        fast.match = matcher
        for e in engines:
            e.stop()
    out = {"engine": kind, "mem": mem, "median_first_action_s": median(r["first_action_s"] or 0 for r in rows),
           "sum_total_s": sum(r["total_s"] for r in rows), "requests": rows}
    print(json.dumps({k: v for k, v in out.items() if k != "requests"}), flush=True)
    return out


if __name__ == "__main__":
    args, kinds = sys.argv[1:], ("freedive", "zivi")
    if "--only" in args:
        i = args.index("--only")
        kinds = (args[i + 1],)
        del args[i:i + 2]
    c.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = Path(__file__).with_name("results.json")
    results = json.loads(path.read_text()) if path.exists() else []
    for mem in args or ["8G"]:
        for kind in kinds:
            new = measure(kind, mem)
            results = [r for r in results if (r["engine"], r["mem"]) != (kind, mem)] + [new]
            path.write_text(json.dumps(results, indent=1))
    print("saved", path)
