import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/zivi")
from zivi.desktop.pointer import Pointer
from zivi import actions as a
out = json.loads(subprocess.check_output(["swaymsg", "-r", "-t", "get_outputs"]))[0]["rect"]; W, H = out["width"], out["height"]
page = subprocess.Popen([sys.executable, "/t/page.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); end = time.time() + 15
while not Path("/tmp/where").exists() and time.time() < end: time.sleep(.2)
P = json.loads(Path("/tmp/where").read_text()); ev = lambda: Path("/tmp/events").read_text().splitlines() if Path("/tmp/events").exists() else []
bad = 0


def step(name, want, fn):
    global bad
    n = len(ev()); t = time.time()
    try:
        with Pointer() as p: fn(p)
    except Exception as e: print("  error", type(e).__name__, e)
    ms = (time.time() - t) * 1000; time.sleep(.4); got = ev()[n:]; ok = any(g.startswith(want) for g in got); bad += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name} in {ms:.0f} ms -> {got[:3]}")


for n in ("Save", "Cancel", "Settings"): step("click " + n, "clicked " + n, lambda p: (p.move(*P[n], W, H), p.click()))
step("right click", "right Save", lambda p: (p.move(*P["Save"], W, H), p.click("right")))
step("scroll", "scrolled", lambda p: (p.move(*P["list"], W, H), p.scroll(5)))
with Pointer() as p: p.move(*P["entry"], W, H); p.click()
a.type_("hello from zivi"); time.sleep(.5); ok = ev()[-1] == "text hello from zivi"; bad += not ok; print("  ok  " if ok else "  FAIL", "typed into it ->", ev()[-1])
subprocess.run(["grim", "/out/page.png"]); print("mouse result", bad); page.kill()
