"""Turn one request into desktop actions. Each command runs the moment its line is complete."""
import time

from . import actions, engine, fast

# Constant text first: the engine keeps it cached, so a request only pays for its own words.
SYSTEM = """You control a Linux desktop. Reply only with commands, one per line, no other text.
open APP - start an app (browser, terminal, files, spotify, ...)
web QUERY_OR_URL - search the web or open a site
focus APP - go to an open window
workspace N - go to workspace N
move N - send the current window to workspace N
close APP - close a window
volume up|down|mute|unmute|0-100
brightness up|down|1-100
media play|pause|next|previous
screenshot
remind MINUTES MESSAGE
type TEXT - type into the focused window
key COMBO - such as ctrl+s or enter
find NAME - find files by name
read PATH - read a text file
windows - list open windows
say TEXT - answer the user in one short sentence

Do exactly what is asked, in order, and nothing more. For a question or chat, use only say.
You cannot delete files, send messages, buy things or run shell commands: use say to tell the user so.
find, read and windows return a result to you; stop after one and wait for it.

User: open the browser and turn the volume to 30
open browser
volume 30
User: remind me in 20 minutes to stretch, then pause the music
remind 20 stretch
media pause
User: what is the capital of Japan
say Tokyo.
User: delete my old screenshots
say I cannot delete files."""
GRAMMAR = r'''root ::= line ("\n" line){0,7}
line ::= "screenshot" | "windows" | "close" | verb " " arg
verb ::= "open" | "web" | "focus" | "workspace" | "move" | "close" | "volume" | "brightness" | "media" | "remind" | "type" | "key" | "find" | "read" | "say"
arg ::= [^\n]{1,400}'''
MAX_TURNS = 4


class Agent:
    def __init__(self, show=print, confirm=lambda what: False, do=actions.perform, chat=engine.chat):
        self.show, self.confirm, self.do, self.chat = show, confirm, do, chat
        self.t0 = self.first_action = None

    def act(self, verb, arg, quiet=False):
        """Run one command; returns (ok, result text)."""
        if self.first_action is None:
            self.first_action = time.monotonic() - self.t0
        if verb == "say":
            self.show(arg)
            return True, ""
        try:
            result = self.do(verb, arg, self.confirm)
        except actions.Declined:
            self.show("Stopped")
            raise
        except Exception as e:                      # reported to the user and to the model
            if quiet:
                self.first_action = None
            else:
                self.show(f"{verb} {arg}: {e}")
            return False, f"error: {e}"
        if verb not in actions.LOOKUPS:
            self.show(result)
        return True, result

    def handle(self, text):
        try:
            return self._handle(text)
        except actions.Declined:
            return {"route": "stopped", "first_action_s": self.first_action}

    def _handle(self, text):
        self.t0, self.first_action = time.monotonic(), None
        quick = fast.match(text)
        if quick:
            ok, _ = self.act(*quick, quiet=True)          # "open youtube" is no app: the model gets it
            if ok:
                return {"route": "instant", "first_action_s": self.first_action}
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]
        stats = []
        for _ in range(MAX_TURNS):
            reply, results, s = self.turn(messages)
            stats.append(s)
            if not results:
                break
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": "Result:\n" + "\n".join(results)}]
        return {"route": "model", "first_action_s": self.first_action, "turns": stats}

    def turn(self, messages):
        buf, feedback, stopped = "", [], False

        def line(raw):
            nonlocal stopped
            cmd = actions.parse(raw)
            if stopped or not cmd:
                return
            ok, result = self.act(*cmd)
            if not ok or cmd[0] in actions.LOOKUPS:
                feedback.append(f"{raw.strip()} -> {result}")
                stopped = True                      # later lines were guessed without this result

        def piece(p):
            nonlocal buf
            buf += p
            while "\n" in buf:
                done, buf = buf.split("\n", 1)
                line(done)

        reply, stats = self.chat(messages, on_text=piece, extra={"grammar": GRAMMAR})
        line(buf)
        return reply, feedback, stats
