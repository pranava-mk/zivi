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
    (r"(?:close|quit|exit) (?:this|this window|this app|the window|it)(?P<a>)", "close"),
    (r"(?:close|quit|exit) (?:the |my )?(?P<a>(?!this\b|that\b|all\b|every)[\w .+-]{2,40}?)(?: app| window)?", "close"),
]
RULES = [(re.compile(p), v) for p, v in RULES]
JOIN = re.compile(r"\b(and|then|after|when|if|unless|but|with|in|on|at|from|except|instead)\b|[,;]")
# "search for cats and dogs" is one request, "search for cats and mute" is two
SECOND = re.compile(r"\b(and|then)( then)? (open|close|go|set|turn|mute|unmute|play|pause|skip|resume|take|remind|move|send|"
                    r"switch|focus|type|press|find|read|lower|raise|make|start|launch|tell|show)\b|[,;]")


NAME = re.compile(r"^(?:(?:hey|hi|ok|okay)[, ]+)?z[aeiy]+[bv]+(?:y|i|ie|ee|ey)\b[,.!? ]*", re.I)     # how it gets written down
POLITE = re.compile(r"^(?:(?:and|then|now|also|so|please|can you|could you|would you)[, ]+)*", re.I)
STOP = re.compile(r"(stop|cancel|never ?mind|stop (that|it))", re.I)
SLEEP = re.compile(r"(stop listening|go to sleep|sleep|that'?s all|goodbye|turn off the mic(rophone)?)", re.I)
YES = re.compile(r"(yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|confirm|yes please)", re.I)
NO = re.compile(r"(no|nope|don'?t|stop|cancel|no thanks|never ?mind)", re.I)
# the sentence is not finished: wait for the rest
OPEN_END = re.compile(r"(open|launch|close|quit|click|type|search|workspace)|"
                      r"(open|launch|close|quit|go|switch|move|send|set|turn|click|double|right|scroll|type|search|google|remind|volume|"
                      r"brightness) (.*\b)?(to|the|a|an|and|then|for|on|in|with|at|of|my|workspace|click)|set (the )?(volume|brightness)", re.I)
# requests no rule covers, recognisable by how they start
REQUEST = re.compile(r"(double |right )?(click|tap)\b|scroll (up|down)|type |remind me (in|to|at|tomorrow) |undo$|redo$|select all$|"
                     r"press (enter|return|escape|tab|space|backspace|delete|ctrl|control|alt|shift|super|f\d+|(the )?(up|down|left|right) arrow)\b|"
                     r"(save|copy|paste) (this|it)$|search for |google .{4,}|find my |read (my|the) .*\b(file|notes?|document)$|"
                     r"(set|turn|make|lower|raise|increase|decrease) .*(volume|brightness|sound|screen|brighter|darker|louder|quieter|music)( .{1,26})?$|"
                     r"(go|switch|move|send|take) (to |this |the |it |that |my )*(window |tab )?(to )?(the )?(next |previous )?(workspace|window|tab)\b", re.I)


def plain(text):
    return re.sub(r"\s+", " ", text).strip(" .!?,")


def is_(rule, text):
    return rule.fullmatch(plain(NAME.sub("", plain(text))).replace(",", "")) is not None


def called(text):
    """What follows the name, for a sentence in which the name was heard. It is often written down as something else."""
    t = plain(text)
    if NAME.match(t):
        return plain(NAME.sub("", t))
    ws = t.split()
    for skip in range(min(4, len(ws))):
        rest = POLITE.sub("", " ".join(ws[skip:]).strip(" ,.!?"))
        if rest and (match(rest) or REQUEST.match(rest)):
            return rest
    return "" if len(ws) < 3 else t


def unfinished(text):
    t = POLITE.sub("", NAME.sub("", plain(text)))
    return OPEN_END.fullmatch(t) is not None and not re.fullmatch(r"turn (it|this|that|.* (light|lights|music)) on", t, re.I)


def meant(text, has_window=lambda name: True, has_app=lambda name: True):
    """Is this said to zivi, or to somebody else in the room? Anything that starts with its name is."""
    t = plain(text)
    if NAME.match(t):
        return True
    t = POLITE.sub("", t)
    first = re.split(r",? (?:and|then) |, ", t)[0]
    quick = match(t) or match(first)
    if quick:
        verb, arg = quick
        if verb == "open":          # "open youtube" is fine, "open the door" is not
            return has_app(arg) or "." in arg or not re.search(r"(open|launch|start) (the|a|my|this|that|question) ", first) and len(arg.split()) < 3
        if verb == "web":
            return re.match(r"search (for|the web)|google .{4,}|look up (?!when|if|at)", first) is not None
        return verb not in ("focus", "close") or not arg or has_window(arg)
    return REQUEST.match(t) is not None


def match(text):
    """(verb, argument) or None. Compound or conditional requests always go to the model."""
    t = re.sub(r"\s+", " ", text.lower()).strip(" .!?")
    t = POLITE.sub("", NAME.sub("", t))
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
