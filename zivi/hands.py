"""Mouse and keyboard requests, said step by step: "ctrl click the first link, then press enter". No model is needed."""
import re

WHAT = r"(?P<a>.{1,80}?)"
MOD = r"(?:(?P<m>control|ctrl|command|cmd|shift|double|right|middle)(?: and |[ -]?))?"
MODS = {"control": "ctrl", "command": "ctrl", "cmd": "ctrl"}
COUNT = {w: i for i, w in enumerate("zero once twice three four five six seven eight nine ten".split())} | {"one": 1, "two": 2}
TIMES = r"(?: (?P<n>once|twice|\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)(?: times)?)?"
HERE = re.compile(r"(here|it|this|that|there|now)?", re.I)
# spoken names of keys
KEYS = {"enter": "enter", "return": "enter", "escape": "escape", "esc": "escape", "tab": "tab", "space": "space", "spacebar": "space", "space bar": "space",
        "backspace": "backspace", "back space": "backspace", "delete": "delete", "home": "home", "end": "end", "insert": "insert", "page up": "pageup", "page down": "pagedown",
        "up": "up", "down": "down", "left": "left", "right": "right", "up arrow": "up", "down arrow": "down", "left arrow": "left",
        "right arrow": "right", "arrow up": "up", "arrow down": "down", "arrow left": "left", "arrow right": "right", "plus": "plus", "minus": "minus"}
HOLD = {"control": "ctrl", "ctrl": "ctrl", "command": "ctrl", "cmd": "ctrl", "alt": "alt", "option": "alt", "shift": "shift", "super": "super", "windows": "super"}
SHORTCUTS = {"copy": "copy", "paste": "paste", "cut": "ctrl+x", "undo": "ctrl+z", "redo": "ctrl+shift+z", "select all": "ctrl+a", "select everything": "ctrl+a",
             "save": "ctrl+s", "new tab": "ctrl+t", "open a new tab": "ctrl+t", "next tab": "ctrl+tab", "previous tab": "ctrl+shift+tab", "reopen the tab": "ctrl+shift+t",
             "go back": "alt+left", "go forward": "alt+right", "refresh": "ctrl+r", "reload": "ctrl+r", "refresh the page": "ctrl+r", "reload the page": "ctrl+r",
             "zoom in": "ctrl+plus", "zoom out": "ctrl+minus", "scroll to the top": "home", "scroll to the bottom": "end"}
# also things people say to each other, so they need the name first
CHAT = {"save", "copy", "paste", "cut", "go back", "go forward", "refresh", "reload", "undo", "redo"}
SCROLL = {"a bit": 2, "a little": 2, "a little bit": 2, "a lot": 15, "more": 5, "a page": 8}
RULES = [(re.compile(p, re.I), verb) for p, verb in (
    (r"type (?!of\b)(?P<a>.+?) (?:in|into|in to) (?P<b>(?:the |my )?[\w ]{0,40}(?:box|field|bar|input))", "typein"),
    (r"type(?: out| in)? (?!of\b)(?P<a>.+)", "type"),
    (rf"{MOD}(?:click|tap)(?: on)?(?: {WHAT})?", "click"),
    (r"(?:drag|drop) (?P<a>.{1,60}?) (?:on ?to|to|into|over to) (?P<b>.{1,60})", "drag"),
    (r"drag (?P<a>.{1,60}?)(?: to the)? (?P<b>left|right|up|down)", "drag"),
    (r"(?:move|put) (?:the |my )?(?:mouse|cursor|pointer) (?:to the )?(?P<d>left|right|up|down)(?: (?:by )?(?P<by>a bit|a little|a lot|\d{1,4})(?: pixels?)?)?", "nudge"),
    (rf"(?:(?:move|put|bring) (?:the |my )?(?:mouse|cursor|pointer) (?:over to|over|on to|onto|on|to)|hover(?: over| on)?|point (?:at|to)) {WHAT}", "point"),
    (rf"scroll (?P<d>up|down)(?: (?P<by>a bit|a little bit|a little|a lot|more|a page))?{TIMES}", "scroll"),
    (rf"(?:press|hit|push)(?: the)? (?P<a>[\w +,-]{{1,40}}?)(?: (?:key|button))?{TIMES}", "key"),
)]
THEN = re.compile(r",? and then |,? then |, and |, | and ", re.I)
# what follows is for the planner: "click save and open telegram"
OTHER = re.compile(r" (?:and|then) (?:open|close|go|set|turn|mute|unmute|play|pause|take|remind|move|send|switch|focus|find|read|lower|raise|start|"
                   r"launch|run|search|google|tell|show)\b", re.I)
MOUSE = re.compile(r"^(?:use|take) (?:the |my )?(?:mouse|cursor|keyboard) (?:to|and) ", re.I)


def combo(said):
    """"control shift t" -> "ctrl+shift+t", or None when that is no key."""
    ws, held = re.sub(r"\s*\+\s*|-", " ", said.lower()).replace(" and ", " ").split(), []
    while len(ws) > 1 and ws[0] in HOLD:
        held.append(HOLD[ws.pop(0)])
    last = " ".join(ws)
    last = KEYS.get(last) or (last if re.fullmatch(r"[a-z0-9]|f([1-9]|1[0-2])", last) else None)
    return "+".join([*dict.fromkeys(held), last]) if last and (held or len(last) > 1) else None


def one(said, last=None):
    """The steps for one part of a request, or None."""
    t = said.strip(" .!?,")
    short = re.sub(r" (this|that|it)$", "", t.lower())
    if short in SHORTCUTS:
        return [("key", SHORTCUTS[short])]
    for rule, verb in RULES:
        m = rule.fullmatch(t)
        if not m:
            continue
        g = m.groupdict()
        times = COUNT.get((g.get("n") or "1").lower()) or int(g["n"] or 1) if "n" in g else 1
        if verb == "click":
            mod = MODS.get((g["m"] or "").lower(), (g["m"] or "").lower())
            where = g["a"] or ""
            if not where and not mod:
                return None                          # only "click": the rest is still to come
            return [(f"{mod}click", "" if HERE.fullmatch(where) else where)]
        if verb == "typein":
            return [("click", g["b"]), ("type", g["a"])]
        if verb == "drag":
            return [("drag", f"{g['a']} -> {g['b']}")]
        if verb == "nudge":
            by = (g["by"] or "").lower()
            return [("nudge", f"{g['d'].lower()} {by if by.isdigit() else {'a lot': 400, '': 100}.get(by, 30)}")]
        if verb == "scroll":
            return [("scroll", f"{g['d'].lower()} {min(SCROLL.get((g['by'] or 'more').lower()) * times, 60)}")]
        if verb == "key":
            keys = combo(g["a"])
            if not keys and re.search(r" (button|link|icon|tab)$", t, re.I):
                return [("click", re.sub(r"^\w+ ", "", t))]
            return [("key", keys)] * min(times, 30) if keys else None
        return [(verb, g["a"])]
    if re.match(r"(control|ctrl|alt) ", t, re.I) and combo(t):
        return [("key", combo(t))]
    if last in ("ctrlclick", "shiftclick") and len(t.split()) < 7 and re.match(r"(the|on|my) ", t, re.I):       # "ctrl click the first and the third"
        return [(last, re.sub(r"^on ", "", t, flags=re.I))]
    return None


def steps(text):
    """[(verb, argument)] when every part of the request is for the mouse or the keyboard, else None."""
    t = MOUSE.sub("", text.strip())
    found, at = [], 0
    while at < len(t):
        rest = t[at:]
        # the longest piece that is a request and is followed by another one: "type salt and pepper and press enter"
        cuts = [*((m.start(), m.end()) for m in THEN.finditer(rest)), (len(rest), len(rest))]
        for start, end in cuts:
            got = one(rest[:start], found[-1][0] if found else None)
            # typed text may hold any word, so there only "then" counts as the next step
            other = OTHER.search(rest[:start])
            if other and not (got and got[-1][0] == "type" and not re.search(r" then ", rest[:start], re.I)):
                continue
            if got and (end == len(rest) or steps_ok(rest[end:], got[-1][0])):
                found += got
                at += end
                break
        else:
            return None
    return found or None


def steps_ok(rest, last):
    """Does what follows start with another step?"""
    return any(one(rest[:end], last) for end in [*(m.start() for m in THEN.finditer(rest)), len(rest)])


def spoken_to_zivi(text):
    """Clear enough without the name."""
    t = MOUSE.sub("", text.strip(" .!?,")).lower()
    first = THEN.split(t)[0]
    return re.sub(r" (this|that|it)$", "", first) not in CHAT or re.search(r" (this|that|it)$", first) is not None and not first.startswith("cut")
