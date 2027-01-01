"""Short, quiet tones that say what zivi is doing, so you do not have to look."""
import array
import math
import queue
import subprocess
import threading
import wave

from . import config as c

RATE = 48000
LEVEL = 0.16
# name: [(hertz, seconds)], played one after the other
TONES = {
    "listening": [(523, .09), (784, .16)],      # going up: the microphone is on
    "off": [(784, .09), (523, .16)],            # going down: it is off
    "heard": [(880, .07)],                      # got it, working
    "thinking": [(392, .10)],                   # still on it, repeats
    "done": [(659, .07), (988, .14)],
    "ask": [(659, .10), (0, .06), (659, .10)],  # waiting for your yes or no
    "failed": [(330, .12), (247, .20)],
}


def samples(notes):
    out = array.array("h")
    for hz, secs in notes:
        n = int(RATE * (secs + .05))
        for i in range(n):
            t = i / RATE
            shape = min(t / .006, 1) * math.exp(-t * 4 / secs) * min((n - i) / (RATE * .01), 1)
            out.append(int(32767 * LEVEL * shape * (math.sin(math.tau * hz * t) + .25 * math.sin(math.tau * 2 * hz * t)) / 1.25))
    return out


class Sounds:
    def __init__(self):
        self.q = queue.Queue()
        self.dir = c.RUN / "tones"
        if c.SOUND:
            threading.Thread(target=self._play, daemon=True).start()

    def play(self, name):
        if c.SOUND and self.q.qsize() < 3:
            self.q.put(name)

    def _play(self):
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name, notes in TONES.items():
            with wave.open(str(self.dir / f"{name}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(samples(notes).tobytes())
        while True:
            name = self.q.get()
            try:
                subprocess.run(["pw-play", str(self.dir / f"{name}.wav")], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
