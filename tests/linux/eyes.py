import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/zivi")
from zivi import actions as a, fast
page = subprocess.Popen([sys.executable, "/t/page.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); end = time.time() + 15
while not Path("/tmp/where").exists() and time.time() < end: time.sleep(.2)
ev = lambda: Path("/tmp/events").read_text().splitlines() if Path("/tmp/events").exists() else []
bad = 0
for said, want in (("click Save", "clicked Save"), ("click on the settings button", "clicked Settings"), ("right click cancel", "right Cancel"), ("click cancel", "clicked Cancel"), ("scroll down", "scrolled")):
    n = len(ev()); t = time.time()
    try: r = a.perform(*fast.match(said), lambda w: True)
    except Exception as e: r = f"{type(e).__name__}: {e}"
    ms = time.time() - t; time.sleep(.3); got = ev()[n:]; ok = bool(got) and got[0].startswith(want); bad += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} \"{said}\" {ms:.2f}s -> {r} | app saw {got[:2]}")
n = len(ev())
try: a.perform("click", "Banana", lambda w: True); r = "clicked something!"
except Exception as e: r = str(e)
time.sleep(.3); print("  something that is not there:", r, "| app saw", ev()[n:]); bad += bool(ev()[n:])
print("eyes result", bad); page.kill()
