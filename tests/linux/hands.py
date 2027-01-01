"""Spoken mouse and keyboard requests against a real window. Runs in the desktop it is started in: use a nested or headless one.

    OUT=/tmp/x python3 tests/linux/hands.py
"""
import os
import subprocess
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(root))
from zivi import agent, log, screen  # noqa: E402
from zivi.desktop.base import ActionError  # noqa: E402

log.c.LOG_DAYS = 0
events = Path(os.environ["OUT"], "events")
events.write_text("")
page = subprocess.Popen([sys.executable, Path(__file__).with_name("hands_page.py")], stderr=subprocess.DEVNULL)
time.sleep(4)
asked, shown, bad = [], [], 0


def no_model(*a, **k):
    raise ActionError("no model in this test")


screen.ask_eyes = no_model


def say(text, want, answer=True, asks=0, wait=0.5):
    global bad
    before = len(events.read_text().splitlines())
    asked.clear()
    shown.clear()
    t0 = time.monotonic()
    r = agent.Agent(show=shown.append, confirm=lambda w, hand=False: asked.append(w) or answer, small=None, big=None).handle(text)
    took = time.monotonic() - t0
    time.sleep(wait)
    got = events.read_text().splitlines()[before:]
    ok = (any(g.startswith(want) for g in got) if want else not [g for g in got if not g.startswith("over")]) and len(asked) == asks
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {text} ({took:.1f}s, {r['route']})" + ("" if ok else f" wanted {want!r} got {got[-6:]} asked {asked} shown {shown}"), flush=True)


try:
    say("click Report", "button1x1 Report")
    say("control click Report", "ctrl+button1x1 Report")
    say("control click Archive and then control click Holiday", "ctrl+button1x1 Holiday")
    say("shift click Holiday", "shift+button1x1 Holiday")
    say("click Archive", "button1x1 Archive")                       # no key is left held down
    say("right click Archive", "button3x1 Archive")
    say("middle click Holiday", "button2x1 Holiday")
    say("double click Archive", "button1x2 Archive")
    say("hover over Report", "over Report")
    say("click here", "button1x1 Report", asks=int("SWAYSOCK" in os.environ and "HYPRLAND_INSTANCE_SIGNATURE" not in os.environ))
    say("drag Report to Archive", "dropped report", wait=1)
    say("click Delete", None, answer=False, asks=1)
    say("type Hello there in the message box", "text Hello there")
    say("press control a", "key ctrl+a")
    say("type See you at 5 and press enter", "sent See you at 5", asks=1)
    say("type Never sent and press enter", None, answer=False, asks=1)
    say("press shift tab", "key shift+")
    say("press escape", "key Escape")
    say("scroll down a lot", "scrolled")
    shot = os.environ["OUT"] + "/hands.png"
    subprocess.run(["grim", "-o", agent.desk.screen()["name"], shot], check=False, timeout=8)
finally:
    page.kill()
print("failures", bad)
sys.exit(bool(bad))
