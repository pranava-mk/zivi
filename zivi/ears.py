"""Hands-free listening: hears when you start and stop, and whether it was you.

Everything runs here. What the microphone picks up stays in memory and is dropped when it is not a request.
"""
import json
import os
import subprocess
import sys
import threading
from collections import deque

from . import config as c
from .desktop.base import ActionError, run

RATE = 16000
FRAME = 512                 # samples the voice detector takes at a time, 32 ms
PAUSE_S = 0.45              # this much silence ends a sentence
LONGEST_S = 15              # longer than this is not a request
SAME = 0.36                 # how alike two voices have to be (bench/voices.py)
SAME_SHORT = 0.25           # right after the name, for an answer too short to judge well
LEAD = 12                   # frames kept from before speech was noticed
NAME_SOUNDS = c.Path(__file__).with_name("name.txt")
LESSON = ("Open the browser and go to workspace three.",
          "Remind me in twenty minutes to call the office back.",
          "Close this window, then turn the volume down a little.")
LESSON_S = 1.8              # the least speech that counts for one line


def installed():
    return c.VAD.exists() and c.VOICES.exists() and (c.EARS / "sherpa_onnx").is_dir()


def knows_you():
    return c.PROFILE.exists()


def _sherpa():
    if str(c.EARS) not in sys.path:
        sys.path.append(str(c.EARS))
    import sherpa_onnx
    return sherpa_onnx


class Voice:
    """Turns speech into a list of numbers that says who is talking, and compares it with the owner's."""

    def __init__(self):
        so = _sherpa()
        self.model = so.SpeakerEmbeddingExtractor(
            so.SpeakerEmbeddingExtractorConfig(model=str(c.VOICES), num_threads=2))
        self.owner = self.load()

    @staticmethod
    def load():
        try:
            d = json.loads(c.PROFILE.read_text())
            return d["voice"] if d["model"] == c.VOICES.name else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def print(self, samples):
        s = self.model.create_stream()
        s.accept_waveform(RATE, samples)
        s.input_finished()
        return unit(self.model.compute(s))

    def score(self, samples):
        return alike(self.owner, self.print(samples)) if self.owner else 0.0

    def learn(self, recordings):
        """Three second pieces of every line, averaged. Raises when they do not sound like one person."""
        size, prints = 3 * RATE, []
        for r in recordings:
            prints += [self.print(r[i:i + size]) for i in range(0, max(len(r) - size // 2, 1), size)]
        mean = unit([sum(v) for v in zip(*prints)])
        if min(alike(mean, p) for p in prints) < SAME:
            raise ActionError("that did not sound like one voice")
        c.PROFILE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(c.PROFILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w") as f:
            json.dump({"model": c.VOICES.name, "voice": mean}, f)
        self.owner = mean


def unit(v):
    size = sum(x * x for x in v) ** 0.5 or 1.0
    return [x / size for x in v]


def alike(a, b):
    return sum(x * y for x, y in zip(a, b))


def in_a_call():
    """The app that is using the microphone for something else, or "". Hex keeps its stream open, so ask it instead."""
    try:
        nodes = json.loads(run("pw-dump", timeout=3))
    except (ActionError, ValueError):
        nodes = []
    for n in nodes:
        info = n.get("info") or {}
        p = info.get("props") or {}
        name = p.get("application.name") or p.get("node.name") or "another app"
        if p.get("media.class") == "Stream/Input/Audio" and info.get("state") == "running" and not (
                p.get("node.name") == "zivi" or name.lower() == "hex" or p.get("stream.capture.sink")
                or p.get("stream.monitor")):
            return name
    return ""


def elsewhere():
    """(talking into Hex, name of the app that has the microphone)"""
    return dictating(), in_a_call()


def dictating():
    """Words spoken into a Hex dictation or meeting are not for zivi."""
    try:
        d = json.loads(run("hex", "status", "--json", check=False, timeout=2))
        return d["capture"]["state"] != "idle" or d["meeting"]["state"] != "idle"
    except (ActionError, ValueError, KeyError, TypeError):
        return False


class Sentence:
    """Speech from its first sound on. It grows while you talk, so it can be written down before you finish."""

    def __init__(self, start, frames, elsewhere=None):
        self.start, self.frames, self.elsewhere = start, frames, elsewhere     # start: samples since the microphone went on
        self.over = threading.Event()
        self.named = self.other = False
        self.draft = (0, "")                     # how far it was written down, and what it said

    def samples(self):
        import numpy as np
        return np.concatenate(self.frames[:])

    def secs(self):
        return len(self.frames) * FRAME / RATE


class Ears:
    """Reads the microphone on its own thread and hands over each finished sentence.

    started(sentence) is called when speech begins, named(sentence) the moment the name is heard, heard(samples, end,
    sentence) when it is over, level(0 to 1) for every 32 ms of sound and lost(reason) when the microphone goes away.
    """

    def __init__(self, heard, started, named, level, lost):
        self.heard, self.started, self.named, self.level, self.lost = heard, started, named, level, lost
        self.proc = None
        so = _sherpa()
        cfg = so.VadModelConfig()
        cfg.silero_vad.model = str(c.VAD)
        cfg.silero_vad.min_silence_duration = PAUSE_S
        cfg.silero_vad.min_speech_duration = 0.15
        cfg.silero_vad.max_speech_duration = LONGEST_S
        cfg.sample_rate = RATE
        cfg.num_threads = 1
        self.vad = so.VoiceActivityDetector(cfg, buffer_size_in_seconds=LONGEST_S * 3)
        self.spotter = None
        if (c.NAME / "tokens.txt").exists():
            part = lambda kind, end: str(c.NAME / f"{kind}-epoch-13-avg-2-chunk-8-left-64.{end}")  # noqa: E731
            self.spotter = so.KeywordSpotter(
                tokens=str(c.NAME / "tokens.txt"), encoder=part("encoder", "int8.onnx"), decoder=part("decoder", "onnx"),
                joiner=part("joiner", "int8.onnx"), keywords_file=str(NAME_SOUNDS), num_threads=1,
                keywords_score=2.0, keywords_threshold=0.15)

    def on(self):
        return self.proc is not None

    def start(self):
        self.vad.reset()
        cmd = ["pw-record", "--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16", "--latency", "32ms",
               "-P", '{ node.name = "zivi" application.name = "zivi" }', "-"]
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise ActionError("pw-record is not installed, zivi needs it to listen") from None
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def stop(self):
        proc, self.proc = self.proc, None
        if proc:
            proc.terminate()
            proc.wait()

    def _spot(self, stream, frame):
        stream.accept_waveform(RATE, frame)
        found = False
        while self.spotter.is_ready(stream):
            self.spotter.decode_stream(stream)
            if self.spotter.get_result(stream):
                found = True
                self.spotter.reset_stream(stream)
        return found

    def _read(self, proc):
        import numpy as np
        now, count, before, floor, peak, stream = None, 0, deque(maxlen=LEAD), -50.0, -24.0, None
        while True:
            raw = proc.stdout.read(FRAME * 2)
            if self.proc is not proc:
                break
            if len(raw) < FRAME * 2:
                self.proc = None
                proc.wait()
                self.lost("the microphone stopped")
                break
            frame = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
            count += FRAME
            loud = 10 * float(np.log10(np.mean(frame * frame) + 1e-9))
            floor = max(min(loud, floor + 0.03), -75)         # the room itself, so silence looks like silence
            peak = max(loud, peak - 0.05, floor + 26)         # and your own loudest sound fills the bar
            self.level(min(max((loud - floor - 6) / (peak - floor - 6), 0), 1) ** 2)
            self.vad.accept_waveform(frame)
            fresh = [frame]
            if self.vad.is_speech_detected():
                if now is None:
                    fresh = [*before, frame]
                    now = Sentence(count - FRAME * len(fresh), list(fresh))
                    stream = self.spotter and self.spotter.create_stream()
                    self.started(now)
                else:
                    now.frames.append(frame)
            if now and stream and any([self._spot(stream, f) for f in fresh]) and not now.named:
                now.named = True
                self.named(now)
            before.append(frame)
            while not self.vad.empty():
                said, start = np.array(self.vad.front.samples, np.float32), self.vad.front.start
                self.vad.pop()
                if now:
                    now.over.set()
                    self.heard(said, start + len(said), now)
                now = None
            if now and not self.vad.is_speech_detected():     # too short to count as speech
                now.over.set()
                self.heard(None, count, now)
                now = None
        if now:
            now.over.set()


def save(samples, path):
    """A wav for the transcriber, readable only by this user. It is deleted right after."""
    import wave

    import numpy as np
    samples = np.asarray(samples, np.float32)
    quiet = np.zeros(RATE // 5, np.float32)
    data = (np.clip(np.concatenate([quiet, samples, quiet]), -1, 1) * 32767).astype("<i2").tobytes()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(fd, "wb") as f, wave.open(f, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data)
