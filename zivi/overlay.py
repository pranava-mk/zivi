"""The overlay and background service: a small card at the bottom of the screen, plus a control socket."""
import ctypes
import os
import socket
import threading
import time
import tomllib
from pathlib import Path

ctypes.CDLL("libgtk4-layer-shell.so", mode=ctypes.RTLD_GLOBAL)    # has to load before GTK

import gi  # noqa: E402

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as Layer  # noqa: E402

from . import config as c, engine, voice  # noqa: E402
from .agent import Agent, prompt  # noqa: E402

SOCK = c.RUN / "zivi.sock"
HIDE_MS = 6000
CSS = """
window {{ background: transparent; }}
.card {{ background: {background}; color: {foreground}; border: 1px solid {accent}; border-radius: 14px;
         padding: 14px 20px; font-size: 15px; }}
.heard {{ color: {accent}; }}
.hint {{ opacity: .65; font-size: 12px; }}
"""


def theme():
    colors = {"background": "#1e1e2e", "foreground": "#cdd6f4", "accent": "#89b4fa"}
    f = Path.home() / ".local/state/omarchy/current/theme/colors.toml"
    try:
        found = tomllib.loads(f.read_text())
        colors.update({k: found[k] for k in colors if isinstance(found.get(k), str)})
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return CSS.format(**colors)


class Overlay:
    def __init__(self, app):
        self.busy = threading.Lock()
        self.answer = self.hide_id = self.rec_id = None
        self.answered = threading.Event()
        self.lines = []
        self.agent = Agent(show=lambda t: GLib.idle_add(self.add, t), confirm=self.confirm,
                           partial=lambda t: GLib.idle_add(self.partial, t))
        self.used = time.monotonic()
        GLib.timeout_add_seconds(30, self.idle)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, 800)

        self.win = Gtk.Window(application=app)
        Layer.init_for_window(self.win)
        Layer.set_namespace(self.win, "zivi")
        Layer.set_layer(self.win, Layer.Layer.OVERLAY)
        Layer.set_anchor(self.win, Layer.Edge.BOTTOM, True)
        Layer.set_margin(self.win, Layer.Edge.BOTTOM, 60)
        Layer.set_keyboard_mode(self.win, Layer.KeyboardMode.NONE)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["card"])
        self.heard = Gtk.Label(xalign=0, wrap=True, max_width_chars=60, css_classes=["heard"])
        self.body = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
        self.hint = Gtk.Label(xalign=0, css_classes=["hint"])
        for w in (self.heard, self.body, self.hint):
            box.append(w)
        self.win.set_child(box)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.win.add_controller(keys)

    def idle(self):
        """Give memory back when nobody is using it, the big engine first."""
        unused = time.monotonic() - self.used
        if not self.busy.locked():
            if unused > c.BIG_IDLE_S and engine.BIG.active():
                engine.BIG.stop()
            if unused > c.BIG_IDLE_S and engine.EYES.active():
                engine.EYES.stop()
            if unused > c.IDLE_S and engine.SMALL.active():
                engine.SMALL.stop()
        return True

    def partial(self, text):
        """An answer while it is being written."""
        if self.busy.locked():
            self.card(self.heard.get_text(), "\n".join([*self.lines[-5:], text]))

    def card(self, heard="", body="", hint="", hide=False):
        self.css.load_from_string(theme())
        for label, text in ((self.heard, heard), (self.body, body), (self.hint, hint)):
            label.set_text(text)
            label.set_visible(bool(text))
        if self.hide_id:
            GLib.source_remove(self.hide_id)
            self.hide_id = None
        self.win.set_visible(True)
        if hide:
            self.hide_id = GLib.timeout_add(HIDE_MS, self.hide)

    def hide(self):
        self.hide_id = None
        self.win.set_visible(False)
        return False

    def add(self, text):
        self.lines.append(text)
        self.card(self.heard.get_text(), "\n".join(self.lines[-6:]), hide=not self.busy.locked())

    # confirmation: the agent thread waits here while the card asks
    def confirm(self, what):
        self.answer = False
        self.answered.clear()
        GLib.idle_add(self.ask, "".join(ch for ch in what if ch.isprintable()))
        self.answered.wait(20)
        GLib.idle_add(self.release)
        threading.Event().wait(0.2)      # keyboard focus goes back to the app first
        return self.answer

    def ask(self, what):
        Layer.set_keyboard_mode(self.win, Layer.KeyboardMode.EXCLUSIVE)
        self.card(self.heard.get_text(), what, "Y to do it, N to stop")

    def release(self):
        Layer.set_keyboard_mode(self.win, Layer.KeyboardMode.NONE)
        self.card(self.heard.get_text(), "\n".join(self.lines[-6:]))

    def on_key(self, _c, val, _code, _state):
        name = (Gdk.keyval_name(val) or "").lower()
        if name in ("y", "n", "escape"):
            self.answer = name == "y"
            self.answered.set()
        return True

    # requests
    def talk(self):
        if voice.recording():
            if self.rec_id:
                GLib.source_remove(self.rec_id)
                self.rec_id = None
            voice.stop()
            self.card(body="...")
            self.work(None)
        elif not self.busy.locked():
            self.used = time.monotonic()
            threading.Thread(target=warm, daemon=True).start()     # loads while you speak
            voice.start()
            self.card(body="Listening", hint="Press again when you are done")
            self.rec_id = GLib.timeout_add_seconds(voice.MAX_S, self.timed_out)

    def timed_out(self):
        self.rec_id = None
        if voice.recording():
            self.talk()
        return False

    def work(self, text):
        threading.Thread(target=self._work, args=(text,), daemon=True).start()

    def _work(self, text):
        if not self.busy.acquire(blocking=False):
            GLib.idle_add(self.hint.set_text, "Still busy with this one, ask again in a moment")
            GLib.idle_add(self.hint.set_visible, True)
            return
        self.lines, self.used = [], time.monotonic()
        try:
            text = text or voice.transcribe()
            if not text:
                GLib.idle_add(self.add, "I did not hear anything")
                return
            GLib.idle_add(self.card, text, "...")
            r = self.agent.handle(text)
            print(f"{r['route']}: first action {r['first_action_s'] or 0:.2f}s", flush=True)
        except Exception as e:                       # keep the service alive, tell the user
            GLib.idle_add(self.add, f"Could not do that: {e}")
        finally:
            self.used = time.monotonic()
            self.busy.release()
            GLib.idle_add(self.finish)

    def finish(self):
        self.card(self.heard.get_text(), "\n".join(self.lines[-6:]) or "Done", hide=True)


def listen(ui):
    c.RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
    SOCK.unlink(missing_ok=True)
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(SOCK))
    os.chmod(SOCK, 0o600)
    s.listen(4)
    while True:
        conn, _ = s.accept()
        with conn:
            conn.settimeout(2)
            try:
                msg = conn.recv(4000).decode("utf-8", "replace").strip()
            except OSError:
                continue
        if msg == "talk":
            GLib.idle_add(ui.talk)
        elif msg.startswith("ask "):
            GLib.idle_add(ui.work, msg[4:])


def warm():
    """The small engine, ready before you finish speaking. The 30B starts when it is needed."""
    try:
        engine.SMALL.warm(prompt())
        print("ready", flush=True)
    except (OSError, RuntimeError) as e:
        print(f"warm: {e}", flush=True)


def main():
    app = Gtk.Application(application_id="in.zivi.overlay")

    def activate(a):
        a.hold()
        ui = Overlay(a)
        threading.Thread(target=listen, args=(ui,), daemon=True).start()
        threading.Thread(target=warm, daemon=True).start()

    app.connect("activate", activate)
    app.run([])


