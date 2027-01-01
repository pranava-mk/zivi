"""What zivi heard, decided and did, one file a day, on this computer only. `zivi log` shows it.

Left out on purpose: sound, screenshots, the text on your screen or in your files, what you dictate with "type",
and anything said by another voice or during a call.
"""
import json
import os
import re
import threading
import time
import traceback

from . import config as c

_LOCK = threading.Lock()
_NAME = re.compile(r"\d{4}-\d\d-\d\d\.log")


_TYPED = re.compile(r"(^|\b(?:and|then|please|you|type|z[aeiy]+[bv]+\w+),? )type (?!of\b)(.+)", re.I | re.M)
_SECRET = re.compile(r"((?:password|passwd|secret|token|api.?key|authorization|bearer)\b[\"' ]*(?:[=:]|is\b)?\s*)(\S+)", re.I)


def scrub(text):
    """What you dictate into a window, and anything that looks like a password, is not written down."""
    text = _TYPED.sub(lambda m: f"{m[1]}type ({len(m[2])} characters)", text)
    return _SECRET.sub(r"\1(hidden)", text)


def files():
    return sorted(p for p in c.LOGS.glob("*.log") if _NAME.fullmatch(p.name)) if c.LOGS.is_dir() else []


def _prune(today):
    """Old days go, by the date in their name."""
    oldest = time.strftime("%Y-%m-%d", time.localtime(time.time() - (c.LOG_DAYS - 1) * 86400))
    for p in files():
        if p.stem < oldest and p.stem != today:
            p.unlink(missing_ok=True)


def write(event, **facts):
    """One line: time, event, then name=value. Logging must never be the reason that something fails."""
    if not c.LOG_DAYS:
        return
    try:
        now = time.time()
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        said = " ".join(f"{k}={round(v, 2) if isinstance(v, float) else json.dumps(scrub(v) if isinstance(v, str) else v, ensure_ascii=False, default=str)[:3000]}"
                        for k, v in facts.items() if v is not None)
        line = f"{time.strftime('%H:%M:%S', time.localtime(now))}.{int(now % 1 * 1000):03d}  {event:<8} {said}\n"
        with _LOCK:
            path = c.LOGS / f"{day}.log"
            if not path.exists():
                c.LOGS.mkdir(mode=0o700, parents=True, exist_ok=True)
                _prune(day)
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", errors="replace") as f:
                f.write(line)
    except OSError:
        pass


def error(where, e):
    """With the place in the code where it happened."""
    at = "; ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_tb(e.__traceback__)[-4:])
    write("error", where=where, kind=type(e).__name__, what=str(e)[:500] or None, at=at or None)
