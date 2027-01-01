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
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango, Gtk4LayerShell as Layer  # noqa: E402

from . import actions, config as c, ears, engine, fast, log, voice  # noqa: E402
from .agent import Agent, prompt  # noqa: E402
from .desktop import desk  # noqa: E402
from .sounds import Sounds  # noqa: E402

SOCK = c.RUN / "zivi.sock"
HIDE_MS = 6000
CSS = """
window {{ background: transparent; }}
.card {{ background: {background}; color: {foreground}; border: 1px solid {accent}; border-radius: 14px;
         padding: 14px 20px; font-size: 15px; }}
.heard, .wave.you, .live.you {{ color: {accent}; }}
.wave, .live {{ transition: opacity 180ms; }}
.wave.other, .live.other {{ opacity: .45; }}
.code {{ font-family: monospace; font-size: 13px; }}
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


def write(label, text, most):
    """The card takes its smallest size, so every label has to say how wide its words need it to be."""
    label.set_text(text)
    label.set_width_chars(min(max(map(len, text.split("\n"))), most))
    label.set_visible(bool(text))


class Wave(Gtk.Widget):
    """The last second of sound as bars, newest on the right. It takes its colour from the theme."""
    BARS, WIDE, GAP, TALL = 30, 3, 2, 22

    def __init__(self):
        super().__init__(valign=Gtk.Align.CENTER, css_classes=["wave"])
        self.levels = deque([0.0] * self.BARS, maxlen=self.BARS)

    def push(self, level):
        """From the microphone thread. A silent room is not redrawn."""
        moving = level > 0 or any(self.levels)
        self.levels.append(level)
        if moving:
            GLib.idle_add(self.queue_draw)

    def do_measure(self, way, _size):
        n = self.BARS * (self.WIDE + self.GAP) - self.GAP if way == Gtk.Orientation.HORIZONTAL else self.TALL
        return n, n, -1, -1

    def do_snapshot(self, snap):
        colour = self.get_color()
        for i, level in enumerate(list(self.levels)):
            tall = max(self.WIDE, level * self.TALL)
            bar = Graphene.Rect().init(i * (self.WIDE + self.GAP), (self.TALL - tall) / 2, self.WIDE, tall)
            shape = Gsk.RoundedRect()
            shape.init_from_rect(bar, self.WIDE / 2)
            snap.push_rounded_clip(shape)
            snap.append_color(colour, bar)
            snap.pop()


class Overlay:
    def __init__(self, app):
        self.busy = threading.Lock()
        self.answer = self.hide_id = self.rec_id = None
        self.answered = threading.Event()
        self.lines, self.todo = [], deque()
        self.asking = self.by_hand = False
        self.ears = self.voice = self.learning = self.now = None
        self.live_id = None
        self.half, self.half_until, self.until, self.asked = None, 0, 0, 0      # an unfinished sentence
        self.pool = ThreadPoolExecutor(1)           # sentences, in the order they were said
        self.side = ThreadPoolExecutor(2)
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
        self.wave = Wave()
        self.live = Gtk.Label(xalign=0, css_classes=["live"], visible=False)
        self.live.set_ellipsize(Pango.EllipsizeMode.START)     # the newest words stay in sight
        self.mic = Gtk.Box(spacing=12, visible=False)
        self.mic.append(self.wave)
        self.mic.append(self.live)
        box.append(self.mic)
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
            code = label is self.body and text.startswith("$ ")      # output of a command: its columns have to line up
            label.set_max_width_chars(92 if code else 60)
            label.set_css_classes(["code"] if code else [k for k in label.get_css_classes() if k != "code"])
            write(label, text, 92 if code else 60)
        if self.hide_id:
            GLib.source_remove(self.hide_id)
            self.hide_id = None
        self.mic.set_visible(bool(self.ears and self.ears.on()))
        self.win.set_default_size(1, 1)              # shrink back to what is shown now
        self.win.set_visible(True)
        if hide:
            self.hide_id = GLib.timeout_add(min(max(HIDE_MS, 70 * len(body)), 30000), self.hide)     # time to read it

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
    def confirm(self, what, hand=False):
        """hand: too serious for a spoken yes, it takes the Y key."""
        self.answer, self.by_hand = False, hand
        self.answered.clear()
        self.asking = True
        self.sounds.play("ask")
        GLib.idle_add(self.ask, "".join(ch for ch in what if ch.isprintable()))
        answered = self.answered.wait(20)
        log.write("asked", what=what, needs_key=hand, answer="yes" if self.answer else "no" if answered else "no answer in 20 s")
        self.asking = False
        GLib.idle_add(self.release)
        threading.Event().wait(0.2)      # keyboard focus goes back to the app first
        return self.answer

    def ask(self, what):
        Layer.set_keyboard_mode(self.win, Layer.KeyboardMode.EXCLUSIVE)
        spoken = self.ears and self.ears.on() and not self.by_hand
        self.card(self.heard.get_text(), what, "Say yes or no, or press Y or N" if spoken else "Press Y to do it, N to stop")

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
            self.ears = self.ears or ears.Ears(self.heard_speech, self.speech_starts, self.name_heard, self.wave.push,
                                               lambda why: GLib.idle_add(self.sleep, why))
            self.voice = self.voice or ears.Voice()
            self.ears.start()
        except Exception as e:
            log.error("microphone", e)
            self.sounds.play("failed")
            return self.card(body=f"I cannot listen: {e}", hide=True)
        self.used = self.asked = time.monotonic()
        threading.Thread(target=warm, daemon=True).start()
        if not self.voice.owner:
            return self.lesson([])
        threading.Thread(target=warm_big, daemon=True).start()
        log.write("mic", on=True)
        self.sounds.play("listening")
        self.say("")
        self.rest()

    def sleep(self, why="Not listening"):
        log.write("mic", on=False, why=why)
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
            log.write("voice", learned=True)
        except Exception as e:
            log.error("learning the voice", e)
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
            self.card()
        return False

    def say(self, text, who="", secs=0):
        """The words beside the waveform. who: "you" in the accent colour, "other" faded."""
        if self.live_id:
            GLib.source_remove(self.live_id)
            self.live_id = None
        for w in (self.live, self.wave):
            w.set_css_classes([w.get_css_classes()[0], *([who] if who else [])])
        write(self.live, text, 52)
        self.win.set_default_size(1, 1)
        if secs:
            self.live_id = GLib.timeout_add(int(secs * 1000), self.quiet)
        return False

    def quiet(self):
        self.live_id = None
        return self.say("")

    def speech_starts(self, sentence):
        """Called on the microphone thread, so everything slow runs beside it."""
        sentence.elsewhere = self.side.submit(ears.elsewhere)
        self.now = sentence
        threading.Thread(target=self.follow, args=(sentence,), daemon=True).start()

    def follow(self, sentence):
        """Write the sentence down again and again while it is being said, so the words appear as you speak."""
        path, shown = c.RUN / f"live-{id(sentence)}.wav", ""
        try:
            dictating, call = sentence.elsewhere.result()
            if dictating or call and not sentence.named or self.learning is not None:
                return                               # nobody's words go on the screen during a call
            while not sentence.over.is_set():
                t0, secs = time.monotonic(), sentence.secs()
                samples = sentence.samples()
                # a clip shorter than this says too little about the voice
                if secs > 1.4 and not sentence.named and self.voice.score(samples) < ears.SAME - 0.06:
                    sentence.other = True
                    GLib.idle_add(self.still, sentence, "another voice", "other")
                    return
                ears.save(samples, path)
                text = voice.transcribe(path)
                sentence.draft = (sentence.start + len(samples), text)
                if text and text != shown and not (sentence.named and not fast.called(text)):
                    shown = text
                    GLib.idle_add(self.still, sentence, text, "you" if sentence.named else "")
                if time.monotonic() - t0 > 0.7:      # too slow for captions here: leave the machine to the command
                    return
                sentence.over.wait(max(0.2 - (time.monotonic() - t0), 0.02))
        except Exception as e:                       # captions are an extra, the sentence itself goes on
            log.error("live words", e)

    def still(self, sentence, text, who):
        """Show it, unless a newer sentence or the result of this one is already there."""
        if self.now is sentence and not sentence.over.is_set():
            self.say(text, who)
        return False

    def name_heard(self, sentence):
        """The moment the name is heard: show it, and take the next words as meant for zivi. They still have to be yours."""
        if self.learning is not None or self.asking:
            return
        self.until = time.monotonic() + 8
        self.sounds.play("heard")
        GLib.idle_add(self.still, sentence, "Yes?", "you")

    def heard_speech(self, samples, end, sentence):
        if samples is not None or sentence.named:
            self.pool.submit(self._heard, samples, end, sentence)

    def _heard(self, samples, end, sentence):
        try:
            self.sort(samples if samples is not None else sentence.samples(), end, sentence)
        except Exception as e:                       # one bad sentence must not end the listening
            log.error("listening", e)

    def result(self, sentence, text, who="", secs=3):
        """How a sentence ended, unless the next one has started."""
        def show():
            if self.now is sentence and self.ears.on():
                self.say(text, who, secs)
            return False
        GLib.idle_add(show)

    def write_down(self, samples, end, sentence):
        """The last draft when it already covers everything that was said, which saves a round."""
        covers, text = sentence.draft
        if covers >= end and text:
            return text
        path = c.RUN / "said.wav"
        ears.save(samples, path)
        return voice.transcribe(path)

    def sort(self, samples, end, sentence):
        """Was that you, and was it for zivi? The card says what became of it, and nothing else happens."""
        secs = len(samples) / ears.RATE
        note = lambda what, **more: log.write("heard", result=what, secs=secs, **more)  # noqa: E731
        if self.learning is not None:
            if secs < ears.LESSON_S:
                GLib.idle_add(self.lesson, self.learning, "A little longer, the whole line please:")
            else:
                GLib.idle_add(self.lesson, [*self.learning, samples], "Good. Now this one:")
            return
        t0 = time.monotonic()
        dictating, call = sentence.elsewhere.result()
        if secs >= ears.LONGEST_S - 1 or dictating:
            note("ignored, dictating in Hex" if dictating else "ignored, too long")
            return self.result(sentence, "")
        text = None
        if sentence.named:
            text = self.write_down(samples, end, sentence)
            if not fast.called(text):                # just the name: the next sentence is for zivi
                self.until = time.monotonic() + 8
                note("name only")
                return self.result(sentence, "Yes?", "you", 8)
        like = self.voice.score(samples)
        if like < (ears.SAME_SHORT if t0 < self.until and secs < 1.2 and not self.asking else ears.SAME):
            note("ignored, another voice", voice=like)
            return self.result(sentence, "another voice", "other", 1.5)
        if self.half is not None and t0 < self.half_until:      # "set the volume to" ... "forty"
            samples, text, end = [*self.half, *[0.0] * (ears.RATE // 6), *samples], None, float("inf")
        self.half = None
        text = text or self.write_down(samples, end, sentence)
        took = time.monotonic() - t0
        if not text or not self.ears.on():
            note("no words" if not text else "already off", voice=like)
            return self.result(sentence, "")
        if self.asking:                              # a question is open: only yes or no counts
            note("while a question was open", voice=like, text=text)
            if self.by_hand and fast.is_(fast.YES, text):
                return self.result(sentence, "This one needs the Y key", "you", 6)
            if fast.is_(fast.YES, text) or fast.is_(fast.NO, text):
                self.answer = fast.is_(fast.YES, text)
                self.answered.set()
            return self.result(sentence, "")
        if fast.is_(fast.SLEEP, text):
            GLib.idle_add(self.sleep)
            return
        if self.busy.locked() and fast.is_(fast.STOP, text):
            note("stop", voice=like, text=text)
            self.agent.stop.set()
            self.todo.clear()
            return self.result(sentence, "")
        now = time.monotonic()
        named = sentence.named or fast.NAME.match(text)
        rest = fast.called(text) if named else fast.plain(text)
        if not rest:
            self.until = now + 8
            self.sounds.play("heard")
            return self.result(sentence, "Yes?", "you", 8)
        called = t0 < self.until or named
        if fast.unfinished(rest):
            self.half, self.half_until = samples, now + 4
            note("waiting for the rest", voice=like, text=text)
            return self.result(sentence, f"{text.rstrip('.')} ...", "you", 4)
        if not called and (call or not fast.meant(text, has_window, has_app)):
            note("ignored, during a call" if call else "ignored, not for zivi", voice=like, text=None if call else text, took_s=took)
            return self.result(sentence, "" if call else f"{text}\n\u201czivi\u201d first, if that was for me", "other", 2.5)
        self.until = 0
        self.asked = now
        if not sentence.named:
            self.sounds.play("heard")
        note("for zivi", voice=like, text=text, named=bool(named), took_s=took)
        self.result(sentence, "")
        self.work(rest)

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
            self.sounds.play("failed" if self.agent.failed else "off" if r["route"] == "stopped" else "done")
        except Exception as e:                       # keep the service alive, tell the user
            log.error("request", e)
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
        log.error("small model", e)


def warm_big():
    """The 30B takes 15 seconds to load. Do that up front when there is plenty of memory."""
    if engine.free_gb() > c.MEM_GB + 1:
        try:
            engine.BIG.warm(prompt())
        except (OSError, RuntimeError) as e:
            log.error("big model", e)


def main():
    log.write("start", version=c.version(), free_gb=engine.free_gb())
    threading.excepthook = lambda a: log.error("thread", a.exc_value)
    app = Gtk.Application(application_id="in.zivi.overlay")

    def activate(a):
        a.hold()
        ui = Overlay(a)
        threading.Thread(target=listen, args=(ui,), daemon=True).start()
        threading.Thread(target=warm, daemon=True).start()

    app.connect("activate", activate)
    app.run([])


