"""Real actions against a real (headless) desktop inside a container."""
import os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/zivi")
from zivi import actions as a
from zivi.desktop import desk
bad = 0


def check(name, fn, want=lambda r: True):
    global bad
    try:
        r = fn(); ok = want(r)
    except Exception as e:
        r, ok = f"{type(e).__name__}: {e}", False
    bad += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name}: {str(r)[:140]!r}", flush=True)


def until(fn, s=8):
    end = time.time() + s
    while time.time() < end:
        try:
            if fn(): return True
        except Exception: pass
        time.sleep(.2)
    return False


kind = desk.session(); print("session", kind, "| missing", desk.missing())
out = Path("/tmp/typed.txt"); out.unlink(missing_ok=True)
term = ["foot", "-a", "testterm"] if kind == "sway" else ["xterm", "-class", "testterm", "-e"]
subprocess.Popen([*term, "sh", "-c", "read line; echo \"$line\" > /tmp/typed.txt; sleep 600"], stderr=subprocess.DEVNULL)
check("window appears", lambda: until(lambda: a.find_window("testterm")), bool)
check("windows", lambda: a.listing(""), lambda r: "testterm" in r)
check("focus", lambda: a.focus("testterm"))
check("active window", lambda: until(lambda: next(w for w in desk.windows() if w["active"])["app"] == "testterm"), bool)
check("type", lambda: a.type_("hello zivi 42")); time.sleep(.5)
check("key", lambda: a.key("enter"))
check("text arrived", lambda: (until(out.exists), time.sleep(.3), out.read_text().strip())[2], lambda r: r == "hello zivi 42")
check("move", lambda: a.move("3"))
check("moved", lambda: until(lambda: a.find_window("testterm")["workspace"] == "3"), bool)
check("workspace", lambda: a.workspace("3"))
check("close by name", lambda: a.close("testterm"))
check("closed", lambda: until(lambda: a.find_window("testterm") is None), bool)
check("apps", lambda: len(desk.apps()), lambda r: r > 0)
check("screenshot", lambda: a.screenshot(""), lambda r: Path(r.split(" ", 1)[1]).stat().st_size > 0)
Path.home().joinpath("lease agreement.txt").write_text("rent")
check("find", lambda: a.find("lease"), lambda r: r == "~/lease agreement.txt")
check("read", lambda: a.read("lease agreement.txt"), lambda r: r == "rent")
sys.exit(bool(bad))
