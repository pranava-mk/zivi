"""Shell commands, only from your own words. What a file, a page or a command printed never comes back in here.

A few commands that only look run at once. Everything else is shown first, exactly as it will run.
"""
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path

from .desktop.base import ActionError, spawn

HOME = Path.home()
MAX_S, MAX_BYTES, LINES, WIDE = 20, 64_000, 12, 92
SYSTEM = """You turn a spoken request into one bash command for Linux. Reply with only the command, on one line.
Spoken words such as dash, dot, slash, pipe and tilde stand for that character. When the words already are a command, keep that command.
Folders in the home folder start with ~/. Use only folders from the list. Use sudo only to install, remove or update packages.
Current folder: {here}. A file or folder named without a place is in it, so use just its name.
Packages: {packages}
Folders: {folders}"""
EXAMPLES = [
    ("git status", "git status"), ("ls dash la", "ls -la"), ("show disk space", "df -h"),
    ("python dash dash version", "python --version"), ("list the files in downloads, newest first", "ls -t ~/Downloads"),
    ("which process uses the most cpu", "ps aux --sort=-%cpu | head -5"), ("make a folder called notes in documents", "mkdir -p ~/Documents/notes"),
    ("the last three commits", "git log --oneline -3"), ("make a folder called ideas", "mkdir -p ideas"), ("delete the file old.txt", "rm old.txt"),
    ("git status in projects atlas", "git -C ~/Projects/atlas status"),
    ("echo hi | wc -c", "echo hi | wc -c"), ("is port 8080 in use", "ss -tlnp | grep :8080"),
    ("show my local ip address", "ip -br addr"), ("install htop", "{install} htop"),
]
MANAGERS = {"pacman": ("sudo pacman -S", "sudo pacman -Syu"), "apt": ("sudo apt install", "sudo apt update && sudo apt upgrade"),
            "dnf": ("sudo dnf install", "sudo dnf upgrade")}
# these questions have one right command, so no model is asked
FACTS = [(re.compile(p), cmd) for p, cmd in (
    (r"(how much |what'?s (my |the )?|show (me )?(my |the )?|check (my |the )?)?(free )?(disk )?(space|storage)( (is |do i have )?(left|free))?( on (my|this) (disk|computer|laptop))?"
     r"|how much (disk )?(space|storage) do i have( left)?", "df -h --output=size,used,avail,pcent /"),
    (r"how much (memory|ram) (is free|is left|is used|do i have( left)?|am i using)|(show|check) (me )?(my |the )?(memory|ram)( usage)?", "free -h"),
    (r"what time is it|what'?s the time|what is the time", "date '+%H:%M'"),
    (r"what day is it( today)?|what('?s| is) (the|today'?s) date( today)?", "date '+%A, %-d %B %Y'"),
    (r"how long has (my|this|the) (computer|laptop|machine|pc) been (on|running|up)", "uptime -p"),
    (r"(how much |what'?s my |what is my |show (me )?(my |the )?|check (my |the )?)battery( level| percentage| is left| do i have( left)?| left)?",
     "cat /sys/class/power_supply/BAT*/capacity"),
    (r"what('?s| is) my (local )?ip( address)?", "ip -br -4 addr"))]
# losing files, changing the system, sending something out: a spoken yes is not enough
GRAVE = re.compile(r"(^|[\s;&|(/])(rm|rmdir|unlink|shred|dd|mkfs\S*|wipefs|fdisk|parted|truncate|mv|ln|tee|chmod|chown|sudo|doas|su|run0|pkexec|kill|"
                   r"killall|pkill|shutdown|reboot|poweroff|halt|systemctl|loginctl|crontab|eval|source|xargs|curl|wget|nc|ssh|scp|sftp|rsync|gh|"
                   r"pacman|yay|paru|apt|apt-get|dnf|flatpak|snap)(?=$|[\s;&|)])"
                   r"|-delete\b|-exec|-ok|\bsed\b.* -i|\bgit\b.*\b(push|reset|clean|checkout|switch|restore|rebase|stash|branch .*-D|rm|config)\b"
                   r"|\b(docker|podman)\b.*\b(rm|rmi|prune|down|kill|stop|push)\b|\bpublish\b|>|`|\$\(|<\(|(^|[;&|(/]\s*)(install|(ba|z|fi|da)?sh)\b"
                   r"|\b(python3?|node|perl|ruby|php)\b.* (-c|-e|-r)\b|\b(export|alias)\b|\bcrypt|\bpasswd\b")
# these want a keyboard, a password or a long time
LONG = re.compile(r"(^|[;&|]\s*)(sudo|su|ssh|sftp|vim?|nvim|nano|emacs|less|more|man|top|htop|btop|watch|tmux|ping|make|cargo|go|mvn|gradle|npm|pnpm|yarn|bun|npx|"
                  r"uv|pip3?|yay|paru|psql|mysql|sqlite3|journalctl .*-f|tail .*-[fF]|docker (run|build|compose|logs .*-f|exec)|(python3?|node|bash|zsh|fish)$)(\s|$)")
BUILTINS = {"cd", "echo", "type", "test", "[", "export", "alias", "source", "true", "false", "printf", "ulimit", "history", "for", "while", "if"}
LOOKS = {"ls": r"-[a-zA-Z]{1,8}|--all|--human-readable|[\w~./ -]+", "df": r"-[hTi]{1,3}|--output=[a-z,]+|[\w~./-]+", "du": r"-[shac]{1,4}|-d\d|[\w~./*-]+",
         "free": r"-[hmgt]{1,3}", "uptime": r"-[ps]", "uname": r"-[a-z]{1,4}", "date": r"\+.*", "ps": r"aux|-ef|--sort=-?%(cpu|mem)", "ip": r"-br|-4|-6|addr|a|link",
         "find": r"[\w~./][\w~./ -]*|-type|-i?name|[\w*.][\w*.-]*|-size|[+-]\d+[kMG]|-mtime", "docker": r"ps|images|-a",
         "pwd": r"(?!)", "whoami": r"(?!)", "nproc": r"(?!)", "lscpu": r"(?!)", "lsblk": r"-f", "hostname": r"(?!)", "which": r"[\w.-]+"}
GIT = re.compile(r"(-C [\w~./-]+ )?(status( -s| --short)?|(log|diff|show)( --oneline| --stat| --graph| --all| -n ?\d+| -\d+)*|branch( -a| -v+)*|remote -v)")


FILTER = re.compile(r"(head|tail)( -n)?( -?\d+)?|wc( -[lcw])?|sort( -[nrhkuV\d]+)*|uniq( -c)?")
SPOKEN = [(re.compile(p, re.I), by) for p, by in (
    (r"^(?:get|kit|gate|good|gid) (?=(?:status|log|logs|diff|pull|push|commit|add|branch|stash|checkout|clone|fetch|merge|init|show|remote|rebase|reset)\b)", "git "),
    (r"\b(?:dash|minus) (?:dash|minus) (?=\w)", "--"), (r"\b(?:dash|minus) (?=\w)", "-"), (r"(?<=\w) dot (?=(?:\w{1,4}|json|yaml|toml|config)\b)", "."),
    (r" slash (?=\w)", "/"), (r"\btilde\b ?", "~"), (r"\bpipe\b", "|"))]


def symbols(said):
    """ls dash la -> ls -la"""
    for pattern, by in SPOKEN:
        said = pattern.sub(by, said)
    return said


def literal(said):
    """A command that only looks, said word for word. It needs no model."""
    name, _, rest = said.partition(" ")
    cmd = f"{name.lower()} {rest}".strip()
    plain = name.lower() == "git" or all(w.startswith("-") or w in ("aux", "addr", "ps", "images") for w in rest.split())
    return cmd if plain and name.lower() in {*LOOKS, "git"} and not risk(cmd) else None


def risk(cmd):
    """"" runs at once, "ask" takes a yes, "hand" takes the Y key."""
    if any(cmd == fact for _, fact in FACTS):
        return ""
    if GRAVE.search(cmd):
        return "hand"
    cmd, *filters = re.split(r"\s*\|\s*", cmd)
    if not all(FILTER.fullmatch(f) for f in filters) or re.search(r"[;&|<>`$(){}\\\n!]", cmd):
        return "ask"
    if cmd.startswith("git "):
        return "" if GIT.fullmatch(cmd[4:]) else "ask"
    try:
        name, *args = shlex.split(cmd)
    except ValueError:
        return "ask"
    return "" if name in LOOKS and all(re.fullmatch(LOOKS[name], a) for a in args) else "ask"


def folders(request):
    """The folders you mentioned: those in home, and the projects inside the usual places for code."""
    said = request.lower()
    bare = re.sub(r"[\W_]+", "", said)

    def inside(p):
        try:
            return sorted(d for d in p.iterdir() if d.is_dir() and not d.name.startswith("."))
        except OSError:
            return []
    top = inside(HOME)
    deep = [d for p in top if p.name.lower() in ("projects", "code", "src", "dev", "repos", "work", "git") for d in inside(p)]
    return ["~/" + d.relative_to(HOME).as_posix() for d in [*top, *deep]
            if re.sub(r"[\W_]+", "", d.name.lower()) in bare or any(len(w) > 3 and w in said.split() for w in re.split(r"[\W_]+", d.name.lower()))][:12]


def write(request, chat, here=HOME):
    """The command for a request, checked: it has to be valid bash and its program has to exist."""
    for pattern, cmd in FACTS:
        if pattern.fullmatch(request.lower()):
            return cmd
    request = symbols(request)
    if literal(request):
        return check(literal(request))
    install, update = next((v for k, v in MANAGERS.items() if shutil.which(k)), ("sudo pacman -S", "sudo pacman -Syu"))
    messages = [{"role": "system", "content": SYSTEM.format(here=short(here), packages=f"install with {install}, update the system with {update}", folders=", ".join(folders(request)) or "~/Downloads, ~/Documents")}]
    for said, cmd in EXAMPLES:
        messages += [{"role": "user", "content": said}, {"role": "assistant", "content": cmd.replace("{install}", install)}]
    reply, _ = chat([*messages, {"role": "user", "content": request}], max_tokens=120, extra={"grammar": r"root ::= [^\n`]{1,300}"})
    cmd = "".join(ch for ch in reply.strip() if ch.isprintable())
    return check(spelled(cmd, here))


def spelled(cmd, here):
    """Speech has no capitals: "Demo" becomes demo when that is the name that exists. Nothing but capitals ever changes."""
    def fix(m):
        word = m[0]
        path = Path(here, os.path.expanduser(word))
        try:
            if word.startswith("-") or path.exists():
                return word
            same = [p.name for p in path.parent.iterdir() if p.name.lower() == path.name.lower()]
        except (OSError, RuntimeError):
            return word
        return word[:len(word) - len(path.name)] + same[0] if len(same) == 1 and word.endswith(path.name) else word
    return re.sub(r"(?<= )[\w.~/-]+(?= |$)", fix, cmd)


def check(cmd):
    first = next((w for w in cmd.split() if not re.fullmatch(r"\w+=\S*|sudo", w)), "")
    if not first or not (first in BUILTINS or shutil.which(os.path.expanduser(first)) or "/" in first):
        raise ActionError(f"I got \u201c{cmd[:80]}\u201d, and there is no program called {first or 'that'}")
    p = subprocess.run(["bash", "-n", "-c", cmd], capture_output=True, text=True, timeout=5)
    if p.returncode:
        raise ActionError(f"I got \u201c{cmd[:80]}\u201d, which is not a valid command")
    return cmd


def short(folder):
    return "~" + str(folder)[len(str(HOME)):] if Path(folder).is_relative_to(HOME) else str(folder)


def tidy(text, top=False):
    """Plain text for the card: no colours, no control characters, and only the last lines (top: the first)."""
    text = re.sub(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|.)", "", text)
    text = "".join(ch for ch in text.expandtabs(4) if ch == "\n" or ch.isprintable())
    lines = [line.rstrip()[:WIDE] for line in text.split("\n") if line.strip()]
    more = len(lines) - LINES
    if more <= 0:
        return "\n".join(lines)
    return "\n".join([*lines[:LINES], f"({more} more lines)"] if top else [f"({more} lines before this)", *lines[-LINES:]])


def run(cmd, folder, stop, top=False):
    """(exit code, output). Ends the command, and everything it started, after 20 seconds or when you say stop."""
    env = {**os.environ, "PAGER": "cat", "GIT_PAGER": "cat", "SYSTEMD_PAGER": "cat", "GIT_TERMINAL_PROMPT": "0", "TERM": "dumb", "NO_COLOR": "1"}
    p = subprocess.Popen(["bash", "-c", cmd], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, start_new_session=True)
    out, end, why = b"", time.monotonic() + MAX_S, ""
    try:
        while True:
            if stop.is_set():
                why = "Stopped"
            elif time.monotonic() > end:
                why = f"Stopped after {MAX_S} seconds. Say \u201crun it in a terminal\u201d for something that takes longer"
            elif len(out) > MAX_BYTES:
                why = "Stopped, it printed too much"
            if why:
                break
            if select.select([p.stdout], [], [], 0.1)[0]:
                piece = os.read(p.stdout.fileno(), 8192)
                if not piece:
                    break
                out += piece
            elif p.poll() is not None:
                break                                # it left something running in the background, that may stay
        if not why:
            p.wait(5)
    except subprocess.TimeoutExpired:
        why = "Stopped"
    finally:
        if why:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
        p.stdout.close()
    text = tidy(out.decode("utf-8", "replace"), top)
    return (1 if why else p.returncode), "\n".join(filter(None, (text, why)))


def terminal(cmd, folder):
    """In a window of its own, which stays open."""
    tools = {"xdg-terminal-exec": [], "foot": [], "kitty": [], "ghostty": ["-e"], "alacritty": ["-e"], "konsole": ["-e"], "xterm": ["-e"]}
    tool = next((t for t in tools if shutil.which(t)), None)
    if not tool:
        raise ActionError("no terminal found")
    spawn(tool, *tools[tool], "bash", "-c", f"cd {shlex.quote(str(folder))} && printf '$ %s\\n' {shlex.quote(cmd)}; {cmd}\nexec \"${{SHELL:-bash}}\"")
