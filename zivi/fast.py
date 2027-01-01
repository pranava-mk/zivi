"""Instant commands: plain requests that need no model. Returns None when unsure."""
import re
import shutil

from . import hands
from .shell import FACTS, symbols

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
    (r"(?:close|quit|exit) (?:it|this|that|(?:(?:this|that|the|my|current|the current|this current) )?(?:window|app))(?P<a>)", "close"),
    (r"close (?:(?:this|that|the|my|current|the current) )?(?P<a>tab)", "close"),
    (r"close (?:all|all (?:of )?(?:the |my |these )?(?:windows|apps)|everything|every window)(?P<all>)", "close"),
    (r"(?:close|quit|exit) (?:the |my )?(?P<a>(?!this\b|that\b|all\b|every)[\w .+-]{2,40}?)(?: app| window)?", "close"),
]
RULES = [(re.compile(p), v) for p, v in RULES]
JOIN = re.compile(r"\b(and|then|after|when|if|unless|but|with|in|on|at|from|except|instead)\b|[,;]")
# "search for cats and dogs" is one request, "search for cats and mute" is two
SECOND = re.compile(r"\b(and|then)( then)? (open|close|go|set|turn|mute|unmute|play|pause|skip|resume|take|remind|move|send|"
                    r"switch|focus|type|press|find|read|lower|raise|make|start|launch|tell|show)\b|[,;]")


NAME = re.compile(r"^(?:(?:hey|hi|ok|okay)[, ]+)?z[aeiy]+[bv]+(?:y|i|ie|ee|ey)\b[,.!? ]*", re.I)     # how it gets written down
POLITE = re.compile(r"^(?:(?:and|then|now|also|so|please|just|can you|could you|would you|i (?:want|need|would like|'?d like) you to|i'?d like you to)[, ]+)*", re.I)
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


_IN_TERMINAL = r"(?: in (?:a|the|my)(?: new)? terminal)"
RUN = re.compile(r"(?P<t>open (?:a |the |my )?(?:new )?terminal and (?:then )?)?(?:run|execute) "
                 r"(?:(?:(?:the|a|this) )?(?:shell |terminal |bash )?command (?:to |that |for |called |which )?)?(?P<a>.+?)(?P<u>" + _IN_TERMINAL + ")?", re.I)
# names of programs that are also everyday words: "run more tests"
WORDS = set("a an the it this that some more time test watch look last script kill who which man less split join cut sort find yes top see "
            "at by on to for into out away".split())
DOING = set("show list delete remove create count update upgrade install uninstall rename copy move print display start".split())
_THING = (r"(screen|page|window|article|e-?mail|error|code|message|chart|graph|diagram|image|picture|photo|website|tab|dialog|popup|notification|"
          r"document|output|text|table|screenshot)")
LOOK = re.compile(r"(what|which|who|is|are|does|do|how|why|where|can you see|tell me|explain|describe|summari[sz]e|read|look|check)\b.*\b(on|at) (my|the|this) screen( .*)?"
                  r"|what (am i|are we) looking at( .*)?|what (do|can) you see( .*)?"
                  rf"|(explain|describe|summari[sz]e)( to me)?( what'?s (on|in))? ((my|this|the|that) )?{_THING}( .*)?|(explain|describe|summari[sz]e) (this|that|it)( to me| for me)?"
                  rf"|(read|look at) (this|my screen|the screen)( {_THING})?( .*)?"
                  rf"|what(('?s| is| does)) (this|that|the) ({_THING}( .*)?|mean|say|do|saying|about)|what('?s| is) (this|that)"
                  rf"|(why|how) .*\b(this|that) (error|message|dialog|popup)( .*)?", re.I)
PLAINLY = re.compile(rf"\bscreen\b|looking at|^(explain|describe|summari[sz]e) this {_THING}|^what does this (error|message)", re.I)


def by_hand(text):
    """Steps for the mouse and the keyboard, or None. Capitals stay as you said them."""
    t = re.sub(r" (please|for me)$", "", POLITE.sub("", NAME.sub("", plain(text))), flags=re.I)
    return hands.steps(t)


def shell(text):
    """(what to run, in a terminal window?) when you ask for a command, else None."""
    t = re.sub(r" (please|for me)$", "", POLITE.sub("", NAME.sub("", plain(text))), flags=re.I)
    m = RUN.fullmatch(t)
    return (symbols(m["a"].strip()), bool(m["t"] or m["u"])) if m else None


def look(text):
    """A question about what is on the screen."""
    t = POLITE.sub("", NAME.sub("", plain(text)))
    return LOOK.fullmatch(t) is not None and not re.search(r"\b(and|then)( then)? (open|close|click|type|press|go|set|turn|scroll)\b", t, re.I)


def fact(text):
    t = POLITE.sub("", NAME.sub("", plain(text))).lower()
    return t if any(p.fullmatch(t) for p, _ in FACTS) else None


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
        if rest and (match(rest) or REQUEST.match(rest) or look(rest) or fact(rest) or shell(rest) or by_hand(rest)):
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
    if by_hand(t):
        return hands.spoken_to_zivi(t)
    if look(t):
        return PLAINLY.search(t) is not None
    if fact(t):
        return True
    command = shell(t)
    if command:                     # "run git status", not "run it by the team"
        word = command[0].split()[0].lower()
        return "command" in t.lower() or command[1] or word not in WORDS and (word in DOING and len(command[0].split()) > 1 or shutil.which(word) is not None or has_app(command[0].lower()))
    first = re.split(r",? (?:and|then) |, ", t)[0]
    quick = match(t) or match(first)
    if quick:
        verb, arg = quick
        if verb == "open":          # "open youtube" is fine, "open the door" is not
            return has_app(arg) or "." in arg or not re.search(r"(open|launch|start) (the|a|my|this|that|question) ", first) and len(arg.split()) < 3
        if verb == "web":
            return re.match(r"search (for|the web)|google .{4,}|look up (?!when|if|at)", first) is not None
        return verb not in ("focus", "close") or arg in ("", "tab", "everything") or has_window(arg)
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
        arg = "everything" if "all" in g else (g.get("a") or g.get("b") or "").strip()
        # "click on save": the "on" belongs to the command, so only what follows it is checked
        if not (SECOND if verb == "web" else JOIN).search(arg if "click" in verb else t):
            return verb, arg
    return None
