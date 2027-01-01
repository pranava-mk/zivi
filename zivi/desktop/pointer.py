"""A mouse for Wayland desktops that offer zwlr_virtual_pointer_v1 (Hyprland, Sway and other wlroots relatives).

Speaks the Wayland wire format directly, so it needs no library, no root and no access to /dev/uinput.
"""
import os
import socket
import struct
import time

from .base import ActionError

BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
SETTLE = 0.15        # with no other mouse attached, apps lose clicks until they have noticed this one
REGISTRY, FIRST_SYNC, MANAGER, POINTER, LAST_SYNC = 2, 3, 4, 5, 6


def _string(s):
    raw = s.encode() + b"\0"
    return struct.pack("=I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


class Pointer:
    def __init__(self):
        name = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        path = name if name.startswith("/") else os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), name)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(3)
        self.buf = b""
        try:
            self.sock.connect(path)
            self.send(1, 1, struct.pack("=I", REGISTRY))             # wl_display.get_registry
            found = self.sync(FIRST_SYNC)
            if "zwlr_virtual_pointer_manager_v1" not in found:
                raise ActionError("this desktop does not let zivi use the mouse")
            number, _version = found["zwlr_virtual_pointer_manager_v1"]
            self.send(REGISTRY, 0, struct.pack("=I", number) + _string("zwlr_virtual_pointer_manager_v1")
                      + struct.pack("=II", 1, MANAGER))              # wl_registry.bind
            self.send(MANAGER, 0, struct.pack("=II", 0, POINTER))    # create_virtual_pointer, any seat
            time.sleep(SETTLE)
        except OSError as e:
            self.sock.close()
            raise ActionError(f"no Wayland desktop to use the mouse on ({e})") from None
        except ActionError:
            self.sock.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        try:
            if not exc[0]:
                self.sync(LAST_SYNC)         # everything has been handled before the pointer goes away
        finally:
            self.sock.close()

    def send(self, obj, opcode, payload=b""):
        self.sock.sendall(struct.pack("=II", obj, (len(payload) + 8) << 16 | opcode) + payload)

    def sync(self, callback):
        """Wait for the compositor to catch up; returns the globals announced meanwhile."""
        self.send(1, 0, struct.pack("=I", callback))
        found = {}
        while True:
            while len(self.buf) < 8 or len(self.buf) < struct.unpack_from("=I", self.buf, 4)[0] >> 16:
                data = self.sock.recv(65536)
                if not data:
                    raise ActionError("the desktop closed the mouse connection")
                self.buf += data
            obj, word = struct.unpack_from("=II", self.buf)
            body, self.buf = self.buf[8:word >> 16], self.buf[word >> 16:]
            if obj == 1 and word & 0xffff == 0:
                raise ActionError("the desktop refused the mouse request")
            if obj == REGISTRY and word & 0xffff == 0:
                number, size = struct.unpack_from("=II", body)
                found[body[8:8 + size - 1].decode()] = number, struct.unpack_from("=I", body, len(body) - 4)[0]
            if obj == callback:
                return found

    @staticmethod
    def now():
        return int(time.monotonic() * 1000) & 0xffffffff

    def frame(self):
        self.send(POINTER, 4)

    def move(self, x, y, width, height):
        """x, y inside the whole layout, which is width by height."""
        self.send(POINTER, 1, struct.pack("=IIIII", self.now(), int(x), int(y), int(width), int(height)))
        self.frame()

    def nudge(self, dx, dy):
        """From where the mouse is now, in layout units."""
        self.send(POINTER, 0, struct.pack("=Iii", self.now(), int(dx * 256), int(dy * 256)))
        self.frame()

    def button(self, name, down):
        self.send(POINTER, 2, struct.pack("=III", self.now(), BUTTONS[name], int(down)))
        self.frame()

    def click(self, name="left", times=1):
        for i in range(times):
            if i:
                time.sleep(0.06)
            self.button(name, True)
            time.sleep(0.03)
            self.button(name, False)

    def scroll(self, notches):
        """Positive is down. One notch is one step of a mouse wheel."""
        step = 1 if notches > 0 else -1
        for _ in range(abs(notches)):
            self.send(POINTER, 5, struct.pack("=I", 0))                                        # axis_source: wheel
            self.send(POINTER, 7, struct.pack("=IIii", self.now(), 0, step * 15 * 256, step))  # axis_discrete
            self.frame()
            time.sleep(0.02)
