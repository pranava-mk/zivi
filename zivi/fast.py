"""Instant commands: plain requests that need no model. Returns None when unsure."""
import re

NUM = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten".split())}
RULES = [
    (r"(?:open|launch|start) (?:the )?(?P<a>[\w .+-]{2,40}?)(?: app)?", "open"),
    (r"(?:switch|go|focus|jump) (?:to )?(?:the )?workspace (?P<a>\d+)", "workspace"),
    (r"workspace (?P<a>\d+)", "workspace"),
    (r"(?:move|send) (?:this|the|this window|the window|it) to workspace (?P<a>\d+)", "move"),
    (r"(?:switch|go|focus) (?:to |on )?(?:the )?(?P<a>[\w.-]{2,30})(?: window)?", "focus"),
    (r"(?:set )?(?:the )?volume (?:to |at )?(?P<a>\d+)(?: ?%| percent)?", "volume"),
    (r"(?:turn )?(?:the )?volume (?P<a>up|down)|turn (?P<b>up|down) the volume", "volume"),
    (r"(?P<a>mute|unmute)(?: (?:the )?(?:sound|volume|audio))?", "volume"),
    (r"(?:set )?(?:the )?brightness (?:to |at )?(?P<a>\d+)(?: ?%| percent)?", "brightness"),
    (r"(?:turn )?(?:the )?brightness (?P<a>up|down)|turn (?P<b>up|down) the brightness", "brightness"),
    (r"(?P<a>pause|play|next|previous)(?: (?:the )?(?:music|song|track))?", "media"),
    (r"(?:take (?:a )?)?screenshot(?P<a>)", "screenshot"),
    (r"(?:search|google|search the web|look up)(?: for)? (?P<a>.{2,120})", "web"),
    (r"(?:click|tap)(?: on)? (?P<a>(?:the )?[\w .+&\'-]{2,60})", "click"),
    (r"double[ -]?click(?: on)? (?P<a>.{2,60})", "doubleclick"),
    (r"right[ -]?click(?: on)? (?P<a>.{2,60})", "rightclick"),
    (r"scroll (?P<a>up|down)(?: a bit| a little)?", "scroll"),
    (r"close (?:this|the|this window|the window|it)(?P<a>)", "close"),
]
RULES = [(re.compile(p), v) for p, v in RULES]
JOIN = re.compile(r"\b(and|then|after|when|if|unless|but|with|in|on|at|from|except|instead)\b|[,;]")
# "search for cats and dogs" is one request, "search for cats and mute" is two
SECOND = re.compile(r"\b(and|then)( then)? (open|close|go|set|turn|mute|unmute|play|pause|skip|resume|take|remind|move|send|"
                    r"switch|focus|type|press|find|read|lower|raise|make|start|launch|tell|show)\b|[,;]")


def match(text):
    """(verb, argument) or None. Compound or conditional requests always go to the model."""
    t = re.sub(r"\s+", " ", text.lower()).strip(" .!?")
    t = re.sub(r"^(hey |ok )?(zivi )?(please |can you |could you )?", "", t)
    t = re.sub(r" (please|for me)$", "", t)
    t = re.sub(r"(?<=workspace )(\w+)$", lambda m: NUM.get(m[1], m[1]), t)
    for rule, verb in RULES:
        m = rule.fullmatch(t)
        if not m:
            continue
        g = m.groupdict()
        arg = (g.get("a") or g.get("b") or "").strip()
        # "click on save": the "on" belongs to the command, so only what follows it is checked
        if not (SECOND if verb == "web" else JOIN).search(arg if "click" in verb else t):
            return verb, arg
    return None
