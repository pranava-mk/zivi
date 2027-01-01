"""What zivi can do on the desktop. A fixed list of verbs. None of them is a shell: see shell.py, which only takes your own words."""
import os
import re
import time
import urllib.parse
from difflib import get_close_matches
from pathlib import Path

from . import screen
from .desktop import desk
from .desktop.base import ActionError

HOME = Path.home()
NEEDS_OK = {"type", "key"}      # can send something or lose work
# read() also refuses anything under a hidden file or folder: .ssh, .config, .env, browser profiles, shell history
SECRET = re.compile(r"keyring|password|passwd|secret|credential|token|wallet|private.?key|id_(rsa|dsa|ecdsa|ed25519)"
                    r"|\.(pem|key|kdbx?|p12|pfx)$", re.I)


class Declined(ActionError):
    """The user said no. The whole request ends there."""


class LeftOpen(Declined):
    """Closing would lose work. Nobody tries again on their own, the user decides."""


ALIASES = {"browser": "browser", "terminal": "terminal", "files": "files", "file manager": "files", "editor": "editor"}


def match(name, names):
    """Exact, then prefix, then whole word, then close spelling. None when nothing fits."""
    name = name.lower().strip()
    if name in names:
        return name
    for test in (lambda n: n.startswith(name), lambda n: name in n.split()):
        hits = sorted(filter(test, names), key=len)
        if hits:
            return hits[0]
    close = get_close_matches(name, names, 1, 0.75)
    return close[0] if close else None


# what people call an app, when its window goes by another name
KINDS = {"terminal": r"foot|ghostty|kitty|alacritty|wezterm|konsole|ptyxis|xterm|terminal",
         "browser": r"browser|brave|chrom|firefox|zen|librewolf|vivaldi",
         "files": r"nautilus|dolphin|thunar|nemo|pcmanfm", "editor": r"editor|code|zed|gedit|kate|mousepad|sublime"}
KINDS["file manager"] = KINDS["files"]


def find_window(name, titles=True):
    """The window in use first, then by app, then by title."""
    name = re.sub(r"^(the|my) | (app|window)$", "", name.lower().strip())
    ws = sorted(desk.windows(), key=lambda w: not w["active"])
    tests = [lambda w: name in w["app"].lower()]
    if name in KINDS:
        tests.append(lambda w: re.search(KINDS[name], w["app"], re.I))
    if titles:
        tests.append(lambda w: name in w["title"].lower())
    for test in tests:
        for w in ws:
            if name and test(w):
                return w
    return None


SITE = re.compile(r"(https?://)?([\w-]+\.)+[a-zA-Z]{2,}(/\S*)?")


def open_(arg):
    found = desk.apps()
    if SITE.fullmatch(arg) and arg.lower() not in found:
        return web(arg)
    if arg.lower() in ALIASES and desk.default(ALIASES[arg.lower()]):
        return f"opened {arg}"
    hit = match(arg, found)
    if not hit:
        raise ActionError(f"no app called {arg}")
    desk.launch(found[hit])
    return f"opened {hit}"


def web(arg):
    if SITE.fullmatch(arg):
        url = arg if arg.startswith("http") else "https://" + arg
    else:
        url = "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(arg)
    desk.browse(url)
    return f"opened {url}"


def focus(arg):
    w = find_window(arg)
    if not w:
        raise ActionError(f"no window matches {arg}")
    desk.focus(w)
    return f"focused {w['app']}"


def number(arg, low, high):
    if not re.fullmatch(r"\d+", arg) or not low <= int(arg) <= high:
        raise ActionError(f"needs a number from {low} to {high}")
    return int(arg)


def workspace(arg):
    n = number(arg, 1, 10)
    desk.workspace(n)
    return f"workspace {n}"


def move(arg):
    n = number(arg, 1, 10)
    desk.move(n)
    return f"moved window to {n}"


# how editors mark a file with changes: "* notes.txt", "notes.txt (modified)"
UNSAVED = re.compile(r"^\s*[●•*]|[●•*]\s*$|\*\s+[-–—]|\((modified|unsaved)\)|\bunsaved\b", re.I)
ASKS = re.compile(r"\b(unsaved|discard|(don.?t|without) sav\w+|save (your |the )?(changes|document|file)|save\b.{0,80}\bbefore clos)", re.I | re.S)


def until(test, secs):
    end = time.monotonic() + secs
    while not test():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def window(wid):
    return next((w for w in desk.windows() if w["id"] == wid), None)


def close(arg, confirm=None):
    """Save what is unsaved, then close. Asks only when closing would end something that cannot be saved."""
    arg = re.sub(r"^(?:(?:this|that|the|my|current|the current) )?(?:window|app)$", "", arg.strip(), flags=re.I)
    if arg == "everything":
        return close_all(confirm)
    if arg == "tab":
        return close_tab()
    w = find_window(arg, titles=False) if arg else next((w for w in desk.windows() if w["active"]), None)
    if not w and arg:
        w = find_window(arg)
        if w and not (confirm and confirm(f"close {w['app']}: {w['title'][:60]}")):       # a title is a weaker hint
            raise Declined("stopped")
    if not w:
        raise ActionError("no window to close")
    return close_window(w, confirm)


def close_window(w, confirm):
    name, saved = w["app"].split(".")[-1], False
    job = desk.running(w)
    if job and not (confirm and confirm(f"close {name}? {job} is still running in it")):
        raise Declined("stopped")
    others = {x["id"] for x in desk.windows()}
    if not job and UNSAVED.search(w["title"]):
        saved = save_first(w)
        if any(x["id"] not in others for x in desk.windows()):
            raise LeftOpen(f"{name} has new work that needs a file name, so I left it open")
    desk.close(w)
    if not until(lambda: not window(w["id"]), 1.2):
        saved = answer(w, name) or saved
    return f"saved and closed {name}" if saved else f"closed {name}"


def close_tab():
    w = next((w for w in desk.windows() if w["active"]), None)
    if not w or not re.search(f"{KINDS['browser']}|{KINDS['files']}", w["app"], re.I):
        raise ActionError("closing a tab works in a browser or the file manager")
    desk.press(["ctrl"], "w")
    return "closed the tab"


def close_all(confirm):
    """Every window on this workspace, one after the other, each with the same care."""
    ws = desk.windows()
    here = next((w["workspace"] for w in ws if w["active"]), None)
    ws = [w for w in ws if w["workspace"] == here]
    if not ws:
        raise ActionError("no window to close")
    if len(ws) > 1 and not (confirm and confirm(f"close all {len(ws)} windows on workspace {here}? Unsaved work is saved first")):
        raise Declined("stopped")
    left = []
    for w in ws:
        try:
            close_window(w, confirm)
        except ActionError as e:
            left.append(str(e) if isinstance(e, LeftOpen) else f"{w['app'].split('.')[-1]} stayed open")
    if left:
        raise LeftOpen(f"closed {len(ws) - len(left)} of {len(ws)}. " + ". ".join(left))
    return f"closed {len(ws)} windows" if len(ws) > 1 else "closed 1 window"


def save_first(w):
    desk.focus(w)
    if not until(lambda: (window(w["id"]) or {}).get("active"), 1):
        return False                              # never press keys in some other window
    desk.press(["ctrl"], "s")
    return until(lambda: not UNSAVED.search((window(w["id"]) or {"title": ""})["title"]), 1.5)


def answer(w, name):
    """The app did not close: when it is asking about unsaved work, press its own Save button."""
    left_open = LeftOpen(f"{name} is asking something before it closes, so I left it open")
    try:
        desk.focus(w)
        time.sleep(0.25)
        others = {x["id"] for x in desk.windows()}
        scr = desk.screen()
        ppm = desk.capture(scr)
        seen = screen.both(ppm)
        if not any(ASKS.search(" ".join(x[0] for x in words)) for words in seen):
            if until(lambda: not window(w["id"]), 2):       # it was only slow
                return False
            raise left_open
        spot = screen.button(ppm, "save")
        if not spot:
            raise left_open
        desk.click(scr["x"] + spot[0] * scr["w"], scr["y"] + spot[1] * scr["h"])
        if until(lambda: not window(w["id"]), 2.5):
            return True
        if any(x["id"] not in others for x in desk.windows()):
            raise LeftOpen(f"{name} has new work that needs a file name, so I left it open")
        raise left_open
    finally:
        screen.forget()


def volume(arg):
    return desk.volume(arg if arg in ("mute", "unmute", "up", "down") else number(arg.rstrip("%"), 0, 100))


def brightness(arg):
    desk.brightness(arg if arg in ("up", "down") else number(arg.rstrip("%"), 1, 100))
    return f"brightness {arg}"


def media(arg):
    if arg not in ("play", "pause", "toggle", "next", "previous"):
        raise ActionError("media takes play, pause, toggle, next or previous")
    return f"{arg}: {desk.media(arg)}"


def screenshot(arg):
    return desk.screenshot()


def remind(arg):
    m = re.fullmatch(r"(\d{1,4})\s+(.+)", arg)
    if not m:
        raise ActionError("remind needs minutes and a message")
    desk.remind(int(m[1]), m[2])
    return f"reminder in {m[1]} min: {m[2]}"


def type_(arg):
    desk.type_text(arg)
    return "typed"


MODS = {"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "super": "super"}


def front():
    return next((w for w in desk.windows() if w["active"]), None) or {"app": "", "title": ""}


def key(arg):
    if arg in ("copy", "paste"):                     # ctrl+c would stop the program in a terminal
        arg = ("ctrl+shift+" if re.search(KINDS["terminal"], front()["app"], re.I) else "ctrl+") + ("c" if arg == "copy" else "v")
    *mods, last = arg.replace(" ", "").split("+")
    if not re.fullmatch(r"\w+", last) or any(m.lower() not in MODS for m in mods):
        raise ActionError(f"unknown key {arg}")
    desk.press([MODS[m.lower()] for m in mods], last)
    return f"pressed {arg}"


# a click on one of these can send, spend or lose something
RISKY = re.compile(r"\b(send|submit|post|publish|reply|buy|pay|purchase|order|checkout|book|transfer|donate|subscribe|"
                   r"delete|remove|erase|discard|trash|bin|uninstall|reset|format|confirm|accept|agree|allow|authori[sz]e|"
                   r"sign ?out|log ?out|shut ?down|restart|install)\b", re.I)


def aside(scr):
    """For screen.locate: the mouse a little further down or up, and a new picture."""
    def go():
        pos = desk.cursor()
        if not pos or not (scr["x"] <= pos[0] < scr["x"] + scr["w"] and scr["y"] <= pos[1] < scr["y"] + scr["h"]):
            return None
        desk.nudge(0, 70 if pos[1] < scr["y"] + scr["h"] - 90 else -70)
        time.sleep(0.08)
        return desk.capture(scr)
    return go


def clicker(button="left", times=1, mod=""):
    name = f"{mod} clicked" if mod else {"left": "", "right": "right ", "middle": "middle "}[button] + ("double " if times > 1 else "") + "clicked"

    def here(scr, ppm, confirm):
        """Where the mouse is. Something risky under it asks first, and so does a spot zivi cannot look up."""
        pos = desk.cursor()
        near = screen.text_near(ppm, (pos[0] - scr["x"]) / scr["w"], (pos[1] - scr["y"]) / scr["h"]) if pos else None
        if confirm and (near is None or RISKY.search(near)) and not confirm("click where the mouse is" + (f" (it says: {near[:60]})" if near else "")):
            raise Declined("stopped")
        desk.click(None, None, button, times, mod)
        return f"{name} here"

    def go(arg, confirm=None):
        scr = desk.screen()
        ppm = desk.capture(scr)
        if not arg:
            return here(scr, ppm, confirm)
        x, y, _how = screen.locate(arg, ppm, lambda: desk.capture(scr, 960), aside=aside(scr))
        near = screen.text_near(ppm, x, y)
        if confirm and (RISKY.search(arg) or RISKY.search(near)):
            if not confirm(f"click {arg}" + (f" (it says: {near[:60]})" if near else "")):
                raise Declined("stopped")
        desk.click(scr["x"] + x * scr["w"], scr["y"] + y * scr["h"], button, times, mod)
        for _ in range(8):                      # go on as soon as the app reacts, at most about half a second
            time.sleep(0.05)
            if screen.changed(ppm, desk.capture(scr)):
                break
        else:
            return f"{name} where I saw {arg}, but nothing changed on the screen"
        return f"{name} {arg}"
    return go


def find_spot(what, scr, ppm):
    x, y, _how = screen.locate(what, ppm, lambda: desk.capture(scr, 960), aside=aside(scr))
    return scr["x"] + x * scr["w"], scr["y"] + y * scr["h"]


def point(arg, confirm=None):
    scr = desk.screen()
    desk.point(*find_spot(arg, scr, desk.capture(scr)))
    return f"the mouse is on {arg}"


WAYS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


def nudge(arg):
    m = re.fullmatch(r"(left|right|up|down) (\d{1,4})", arg)
    if not m:
        raise ActionError("the mouse moves left, right, up or down")
    dx, dy = WAYS[m[1]]
    desk.nudge(dx * int(m[2]), dy * int(m[2]))
    return f"moved the mouse {m[1]}"


def drag(arg, confirm=None):
    what, _, to = arg.partition(" -> ")
    if not what or not to:
        raise ActionError("drag what, and where to?")
    if confirm and RISKY.search(arg) and not confirm(f"drag {what} to {to}"):
        raise Declined("stopped")
    scr = desk.screen()
    ppm = desk.capture(scr)
    x, y = find_spot(what, scr, ppm)
    if to.lower() in WAYS:
        dx, dy = WAYS[to.lower()]
        x1 = min(max(x + dx * 200, scr["x"] + 2), scr["x"] + scr["w"] - 2)
        y1 = min(max(y + dy * 200, scr["y"] + 2), scr["y"] + scr["h"] - 2)
    else:
        x1, y1 = find_spot(to, scr, ppm)
    desk.drag(x, y, x1, y1)
    return f"dragged {what} to {to}"


def private(go):
    """Whatever happens, no screenshot stays in memory afterwards."""
    def run(arg, confirm=None):
        try:
            return go(arg, confirm)
        finally:
            screen.forget()
    return run


CLICKS = {"click": private(clicker()), "doubleclick": private(clicker(times=2)), "rightclick": private(clicker("right")),
          "middleclick": private(clicker("middle")), "ctrlclick": private(clicker(mod="ctrl")), "shiftclick": private(clicker(mod="shift")),
          "point": private(point), "drag": private(drag)}


def scroll(arg):
    way, _, by = arg.partition(" ")
    if way not in ("up", "down") or by and not by.isdigit():
        raise ActionError("scroll takes up or down")
    by = min(int(by or 5), 60)
    desk.scroll(by if way == "down" else -by)
    return f"scrolled {way}"


def find(arg):
    """Files by name, skipping hidden folders. Every word has to be in the name."""
    words, hits, until = arg.lower().split(), [], time.monotonic() + 5
    for folder, dirs, files in os.walk(HOME):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
        for name in dirs + files:
            if not name.startswith(".") and all(w in name.lower() for w in words):
                hits.append("~/" + Path(folder, name).relative_to(HOME).as_posix())
        if len(hits) >= 8 or time.monotonic() > until:
            break
    return "\n".join(hits[:8]) or "no files found"


def read(arg):
    if not arg.startswith(f"{HOME}/"):                # the models do not know the user's name
        arg = re.sub(r"^/home/(user/)?", "", arg)
    p = (HOME / Path(arg).expanduser()).resolve()
    if not p.is_relative_to(HOME) or SECRET.search(str(p)) or any(
            part.startswith(".") for part in p.relative_to(HOME).parts):
        raise ActionError("not allowed to read that file")
    if not p.is_file():
        raise ActionError(f"no file {arg}")
    text = p.read_bytes()[:2400]
    if b"\0" in text:
        raise ActionError("not a text file")
    return text.decode("utf-8", "replace")


def listing(arg):
    return "\n".join(f"{w['app']}: {w['title'][:50]} (workspace {w['workspace']})" for w in desk.windows()) or "no windows"


ACTIONS = {"open": open_, "web": web, "focus": focus, "workspace": workspace, "move": move, "close": close,
           "volume": volume, "brightness": brightness, "media": media, "screenshot": screenshot,
           "remind": remind, "type": type_, "key": key, "find": find, "read": read, "windows": listing,
           "scroll": scroll, "nudge": nudge, **CLICKS}
BY_HAND = {"nudge", "point", "drag", "ctrlclick", "shiftclick", "middleclick"}      # only from hands.py, the models do not know them
LOOKUPS = {"find", "read", "windows"}    # the model needs to see the result


def parse(line):
    """'verb argument' -> (verb, argument), or None when it is not a command."""
    verb, _, arg = line.strip().strip("`").partition(" ")
    verb = verb.lower()
    return (verb, arg.strip()) if verb in ACTIONS or verb == "say" else None


def harmless(verb, arg):
    """Opening an installed app and closing a window (it saves first) lose nothing and send nothing."""
    return verb == "close" or verb == "open" and not SITE.fullmatch(arg) and (
        arg.lower() in ALIASES or match(arg, desk.apps()) is not None)


def grave_key(arg):
    """Keys that can run, close or delete something, even when you asked for them yourself."""
    *mods, last = arg.split("+")
    if "super" in mods or {"ctrl", "alt"} <= set(mods) or arg in ("alt+f4", "ctrl+q"):
        return True
    if last == "enter":
        return re.search(KINDS["terminal"], front()["app"], re.I) is not None
    return last in ("delete", "backspace") and re.search(KINDS["files"], front()["app"], re.I) is not None


def perform(verb, arg, confirm, tainted=False, own=False):
    """tainted: text the user did not write (a file, a window title) is in the conversation, so ask first.
    own: the user said exactly this, no model made it up. Typing and ordinary keys then need no yes."""
    if own and not tainted:
        ask = verb == "key" and grave_key(arg)
    else:
        ask = verb in NEEDS_OK
    if (ask or tainted and verb not in LOOKUPS and not harmless(verb, arg)) and not confirm(f"{verb} {arg}".strip()):
        raise Declined("stopped")
    if verb == "close":
        return ACTIONS[verb](arg, confirm)
    if verb in CLICKS:
        return ACTIONS[verb](arg, None if tainted else confirm)      # tainted: just asked
    return ACTIONS[verb](arg)
