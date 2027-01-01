"""How well can zivi tell people apart from a second or two of speech?

Needs LibriSpeech dev-clean (openslr.org/12), ffmpeg and zivi setup. Usage: python3 bench/voices.py LibriSpeech/dev-clean
Every speaker teaches their voice with two recordings. Ten others are cut short and scored against all speakers,
once clean and once with somebody else talking 10 dB quieter underneath.
"""
import random
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from zivi import ears  # noqa: E402

random.seed(1)
voice = ears.Voice()


def load(f):
    raw = subprocess.run(["ffmpeg", "-v", "quiet", "-i", f, "-ar", "16000", "-ac", "1", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return x[np.argmax(np.abs(x) > 0.03):]


people = {}
for folder in sorted(Path(sys.argv[1]).iterdir()):
    files = sorted(folder.glob("*/*.flac"))
    random.shuffle(files)
    people[folder.name] = [load(f) for f in files[:14]]
owners = {}
for name, clips in people.items():
    x = np.concatenate(clips[:2])[:16000 * 15]
    owners[name] = ears.unit(np.mean([voice.print(x[i:i + 48000]) for i in range(0, len(x) - 47999, 32000)], 0))
for secs in (1.0, 1.5, 2.0, 2.3, 3.0):
    for noisy in (False, True):
        own, strangers, n = [], [], int(16000 * secs)
        for name, clips in people.items():
            for x in clips[4:]:
                x = x[:n]
                if len(x) < n:
                    continue
                if noisy:
                    y = people[random.choice([p for p in people if p != name])][3][:n]
                    if len(y) < n:
                        continue
                    x = x + y * np.sqrt((x ** 2).mean() / (y ** 2).mean() / 10)
                p = voice.print(x.astype(np.float32))
                for who, print_ in owners.items():
                    (own if who == name else strangers).append(ears.alike(p, print_))
        print(f"{secs}s {'with a voice underneath' if noisy else 'clean':24} "
              f"strangers let in {np.mean(np.array(strangers) >= ears.SAME):.1%}, "
              f"owner missed {np.mean(np.array(own) < ears.SAME):.1%}", flush=True)
