"""Hands-free listening: hears when you start and stop, and whether it was you.

Everything runs here. What the microphone picks up stays in memory and is dropped when it is not a request.
"""
import json
import os
import subprocess
import sys
import threading

from . import config as c
from .desktop.base import ActionError, run

RATE = 16000
FRAME = 512                 # samples the voice detector takes at a time, 32 ms
PAUSE_S = 0.45              # this much silence ends a sentence
LONGEST_S = 15              # longer than this is not a request
SAME = 0.36                 # how alike two voices have to be (bench/voices.py)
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


def dictating():
    """Words spoken into a Hex dictation or meeting are not for zivi."""
    try:
        d = json.loads(run("hex", "status", "--json", check=False, timeout=2))
        return d["capture"]["state"] != "idle" or d["meeting"]["state"] != "idle"
    except (ActionError, ValueError, KeyError, TypeError):
        return False


class Ears:
    """Reads the microphone on its own thread and hands over each finished sentence.

    started() is called when speech begins, heard(samples) when it ends, lost(reason) when the microphone goes away.
    """

    def __init__(self, heard, started=lambda: None, lost=lambda why: None):
        self.heard, self.started, self.lost = heard, started, lost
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

    def _read(self, proc):
        import numpy as np
        talking = False
        while True:
            raw = proc.stdout.read(FRAME * 2)
            if self.proc is not proc:
                return
            if len(raw) < FRAME * 2:
                self.proc = None
                proc.wait()
                return self.lost("the microphone stopped")
            self.vad.accept_waveform(np.frombuffer(raw, "<i2").astype(np.float32) / 32768)
            now = self.vad.is_speech_detected()
            if now and not talking:
                self.started()
            talking = now
            while not self.vad.empty():
                said = np.array(self.vad.front.samples, np.float32)
                self.vad.pop()
                self.heard(said)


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
