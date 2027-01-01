"""zivi command line."""
import hashlib
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile

from . import config as c, engine, log
from .desktop import desk

USAGE = """zivi setup        build the engine, download the model (24 GB) and prepare it
zivi up | down    start or stop the background service and the engine
zivi talk         start listening, and again to stop (bind this to a key)
zivi voice        learn your voice again
zivi ask TEXT     type a request instead
zivi run TEXT     one request in the terminal, with timings, no overlay
zivi log          what it heard, decided and did (zivi log follow: live)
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


def confirm(what, hand=False):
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


def ears():
    """Hands-free listening: 80 MB."""
    wheel = c.EARS_WHEELS.get(f"{sys.version_info[0]}.{sys.version_info[1]}")
    if not wheel:
        print("  hands-free listening needs Python 3.12 to 3.14, so zivi talk stays press to speak, press to send")
        return
    for url, sha in (c.VAD_MODEL, c.VOICE_MODEL):
        fetch(url, sha)
    if not (c.NAME / "tokens.txt").exists():
        fetch(*c.NAME_MODEL)
        tar = c.MODELS / c.NAME_MODEL[0].rsplit("/", 1)[1]
        part = c.NAME.with_suffix(".part")
        shutil.rmtree(part, ignore_errors=True)
        with tarfile.open(tar) as t:
            t.extractall(part, filter="data")
        next(part.iterdir()).rename(c.NAME)
        part.rmdir()
        tar.unlink()
    if (c.EARS / "sherpa_onnx").is_dir():
        return
    part = c.EARS.with_suffix(".part")
    shutil.rmtree(part, ignore_errors=True)
    for url, sha in (wheel, c.EARS_CORE):
        fetch(url, sha)
        whl = c.MODELS / url.rsplit("/", 1)[1]
        with zipfile.ZipFile(whl) as z:
            z.extractall(part)
        whl.unlink()
    part.rename(c.EARS)


def setup():
    root = c.Path(__file__).resolve().parent.parent
    if not c.SERVER.exists():
        subprocess.run([root / "engine/build.sh"], check=True)
    c.MODELS.mkdir(parents=True, exist_ok=True)
    subprocess.run(["chattr", "+C", c.MODELS], stderr=subprocess.DEVNULL)   # btrfs: faster direct reads
    for url, sha in (c.SMALL_MODEL, c.EYES_MODEL, c.EYES_VISION, c.BIG_MODEL):
        fetch(url, sha)
    ears()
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
    elif cmd in ("talk", "voice"):
        send(cmd)
    elif cmd == "ears":
        ears()
    elif cmd == "ask" and rest:
        send(f"ask {rest}")
    elif cmd == "run" and rest:
        from .agent import Agent
        r = Agent(confirm=confirm).handle(rest)
        print(f"[{r['route']}, first action {r['first_action_s'] or 0:.2f}s]")
    elif cmd == "log":
        days = log.files()
        if not days:
            print(f"nothing yet in {c.LOGS}")
        elif rest == "follow":
            try:
                subprocess.run(["tail", "-n", "20", "-F", days[-1]])
            except KeyboardInterrupt:
                pass
        else:
            print(f"{days[-1]}\n" + "".join(days[-1].read_text(errors="replace").splitlines(True)[-60:]), end="")
    elif cmd == "status":
        for e in (engine.SMALL, engine.BIG, engine.EYES):
            print(f"{e.name}:", "ready" if e.healthy() else "off")
    else:
        print(USAGE)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
