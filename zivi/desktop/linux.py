"""Linux. Windows are controlled through Hyprland, Sway or X11, whichever is running.

GNOME and KDE on Wayland do not let other programs control windows, so those verbs say so there.
A window is {"id", "app", "title", "workspace", "active", "pid"}, and "rect" (x, y, width, height) on Hyprland and Sway.
"""
import json
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from configparser import ConfigParser, Error as ConfigError
from pathlib import Path

from .base import ActionError, run, spawn
from .pointer import Pointer

HOME = Path.home()
SINK = "@DEFAULT_AUDIO_SINK@"
WTYPE_WAIT = "150"       # ms: apps miss the first key when it comes right after the virtual keyboard appears


def has(tool):
    return shutil.which(tool) is not None


def first(*tools):
    return next((t for t in tools if has(t)), None)


def session():
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if os.environ.get("SWAYSOCK"):
        return "sway"
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    return "x11" if os.environ.get("DISPLAY") else "none"


def unsupported():
    raise ActionError(f"this desktop ({os.environ.get('XDG_CURRENT_DESKTOP') or 'unknown'}) "
                      "does not let zivi control windows")


# windows and workspaces

def hypr(lua, classic):
    """Newer Hyprland takes Lua, older versions take 'dispatcher argument'."""
    out = run("hyprctl", "dispatch", lua, check=False)
    if out != "ok":
        out = run("hyprctl", "dispatch", *classic, check=False)
    if out != "ok":
        raise ActionError(out[:200] or "Hyprland refused")


def sway(command):
    replies = json.loads(run("swaymsg", "-r", command, check=False) or "[]")
    if not replies or not all(r.get("success") for r in replies):
        raise ActionError(next((r["error"] for r in replies if r.get("error")), "Sway refused"))


def _sway_windows(node, workspace=""):
    if node.get("type") == "workspace":
        workspace = node.get("name", "")
    if node.get("pid") and node.get("type") in ("con", "floating_con"):
        app = node.get("app_id") or (node.get("window_properties") or {}).get("class") or ""
        yield {"id": str(node["id"]), "app": app, "title": node.get("name") or "", "workspace": workspace,
               "active": bool(node.get("focused")), "pid": node["pid"],
               "rect": tuple(node["rect"][k] for k in ("x", "y", "width", "height"))}
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        yield from _sway_windows(child, workspace)


def _x11_active():
    m = re.search(r"0x[0-9a-f]+", run("xprop", "-root", "_NET_ACTIVE_WINDOW", check=False))
    return int(m[0], 16) if m else 0


def windows():
    s = session()
    if s == "hyprland":
        active = json.loads(run("hyprctl", "activewindow", "-j") or "{}").get("address")
        return [{"id": w["address"], "app": w["class"], "title": w["title"], "workspace": w["workspace"]["name"],
                 "active": w["address"] == active, "pid": w["pid"], "rect": (*w["at"], *w["size"])}
                for w in json.loads(run("hyprctl", "clients", "-j") or "[]")]
    if s == "sway":
        return list(_sway_windows(json.loads(run("swaymsg", "-r", "-t", "get_tree"))))
    if s == "x11":
        active, found = _x11_active(), []
        for line in run("wmctrl", "-lpx").splitlines():
            wid, desk, pid, app, _host, *title = line.split(None, 5)
            found.append({"id": wid, "app": app.split(".")[-1], "title": title[0] if title else "",
                          "workspace": str(int(desk) + 1), "active": int(wid, 16) == active, "pid": int(pid)})
        return found
    unsupported()


def focus(w):
    s = session()
    if s == "hyprland":
        hypr(f'hl.dsp.focus({{ window = "address:{w["id"]}" }})', ("focuswindow", f"address:{w['id']}"))
    elif s == "sway":
        sway(f"[con_id={w['id']}] focus")
    elif s == "x11":
        run("wmctrl", "-ia", w["id"])
    else:
        unsupported()


def close(w):
    s = session()
    if s == "hyprland":
        hypr(f'hl.dsp.window.close({{ window = "address:{w["id"]}" }})', ("closewindow", f"address:{w['id']}"))
    elif s == "sway":
        sway(f"[con_id={w['id']}] kill")
    elif s == "x11":
        run("wmctrl", "-ic", w["id"])
    else:
        unsupported()


TERMINALS = re.compile(r"foot|ghostty|kitty|alacritty|wezterm|konsole|ptyxis|xterm|terminal", re.I)
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "nu"}
# closing the window loses nothing in these
HARMLESS = {"tmux", "btop", "htop", "top", "less", "man", "watch", "cava", "fastfetch", "sleep"}


def _stat(pid):
    """(name, parent, process group, foreground group of its terminal)"""
    with open(f"/proc/{pid}/stat") as f:
        name, _, rest = f.read().partition("(")[2].rpartition(")")
    v = rest.split()
    return name, int(v[1]), int(v[2]), int(v[5])


def running(w):
    """The program a terminal window is busy with, or "". Closing the window would end it."""
    if not TERMINALS.search(w["app"]) or not w.get("pid"):
        return ""
    procs = {}
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                procs[int(p.name)] = _stat(p.name)
            except (OSError, ValueError, IndexError):
                continue
    for name, parent, group, front in list(procs.values()):
        if parent == w["pid"]:
            busy = procs.get(front, (name,))[0] if front > 0 else name
            busy = busy.split(":")[0]
            if busy not in SHELLS | HARMLESS:
                return busy
    return ""


def folder(w):
    """Where the shell in a terminal window is, or None."""
    if not w or not TERMINALS.search(w["app"]) or not w.get("pid"):
        return None
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                name, parent, *_ = _stat(p.name)
                if parent == w["pid"] and name in SHELLS:
                    here = (p / "cwd").resolve(strict=True)
                    return here if here.is_dir() else None
            except (OSError, ValueError, IndexError):
                continue
    return None


def workspace(n):
    s = session()
    if s == "hyprland":
        hypr(f'hl.dsp.focus({{ workspace = "{n}" }})', ("workspace", str(n)))
    elif s == "sway":
        sway(f"workspace number {n}")
    elif s == "x11":
        run("wmctrl", "-s", str(n - 1))
    else:
        unsupported()


def move(n):
    s = session()
    if s == "hyprland":
        hypr(f'hl.dsp.window.move({{ workspace = "{n}" }})', ("movetoworkspace", str(n)))
    elif s == "sway":
        sway(f"move container to workspace number {n}")
    elif s == "x11":
        run("wmctrl", "-r", ":ACTIVE:", "-t", str(n - 1))
    else:
        unsupported()


# apps

def apps():
    """{lowercase name: desktop id} for every visible launcher."""
    found = {}
    dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    extra = [HOME / ".local/share/flatpak/exports/share", Path("/var/lib/flatpak/exports/share"),
             Path("/var/lib/snapd/desktop")]
    for d in [HOME / ".local/share", *map(Path, dirs), *extra]:
        for f in sorted((d / "applications").glob("*.desktop")):
            cp = ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                e = cp["Desktop Entry"]
            except (ConfigError, KeyError, UnicodeDecodeError, OSError):
                continue
            if "true" in (e.get("NoDisplay", "").lower(), e.get("Hidden", "").lower()):
                continue
            found.setdefault(e.get("Name", f.stem).lower(), f.stem)
    return found


def launch(app_id):
    spawn(*(("uwsm-app", "--") if has("uwsm-app") else ()), "gtk-launch", app_id)


def default(kind):
    """Open the user's own browser, terminal, file manager or editor. False when it is not clear which that is."""
    if has("omarchy"):
        spawn("omarchy", "launch", kind, *([str(HOME)] if kind == "editor" else []))
        return True
    mime = {"browser": "x-scheme-handler/https", "files": "inode/directory", "editor": "text/plain"}.get(kind)
    if mime:
        entry = run("xdg-mime", "query", "default", mime, check=False)
        if entry:
            launch(entry.removesuffix(".desktop"))
        return bool(entry)
    term = first("xdg-terminal-exec", "x-terminal-emulator", "gnome-terminal", "ptyxis", "konsole", "foot", "kitty",
                 "alacritty", "xterm")
    if term:
        spawn(term)
    return bool(term)


def browse(url):
    spawn("xdg-open", url)


# sound, light, media

def volume(level):
    """level: mute, unmute, up, down or 0-100. PipeWire's wpctl, or pactl where there is only PulseAudio."""
    if has("wpctl"):
        if level in ("mute", "unmute"):
            run("wpctl", "set-mute", SINK, "1" if level == "mute" else "0")
        elif level in ("up", "down"):
            run("wpctl", "set-volume", "-l", "1.0", SINK, "10%" + ("+" if level == "up" else "-"))
        else:
            run("wpctl", "set-volume", SINK, f"{level}%")
        return run("wpctl", "get-volume", SINK).lower()
    if level in ("mute", "unmute"):
        run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if level == "mute" else "0")
    else:
        run("pactl", "set-sink-volume", "@DEFAULT_SINK@", {"up": "+10%", "down": "-10%"}.get(level, f"{level}%"))
    return f"volume {level}"


def brightness(level):
    step = {"up": "+10%", "down": "10%-"}.get(level, f"{level}%")
    if has("omarchy"):
        run("omarchy", "brightness", "display", step)
    else:
        run("brightnessctl", "-q", "set", step)


def media(verb):
    member = {"play": "Play", "pause": "Pause", "toggle": "PlayPause", "next": "Next", "previous": "Previous"}[verb]
    names = [n.split()[0] for n in run("busctl", "--user", "--no-legend", "list").splitlines()
             if n.startswith("org.mpris.MediaPlayer2.")]
    if not names:
        raise ActionError("nothing is playing")
    run("busctl", "--user", "call", names[0], "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", member)
    return names[0].split(".")[3]


def screenshot():
    if has("omarchy"):
        spawn("omarchy", "capture", "screenshot", "fullscreen", "save")
        return "screenshot saved"
    pictures = Path(run("xdg-user-dir", "PICTURES", check=False) or HOME)
    path = str(pictures / time.strftime("zivi-%Y%m%d-%H%M%S.png"))
    wlroots = session() in ("hyprland", "sway")
    tool = first(*(("grim",) if wlroots else ()), "gnome-screenshot", "spectacle",
                 *(("scrot",) if session() == "x11" else ()))
    args = {"grim": (path,), "gnome-screenshot": ("-f", path), "spectacle": ("-b", "-n", "-f", "-o", path),
            "scrot": (path,)}
    if not tool:
        raise ActionError("no screenshot tool found; install grim, gnome-screenshot, spectacle or scrot")
    run(tool, *args[tool])
    return f"saved {path}"


def remind(minutes, message):
    if has("omarchy"):
        run("omarchy", "reminder", str(minutes), message)
    else:
        run("systemd-run", "--user", "--quiet", "--collect", f"--on-active={minutes}m",
            "notify-send", "-u", "critical", "--", "Reminder", message)


# screen and mouse

def screen():
    """The monitor in use: its name, its rectangle and the rectangle around all monitors, in layout units."""
    s = session()
    if s == "hyprland":
        rects = []
        for m in json.loads(run("hyprctl", "monitors", "-j") or "[]"):
            w, h = m["width"] / m["scale"], m["height"] / m["scale"]
            rects.append((m["name"], m["x"], m["y"], *((h, w) if m["transform"] % 2 else (w, h)), m["focused"]))
    elif s == "sway":
        rects = [(o["name"], *(o["rect"][k] for k in ("x", "y", "width", "height")), o.get("focused"))
                 for o in json.loads(run("swaymsg", "-r", "-t", "get_outputs")) if o.get("active")]
    else:
        raise ActionError("clicking works on Hyprland and Sway for now")
    if not rects:
        raise ActionError("no monitor found")
    left, top = min(r[1] for r in rects), min(r[2] for r in rects)
    right, bottom = max(r[1] + r[3] for r in rects), max(r[2] + r[4] for r in rects)
    name, x, y, w, h, _ = next((r for r in rects if r[5]), rects[0])
    return {"name": name, "x": x, "y": y, "w": w, "h": h, "all": (left, top, right - left, bottom - top)}


def capture(scr, width=None):
    """The monitor as a PPM, or as a PNG that is width pixels wide. It stays in memory, nothing is written to disk."""
    cmd = ["grim", "-o", scr["name"], *(("-s", f"{width / scr['w']:.4f}") if width else ("-t", "ppm")), "-"]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=8)
    except FileNotFoundError:
        raise ActionError("grim is not installed, zivi needs it to see the screen") from None
    if p.returncode:
        raise ActionError(p.stderr.decode("utf-8", "replace").strip()[:200] or "could not capture the screen")
    return p.stdout


def _at(p, x, y):
    left, top, width, height = screen()["all"]
    p.move(x - left, y - top, width, height)
    if session() == "hyprland":                  # never click when the pointer is not where it should be
        time.sleep(0.03)
        pos = [int(v) for v in re.findall(r"-?\d+", run("hyprctl", "cursorpos"))]
        if len(pos) != 2 or abs(pos[0] - x) > 4 or abs(pos[1] - y) > 4:
            raise ActionError("the mouse did not go where it should, so I did not click")


@contextmanager
def held(mod):
    """Hold ctrl or shift. wtype lets go by itself, so the key can never stay stuck, whatever happens here."""
    if not mod:
        yield
        return
    if not has("wtype"):
        raise ActionError("wtype is not installed, zivi needs it to hold a key")
    p = subprocess.Popen(["wtype", "-s", WTYPE_WAIT, "-M", mod, "-s", "500", "-m", mod], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.3)
        yield
    finally:
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.terminate()


def click(x, y, button="left", times=1, mod=""):
    """x None: where the mouse is now."""
    with Pointer() as p:
        if x is not None:
            _at(p, x, y)
        with held(mod):
            p.click(button, times)


def point(x, y):
    with Pointer() as p:
        _at(p, x, y)
        p.nudge(1, 0)                            # apps show a tooltip only after a movement inside them


def nudge(dx, dy):
    with Pointer() as p:
        p.nudge(dx, dy)


def cursor():
    """Where the mouse is, or None when the desktop does not tell."""
    if session() != "hyprland":
        return None
    pos = [int(v) for v in re.findall(r"-?\d+", run("hyprctl", "cursorpos"))]
    return tuple(pos) if len(pos) == 2 else None


def drag(x0, y0, x1, y1):
    left, top, width, height = screen()["all"]
    with Pointer() as p:
        _at(p, x0, y0)
        time.sleep(0.08)
        p.button("left", True)
        try:
            for i in range(1, 21):                   # apps only see a drag when the mouse travels
                time.sleep(0.015)
                p.move(x0 + (x1 - x0) * i / 20 - left, y0 + (y1 - y0) * i / 20 - top, width, height)
            time.sleep(0.15)
        finally:
            p.button("left", False)


def scroll(notches):
    """In the window in use."""
    s = screen()
    x, y = s["x"] + s["w"] / 2, s["y"] + s["h"] / 2
    w = next((w for w in windows() if w["active"] and w.get("rect")), None)
    if w:
        wx, wy, wide, tall = w["rect"]
        if s["x"] <= wx + wide / 2 <= s["x"] + s["w"] and s["y"] <= wy + tall / 2 <= s["y"] + s["h"]:
            x, y = wx + wide / 2, wy + tall / 2
    with Pointer() as p:
        _at(p, x, y)
        p.scroll(notches)


# keyboard

def type_text(text):
    if session() == "x11":
        run("xdotool", "type", "--clearmodifiers", "--", text)
    elif has("wtype") and session() in ("hyprland", "sway"):
        run("wtype", "-s", WTYPE_WAIT, "--", text)
    else:
        run("ydotool", "type", "--", text)


NAMES = {"enter": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": "space",
         "backspace": "BackSpace", "delete": "Delete", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
         "home": "Home", "end": "End", "insert": "Insert", "pageup": "Prior", "pagedown": "Next", "plus": "plus", "minus": "minus",
         **{f"f{i}": f"F{i}" for i in range(1, 13)}}


def press(mods, name):
    """mods: any of ctrl, alt, shift, super."""
    name = NAMES.get(name.lower(), name)
    if session() == "x11":
        run("xdotool", "key", "--clearmodifiers", "+".join([*mods, name]))
    elif has("wtype") and session() in ("hyprland", "sway"):
        wl = ["logo" if m == "super" else m for m in mods]
        run("wtype", "-s", WTYPE_WAIT, *(x for m in wl for x in ("-M", m)), "-k", name, *(x for m in wl for x in ("-m", m)))
    else:
        raise ActionError("this desktop does not let zivi press keys")


def missing():
    """{what will not work: what to install}"""
    gone, s = {}, session()
    need = [("sound", ("wpctl", "pactl")), ("media keys", ("busctl",)), ("opening apps", ("gtk-launch",)),
            ("opening websites", ("xdg-open",)), ("brightness", ("brightnessctl", "omarchy")),
            ("recording your voice", ("pw-record", "arecord"))]
    if s in ("hyprland", "sway"):
        need += [("typing", ("wtype",)), ("seeing the screen", ("grim",)), ("reading the screen", ("tesseract",))]
    if s == "x11":
        need += [("typing", ("xdotool",)), ("windows", ("wmctrl",))]
    for what, tools in need:
        if not first(*tools):
            gone[what] = " or ".join(tools)
    if s in ("wayland", "none"):
        gone["windows and workspaces"] = "Hyprland, Sway or an X11 session"
    return gone
