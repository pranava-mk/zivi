"""A window with buttons, a text field and a long list. Everything that happens to it is written to /tmp/events."""
import json, gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
log = lambda *a: open("/tmp/events", "a").write(" ".join(map(str, a)) + "\n")


def build(app):
    w = Gtk.ApplicationWindow(application=app, title="Click test"); box = Gtk.Box(orientation=1, spacing=30); w.set_child(box)
    row = Gtk.Box(spacing=60); box.append(row); named = {}
    for n in ("Save", "Cancel", "Settings"):
        b = Gtk.Button(label=n); b.set_size_request(160, 60); b.connect("clicked", lambda _b, n=n: log("clicked", n)); row.append(b); named[n] = b
        g = Gtk.GestureClick(button=3); g.connect("pressed", lambda *_a, n=n: log("right", n)); b.add_controller(g)
    e = Gtk.Entry(); e.connect("changed", lambda e: log("text", e.get_text())); box.append(e); named["entry"] = e
    s = Gtk.ScrolledWindow(vexpand=True); l = Gtk.Label(label="\n".join(f"line {i}" for i in range(400))); s.set_child(l); box.append(s); named["list"] = s
    s.get_vadjustment().connect("value-changed", lambda a: log("scrolled", int(a.get_value())))

    def report():
        out = {}
        for n, x in named.items():
            ok, r = x.compute_bounds(w)
            out[n] = [r.get_x() + r.get_width() / 2, r.get_y() + r.get_height() / 2]
        json.dump(out, open("/tmp/where", "w")); return False
    w.fullscreen(); w.present(); GLib.timeout_add(1500, report)


a = Gtk.Application(application_id="zivi.clicktest"); a.connect("activate", build); a.run()
