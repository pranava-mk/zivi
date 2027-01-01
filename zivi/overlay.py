"""The overlay and background service: a small card at the bottom of the screen, plus a control socket."""
import ctypes
import os
import socket
import threading
import time
import tomllib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ctypes.CDLL("libgtk4-layer-shell.so", mode=ctypes.RTLD_GLOBAL)    # has to load before GTK

import gi  # noqa: E402

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as Layer  # noqa: E402

from . import actions, config as c, ears, engine, fast, voice  # noqa: E402
from .agent import Agent, prompt  # noqa: E402
from .desktop import desk  # noqa: E402
from .sounds import Sounds  # noqa: E402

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
        self.lines, self.todo = [], deque()
        self.asking = False
        self.ears = self.voice = self.learning = self.elsewhere = None
        self.half, self.half_until, self.until, self.asked = None, 0, 0, 0      # an unfinished sentence
        self.pool = ThreadPoolExecutor(1)           # sentences, in the order they were said
        self.side = ThreadPoolExecutor(1)
        self.sounds = Sounds()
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
        on = self.ears and self.ears.on()
        if on and time.monotonic() - self.asked > c.LISTEN_MIN * 60:
            self.sleep("Stopped listening, it has been quiet for a while")
        if not self.busy.locked():
            if unused > c.BIG_IDLE_S and not (on and engine.free_gb() > 3) and engine.BIG.active():
                engine.BIG.stop()
            if unused > c.BIG_IDLE_S and engine.EYES.active():
                engine.EYES.stop()
            if unused > c.IDLE_S and not on and engine.SMALL.active():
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
        self.win.set_default_size(1, 1)              # shrink back to what is shown now
        self.win.set_visible(True)
        if hide:
            self.hide_id = GLib.timeout_add(HIDE_MS, self.hide)

    def hide(self):
        self.hide_id = None
        if self.ears and self.ears.on():
            return self.rest()
        self.win.set_visible(False)
        return False

    def add(self, text):
        self.lines.append(text)
        self.card(self.heard.get_text(), "\n".join(self.lines[-6:]), hide=not self.busy.locked())

    # confirmation: the agent thread waits here while the card asks
    def confirm(self, what):
        self.answer = False
        self.answered.clear()
        self.asking = True
        self.sounds.play("ask")
        GLib.idle_add(self.ask, "".join(ch for ch in what if ch.isprintable()))
        self.answered.wait(20)
        self.asking = False
        GLib.idle_add(self.release)
        threading.Event().wait(0.2)      # keyboard focus goes back to the app first
        return self.answer

    def ask(self, what):
        Layer.set_keyboard_mode(self.win, Layer.KeyboardMode.EXCLUSIVE)
        self.card(self.heard.get_text(), what, "Say yes or no, or press Y or N" if self.ears and self.ears.on() else "Y to do it, N to stop")

    def release(self):
        Layer.set_keyboard_mode(self.win, Layer.KeyboardMode.NONE)
        self.card(self.heard.get_text(), "\n".join(self.lines[-6:]))

    def on_key(self, _c, val, _code, _state):
        name = (Gdk.keyval_name(val) or "").lower()
        if name in ("y", "n", "escape"):
            self.answer = name == "y"
            self.answered.set()
        return True

    # listening: one press turns it on, requests flow until you turn it off
    def talk(self):
        if not ears.installed():
            return self.push_to_talk()
        if self.learning is not None or self.ears and self.ears.on():
            return self.sleep()
        try:
            self.ears = self.ears or ears.Ears(self.heard_speech, self.speech_starts,
                                               lambda why: GLib.idle_add(self.sleep, why))
            self.voice = self.voice or ears.Voice()
            self.ears.start()
        except Exception as e:
            self.sounds.play("failed")
            return self.card(body=f"I cannot listen: {e}", hide=True)
        self.used = self.asked = time.monotonic()
        threading.Thread(target=warm, daemon=True).start()
        if not self.voice.owner:
            return self.lesson([])
        threading.Thread(target=warm_big, daemon=True).start()
        self.sounds.play("listening")
        self.rest()

    def sleep(self, why="Not listening"):
        if self.ears:
            self.ears.stop()
        self.learning, self.half, self.until = None, None, 0
        self.sounds.play("off")
        if not self.busy.locked():
            self.card(body=why, hide=True)
        return False

    def relearn(self):
        """zivi voice: forget the voice and learn it again."""
        if not ears.installed():
            return self.card(body="Run zivi setup first", hide=True)
        if self.ears and self.ears.on():
            self.sleep()
        c.PROFILE.unlink(missing_ok=True)
        if self.voice:
            self.voice.owner = None
        self.talk()

    def lesson(self, done, note=""):
        """The first time, you read three lines so that zivi can tell you from everybody else."""
        self.learning = done
        n = len(done)
        if n < len(ears.LESSON):
            if not done and not note:
                self.sounds.play("listening")
            return self.card(note or "Let me learn your voice. Read this aloud:", f"\u201c{ears.LESSON[n]}\u201d",
                             f"{n + 1} of {len(ears.LESSON)}. Only numbers that describe your voice are kept, on this computer")
        self.learning = None
        try:
            self.voice.learn(done)
        except Exception as e:
            self.sounds.play("failed")
            return self.lesson([], f"Once more please, {e}")
        self.sounds.play("done")
        self.card("Got it, I know your voice now.", "Just say what you want", "Super+Z or \u201cstop listening\u201d turns me off")
        self.hide_id = GLib.timeout_add(HIDE_MS, self.rest)

    def rest(self):
        """The small sign that the microphone is on."""
        self.hide_id = None
        if self.ears and self.ears.on() and self.learning is None and not self.busy.locked():
            self.lines = []
            self.card(hint="\u25cf  listening")
        return False

    def speech_starts(self):
        """Called on the microphone thread, so the slow check runs beside it."""
        self.elsewhere = self.side.submit(ears.dictating)

    def heard_speech(self, samples):
        self.pool.submit(self._heard, samples, self.elsewhere)

    def _heard(self, samples, elsewhere):
        try:
            self.sort(samples, elsewhere)
        except Exception as e:                       # one bad sentence must not end the listening
            print(f"ears: {e}", flush=True)

    def sort(self, samples, elsewhere):
        """Was that you, and was it for zivi? Everything else is dropped without a sound."""
        secs = len(samples) / ears.RATE
        if self.learning is not None:
            if secs < ears.LESSON_S:
                GLib.idle_add(self.lesson, self.learning, "A little longer, the whole line please:")
            else:
                GLib.idle_add(self.lesson, [*self.learning, samples], "Good. Now this one:")
            return
        t0 = time.monotonic()
        if secs >= ears.LONGEST_S - 1 or elsewhere and elsewhere.result():
            return
        like = self.voice.score(samples)
        if like < ears.SAME:
            print(f"ears: somebody else ({like:.2f}, {secs:.1f}s)", flush=True)
            return
        if self.half is not None and t0 < self.half_until:      # "set the volume to" ... "forty"
            samples = [*self.half, *[0.0] * (ears.RATE // 6), *samples]
        self.half = None
        path = c.RUN / "said.wav"
        ears.save(samples, path)
        text = voice.transcribe(path)
        took = time.monotonic() - t0
        if not text or not self.ears.on():
            return
        if self.asking:                              # a question is open: only yes or no counts
            if fast.is_(fast.YES, text) or fast.is_(fast.NO, text):
                self.answer = fast.is_(fast.YES, text)
                self.answered.set()
            return
        if fast.is_(fast.SLEEP, text):
            GLib.idle_add(self.sleep)
            return
        if self.busy.locked() and fast.is_(fast.STOP, text):
            self.agent.stop.set()
            self.todo.clear()
            return
        now = time.monotonic()
        named = fast.NAME.match(text)
        if named and not fast.plain(fast.NAME.sub("", text)):
            self.until = now + 8                     # just the name: the next sentence is for zivi
            self.sounds.play("heard")
            GLib.idle_add(self.card, "", "Yes?")
            GLib.timeout_add(8000, self.rest)
            return
        called = now < self.until or named
        if fast.unfinished(text):
            self.half, self.half_until = samples, now + 4
            return
        if not called and (ears.in_a_call() or not fast.meant(text, has_window, has_app)):
            print(f"ears: not for me ({like:.2f}, {took:.2f}s)", flush=True)
            return
        self.until = 0
        self.asked = now
        self.sounds.play("heard")
        print(f"ears: you ({like:.2f}), understood {took:.2f}s after you stopped", flush=True)
        self.work(fast.NAME.sub("", fast.plain(text)))

    def push_to_talk(self):
        """Without the listening parts: press to speak, press again to send."""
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
            self.sounds.play("listening")
            self.card(body="Listening", hint="Press again when you are done")
            self.rec_id = GLib.timeout_add_seconds(voice.MAX_S, self.timed_out)

    def timed_out(self):
        self.rec_id = None
        if voice.recording():
            self.push_to_talk()
        return False

    # requests: one at a time, the next ones wait their turn
    def work(self, text):
        if len(self.todo) >= 3:
            GLib.idle_add(self.add, "That is too much at once, ask again in a moment")
            return
        self.todo.append(text)
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        with self.busy:
            if not self.todo:
                return                               # "stop" emptied the list
            self._one(self.todo.popleft())
        GLib.idle_add(self.finish)

    def _one(self, text):
        self.lines, self.used = [], time.monotonic()
        over = threading.Event()
        threading.Thread(target=self.pulse, args=(over,), daemon=True).start()
        try:
            text = text or voice.transcribe()
            if not text:
                GLib.idle_add(self.add, "I did not hear anything")
                return
            GLib.idle_add(self.card, text, "...")
            r = self.agent.handle(text)
            print(f"{r['route']}: first action {r['first_action_s'] or 0:.2f}s", flush=True)
            self.sounds.play("failed" if self.agent.failed else "off" if r["route"] == "stopped" else "done")
        except Exception as e:                       # keep the service alive, tell the user
            self.sounds.play("failed")
            GLib.idle_add(self.add, f"Could not do that: {e}")
        finally:
            over.set()
            self.used = time.monotonic()

    def pulse(self, over):
        """A soft tick while it takes longer, so silence never means it did not hear you."""
        while not over.wait(1.6):
            if not self.asking:
                self.sounds.play("thinking")

    def finish(self):
        if not self.busy.locked():
            self.card(self.heard.get_text(), "\n".join(self.lines[-6:]) or "Done", hide=True)


def has_window(name):
    try:
        return actions.find_window(name, titles=False) is not None
    except actions.ActionError:
        return False


def has_app(name):
    return name in actions.ALIASES or actions.match(name, desk.apps()) is not None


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
        elif msg == "voice":
            GLib.idle_add(ui.relearn)
        elif msg.startswith("ask "):
            GLib.idle_add(ui.work, msg[4:])


def warm():
    """The small engine, ready before you finish speaking. The 30B starts when it is needed."""
    try:
        engine.SMALL.warm(prompt())
        print("ready", flush=True)
    except (OSError, RuntimeError) as e:
        print(f"warm: {e}", flush=True)


def warm_big():
    """The 30B takes 15 seconds to load. Do that up front when there is plenty of memory."""
    if engine.free_gb() > c.MEM_GB + 1:
        try:
            engine.BIG.warm(prompt())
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


