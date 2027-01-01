"""Start, stop and query the model engines: llama-server, sandboxed, on a private unix socket."""
import hashlib
import http.client
import json
import os
import socket
import subprocess
import threading
import time

from . import config as c, log


class _UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def sandbox(run_dir, model, state, extra=()):
    """No network at all, no view of the home directory, read-only system, no new privileges."""
    root = c.ENGINE
    return [f"--property={p}" for p in (
        "PrivateNetwork=yes", "RestrictAddressFamilies=AF_UNIX",
        "ProtectSystem=strict", "ProtectHome=tmpfs", "PrivateTmp=yes", "PrivateDevices=yes",
        "BindReadOnlyPaths=" + " ".join(map(str, (root, model, *extra))), f"BindPaths={run_dir} {state}",
        "NoNewPrivileges=yes", "CapabilityBoundingSet=", "RestrictNamespaces=yes", "RestrictSUIDSGID=yes",
        "LockPersonality=yes", "MemoryDenyWriteExecute=yes", "ProtectKernelTunables=yes", "ProtectKernelModules=yes",
        "ProtectControlGroups=yes", "ProtectClock=yes", "ProtectProc=invisible", "SystemCallArchitectures=native",
        "SystemCallFilter=@system-service", "SystemCallFilter=~@privileged @resources", "SystemCallErrorNumber=EPERM",
        "UMask=0077", "LimitCORE=0", "TasksMax=128", "InaccessiblePaths=-/run/dbus")]


class Engine:
    def __init__(self, name, model, mem, args=(), env=None, run_dir=None, extra=()):
        self.extra = extra                   # more files the sandbox has to show it
        self.name, self.model, self.mem, self.args, self.env = name, model, mem, list(args), env or {}
        self.unit = f"zivi-engine-{name}"
        self.dir = (run_dir or c.RUN) / f"engine-{name}"
        self.sock = self.dir / "llama.sock"
        self.warming = threading.Lock()      # the service and a first request both ask for the engine

    def request(self, method, path, body=None, timeout=1800):
        conn = _UnixHTTP(str(self.sock), timeout)
        conn.request(method, path, json.dumps(body) if body is not None else None,
                     {"Content-Type": "application/json"})
        return conn.getresponse()

    def healthy(self):
        try:
            return self.request("GET", "/health", timeout=1).status == 200
        except (OSError, http.client.HTTPException):
            return False

    def command(self, sandboxed=True):
        """A memory cap, no swap (the model must not go to zram), and the sandbox."""
        cmd = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={self.unit}",
               f"--property=MemoryMax={self.mem() if callable(self.mem) else self.mem}", "--property=MemorySwapMax=0",
               "--property=TimeoutStopSec=5"]
        cmd += sandbox(self.dir, self.model, c.STATE, self.extra) if sandboxed else []
        cmd += [f"--setenv={k}={v}" for k, v in self.env.items()]
        return cmd + [str(c.SERVER), "-m", str(self.model), "--host", str(self.sock), "--offline", "--no-ui",
                      "--no-slots", "--cors-origins", "localhost", "-np", "1", "--cache-ram", "0", "--jinja",
                      "--slot-save-path", str(c.STATE), *self.args]

    def active(self):
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", self.unit]).returncode == 0

    def start(self, wait=180):
        """Returns the seconds it took, 0 when it was already up."""
        if self.healthy():
            return 0.0
        for path in (c.SERVER, self.model, *self.extra):
            if not path.exists():
                raise RuntimeError(f"missing {path}. Run: zivi setup")
        t0 = time.monotonic()
        if not self.active():
            for d in (c.STATE, self.dir):
                d.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.chmod(d, 0o700)
            self.sock.unlink(missing_ok=True)
            subprocess.run(self.command(), check=True)
        while time.monotonic() - t0 < wait:
            if self.healthy():
                log.write("engine", name=self.name, ready_s=time.monotonic() - t0, free_gb=free_gb())
                return time.monotonic() - t0
            if not self.active():
                break
            time.sleep(0.05)
        raise RuntimeError(f"the {self.name} engine did not start. See: journalctl --user -u {self.unit}")

    def stop(self):
        log.write("engine", name=self.name, stopped=True)
        subprocess.run(["systemctl", "--user", "stop", self.unit], stderr=subprocess.DEVNULL)

    def slot(self, action, tag):
        """Save or restore the prompt cache, so a restarted engine does not read the instructions again."""
        key = hashlib.sha256(f"{tag}|{self.model.name}|{self.args}".encode()).hexdigest()[:12]
        r = self.request("POST", f"/slots/0?action={action}", {"filename": f"{self.name}-{key}.kv"}, 30)
        r.read()
        return r.status == 200

    def warm(self, prompt):
        """Up, with the instructions already in the prompt cache."""
        with self.warming:
            if self.healthy():
                return
            self.start()
            if not self.slot("restore", str(prompt)):
                self.chat([*prompt, {"role": "user", "content": "hi"}], max_tokens=1)
                self.slot("save", str(prompt))

    def aside(self, messages, tag, **kw):
        """A chat with other instructions. Afterwards the usual ones are back in the cache, so the next request stays fast."""
        with self.warming:
            try:
                return self.chat(messages, **kw)
            finally:
                try:
                    self.slot("restore", str(tag))
                except (OSError, http.client.HTTPException):
                    pass

    def chat(self, messages, max_tokens=200, on_text=None, extra=None):
        """Stream one reply. Returns (text, stats); on_text gets each piece as it arrives."""
        body = {"messages": messages, "stream": True, "temperature": 0, "max_tokens": max_tokens,
                "cache_prompt": True, **(extra or {})}
        t0, first, out, timings, probs = time.monotonic(), None, [], {}, []
        r = self.request("POST", "/v1/chat/completions", body)
        if r.status != 200:
            raise RuntimeError(f"engine: {r.read(300).decode('utf-8', 'replace')}")
        for raw in r:
            if not raw.startswith(b"data: ") or raw.strip() == b"data: [DONE]":
                continue
            d = json.loads(raw[6:])
            timings = d.get("timings") or timings
            for ch in d.get("choices", []):
                probs += [t["logprob"] for t in (ch.get("logprobs") or {}).get("content") or []]
                piece = ch.get("delta", {}).get("content")
                if piece:
                    first = first or time.monotonic() - t0
                    out.append(piece)
                    if on_text:
                        on_text(piece)
        return "".join(out), {"first_s": first, "total_s": time.monotonic() - t0, "logprobs": probs, **timings}


def free_gb():
    with open("/proc/meminfo") as f:
        return next(int(line.split()[1]) for line in f if line.startswith("MemAvailable")) / 2**20


def big_memory():
    """The cap for the 30B: less when the desktop is using the memory, so nothing else gets pushed out."""
    return f"{max(5.0, min(c.MEM_GB, free_gb() - 1.5)):.1f}G"


# MOE_*: the expert cache (engine/stream). Guessing ahead is only worth it for prompts of 64 tokens or more.
BIG = Engine("big", c.MODEL, big_memory,
             ["-c", str(c.CTX), "-t", str(c.THREADS), "-tb", "8", "-lzm", "on"],
             {"MOE_CACHE_SLOTS": "auto", "MOE_IO_THREADS": str(c.IO_THREADS), "MOE_PREDICT_MIN_BATCH": "64"})
SMALL = Engine("small", c.SMALL, "4G", ["-c", "2048", "-t", str(c.THREADS), "-tb", str(c.THREADS)])
EYES = Engine("eyes", c.EYES, "4G", ["-c", "2048", "-t", str(c.THREADS), "-tb", "8", "--mmproj", str(c.VISION)],
              extra=(c.VISION,))
