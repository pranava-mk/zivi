"""Find a thing on the screen by its name: read the text first (fast), ask the vision model only when that fails."""
import base64
import csv
import io
import re
import struct
import subprocess
import zlib
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from functools import lru_cache

from . import engine
from .desktop.base import ActionError

NOISE = set("a an the this that button link tab icon field box menu item option entry folder song email chat called "
            "named labelled labeled says saying which with from on to".split())
NEGATIVE = bytes(range(255, -1, -1))
WHITE = bytes(0 if v > 204 else 255 for v in range(256))


def words(ppm):
    """[(text, line, x0, y0, x1, y1)] in pixels. One screenshot is read once, however often it is asked about."""
    return list(_read(ppm))


@lru_cache(maxsize=2)
def _read(ppm):
    try:
        out = subprocess.run(["tesseract", "-", "-", "--psm", "11", "tsv"], input=ppm, capture_output=True, timeout=20)
    except FileNotFoundError:
        raise ActionError("tesseract is not installed, zivi needs it to read the screen") from None
    found = []
    for r in csv.DictReader(io.StringIO(out.stdout.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (r.get("text") or "").strip()
        x, y, wide, tall = (int(r[k] or 0) for k in ("left", "top", "width", "height"))
        for m in re.finditer(r"[^_]+", text):        # the line under a link joins its words: Opening_hours
            found.append((m[0], (r["block_num"], r["par_num"], r["line_num"]), x + wide * m.start() // len(text), y,
                          x + wide * m.end() // len(text), y + tall))
    return found


def both(ppm):
    """The screen as it is and as a negative, read at the same time on two cores."""
    with ThreadPoolExecutor(2) as pool:
        return tuple(pool.map(words, (ppm, negative(ppm))))


@lru_cache(maxsize=1)
def negative(ppm):
    """Light text on a dark button reads better the other way round."""
    head = re.match(rb"P6\s+\d+\s+\d+\s+\d+\s", ppm)
    return ppm[:head.end()] + ppm[head.end():].translate(NEGATIVE) if head else ppm


def forget():
    """Drop the last screenshot and what was read on it."""
    _read.cache_clear()
    negative.cache_clear()


def norm(text):
    return re.sub(r"[^\w]+", "", text.lower())


def label(target):
    """The words that should be on the screen: 'the Save changes button' -> save, changes."""
    ws = [w for w in map(norm, target.split()) if w]
    while ws and ws[0] in NOISE:
        ws = ws[1:]
    while ws and ws[-1] in NOISE:
        ws = ws[:-1]
    return ws


def same(a, b):
    return a == b or min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.85


PICTURE = re.compile(r"\b(chart|graph|diagram|image|picture|photo|icon|logo|drawing|plot|map|look like|colou?r)\b", re.I)
ASK = ("Answer the user's question about their screen in at most three short, plain sentences. Say what app or page it is and what matters on it, "
       "such as an error or something that needs them. Use only what is there, and do not guess. No lists and no markdown.")


def reading(ppm, rect=None, skip=""):
    """(text of the window in use, text of the rest), line by line. rect is that window as fractions of the screen."""
    width, height, _ = pixels(ppm)
    parts = {True: {}, False: {}}
    for text, line, x0, y0, x1, y1 in words(ppm):
        x, y = (x0 + x1) / 2 / width, (y0 + y1) / 2 / height
        mine = not rect or rect[0] <= x <= rect[0] + rect[2] and rect[1] <= y <= rect[1] + rect[3]
        parts[mine].setdefault(line, []).append(text)

    def lines(rows):
        said = norm(skip)
        out = (" ".join(r) for r in rows.values())
        return "\n".join(t for t in out if len(norm(t)) > 1 and not (said and SequenceMatcher(None, norm(t), said).ratio() > 0.7))    # zivi's own card
    return lines(parts[True]), lines(parts[False])


def explain(question, ppm, small_png, window, small, eyes, notice=lambda text: None):
    """Answer a question about the screen. The words on it go to the small model, pictures go to the vision model."""
    here, rest = reading(ppm, window.get("part"), question)
    if not PICTURE.search(question) and len(norm(here)) + len(norm(rest)) >= 120:
        for room in (2600, 1100):                     # code and other alphabets take more tokens
            seen = (f"Window in use: {window.get('app', '')}, titled {window.get('title', '')[:80]}\nText in it:\n{here[:room]}"
                    + (f"\n\nText elsewhere on the screen:\n{rest[:max(room - len(here), 300)]}" if rest else ""))
            try:
                return small([{"role": "system", "content": ASK}, {"role": "user", "content": f"{seen}\n\nQuestion: {question}"}])
            except RuntimeError:
                if room == 1100:
                    raise
    notice("Looking at the picture, this takes about 20 seconds")
    image = "data:image/png;base64," + base64.b64encode(small_png()).decode()
    return eyes([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": image}},
                                              {"type": "text", "text": f"{ASK}\n\nQuestion: {question}"}]}])


def places(found, wanted):
    """Centres of every run of words on one line that spells the label."""
    hits = []
    for i in range(len(found) - len(wanted) + 1):
        run = found[i:i + len(wanted)]
        if len({w[1] for w in run}) == 1 and all(same(norm(w[0]), t) for w, t in zip(run, wanted)):
            hits.append(((run[0][2] + run[-1][4]) / 2, (min(w[3] for w in run) + max(w[5] for w in run)) / 2))
    return hits


def button(ppm, word):
    """The one button that says just this word, as fractions of the screen: Save, but not Don't Save or Save As."""
    width, height, _ = pixels(ppm)
    hits = []
    for read in (words, lambda p: words(negative(p)), coloured):
        found = read(ppm)
        for w in found:
            near = 2 * max(w[5] - w[3], 9)
            if norm(w[0]) == word and not any(
                    o is not w and abs(o[3] + o[5] - w[3] - w[5]) < near
                    and max(w[2] - o[4], o[2] - w[4]) < near for o in found):
                hits = merge(hits, [((w[2] + w[4]) / 2, (w[3] + w[5]) / 2)])
        if hits:
            break
    return (hits[0][0] / width, hits[0][1] / height) if len(hits) == 1 else None


def coloured(ppm):
    """White words on a blue or green button: keep only what is nearly white, as black, twice as large."""
    width, height, px = pixels(ppm)
    grey = bytes(map(min, bytes(px[0::3]), bytes(px[1::3]), bytes(px[2::3]))).translate(WHITE)
    rows = []
    for y in range(height):
        line = grey[y * width:(y + 1) * width]
        twice = bytearray(2 * width)
        twice[0::2] = twice[1::2] = line
        rows += [bytes(twice)] * 2
    big = b"P5 %d %d 255\n" % (2 * width, 2 * height) + b"".join(rows)
    return [(t, n, a / 2, b / 2, c / 2, d / 2) for t, n, a, b, c, d in _read(big)]


def merge(a, b):
    return a + [p for p in b if all(abs(p[0] - q[0]) > 12 or abs(p[1] - q[1]) > 12 for q in a)]


def ask_eyes(target, png, chat=None):
    """The vision model's answer as fractions of the screen."""
    if chat is None:
        engine.EYES.start()
        chat = engine.EYES.chat
    image = "data:image/png;base64," + base64.b64encode(png).decode()
    reply, _ = chat([{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": image}},
        {"type": "text", "text": f"Point to {target} in this screenshot. Reply only with JSON: "
                                 '{"point_2d": [x, y]}, normalized to 0-1000. If it is not there, reply none.'}]}], max_tokens=40)
    m = re.search(r"\[\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\]", reply)
    if not m or not all(0 <= float(v) <= 1000 for v in m.groups()):
        raise ActionError(f"I cannot see {target} on the screen")
    return float(m[1]) / 1000, float(m[2]) / 1000


def pixels(ppm):
    head = re.match(rb"P6\s+(\d+)\s+(\d+)\s+\d+\s", ppm)
    return int(head[1]), int(head[2]), memoryview(ppm)[head.end():]


def cut(ppm, x, y, w=640, h=360):
    """A full-size piece of the screen around x, y (fractions): (left, top, width, height, png)."""
    width, height, px = pixels(ppm)
    w, h = min(w, width), min(h, height)
    left = int(min(max(x * width - w / 2, 0), width - w))
    top = int(min(max(y * height - h / 2, 0), height - h))
    rows = b"".join(b"\0" + bytes(px[((top + r) * width + left) * 3:((top + r) * width + left + w) * 3]) for r in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return left, top, w, h, (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                             + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


def blank(ppm, x, y, r=14):
    """Nothing but background around that spot, so it cannot be what was asked for."""
    width, height, px = pixels(ppm)
    cx, cy = int(x * width), int(y * height)
    rows = range(max(cy - r, 0), min(cy + r, height))
    spot = b"".join(bytes(px[(row * width + max(cx - r, 0)) * 3:(row * width + min(cx + r, width)) * 3]) for row in rows)
    return not spot or all(max(spot[ch::3]) - min(spot[ch::3]) < 24 for ch in range(3))


def changed(before, after):
    """Did anything on the screen change? A few pixels do not count: that is a blinking cursor or a clock."""
    a, b = pixels(before), pixels(after)
    if a[:2] != b[:2]:
        return True
    return sum(p != q for p, q in zip(a[2][::51], b[2][::51])) > 12


def locate(target, ppm, small_png, chat=None, aside=None):
    """(x, y, how) as fractions of the screen. small_png() is only called when the vision model is needed.
    aside() moves the mouse away and takes a new picture: on some screens the arrow is in it and covers the word."""
    size = re.match(rb"P6\s+(\d+)\s+(\d+)", ppm)
    width, height = int(size[1]), int(size[2])
    wanted, hits = label(target), []
    if wanted:
        plain, inverse = both(ppm)
        hits = places(plain, wanted)
        if len(hits) != 1:
            hits = merge(hits, places(inverse, wanted))
    if wanted and not hits and aside:
        again = aside()
        if again and again != ppm:
            ppm = again
            for read in both(ppm):
                hits = merge(hits, places(read, wanted))
    if wanted and not hits:                 # one more way to read, still much faster than the vision model
        hits = places(coloured(ppm), wanted)
    if len(hits) == 1:
        return hits[0][0] / width, hits[0][1] / height, "read"
    x, y = ask_eyes(target, small_png(), chat)
    if not hits and blank(ppm, x, y):       # small icons blur in the small picture: look again at full size
        left, top, w, h, png = cut(ppm, x, y)
        cx, cy = ask_eyes(target, png, chat)
        return (left + cx * w) / width, (top + cy * h) / height, "seen"
    if hits:        # the same words in several places: the model chooses, the text gives the exact spot
        near = min(hits, key=lambda h: (h[0] - x * width) ** 2 + (h[1] - y * height) ** 2)
        if abs(near[0] - x * width) < 0.08 * width and abs(near[1] - y * height) < 0.04 * height:
            return near[0] / width, near[1] / height, "read and seen"
    return x, y, "seen"


def text_near(ppm, x, y):
    """What is written at that spot, so that a click on Send is recognised however it was asked for."""
    size = re.match(rb"P6\s+(\d+)\s+(\d+)", ppm)
    px, py = x * int(size[1]), y * int(size[2])
    return " ".join(w[0] for w in sum(both(ppm), []) if w[2] - 40 <= px <= w[4] + 40 and w[3] - 12 <= py <= w[5] + 12)
