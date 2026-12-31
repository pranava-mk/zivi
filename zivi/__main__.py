"""zivi command line."""
import hashlib
import socket
import subprocess
import sys
import time

from . import config as c, engine
from .desktop import desk

USAGE = """zivi setup        build the engine, download the model (24 GB) and prepare it
zivi up | down    start or stop the background service and the engine
zivi talk         press once to speak, again to send (bind this to a key)
zivi ask TEXT     type a request instead
zivi run TEXT     one request in the terminal, with timings, no overlay
zivi status       what is running"""


def up():
    subprocess.run(["systemctl", "--user", "reset-failed", "zivi"], stderr=subprocess.DEVNULL)
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit=zivi",
                    c.Path(__file__).resolve().parent.parent / "bin/zivi", "daemon"], check=True)


def send(msg):
    """Pass a request to the service, starting it on first use."""
    for attempt in range(60):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(str(c.RUN / "zivi.sock"))
                s.sendall(msg.encode())
                return
        except OSError:
            if attempt == 0:
                up()
            time.sleep(0.1)
    raise SystemExit("zivi did not start. See: journalctl --user -u zivi")


def confirm(what):
    return input(f"{what}  [y/N] ").strip().lower() == "y"


def fetch(url, sha):
    path = c.MODELS / url.rsplit("/", 1)[1]
    if path.exists():
        return
    part = path.with_suffix(".part")
    subprocess.run(["curl", "-fL", "--proto", "=https", "-C", "-", "-o", part, url], check=True)
    with open(part, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            part.unlink()
            raise SystemExit(f"zivi: {path.name} does not match its checksum, deleted it")
    part.rename(path)


def setup():
    root = c.Path(__file__).resolve().parent.parent
    if not c.SERVER.exists():
        subprocess.run([root / "engine/build.sh"], check=True)
    c.MODELS.mkdir(parents=True, exist_ok=True)
    subprocess.run(["chattr", "+C", c.MODELS], stderr=subprocess.DEVNULL)   # btrfs: faster direct reads
    for url, sha in (c.SMALL_MODEL, c.EYES_MODEL, c.EYES_VISION, c.BIG_MODEL):
        fetch(url, sha)
    print("ready")
    for what, tools in desk.missing().items():
        print(f"  {what} will not work yet, it needs {tools}")


def main(argv):
    cmd, rest = (argv[0], " ".join(argv[1:])) if argv else ("", "")
    if cmd == "setup":
        setup()
    elif cmd == "up":
        up()
    elif cmd == "daemon":
        from . import overlay
        overlay.main()
    elif cmd == "down":
        subprocess.run(["systemctl", "--user", "stop", "zivi"], stderr=subprocess.DEVNULL)
        engine.SMALL.stop()
        engine.BIG.stop()
        engine.EYES.stop()
    elif cmd in ("talk", "ask") and (cmd == "talk" or rest):
        send("talk" if cmd == "talk" else f"ask {rest}")
    elif cmd == "run" and rest:
        from .agent import Agent
        r = Agent(confirm=confirm).handle(rest)
        print(f"[{r['route']}, first action {r['first_action_s'] or 0:.2f}s]")
    elif cmd == "status":
        for e in (engine.SMALL, engine.BIG, engine.EYES):
            print(f"{e.name}:", "ready" if e.healthy() else "off")
    else:
        print(USAGE)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
