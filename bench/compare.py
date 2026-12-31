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
import urllib.request
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from zivi import agent, config as c, engine, fast  # noqa: E402

PORT = 8441
URL = f"http://127.0.0.1:{PORT}"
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


def launch(kind, mem):
    env = []
    if kind == "zivi":
        cmd = engine.command()
        cmd = cmd[cmd.index(str(c.SERVER)):]
        cmd[cmd.index("--port") + 1] = str(PORT)
        env = [f"--setenv={k}={v}" for k, v in engine.ENV.items()]
    else:
        cmd = [str(c.SERVER), "--host", "127.0.0.1", "--port", str(PORT), "--model", str(c.MODEL),
               "--threads", "4", "--threads-batch", "8", "--batch-size", "1024", "--ubatch-size", "512",
               "--parallel", "1", "--flash-attn", "auto", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
               "--cache-reuse", "256", "--ctx-size", str(c.CTX), "--jinja",
               "--no-repack"]    # added: with FreeDive's exact flags the kernel kills it at 8 GB while loading
    subprocess.run(["systemctl", "--user", "stop", "zivi-bench"], stderr=subprocess.DEVNULL)
    evict(c.MODEL)
    t0 = time.monotonic()
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit=zivi-bench",
                    "-p", f"MemoryMax={mem}", "-p", "MemorySwapMax=0", *env, *cmd], check=True)
    while time.monotonic() - t0 < 600:
        try:
            if urllib.request.urlopen(f"{URL}/health", timeout=1).status == 200:
                return time.monotonic() - t0
        except OSError:
            time.sleep(0.2)
            if subprocess.run(["systemctl", "--user", "is-active", "--quiet", "zivi-bench"]).returncode:
                break
    raise SystemExit(f"{kind}: engine did not start")


def measure(kind, mem):
    rows, load = [], launch(kind, mem)

    def chat(messages, **kw):
        return engine.chat(messages, url=URL, **kw)

    # the instructions are read once per engine start; timed on its own
    _, s = chat([{"role": "system", "content": agent.SYSTEM}, {"role": "user", "content": "hi"}], max_tokens=1)
    warm = s["total_s"]
    matcher = fast.match
    if kind != "zivi":
        fast.match = lambda t: None
    try:
        for text in REQUESTS:
            did = []

            def do(verb, arg, _confirm):
                did.append(f"{verb} {arg}".strip())
                return "~/Documents/resume.pdf" if verb == "find" else "ok"
            t0 = time.monotonic()
            r = agent.Agent(show=lambda t: did.append(f"say {t}") if t != "ok" else None, do=do, chat=chat).handle(text)
            turns = r.get("turns", [])
            rows.append({"text": text, "route": r["route"], "first_action_s": r["first_action_s"],
                         "total_s": time.monotonic() - t0, "did": did,
                         "tok_s": [t.get("predicted_per_second") for t in turns if t.get("predicted_n", 0) > 3]})
            print(f"  {kind:8} {rows[-1]['first_action_s'] or 0:7.2f}s first  {rows[-1]['total_s']:7.2f}s total  "
                  f"{text!r} -> {did}", flush=True)
    finally:
        fast.match = matcher
    speeds = [x for r in rows for x in r["tok_s"] if x]
    out = {"engine": kind, "mem": mem, "load_s": load, "read_instructions_s": warm,
           "decode_tok_s": median(speeds) if speeds else None,
           "median_first_action_s": median(r["first_action_s"] or 0 for r in rows),
           "sum_total_s": sum(r["total_s"] for r in rows), "requests": rows}
    subprocess.run(["systemctl", "--user", "stop", "zivi-bench"])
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
