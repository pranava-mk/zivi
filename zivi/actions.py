"""What zivi can do on the desktop. A fixed list of verbs: there is no shell verb."""
import json
import os
import re
import shutil
import subprocess
import urllib.parse
from configparser import ConfigParser, Error as ConfigError
from difflib import get_close_matches
from pathlib import Path

HOME = Path.home()
NEEDS_OK = {"close", "type", "key"}      # can lose work or send something
# read() also refuses anything under a hidden file or folder: .ssh, .config, .env, browser profiles, shell history
SECRET = re.compile(r"keyring|password|passwd|secret|credential|token|wallet|private.?key|id_(rsa|dsa|ecdsa|ed25519)"
                    r"|\.(pem|key|kdbx?|p12|pfx)$", re.I)


class ActionError(Exception):
    pass


class Declined(ActionError):
    """The user said no. The whole request ends there."""


def run(*cmd, check=True, timeout=8, stdin=None):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin)
    if check and p.returncode:
        raise ActionError((p.stderr or p.stdout).strip()[:200] or f"{cmd[0]} failed")
    return p.stdout.strip()


def spawn(*cmd):
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)


def dispatch(lua):
    out = run("hyprctl", "dispatch", lua)
    if out and out != "ok":
        raise ActionError(out[:200])


def windows():
    return json.loads(run("hyprctl", "clients", "-j") or "[]")


def apps():
    """{lowercase name: desktop id} for every visible launcher."""
    found = {}
    dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for d in [HOME / ".local/share", *map(Path, dirs)]:
        for f in sorted((d / "applications").glob("*.desktop")):
            cp = ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                e = cp["Desktop Entry"]
            except (ConfigError, KeyError, UnicodeDecodeError):
                continue
            if e.get("NoDisplay", "").lower() == "true" or e.get("Hidden", "").lower() == "true":
                continue
            found.setdefault(e.get("Name", f.stem).lower(), f.stem)
    return found


ALIASES = {"browser": ("omarchy", "launch", "browser"), "terminal": ("omarchy", "launch", "terminal"),
           "files": ("omarchy", "launch", "files"), "file manager": ("omarchy", "launch", "files"),
           "editor": ("omarchy", "launch", "editor", str(HOME))}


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
    ws = windows()
    for key in ("class", "title"):
        for w in ws:
            if name and name in w.get(key, "").lower():
                return w
    return None


SITE = re.compile(r"(https?://)?([\w-]+\.)+[a-zA-Z]{2,}(/\S*)?")


def open_(arg):
    if SITE.fullmatch(arg) and arg.lower() not in apps():
        return web(arg)
    if arg.lower() in ALIASES:
        spawn(*ALIASES[arg.lower()])
        return f"opened {arg}"
    found = apps()
    hit = match(arg, found)
    if not hit:
        raise ActionError(f"no app called {arg}")
    spawn("uwsm-app", "--", "gtk-launch", found[hit])
    return f"opened {hit}"


def web(arg):
    if SITE.fullmatch(arg):
        url = arg if arg.startswith("http") else "https://" + arg
    else:
        url = "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(arg)
    spawn("omarchy", "launch", "browser", url)
    return f"opened {url}"


def focus(arg):
    w = find_window(arg)
    if not w:
        raise ActionError(f"no window matches {arg}")
    dispatch(f'hl.dsp.focus({{ window = "address:{w["address"]}" }})')
    return f"focused {w['class']}"


def number(arg, low, high):
    if not re.fullmatch(r"\d+", arg) or not low <= int(arg) <= high:
        raise ActionError(f"needs a number from {low} to {high}")
    return int(arg)


def workspace(arg):
    n = number(arg, 1, 10)
    dispatch(f'hl.dsp.focus({{ workspace = "{n}" }})')
    return f"workspace {n}"


def move(arg):
    n = number(arg, 1, 10)
    dispatch(f'hl.dsp.window.move({{ workspace = "{n}" }})')
    return f"moved window to {n}"


def close(arg):
    w = find_window(arg) if arg else json.loads(run("hyprctl", "activewindow", "-j") or "{}")
    if not w or "address" not in w:
        raise ActionError("no window to close")
    dispatch(f'hl.dsp.window.close({{ window = "address:{w["address"]}" }})')
    return f"closed {w['class']}"


def volume(arg):
    sink = "@DEFAULT_AUDIO_SINK@"
    if arg in ("mute", "unmute"):
        run("wpctl", "set-mute", sink, "1" if arg == "mute" else "0")
    elif arg in ("up", "down"):
        run("wpctl", "set-volume", "-l", "1.0", sink, "10%" + ("+" if arg == "up" else "-"))
    else:
        run("wpctl", "set-volume", sink, f"{number(arg.rstrip('%'), 0, 100)}%")
    return run("wpctl", "get-volume", sink).lower()


def brightness(arg):
    step = {"up": "+10%", "down": "10%-"}.get(arg) or f"{number(arg.rstrip('%'), 1, 100)}%"
    run("omarchy", "brightness", "display", step)
    return f"brightness {arg}"


def media(arg):
    verb = {"play": "Play", "pause": "Pause", "toggle": "PlayPause", "next": "Next", "previous": "Previous"}.get(arg)
    if not verb:
        raise ActionError("media takes play, pause, toggle, next or previous")
    names = [l.split()[0] for l in run("busctl", "--user", "--no-legend", "list").splitlines()
             if l.startswith("org.mpris.MediaPlayer2.")]
    if not names:
        raise ActionError("nothing is playing")
    run("busctl", "--user", "call", names[0], "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", verb)
    return f"{arg}: {names[0].split('.')[3]}"


def screenshot(arg):
    spawn("omarchy", "capture", "screenshot", "fullscreen", "save")
    return "screenshot saved"


def remind(arg):
    m = re.fullmatch(r"(\d+)\s+(.+)", arg)
    if not m:
        raise ActionError("remind needs minutes and a message")
    run("omarchy", "reminder", m[1], m[2])
    return f"reminder in {m[1]} min: {m[2]}"


def type_(arg):
    run("wtype", "--", arg)
    return "typed"


MODS = {"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "super": "logo"}


def key(arg):
    *mods, last = arg.replace(" ", "").split("+")
    if not re.fullmatch(r"\w+", last) or any(m.lower() not in MODS for m in mods):
        raise ActionError(f"unknown key {arg}")
    cmd = ["wtype"]
    for m in mods:
        cmd += ["-M", MODS[m.lower()]]
    cmd += ["-k", {"enter": "Return", "esc": "Escape"}.get(last.lower(), last)]
    for m in mods:
        cmd += ["-m", MODS[m.lower()]]
    run(*cmd)
    return f"pressed {arg}"


def find(arg):
    out = run("fd", "--ignore-case", "--fixed-strings", "--max-results", "8", "--exclude", "node_modules",
              "--", arg, str(HOME), check=False)
    return out.replace(str(HOME), "~") or "no files found"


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
    return "\n".join(f"{w['class']}: {w['title'][:50]} (workspace {w['workspace']['name']})"
                     for w in windows()) or "no windows"


ACTIONS = {"open": open_, "web": web, "focus": focus, "workspace": workspace, "move": move, "close": close,
           "volume": volume, "brightness": brightness, "media": media, "screenshot": screenshot,
           "remind": remind, "type": type_, "key": key, "find": find, "read": read, "windows": listing}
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
    return ACTIONS[verb](arg)


def missing_tools():
    need = ("hyprctl", "wpctl", "wtype", "fd", "busctl", "omarchy", "gtk-launch", "uwsm-app", "pw-record", "hex")
    return [t for t in need if not shutil.which(t)]
