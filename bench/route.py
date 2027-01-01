"""Accuracy and speed on the graded requests: the 30B alone against the full router. Nothing runs on the desktop.

    python3 bench/route.py [DEV|TEST]
"""
import json
import re
import sys
import time
from pathlib import Path
from statistics import mean, median

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
import graded  # noqa: E402
from zivi import actions, agent, engine, fast, log  # noqa: E402

log.c.LOG_DAYS = 0


APPS = {"browser", "terminal", "files", "spotify", "telegram", "calendar", "calculator", "editor", "obsidian"}


def right(did, want):
    did = [re.sub(r"^open (?=\S+\.[a-z]{2,}$)", "web ", d) for d in did]     # actions.open_ does this too
    return len(did) == len(want) and all(re.fullmatch(w, d, re.I) for w, d in zip(want, did))


def ask(text, router):
    did = []

    def do(verb, arg, _confirm, _tainted=False, own=False):
        did.append("key ctrl+c" if arg == "copy" else f"{verb} {arg}".strip())
        if verb in ("open", "focus") and arg.lower() not in APPS:
            did.pop()                    # as on a real desktop: no such app or window, so the next route gets it
            raise actions.ActionError(f"no app or window called {arg}")
        if verb in actions.LOOKUPS:
            raise actions.Declined       # the commands up to the first lookup are what gets graded
        return "ok"
    kw = {} if router else {"small": lambda *a, **k: ("", {})}
    a = agent.Agent(show=lambda t: did.append(f"say {t}") if t not in ("ok", "Stopped") else None, do=do, **kw)
    t0 = time.monotonic()
    r = a.handle(text)
    return did, r["route"], r["first_action_s"] or 0, time.monotonic() - t0


def main(name):
    rows, matcher = {}, fast.match
    for e in (engine.SMALL, engine.BIG):
        e.warm(agent.prompt())
    for label, router in (("30B alone", False), ("router", True)):
        fast.match = matcher if router else lambda t: None
        rows[label] = []
        for text, want in getattr(graded, name):
            did, route, first, total = ask(text, router)
            rows[label].append({"text": text, "did": did, "right": right(did, want), "route": route,
                                "first_s": first, "total_s": total})
            if not rows[label][-1]["right"]:
                print(f"  {label}: wrong {text!r} -> {did}", flush=True)
    fast.match = matcher
    for label, rs in rows.items():
        print(f"{label:10} {sum(r['right'] for r in rs)}/{len(rs)} right, total median {median(r['total_s'] for r in rs):.2f}s "
              f"mean {mean(r['total_s'] for r in rs):.2f}s, first action median {median(r['first_s'] for r in rs):.2f}s")
    old = {r["text"]: r for r in rows["30B alone"]}
    for route in ("instant", "small", "stopped", "big"):
        rs = [r for r in rows["router"] if r["route"] == route]
        if rs:
            print(f"  {route:8} {len(rs):3} requests: {median(r['total_s'] for r in rs):.2f}s, "
                  f"30B alone {median(old[r['text']]['total_s'] for r in rs):.2f}s")
    Path(__file__).with_name(f"route-{name}.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "TEST")
