"""What zivi can do on the desktop. A fixed list of verbs: there is no shell verb."""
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
NEEDS_OK = {"close", "type", "key"}      # can lose work or send something
# read() also refuses anything under a hidden file or folder: .ssh, .config, .env, browser profiles, shell history
SECRET = re.compile(r"keyring|password|passwd|secret|credential|token|wallet|private.?key|id_(rsa|dsa|ecdsa|ed25519)"
                    r"|\.(pem|key|kdbx?|p12|pfx)$", re.I)


class Declined(ActionError):
    """The user said no. The whole request ends there."""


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


def find_window(name):
    name = name.lower().strip()
    ws = desk.windows()
    for field in ("app", "title"):
        for w in ws:
            if name and name in w[field].lower():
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


def close(arg):
    w = find_window(arg) if arg else next((w for w in desk.windows() if w["active"]), None)
    if not w:
        raise ActionError("no window to close")
    desk.close(w)
    return f"closed {w['app']}"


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


def key(arg):
    *mods, last = arg.replace(" ", "").split("+")
    if not re.fullmatch(r"\w+", last) or any(m.lower() not in MODS for m in mods):
        raise ActionError(f"unknown key {arg}")
    desk.press([MODS[m.lower()] for m in mods], last)
    return f"pressed {arg}"


# a click on one of these can send, spend or lose something
RISKY = re.compile(r"\b(send|submit|post|publish|reply|buy|pay|purchase|order|checkout|book|transfer|donate|subscribe|"
                   r"delete|remove|erase|discard|trash|bin|uninstall|reset|format|confirm|accept|agree|allow|authori[sz]e|"
                   r"sign ?out|log ?out|shut ?down|restart|install)\b", re.I)


def clicker(button="left", times=1):
    def go(arg, confirm=None):
        if not arg:
            raise ActionError("click what?")
        scr = desk.screen()
        ppm = desk.capture(scr)
        x, y, _how = screen.locate(arg, ppm, lambda: desk.capture(scr, 960))
        near = screen.text_near(ppm, x, y)
        if confirm and (RISKY.search(arg) or RISKY.search(near)):
            if not confirm(f"click {arg}" + (f" (it says: {near[:60]})" if near else "")):
                raise Declined("stopped")
        desk.click(scr["x"] + x * scr["w"], scr["y"] + y * scr["h"], button, times)
        for _ in range(8):                      # go on as soon as the app reacts, at most about half a second
            time.sleep(0.05)
            if screen.changed(ppm, desk.capture(scr)):
                break
        else:
            return f"clicked where I saw {arg}, but nothing changed on the screen"
        return f"clicked {arg}"
    return go


def private(go):
    """Whatever happens, no screenshot stays in memory afterwards."""
    def run(arg, confirm=None):
        try:
            return go(arg, confirm)
        finally:
            screen.forget()
    return run


CLICKS = {"click": private(clicker()), "doubleclick": private(clicker(times=2)), "rightclick": private(clicker("right"))}


def scroll(arg):
    if arg not in ("up", "down"):
        raise ActionError("scroll takes up or down")
    desk.scroll(5 if arg == "down" else -5)
    return f"scrolled {arg}"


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
           "scroll": scroll, **CLICKS}
LOOKUPS = {"find", "read", "windows"}    # the model needs to see the result


def parse(line):
    """'verb argument' -> (verb, argument), or None when it is not a command."""
    verb, _, arg = line.strip().strip("`").partition(" ")
    verb = verb.lower()
    return (verb, arg.strip()) if verb in ACTIONS or verb == "say" else None


def perform(verb, arg, confirm, tainted=False):
    """tainted: text the user did not write (a file, a window title) is in the conversation, so ask first."""
    if (verb in NEEDS_OK or tainted and verb not in LOOKUPS) and not confirm(f"{verb} {arg}".strip()):
        raise Declined("stopped")
    if verb in CLICKS:
        return ACTIONS[verb](arg, None if tainted else confirm)      # tainted: just asked
    return ACTIONS[verb](arg)
