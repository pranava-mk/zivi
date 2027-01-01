"""A window to click, drag and type in. Everything that reaches it is written to $OUT/events."""
import os

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

OUT = os.environ["OUT"]


def log(*a):
    with open(f"{OUT}/events", "a") as f:
        f.write(" ".join(map(str, a)) + "\n")


def held(state):
    return "".join(n for n, m in (("ctrl+", Gdk.ModifierType.CONTROL_MASK), ("shift+", Gdk.ModifierType.SHIFT_MASK)) if state & m)


def build(app):
    w = Gtk.ApplicationWindow(application=app, title="Hands")
    css = Gtk.CssProvider()
    css.load_from_string("* { font-size: 22px; }")
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 800)
    box = Gtk.Box(orientation=1, spacing=40, margin_top=40, margin_start=40, margin_end=40)
    w.set_child(box)
    row = Gtk.Box(spacing=120)
    box.append(row)
    for name in ("Report", "Archive", "Delete", "Holiday"):
        label = Gtk.Label(label=name)
        label.set_size_request(180, 70)
        g = Gtk.GestureClick(button=0)
        g.connect("pressed", lambda g, n, x, y, name=name: log(f"{held(g.get_current_event_state())}button{g.get_current_button()}x{n}", name))
        label.add_controller(g)
        m = Gtk.EventControllerMotion()
        m.connect("enter", lambda *a, name=name: log("over", name))
        label.add_controller(m)
        row.append(label)
        if name == "Report":
            d = Gtk.DragSource()
            d.connect("prepare", lambda *a: Gdk.ContentProvider.new_for_value("report"))
            label.add_controller(d)
        if name == "Archive":
            t = Gtk.DropTarget.new(str, Gdk.DragAction.COPY)
            t.connect("drop", lambda t, v, x, y: log("dropped", v) or True)
            label.add_controller(t)
    entry = Gtk.Entry(placeholder_text="Message box")
    entry.connect("changed", lambda e: log("text", e.get_text()))
    entry.connect("activate", lambda e: log("sent", e.get_text()))
    box.append(entry)
    scroll = Gtk.ScrolledWindow(vexpand=True)
    scroll.set_child(Gtk.Label(label="\n".join(f"line {i}" for i in range(300))))
    scroll.get_vadjustment().connect("value-changed", lambda a: log("scrolled", int(a.get_value())))
    box.append(scroll)
    k = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    k.connect("key-pressed", lambda c, v, code, s: log("key", held(s) + Gdk.keyval_name(v)))
    w.add_controller(k)
    w.maximize()
    w.present()


a = Gtk.Application(application_id="zivi.hands")
a.connect("activate", build)
a.run()
