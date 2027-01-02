"""CBB MuzzleSmith - line a 3D object up with a plate by clicking it in the viewer, then track it between your poses."""
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time

import nuke

import cbb_colour as colour
import cbb_object_camera as camera
import cbb_object_elements as elements
import cbb_object_flash as flash
import cbb_object_grade as grade
import cbb_object_saved as saved
import cbb_object_shell as shell
import cbb_object_spots as spots
import cbb_object_streams as streams
import cbb_object_match as match
import cbb_object_input as plugged
import cbb_object_pose as pose
import cbb_object_view as view
import cbb_shot as shot

VERSION = "0.58"
FIRST = "Rifle, M4 type"          # what a new node starts on
HERE = os.path.dirname(os.path.abspath(__file__))
OBJECTS = os.path.join(HERE, "objects")
SETTINGS = "object geo_file facing size stretch focal haperture cam_link cam_live cam_data cam_rev cam_size cam_auto matte_is plate_is show fill line colour translate rotate clicks pins posed fire f_single f_burst burst_rounds burst_gap f_auto auto_gap fl_size fl_bright other_end stage flash_dir fl_status shot fl_on fl_pick fl_x fl_y fl_turn fl_flip fl_scale spots li_on li_kind li_gain li_spread li_reach li_rim".split() + shell.KEEP + elements.KEEP + saved.KEEP
PINS = ["pin%d" % i for i in range(1, 13)]
_sliding = set()
_busy = set()                   # nodes we are changing ourselves, so our own changes don't count as yours
_files, _past, _front, _jobs, _nudge, _notes, _faced = {}, {}, [], {}, {}, {}, {}
TURNS = "roll", "tip", "swing"


def library():
    out = {}
    for f in sorted(os.listdir(OBJECTS)):
        if f.endswith(".json"):
            with open(os.path.join(OBJECTS, f)) as o: d = json.load(o)
            out[d["title"]] = d
    return out


def create():
    nuke.nodePaste(os.path.join(HERE, "nodes", "CBB_MuzzleSmith.nk").replace("\\", "/"))
    n = nuke.selectedNode()
    with _Quiet(n), _NoUndo(): n["object"].setValue(FIRST)
    choose(n)
    with _Quiet(n), _NoUndo():
        for k in elements.KINDS: elements.fill(n, k)
    return n


def moved(n):
    """The object's file isn't where the script says, such as after the tool changed its name or on another computer: use the one that came with this copy."""
    path = n["geo_file"].value(); mine = os.path.join(OBJECTS, os.path.basename(path)).replace("\\", "/")
    if path and path != mine and not os.path.exists(path) and os.path.exists(mine):
        with _Quiet(n), _NoUndo(): n["geo_file"].setValue(mine)


def mesh(n):
    """The object's points and triangles, at size 1."""
    moved(n)
    path = n["geo_file"].value()
    if path and not os.path.exists(path) and plugged.has(n, 2):            # made on another computer, or cleared away: make it again
        with _Quiet(n), _NoUndo(): n["geo_file"].setValue(plugged.model(n.input(2), int(nuke.frame()))[0]); path = n["geo_file"].value()
    try: key = (path, os.path.getmtime(path))
    except OSError: raise RuntimeError("Can't find that object file:\n%s" % (path or "(none chosen)"))
    if key not in _files:
        V, T = [], []
        with open(path, errors="replace") as o:
            for l in o:
                w = l.split()
                if l.startswith("v "): V.append([float(a) for a in w[1:4]])
                elif l.startswith("f "):
                    q = [int(a.split("/")[0]) for a in w[1:]]; q = [a - 1 if a > 0 else len(V) + a for a in q]; T += [(q[0], q[i], q[i + 1]) for i in range(1, len(q) - 1)]
        if not V or not T: raise RuntimeError("There is no shape in that file. It needs to be an OBJ.")
        _files[key] = V, T
    return _files[key]


def scale(n): return [n["size"].value() * n["stretch"].value(i) for i in range(3)]
def grow(p, s): return [a * b for a, b in zip(p, s)]
def lens(n, f): return n["focal"].getValueAt(f) / n["haperture"].getValueAt(f) * n.width(), n.width(), n.height(), n.pixelAspect()
def angles(n, f): return [n["rotate"].getValueAt(f, i) for i in range(3)]
def get(n, f): return pose.from_angles(*angles(n, f)), [n["translate"].getValueAt(f, i) for i in range(3)]


def put(n, f, P, posed=True):
    """Key the pose on this frame. posed: you made it, rather than the tracker."""
    for k, v in (("translate", P[1]), ("rotate", pose.to_angles(P[0], angles(n, f)))):
        for i in range(3):
            if not n[k].isAnimated(i): n[k].setAnimated(i)
            n[k].setValueAt(v[i], f, i)
    if posed and f not in keys(n): write(n, "posed", sorted(keys(n) + [f]))


def read(n, k, empty): return json.loads((n[k].value() or empty).replace("(", "[").replace(")", "]"))
def write(n, k, v): n[k].setValue(json.dumps(v).replace("[", "(").replace("]", ")"))       # Nuke would run square brackets as code
def keys(n): return read(n, "posed", "()")
def tracked(n): return sorted({int(k.x) for c in n["translate"].animations() for k in c.keys()} - set(keys(n)))


def pins(n, f):
    """This frame's pins: [place on the object at size 1, place in the picture]."""
    return read(n, "pins", "{}").get(str(int(f)), [])


def pin(n, f, h):
    d = read(n, "pins", "{}"); d.pop(str(int(f)), None)
    if h: d[str(int(f))] = h
    write(n, "pins", d)


def show(n, f=None):
    """Put the pin markers in place and say what is going on."""
    f = int(nuke.frame() if f is None else f); B = _nudge.get(n.fullName())
    if any(n[k].value() for k in TURNS) and (not B or B["f"] != f or B.get("now", 0) not in (0, angles(n, f) + list(get(n, f)[1]))) and n.fullName() not in _sliding:
        for k in TURNS: n[k].setValue(0)            # the pose changed some other way, so the sliders start from here
    h, ks, tr = pins(n, f), keys(n), tracked(n)
    for i, k in enumerate(PINS):
        on = i < len(h)
        if n[k].visible() != on: n[k].setVisible(on)
        if on and max(abs(n[k].value(j) - h[i][1][j]) for j in (0, 1)) > .01: n[k].setValue(h[i][1])
    text = "Posed on: %s\nTracked: %s\nPins on this frame: %s" % (", ".join(map(str, ks)) or "no frames yet", "%d to %d" % (tr[0], tr[-1]) if tr else "nothing yet", len(h) or "none")
    note = _notes.get(n.fullName()); text = _going(n) or (text + "\n" + note if note else text)
    if n["status"].value() != text: n["status"].setValue(text)
    n["shown"].setValue("%s %s" % (f, n.width())); m = n.knob("mark")
    if m and [(int(k.x), k.y) for k in (m.animation(0).keys() if m.isAnimated() else [])] != [(k, i + 1.) for i, k in enumerate(ks)]:      # one key for each pose, which Nuke marks on the viewer's timeline
        m.clearAnimated(); m.setValue(0)
        if ks:
            m.setAnimated(0); m.animation(0).clear()
            for i, k in enumerate(ks): m.setValueAt(i + 1, k)
            for k in m.animation(0).keys(): k.interpolation = nuke.CONSTANT


class _Quiet:
    def __init__(self, n): self.k = n.fullName()
    def __enter__(self): self.mine = self.k not in _busy; _busy.add(self.k); return self
    def __exit__(self, *a):
        if self.mine: _busy.discard(self.k)


class _NoUndo:                  # Nuke counts these, so every disable needs its own enable
    def __enter__(self): nuke.Undo.disable()
    def __exit__(self, *a): nuke.Undo.enable()


def snap(n): return [n["translate"].toScript(), n["rotate"].toScript(), n["pins"].value(), n["posed"].value(), n["facing"].value()]


def apply(n, s):
    for k, v in zip(("translate", "rotate"), s): n[k].clearAnimated(); n[k].fromScript(v)
    n["pins"].setValue(s[2]); n["posed"].setValue(s[3]); n["facing"].setValue(s[4]); _faced[n.fullName()] = s[4]; _safe(n)


class step:
    """Everything done inside is one step for Ctrl+Z and for the Step back button. We keep the poses ourselves, and only
    the number of the step goes on Nuke's undo list."""
    def __init__(self, n): self.n = n
    def __enter__(self): start_step(self.n)
    def __exit__(self, *a): end_step(self.n)


def start_step(n):
    _notes.pop(n.fullName(), None)
    with _Quiet(n), _NoUndo():
        past = _past.setdefault(n.fullName(), []); i = int(n["at"].value()); now = snap(n)
        if not (i < len(past) and past[i] == now): del past[i + 1:]; past.append(now); n["at"].setValue(len(past) - 1)


def end_step(n):
    with _Quiet(n):
        past = _past[n.fullName()]; now = snap(n)
        if now != past[-1]:
            past.append(now); nuke.Undo.begin("Pose the object")
            try: n["at"].setValue(len(past) - 1)
            finally: nuke.Undo.end()


def to_step(n, i):
    past = _past.get(n.fullName(), [])
    if 0 <= i < len(past):
        with _Quiet(n), _NoUndo(): n["at"].setValue(i); apply(n, past[i])


def changed(n, k):
    """The node's knobChanged."""
    name = k.name()
    if name == "showPanel":
        for q in TURNS + ("facing",): n[q].setFlag(nuke.NO_UNDO)
        _faced[n.fullName()] = n["facing"].value()
        if n.fullName() in _front: _front.remove(n.fullName())
        _front.append(n.fullName()); view.listen(); view.later(view.tabs); view.later(view.tabs, 400)
        if n.knob("sm_flag"):
            with _Quiet(n), _NoUndo():
                for q in elements.KINDS: elements.fill(n, q)
    if n.fullName() in _busy: return
    if name == "sc_live" or name in saved.LOOK and n.knob("sc_file") and n["sc_file"].value():
        with _Quiet(n), _NoUndo(): saved.look(n)
    if name in PINS:
        i = PINS.index(name)
        if i < len(pins(n, nuke.frame())): start_step(n); pin_to(n, i, list(k.value())); pin_done(n, i, True)
    elif name in TURNS:
        _sliding.add(n.fullName())
        try: nudge(n)
        except RuntimeError as e: n["status"].setValue(str(e))
        finally: _sliding.discard(n.fullName())
    elif name == "at": to_step(n, int(k.value()))
    elif name == "object": choose(n)
    elif name == "facing":
        try: face(n)
        except RuntimeError as e: n["status"].setValue(str(e))
    elif name == "fire":
        with _Quiet(n), _NoUndo(): flash.fields(n); flash.check(n)
    elif name in flash.FIELDS["Semi-automatic"] + flash.FIELDS["Burst"] + flash.FIELDS["Automatic"] + ("other_end", "sh_case", "fl_use", "sm_on", "sh_on", "li_on") + tuple(shell.MOTION) + tuple(elements.ASK["fl"] + elements.ASK["sm"]):
        with _Quiet(n), _NoUndo():
            if name in ("fl_lib", "sm_lib"): elements.fill(n, name[:2])
            flash.fields(n); shell.fits(n); flash.check(n)
    elif name == "fl_style":
        with _Quiet(n):                                 # kept in the undo step of the menu itself, so one undo brings the old style back
            try: elements.restyle(n)
            except RuntimeError as e: flash.say(n, str(e))
        with _Quiet(n), _NoUndo(): flash.fields(n); flash.check(n)
    elif name == "mark":                                # it only counts the poses, so put it back
        with _Quiet(n), _NoUndo(): _safe(n)
    elif name in ("fl_pass", "sm_pass", "fl_spark_on"):
        with _Quiet(n), _NoUndo(): elements.passes(n, name[:2])
    elif name == "cam_live": camera.switch(n)
    elif name == "sh_cut":
        with _Quiet(n), _NoUndo(): n["sh_hold"].setValue(n["sh_cut"].getValue() != 2)
    elif name in ("cam_size", "cam_auto", "sm_card"):
        with _Quiet(n), _NoUndo():
            if name == "cam_size": n["cam_auto"].setValue(False)
            shell.camera_note(n); flash.check(n)
    elif name in ("size", "stretch", "focal", "haperture"):
        refit(n)
        if name in ("focal", "haperture"):
            with _Quiet(n), _NoUndo(): camera.lens_note(n)
    elif name in ("inputChange", "showPanel"):
        moved(n); link(n)
        with _Quiet(n), _NoUndo(): _safe(n)
        if name == "inputChange":
            with _Quiet(n), _NoUndo(): flash.look(n)


def _safe(n):
    try: show(n)
    except RuntimeError as e: n["status"].setValue(str(e))


def rendering(on):
    """A render is starting or has ended. One that runs inside the Nuke window gets every blur sample too, not the proxy."""
    try:
        for name in (nuke.tcl("in root {set o {}; foreach q [nodes] {if {[exists $q.sh_full] && [exists $q.sh_proxy]} {lappend o [value $q.name]}}; set o}") or "").split():
            if on and nuke.tcl("value root.%s.sh_proxy" % name) == "true" or not on and nuke.tcl("value root.%s.sh_full" % name) == "true": nuke.tcl("knob root.%s.sh_full %s" % (name, "true" if on else "false"))
    except Exception as e: nuke.tprint("CBB MuzzleSmith: %s" % e)          # nothing in here may ever stop a render


def update(n):
    """The node's updateUI: when the frame moves, show that frame's pins."""
    if n.knob("sh_full") and n["sh_full"].value() and not nuke.executing(): n["sh_full"].setValue(False)          # a render that was stopped halfway
    view.listen(); view.tabs()
    if n.knob("bg_on") and n["bg_on"].value() and match.gone(n): match.feed(n)
    if n.fullName() not in _busy and n.knob("sm_flag") and n["stage"].value():
        with _Quiet(n), _NoUndo(): flash.look(n)
    if n.fullName() not in _busy:
        shell.shade_soon(n)
        if nuke.tcl("exists root.%s_Grade.yaw" % n.fullName()) == "1" and not view.dragging(): grade.sync(n)
    if n.fullName() not in _busy and n["shown"].value() != "%s %s" % (int(nuke.frame()), n.width()):
        with _Quiet(n), _NoUndo(): _safe(n)


# ---- pins, called by the viewer ----

def listening(v):
    """The CBB MuzzleSmith whose panel was opened last, if this viewer is showing its picture."""
    ups = lambda q: [w for w in (nuke.tcl("set o {}; for {set i 0} {$i<[value root.%s.inputs]} {incr i} {if {![catch {value root.%s.input$i.name} r]} {lappend o $r}}; set o" % (q, q)) or "").split() if w != "0"]
    if not nuke.tcl("exists root.%s" % v.name()) == "1": return
    one = int(v["input_number"].value()); top = nuke.tcl("if {[catch {value root.%s.input%d.name} r]} {set r {}} {set r}" % (v.name(), one)); see, seen = [top] if top and top != "0" else [], set()
    while see and len(seen) < 300:                       # by name, in TCL: Indie lets Python touch only ten nodes
        m = see.pop()
        if m not in seen: seen.add(m); see += ups(m)
    for name in reversed(_front):
        n = nuke.toNode(name) if name in seen else None
        if n is not None and n.shown() and n["clicks"].value() and not (n.knob("stage") and n["stage"].value()) and n["show"].value() != "Plate only": return n


def press(n, xy, near, remove=False):
    """The mouse went down here. Gives (pin number, where that pin is), or None if this isn't on a pin or the object."""
    f = int(nuke.frame()); h = pins(n, f)
    far = [(max(abs(a - b) for a, b in zip(q[1], xy)), i) for i, q in enumerate(h)]
    if far and min(far)[0] <= near:
        i = min(far)[1]
        if remove:
            with step(n), _Quiet(n), _NoUndo(): pin(n, f, h[:i] + h[i + 1:]); show(n, f)
        else: start_step(n)
        return i, h[i][1]
    if remove: return None
    if len(h) >= len(PINS): _say(n, "All %d pins are in use on this frame. Shift+click one to remove it." % len(PINS)); return None
    V, T = mesh(n); s = scale(n); at = pose.pick(get(n, f), [grow(p, s) for p in V], T, xy, lens(n, f))
    if at is None: _say(n, "That click missed the object. Pins go on the coloured shape, not on the plate."); return None
    start_step(n)
    with _Quiet(n), _NoUndo(): put(n, f, get(n, f)); pin(n, f, h + [[[a / b for a, b in zip(at, s)], list(xy)]]); show(n, f)
    return len(h), list(xy)


def _say(n, text):
    """Say something under the usual lines. It stays until the next thing you do, not just until the frame changes."""
    _notes[n.fullName()] = text
    with _Quiet(n), _NoUndo(): show(n)


def seat(n, f):
    """The pose changed without the pins: keep them on the same spots of the object, moved to where those are now."""
    P, s, L = get(n, f), scale(n), lens(n, f); pin(n, f, [[p, list(pose.see(P, grow(p, s), L))] for p, _ in pins(n, f)])


def nudge(n):
    """The roll, tip and swing sliders. They turn the object about its own axes, whichever way it faces, starting from the
    pose it had when you first touched one. The whole visit to the sliders is one step back."""
    f = int(nuke.frame()); name = n.fullName(); B = _nudge.get(name); fresh = not B or B["f"] != f or B["now"] != angles(n, f) + list(get(n, f)[1])
    with _Quiet(n), _NoUndo():
        if fresh: B = _nudge[name] = dict(f=f, P=get(n, f), step=None)
        V, s = mesh(n)[0], scale(n); box = [((min(q) + max(q)) / 2 * k, (max(q) - min(q)) * k) for q, k in zip(zip(*V), s)]; a = max(range(3), key=lambda i: box[i][1]); up = 2 if a == 1 else 1; side = 3 - a - up
        mid = [box[a][0] if i == a else 0. for i in range(3)]; R, t = B["P"]; Q = R
        for k, ax in (("swing", up), ("tip", side), ("roll", a)): Q = pose.mul(Q, pose.about("xyz"[ax], math.radians(n[k].value())))
        if fresh: start_step(n)
        put(n, f, (Q, [x + u - v for x, u, v in zip(t, pose.turn(R, mid), pose.turn(Q, mid))])); seat(n, f); show(n, f); B["now"] = angles(n, f) + list(get(n, f)[1])
    def keep():                 # Nuke records no undo while a slider is telling us it moved, so this waits until just after
        m = nuke.toNode(name)
        if m and _nudge.get(name) is B: end_step(m); B["step"] = int(m["at"].value())
    if fresh: view.later(keep)
    elif B["step"] is not None and int(n["at"].value()) == B["step"]: _past[name][B["step"]] = snap(n)


def fit(n, f, h, i=None, final=False):
    """Pose the object to its pins. The one being dragged goes last."""
    s = scale(n); q = [(grow(p, s), at) for p, at in h]
    if i is not None: q.append(q.pop(i))
    put(n, f, (pose.settle if final else pose.pull)(get(n, f), q, lens(n, f)))


def pin_to(n, i, xy):
    f = int(nuke.frame()); h = pins(n, f); h[i][1] = list(xy)
    with _Quiet(n), _NoUndo(): fit(n, f, h, i); pin(n, f, h); show(n, f)


def pin_done(n, i, moved):
    f = int(nuke.frame())
    if moved and len(pins(n, f)) > 3:
        with _Quiet(n), _NoUndo(): fit(n, f, pins(n, f), i, True); show(n, f)
    end_step(n)


def refit(n):
    """The size or lens changed: keep this frame's pins where they are on the picture."""
    f = int(nuke.frame())
    with _Quiet(n), _NoUndo():
        try:
            if len(pins(n, f)) > 1: fit(n, f, pins(n, f))
            show(n, f)
        except RuntimeError as e: n["status"].setValue(str(e))


def choose(n):
    with _Quiet(n), _NoUndo():
        title = n["object"].value(); g = n.input(2)
        try: n["geo_file"].setValue(plugged.model(g, int(nuke.frame()))[0] if g else os.path.join(OBJECTS, library()[title]["file"]).replace("\\", "/"))
        except KeyError: n["status"].setValue("That object isn't in the library any more."); return
        except RuntimeError as e: n["status"].setValue(str(e)); return
        n["geo_from"].setValue(g.fullName() if g else "")
        n["pins"].setValue("")
        if n.knob("sh_on") and shell.gun(n).get("ejects") == "no": n["sh_on"].setValue(False)          # a revolver keeps its empties
        try:
            if not keys(n): start(n)
            show(n)
        except RuntimeError as e: n["status"].setValue(str(e))


def link(n):
    """Something was plugged in or out. geo takes over from the object menu, and cam takes over the lens."""
    if not n.knob("cam_data"): return                       # a node from an older version, not updated yet
    if (plugged.up("root." + n.fullName(), 2)[5:], plugged.camera_name(n)[5:]) == (n["geo_from"].value(), n["cam_link"].value()) and n["object"].enabled() != bool(n["geo_from"].value()) and (not n["cam_link"].value() or camera.live(n) or camera.held(n)): camera.feed(n); match.feed(n); match.matte(n); return camera.note(n)
    g, c = n.input(2), plugged.camera(n); n["object"].setEnabled(g is None)
    if n["geo_from"].value() != (g.fullName() if g else ""): choose(n)
    name = c.fullName() if c else n["cam_link"].value() if camera.lost(n) else ""
    if n["cam_link"].value() != name:
        with _Quiet(n), _NoUndo():
            for k in ("focal", "haperture"):
                v = n[k].value(); n[k].clearAnimated()
                n[k].setValue(v)
                n[k].setEnabled(c is None)
            n["cam_link"].setValue(name); n["cam_data"].setValue(""); n["cam_live"].setValue(False); n["cam_rev"].setValue(0); shell.camera_note(n); shell.lens(n)
        if c: camera.read(n)
        refit(n)
        if c and any(abs(c[k].value(i) - v) > 1e-6 for k, v in (("win_translate", 0), ("win_scale", 1)) if c.knob(k) for i in (0, 1)): _say(n, "That camera uses window translate or scale, which this tool doesn't read yet, so the line-up may be off.")
    elif c and not camera.live(n) and not camera.held(n): camera.read(n)          # from a version that followed it live
    camera.feed(n); match.feed(n); match.matte(n); camera.note(n)


def use_track(n):
    """geo and cam are already tracked: turn their motion into poses on every frame, as if we had tracked it ourselves."""
    g, c = n.input(2), plugged.camera(n); eye = plugged.camera_name(n); root = nuke.root(); a, b = int(root["first_frame"].value()), int(root["last_frame"].value()); at = min(max(int(nuke.frame()), a), b)
    if not g or not c: return nuke.message("Plug a tracked model into geo and its camera into cam first.")
    link(n)
    if not camera.live(n): camera.read(n)
    bar = nuke.ProgressTask("Reading the track")
    def tell(f):
        if bar.isCancelled(): raise RuntimeError("Cancelled. Nothing was changed.")
        bar.setProgress(int(100 * (f - a) / max(1, b - a)))
    try: path, P = plugged.motion(g, eye, a, b, at, tell)
    except RuntimeError as e: return nuke.message(str(e))
    finally: del bar
    with step(n), _Quiet(n), _NoUndo():
        n["geo_file"].setValue(path); n["geo_from"].setValue(g.fullName()); n["size"].setValue(1); n["stretch"].setValue([1, 1, 1]); n["pins"].setValue(""); n["cam_size"].setValue(1); n["cam_auto"].setValue(False); shell.camera_note(n)          # the model and the camera share their units
        for k in ("translate", "rotate"): n[k].clearAnimated(); n[k].setValue([0, 0, 0])
        write(n, "posed", []); near = None
        for f in sorted(P):
            near = pose.to_angles(P[f][0], near or (0, 0, 0))
            for k, v in (("translate", P[f][1]), ("rotate", near)):
                for i in range(3):
                    if not n[k].isAnimated(i): n[k].setAnimated(i)
                    n[k].setValueAt(v[i], f, i)
        for f in set(tracked(n)) - set(P):              # Nuke adds a key on the frame you are on
            for k in ("translate", "rotate"):
                for i in range(3): n[k].removeKeyAt(f, i)
        show(n)
    _say(n, "Using the track plugged into geo and cam. Press the button again if you change it.")


def start(n):
    """In the middle of the picture, facing the way the menu says, a bit under half its width."""
    s = scale(n); V = [grow(p, s) for p in mesh(n)[0]]; R = pose.from_angles(0, 45 * int(n["facing"].getValue()), 0)
    lo, hi = [min(q) for q in zip(*V)], [max(q) for q in zip(*V)]; f, w, h, a = lens(n, nuke.frame())
    P = R, [u - v for u, v in zip([0, 0, -max(b - a for a, b in zip(lo, hi)) * f / (.45 * w)], pose.turn(R, [(a + b) / 2 for a, b in zip(lo, hi)]))]
    for k, v in (("translate", P[1]), ("rotate", pose.to_angles(R))):
        if not n[k].isAnimated(): n[k].setValue(v)
    return P


def face(n):
    """A new way was picked under it points: turn the object that way where it is, the same size and in the same place."""
    f = int(nuke.frame()); new = n["facing"].value(); s = scale(n); V = [grow(p, s) for p in mesh(n)[0]]; mid = [(min(q) + max(q)) / 2. for q in zip(*V)]
    with _Quiet(n), _NoUndo(): n["facing"].setValue(_faced.get(n.fullName(), new))          # so that one undo brings back the menu as well as the pose
    with step(n), _Quiet(n), _NoUndo():
        n["facing"].setValue(new); _faced[n.fullName()] = new; R, t = get(n, f); Q = pose.from_angles(0, 45 * int(n["facing"].getValue()), 0)
        P = Q, [a + b - c for a, b, c in zip(t, pose.turn(R, mid), pose.turn(Q, mid))]
        if keys(n): put(n, f, P); pin(n, f, [])
        else:                                           # nothing is posed yet, so this isn't a pose either, only a better start
            n["translate"].setValue(P[1]); n["rotate"].setValue(pose.to_angles(Q))
        show(n, f)


def unkey(n, f):
    ks = [k for k in keys(n) if k != f]
    for k in ("translate", "rotate"):
        if n[k].isAnimated():
            if not ks: v = n[k].value(); n[k].clearAnimated(); n[k].setValue(v)
            else:
                for i in range(3): n[k].removeKeyAt(f, i)
    write(n, "posed", ks); pin(n, f, [])


INSIDE = {"obj": [], "fl": ["Flashes"], "sm": ["Smoke"], "sh": ["Shells"], "li": ()}          # which of the groups inside belongs to each tab


def reset(name, tab):
    """Everything on one tab, back to how a new node has it. The inside is built again from scratch, so a value changed deep in there goes back too.
    Work stays: poses, tracking, the object, the frames you typed, your folders, and everything on the other tabs."""
    n = nuke.toNode("root." + name)
    if n is None: return
    if name in _jobs: return nuke.message("Wait for the tracking to finish first.")
    if tab == "obj" and not nuke.ask("Put everything on the Object tab back to its defaults?\n\nYour poses and tracking stay, but size and proportions go back too, so a finished track may stop lining up. One undo brings it all back."): return
    own = [g for g in INSIDE[tab] if elements.own(n, g)]
    drop = own if own and not nuke.ask("You have your own nodes inside, in the green boxes for this tab.\n\nKeep them? No takes them out.") else []
    with open(os.path.join(HERE, "nodes", "defaults.json")) as o: new = set(json.load(o)[tab])
    if tab == "fl": new.add("spots")
    if tab == "sh": new |= set(grade.PLACE)
    lit = grade.stand(n) is not None; deep = grade.stand3(n) is not None; marks = tab == "fl" and bool(n["spots"].value())
    if lit or deep: grade.close(n)
    if spots.stand(n) is not None: spots.close(n)
    nuke.Undo.begin("Reset tab")
    try: m = swap(n, new, drop)
    finally: nuke.Undo.end()
    if m is None: return
    with _Quiet(m), _NoUndo():
        if tab == "obj": refit(m)
        if tab == "sh": grade.reset(m)
    if marks: spots.again(m.fullName())
    if lit: grade.show(m)
    if deep: grade.three(m)
    m.showControlPanel(); title = {"obj": "Object", "fl": "Muzzle flashes", "sm": "Muzzle smoke", "sh": "Shells", "li": "Interactive light"}[tab]
    for ms in (50, 400): view.later(lambda: view.turn_to("Object", title), ms)


def matched(n, q):
    """Match the smoke, cases or flash, then say what it was matched to."""
    try:
        if match.screen(n, q) and not nuke.ask("This looks like a greenscreen or bluescreen, which isn't the light your finished shot will have, so treat the match as a starting point.\n\nFor a better match, plug your background into env or register it in CBB Buddy.\n\nMatch to this plate anyway?"): return
        if nuke.GUI:
            with view.Wait(): said = match.match(n, q)
        else: said = match.match(n, q)
    except RuntimeError as e: return nuke.message(str(e))
    with _Quiet(n), _NoUndo(): n[q + "_match"].setValue(said)


def button(n, what):
    f = int(nuke.frame()); ks = keys(n)
    if what in ("back", "on"):
        to = [k for k in ks if (k < f if what == "back" else k > f)]
        if to: nuke.frame(to[-1] if what == "back" else to[0])
        return
    if what in ("track", "track_all", "track_back", "track_on", "snap"): return track(n, what)
    if what == "stop": return stop(n)
    if what in ("match_sm", "match_sh", "match_fl"):
        if nuke.GUI: return view.later(lambda: matched(n, what[6:]), 0)          # Nuke wraps a click in an undo step of its own, which would join this one to the last
        return matched(n, what[6:])
    if what == "cam_read":
        if n.fullName() in _jobs: return nuke.message("Wait for the tracking to finish first.")
        return camera.read(n)
    if what == "lens_sheet": return view.later(lambda: camera.use_sheet(n), 0) if nuke.GUI else camera.use_sheet(n)          # after the click, so it is an undo step of its own
    if what == "use_track": return use_track(n)
    if what in ("spots", "spots_eject", "spots_back", "spots_reset"):
        with _Quiet(n):
            try:
                if grade.stand(n) is not None: grade.close(n)
                if what == "spots_back": spots.close(n)
                else:
                    if what == "spots_reset":
                        n["spots"].setValue(""); spots.again(n.fullName())
                    if what != "spots_reset" or spots.stand(n) is not None: spots.show(n, "eject" if what == "spots_eject" else "muzzle", what == "spots_reset")
            except RuntimeError as e: flash.say(n, str(e))
        return
    if what in ("solve2", "solve3"): what = "solve"
    if what in ("solve", "no_flash"):
        with _Quiet(n):
            nuke.Undo.begin("Muzzle flashes")
            try:
                if what == "solve": n["stage"].setValue(True); flash.solve(n); flash.check(n)
                else: flash.clear(n); flash.say(n, "No flashes yet")
                flash.check(n)
            except RuntimeError as e: flash.say(n, str(e)); flash.check(n)
            finally: nuke.Undo.end()
        return
    if what == "shell_nodes" and n.knob("sc_on") and n["sc_on"].value(): nuke.message("The saved cases are playing, so changes in here won't show. Tick show live cases first, and save them again when you're happy.")
    if what in ("shell_nodes", "smoke_nodes", "fl_nodes"): return elements.open_nodes(n, {"shell_nodes": "Shells", "smoke_nodes": "Smoke", "fl_nodes": "Flashes"}[what])
    if what in ("fl_folders", "sm_folders"):
        ask = nuke.Panel("CBB MuzzleSmith: elements folder"); ask.setWidth(720); ask.addFilenameSearch("elements folder", n[what[:2] + "_lib"].value() or ""); name = n.fullName()
        if not ask.show(): return
        try:
            n = nuke.toNode(name)          # the panel was open for a while
            with _Quiet(n): said = elements.make_show(n, ask.value("elements folder")); flash.fields(n); flash.check(n)
            return nuke.message(said)
        except (RuntimeError, OSError) as e: return nuke.message(str(e))
    if what.startswith("reset_"): return view.later(lambda a=n.fullName(): reset(a, what[6:]), 10)          # it replaces the node, so let the button finish first
    if what in ("grade", "grade_back", "lamp_reset", "pick", "pick_rim", "face", "three"):
        with _Quiet(n):
            try: {"grade": grade.show, "grade_back": grade.close, "lamp_reset": grade.reset, "pick": grade.ask, "pick_rim": lambda m: grade.ask(m, 2), "face": grade.face, "three": grade.three}[what](n)
            except (RuntimeError, OSError) as e: flash.say(n, str(e)); nuke.message(str(e))
        return
    if what == "sc_save":
        try: return saved.save(n) and None
        except RuntimeError as e: return nuke.message(str(e))
    if what in ("split", "lens"):
        def go(name=n.fullName()):
            try: getattr(streams, what)(nuke.toNode(name))
            except RuntimeError as e: nuke.message(str(e))
        return view.later(go, 0) if nuke.GUI else go()          # after the click: inside it, redo would make every node twice
    if what == "undo": return to_step(n, int(n["at"].value()) - 1)
    try:
        with step(n), _Quiet(n), _NoUndo():
            if what == "middle": put(n, f, start(n)); pin(n, f, [])
            elif what == "free": pin(n, f, [])
            elif what == "drop": pin(n, f, pins(n, f)[:-1])
            elif what == "flip":
                h = pins(n, f); s = scale(n); q = [grow(p, s) for p, _ in h] or [grow(p, s) for p in mesh(n)[0]]
                put(n, f, pose.other_way(get(n, f), [sum(c) / len(q) for c in zip(*q)]))
                if len(h) > 1: fit(n, f, h)
            elif what == "key": put(n, f, get(n, f))
            elif what == "unkey": unkey(n, f)
            elif what in ("untrack", "clear_back", "clear_on"):
                for t in [t for t in tracked(n) if what == "untrack" or (t < f if what == "clear_back" else t > f)]:
                    for k in ("translate", "rotate"):
                        for i in range(3): n[k].removeKeyAt(t, i)
            show(n, f)
    except RuntimeError as e: nuke.message(str(e))


# ---- tracking ----

def python():
    """Nuke's own Python, which needs no licence."""
    home = os.path.dirname(nuke.env["ExecutablePath"])
    for p in ("python.exe", "python3", "python", "../Frameworks/Python.framework/Versions/Current/bin/python3"):
        if os.path.exists(os.path.join(home, p)): return os.path.join(home, p)
    raise RuntimeError("Can't find the Python that comes with Nuke.")


def plate_kind(n):
    """Whether the plate is linear, and why we think so. The tracker wants it as the eye sees it."""
    q = n["plate_is"].value() if n.knob("plate_is") else ""
    if q == "Linear": return "linear", "you said so"
    if q == "sRGB or log": return "sRGB", "you said so"
    up = plugged.up("root." + n.fullName(), 0); return colour.kind(up) if up else ("linear", "no plate")


def save_plate(n, folder, first, last, matte):
    """A small grey copy of the frames, plus how green each pixel is, for the tracker to read. Saved in the order they are
    needed. Plain TCL, so it works in every Nuke licence."""
    p = colour.power(plate_kind(n)[0]); n.begin()
    try:
        g = "pow(max((r+g+b)/3,0),%s)" % p
        nuke.tcl("Expression {inputs 0 name CBB_tmp_grey expr0 {%s} expr1 0 expr2 {%s}}" % (g, "pow(max(g,0),{0})/(pow(max(r,0),{0})+pow(max(g,0),{0})+pow(max(b,0),{0})+.02)".format(p))); nuke.tcl("input CBB_tmp_grey 0 plate")
        last_one = "CBB_tmp_grey"
        if matte:
            nuke.tcl("MergeExpression {inputs 0 name CBB_tmp_matte expr0 Br expr1 {%s} expr2 Bb expr3 0}" % ("1-Aa" if n["matte_is"].getValue() else "Aa")); nuke.tcl("input CBB_tmp_matte 0 CBB_tmp_grey"); nuke.tcl("input CBB_tmp_matte 1 matte"); last_one = "CBB_tmp_matte"
        nuke.tcl("Write {inputs 0 name CBB_tmp_save channels {rgba.red rgba.green rgba.blue none} file {%s/f%%05d.exr} file_type exr raw true datatype {16 bit half} compression none}" % folder.replace("\\", "/"))
        nuke.tcl("input CBB_tmp_save 0 %s" % last_one); nuke.tcl("execute CBB_tmp_save %d,%d,%d" % (first, last, 1 if last >= first else -1))
    finally:
        for k in ("CBB_tmp_save", "CBB_tmp_matte", "CBB_tmp_grey"):
            if nuke.exists(k): nuke.tcl("delete %s" % k)
        n.end()


def clip(n):
    """The first and last frame of the plate, or of the script if the plate doesn't say."""
    try: a, b = [int(float(nuke.tcl("value root.%s.plate.%s" % (n.fullName(), k)))) for k in ("first_frame", "last_frame")]
    except (RuntimeError, ValueError, TypeError): a = b = 0
    root = nuke.root(); return (a, b) if b > a else (int(root["first_frame"].value()), int(root["last_frame"].value()))


def ask(way, a, end, why):
    """Where should it stop? The frame, or None for Cancel."""
    v = nuke.getInput("Track %s from frame %d. Stop on frame (%s):" % (way, a, why), str(end))
    if v is None: return None
    try: v = int(float(v))
    except ValueError: nuke.message("Type a frame number, such as %d." % end); return None
    low, high = sorted((a, end)); v = max(low, min(high, v))
    if v == a: nuke.message("Pick a frame %s frame %d." % ("after" if end > a else "before", a)); return None
    return v


def track(n, what):
    """what: track, between the two poses either side of the frame you are on. track_all, between all your poses. track_on and track_back, from the pose you are on, or the nearest one before
    (or after) it, until the next pose or the end of the script. snap, just this frame."""
    name = n.fullName(); ks = keys(n); root = nuke.root(); now = int(nuke.frame())
    if name in _jobs: return
    if not ks: return nuke.message("Pose the object on at least one frame first.")
    if what in ("track", "track_all"):
        if len(ks) < 2: return nuke.message("Track between poses needs two posed frames.\n\nPose another frame, or use Track on or Track back.")
        gaps = [(a, b) for a, b in zip(ks, ks[1:]) if b - a > 1]; 
        if what == "track" and gaps: gaps = [min(gaps, key=lambda g: (max(g[0] - now, now - g[1], 0), -g[0]))]         # on a pose, the gap after it
        what = "track"; runs = gaps + [(b, a) for a, b in gaps]
    elif what == "snap": runs = [(now, now)]
    elif what == "track_on": a = max([k for k in ks if k <= now] or ks[:1]); stop = [k for k in ks if k > a][:1]; end = stop[0] if stop else clip(n)[1]
    else: a = min([k for k in ks if k >= now] or ks[-1:]); stop = [k for k in ks if k < a][-1:]; end = stop[0] if stop else clip(n)[0]
    if what in ("track_on", "track_back"):
        if (end > a) == (what == "track_on") and end != a:
            end = ask("on" if what == "track_on" else "back", a, end, "your next pose is on %d" % end if stop else "the clip ends on %d" % end if what == "track_on" else "the clip starts on %d" % end)
            if end is None: return
        runs = [(a, end)]
    runs = [r for r in runs if r[0] != r[1] or what == "snap"]
    if not runs or what in ("track_on", "track_back") and (runs[0][1] > runs[0][0]) != (what == "track_on"):
        return nuke.message("There are no frames of the clip left to track that way.")
    folder = tempfile.mkdtemp(prefix="cbb_muzzlesmith_")
    try:
        with _Quiet(n), _NoUndo(): save_plate(n, folder, *(runs[0] if len(runs) == 1 else (min(map(min, runs)), max(map(max, runs)))), n.input(1) is not None)
        V, T = mesh(n); s = scale(n); jobs = []
        for i, (a, b) in enumerate(runs):
            L = lens(n, a); P = get(n, a); job = dict(start=a, end=b, R=P[0], t=P[1], base=get(n, min(a, b) if what == "track" else a)[0], points=[grow(p, s) for p in V], tris=T, f=L[0], w=L[1], h=L[2], a=L[3], matte=n.input(1) is not None, skip=bool(n["matte_is"].getValue()), frames=folder.replace("\\", "/") + "/f%05d.exr", snap=what == "snap", pins=[[grow(p, s), q] for p, q in pins(n, a)])
            path = os.path.join(folder, "job%d.json" % i)
            with open(path, "w") as o: json.dump(job, o)
            jobs.append(dict(path=path, run=(a, b), got={}, error=None))
        _jobs[name] = dict(what=what, at=runs[0][0], jobs=jobs, folder=folder, live=[], stopped=False, total=sum(abs(b - a) for a, b in runs)); start_step(n)
        if what != "snap": nuke.frame(runs[0][0])
        with _Quiet(n), _NoUndo(): show(n)
        threading.Thread(target=_work, args=(name, python()), daemon=True).start()
    except Exception as e:
        _jobs.pop(name, None); _tidy(folder)
        if "cancel" not in str(e).lower(): nuke.message("Couldn't start tracking.\n\n%s" % e)


def _work(name, exe):
    J = _jobs[name]; todo = list(J["jobs"]); lock = threading.Lock()
    system = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux"); env = dict(os.environ, PYTHONPATH=os.path.join(HERE, "vendor", "%s_py%d%d" % ((system,) + sys.version_info[:2])), PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1")
    env.pop("PYTHONHOME", None)
    def one():
        while not J["stopped"]:
            with lock:
                if not todo: return
                j = todo.pop(0)
            p = subprocess.Popen([exe, os.path.join(HERE, "cbb_object_follow.py"), j["path"]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, creationflags=0x08000000 if os.name == "nt" else 0); J["live"].append(p); other = []; ended = False
            for l in p.stdout:
                try: d = json.loads(l)
                except ValueError: other.append(l); continue
                if "part" in d: j["part"] = d["part"]
                elif "R" in d and "f" not in d: j["snap"] = d; ended = True
                elif "f" in d: j["got"][d["f"]] = d; nuke.executeInMainThread(_progress, (name,))
                elif "error" in d: j["error"] = d["error"]; ended = True
                else: ended = True
            p.wait()
            if not ended and not J["stopped"]: j["error"] = "The tracker stopped early. " + "".join(other[-3:])
    crew = [threading.Thread(target=one) for _ in range(min(4, max(1, (os.cpu_count() or 2) // 2)))]
    for t in crew: t.start()
    bar = nuke.ProgressTask("Snap into place" if J["what"] == "snap" else "Tracking the object")
    bar.setMessage("Trying different rolls against the picture" if J["what"] == "snap" else "Cancel keeps the frames done so far")
    while any(t.is_alive() for t in crew):
        bar.setProgress(int(100 * (J["jobs"][0].get("part", 0) if J["what"] == "snap" else sum(len(j["got"]) for j in J["jobs"]) / float(J["total"]))))
        if bar.isCancelled() and not J["stopped"]: _halt(J)
        time.sleep(.1)
    del bar
    nuke.executeInMainThread(_finish, (name,))


def _going(n):
    J = _jobs.get(n.fullName())
    if not J: return ""
    if J["what"] == "snap": return "SNAPPING frame %d... Leave the pins alone until the progress bar is gone." % J["at"]
    return "Tracking: %d%%%s\nYou can keep working.\nPress Stop to end it early." % (100 * sum(len(j["got"]) for j in J["jobs"]) / J["total"], ", on frame %d" % J["at"])


def _progress(name):
    """One more frame is done: show it, and move along with it unless you went to another frame. Between poses that goes
    from the first pose to the last, showing the way forward; the two ways are blended at the end."""
    n, J = nuke.toNode(name), _jobs.get(name)
    if not n or not J: return
    with _Quiet(n), _NoUndo():
        if J["what"] == "track":
            f = J["at"] + 1; last = max(map(max, (j["run"] for j in J["jobs"]))); got = next((j["got"] for j in J["jobs"] if j["run"][0] < f < j["run"][1]), {}); ks = keys(n)
            if f in got or f <= last and (f in ks or not any(min(j["run"]) < f < max(j["run"]) for j in J["jobs"])):
                was = J["at"]; J["at"] = f
                if f in got: pin(n, f, []); put(n, f, (got[f]["R"], got[f]["t"]), False)
                if int(nuke.frame()) == was: nuke.frame(f)
        else:
            got = J["jobs"][0]["got"]; a, b = J["jobs"][0]["run"]; was = J["at"]
            while J["at"] != b and J["at"] + (1 if b > a else -1) in got:
                J["at"] += 1 if b > a else -1; f = J["at"]
                if f not in keys(n): pin(n, f, []); put(n, f, (got[f]["R"], got[f]["t"]), False)
            if int(nuke.frame()) == was: nuke.frame(J["at"])
        show(n)


def stop(n):
    J = _jobs.get(n.fullName())
    if J: _halt(J)


def _halt(J):
    J["stopped"] = True
    for p in J["live"]:
        if p.poll() is None: p.kill()


def _close(got, a, b, end, tip):
    """This way of tracking ran from pose a to pose b, and pose b shows how far it had turned out of true by then. Take
    that out again bit by bit along the way. It turns about tip, the muzzle, so the muzzle stays where it was tracked."""
    if b not in got: return got
    none = pose.from_angles(0, 0, 0), [0, 0, 0]; E = pose.mul(end[0], [list(c) for c in zip(*got[b]["R"])]), [0, 0, 0]; out = {}
    for f, d in got.items():
        R = pose.mul(pose.between(none, E, (f - a) / float(b - a))[0], d["R"]); out[f] = dict(d, R=R, t=[t + u - v for t, u, v in zip(d["t"], pose.turn(d["R"], tip), pose.turn(R, tip))])
    return out


def _share(on, back, a, b):
    """How much of the way back to use on each frame between two poses. Where both ways agree they are blended evenly. If
    they part, one of them has lost the object and stays lost, so change over once, where the picture says is best."""
    both = [f for f in range(a + 1, b) if f in on and f in back]; even = {f: (f - a) / float(b - a) for f in both}
    def apart(P, Q): return math.degrees(math.acos(max(-1, min(1, (sum(x * y for r, q in zip(P["R"], Q["R"]) for x, y in zip(r, q)) - 1) / 2))))
    if not both or max(apart(on[f], back[f]) for f in both) < 8: return even
    fit = lambda d: math.log(max(1, d["n"])) + .35 * d["s"]
    gain = [fit(on[f]) - fit(back[f]) for f in both]; run = [0.]
    for g in gain: run.append(run[-1] + g)
    cut = both[0] + run.index(max(run)) - .5; return {f: max(0., min(1., (f - cut) / 6. + .5)) for f in both}


def _finish(name):
    J = _jobs.pop(name); n = nuke.toNode(name); _tidy(J["folder"])
    if not n: return
    both = {}; note = ""
    if J["what"] == "snap":
        d = J["jobs"][0].get("snap"); f = J["at"]
        with _Quiet(n), _NoUndo():
            if d and d["to"] > d["from"] + 3: put(n, f, (d["R"], d["t"])); seat(n, f); note = "Snapped into place%s. The sliders start again from 0.\nStep back if it looks worse." % (", and rolled it %d degrees" % round(abs(d["roll"])) if abs(d["roll"]) >= 1 else "")
            elif J["stopped"]: note = "Snap cancelled. Nothing moved."
            elif d: note = "Snap finished. Your pose already fits the outline about as well as snap can, so nothing moved."
        J["jobs"][0]["run"] = (f, f - 1)
    if J["what"] == "track": tip = grow(spots.get(n)["muzzle"][0], scale(n))
    for j in J["jobs"]: both.setdefault(tuple(sorted(j["run"])), []).append(j)
    with _Quiet(n), _NoUndo():
        for (a, b), js in sorted(both.items()):
            on, back = [next((j["got"] for j in js if (j["run"][1] > j["run"][0]) == way), {}) for way in (True, False)]; share = _share(on, back, a, b)
            if on and back: on, back = _close(on, a, b, get(n, b), tip), _close(back, b, a, get(n, a), tip)
            for f in range(a, b + 1):
                if f in keys(n) or f not in on and f not in back: continue
                P, Q = [(d[f]["R"], d[f]["t"]) if f in d else None for d in (on, back)]
                pin(n, f, []); put(n, f, pose.between(P, Q, share[f]) if P and Q else P or Q, False)
        _safe(n)
    end_step(n); wrong = [j["error"] for j in J["jobs"] if j["error"]]
    if J["what"] != "snap":
        weak = sorted((d["n"], f) for j in J["jobs"] for f, d in j["got"].items() if d.get("weak")); J["at"] = int(nuke.frame())
        if weak and J["what"] == "track": note = "Done. Least sure around frame %d. If it looks wrong there, add a pose and track again." % weak[0][1]
        elif weak: note = "Done. Least sure around frame %d. If the object is off %s that, pose a frame %s it and press Track between poses." % ((weak[0][1],) + (("after", "beyond") if J["what"] == "track_on" else ("before", "before")))
    if wrong and not J["stopped"]: note = wrong[0]
    if note: _say(n, note)


def _tidy(folder):
    import shutil
    shutil.rmtree(folder, ignore_errors=True)


def plugs(name, top="root"):
    """What this node is plugged into, and which nodes are plugged into it. All in TCL: Nuke Indie and Non-commercial hand Python only ten nodes in one go, and asking twice for the same one counts twice."""
    ins = (nuke.tcl("in %s {set o {}; for {set i 0} {$i<[value %s.inputs]} {incr i} {if {![catch {value %s.input$i.name} r] && $r!={} && $r!=0} {lappend o $i $r}}; set o}" % (top, name, name)) or "").split()
    outs = (nuke.tcl("in %s {set o {}; foreach q [nodes] {for {set i 0} {$i<[value $q.inputs]} {incr i} {if {![catch {value $q.input$i.name} r] && $r=={%s}} {lappend o [value $q.name] $i}}}; set o}" % (top, name)) or "").split()
    return [(int(i), q) for i, q in zip(ins[::2], ins[1::2])], [(q, int(i)) for q, i in zip(outs[::2], outs[1::2])]


def swap(n, fresh=(), drop=()):
    """Swap the node for a new one. If anything goes wrong, the half-made one is taken away again and the old one stays."""
    top = ".".join(["root"] + n.fullName().split(".")[:-1]); had = set(nuke.tcl("in %s {set o {}; foreach q [nodes] {lappend o [value $q.name]}; set o}" % top).split()); old = n.name()
    try: return _swap(n, top, fresh, drop)
    except Exception:
        now = nuke.tcl("in %s {set o {}; foreach q [nodes] {lappend o [value $q.name]}; set o}" % top).split()
        if old in now:
            for q in now:
                if q not in had and nuke.tcl("exists %s.%s.geo_file" % (top, q)) == "1": nuke.tcl("in %s {delete %s}" % (top, q))
        raise


def _swap(n, top, fresh, drop):
    """Put a new node in the place of this one, with its settings, poses, pins, connections and the artist's own nodes. fresh: settings to leave as new. drop: groups whose own nodes aren't kept."""
    nuke.tcl("in %s {foreach q [nodes] {knob $q.selected false}}" % top)
    was = n["at"].value(); m = create(); name = n.name(); mark = shot.mark_of(name) if "." not in n.fullName() else ""; ins, users = plugs(name, top)
    with _Quiet(m), _NoUndo():
        for k in SETTINGS:
            if k in fresh: continue
            if k in ("fl_set", "sm_set") and n.knob(k): m[k].setValues(n[k].values())
            if n.knob(k): m[k].fromScript(n[k].toScript())
        elements.old_style(m)
        for kind in elements.KINDS:                     # own pictures solved before there was a pass through keep the look they had
            if not n.knob(kind + "_pass") and n[kind + "_data"].value() and not elements.library(n, kind)[1]: m[kind + "_pass"].setValue(False)
        if not n.knob("sh_cut") and n.knob("sh_hold"): m["sh_cut"].setValue(1 if n["sh_hold"].value() else 2)          # as it was, until the artist picks the matte
        if not n.knob("sm_clean") and any(abs(n["sm_tint"].value(i) - 1) > 1e-3 for i in range(3)): m["sm_clean"].setValue(False)          # its tint already takes the green of the screen away
        for i, q in ins: nuke.tcl("in %s {input %s %d %s}" % (top, m.name(), i, q))
        if n.knob("own_file") and n["object"].value() == "My own OBJ file" and n["own_file"].value():
            q = nuke.nodes.ReadGeo2(file=n["own_file"].value()); q.setXYpos(n.xpos() + 120, n.ypos() - 80); m["object"].setValue(0); m.setInput(2, q)
        m["geo_from"].setValue("" if n.knob("own_file") else next((".".join(top.split(".")[1:] + [q]) for i, q in ins if i == 2), ""))
    try:
        for g in ("Flashes", "Smoke", "Shells"):
            if g not in drop: elements.move_grades(n, m, g, tempfile.gettempdir())
        for kind, K in elements.KINDS.items():
            elements.build(m, kind)
            if K["group"] not in drop: elements.move_fixes(n, m, K["group"], tempfile.gettempdir())
    except Exception as e:                               # never lose the artist's own nodes: leave the old one as it was
        nuke.delete(m); nuke.message("%s was left as it was: your own nodes inside it couldn't be moved to the new version.\n%s" % (name, e)); return None
    shell.old_light(n, m); moved(m); camera.keep(m.name(), mark); link(m)
    quiet = {".".join(top.split(".")[1:] + [q]) for q, _ in users} - _busy; _busy.update(quiet)          # another MuzzleSmith below this one would run TCL of its own in the middle of ours, which Nuke won't have
    try:
        for q, i in users:
            if nuke.env.get("indie") or nuke.env.get("nc"): nuke.tcl("in %s {input %s %d %s}" % (top, q, i, m.name()))
            else: nuke.toNode("%s.%s" % (top, q)).setInput(i, m)
    finally: _busy.difference_update(quiet)
    at = n.xpos(), n.ypos(); n.hideControlPanel(); nuke.tcl("in %s {delete %s}" % (top, name)); m.setName(name); m.setXYpos(*at)
    if name.startswith("CBB_ObjectTrack"): m.setName(name.replace("CBB_ObjectTrack", "CBB_MuzzleSmith", 1), updateExpressions=True)          # the old name. In two goes, so anything linked to the node follows
    if not fresh: _past.pop(m.fullName(), None)
    for d in (_faced, elements._seen if hasattr(elements, "_seen") else {}, flash._seen, shell._shades): d.pop(m.fullName(), None)
    with _Quiet(m), _NoUndo():
        if fresh: m["at"].setValue(was)                  # Step back still works
        _safe(m)
        try: shell.camera_note(m); flash.fields(m); flash.fits(m); flash.check(m)          # build the flashes, smoke and cases now, not when somebody first looks at the node
        except RuntimeError as e: flash.say(m, str(e))
        import cbb_object_streams as streams; streams.renew(m)
    return m


def older():
    """The MuzzleSmith nodes in the script from another version. Python never asks for a node here: Nuke Indie and Non-commercial only hand it ten in one go."""
    return (nuke.tcl("in root {set o {}; foreach q [nodes] {if {[class $q]=={Group} && [exists $q.posed] && [exists $q.geo_file] && [exists $q.version] && (![exists $q.ver_no] || [value $q.ver_no]!={v%s})} {lappend o [value $q.name]}}; set o}" % VERSION) or "").split()


def update_ours(before=0):
    """Swap every CBB MuzzleSmith in the script for this version. Gives a line that says what happened.
    When this Nuke won't hand over any more nodes, the rest follow in rounds of their own, for as long as each round gets somewhere."""
    old, done, stuck = older(), 0, 0
    if not old and not before: return "CBB MuzzleSmith: nothing to update, v%s is the latest here." % VERSION
    nuke.Undo.begin("Update CBB MuzzleSmith")            # a step of its own, or the next undo would take the new node away with it
    try:
        for q in old:
            n = nuke.toNode("root." + q)
            try:
                if n is None: raise RuntimeError("Nuke wouldn't hand over %s." % q)
                if swap(n) is None: stuck += 1
                else: done += 1
            except Exception:
                if done and (nuke.env.get("indie") or nuke.env.get("nc")): break
                if not before: raise
                break
    finally: nuke.Undo.end()
    left = max(0, len(older()) - stuck); done += before
    if left and done > before and nuke.GUI:
        import nukescripts
        nukescripts.utils.executeDeferred(lambda: _next_round(done)); return "CBB MuzzleSmith: updated %d so far. The other %d follow by themselves." % (done, left)
    return "CBB MuzzleSmith: updated %d node%s to v%s.%s" % (done, "" if done == 1 else "s", VERSION, " %d couldn't be updated in this go. Save, reopen the script and choose Update CBB nodes again." % left if left else "")


def _next_round(before):
    said = update_ours(before)
    if "so far" not in said: nuke.message(said)


def renew():
    """The menu item. Every CBB tool can put its own updater in nuke.cbb_updaters, as {name: function that gives a line of text}, and this runs them all. No tool needs another one to be there."""
    said = []
    for name, go in sorted(getattr(nuke, "cbb_updaters", {"CBB_MuzzleSmith": update_ours}).items()):
        try: said.append(go() or "%s: done." % name)
        except Exception as e: said.append("%s couldn't be updated: %s" % (name, e))          # one tool's trouble doesn't stop the rest
    nuke.message("\n".join(said))


def install():
    menu = nuke.menu("Nodes").addMenu("CBB", icon="CBB.png")
    menu.addCommand("CBB_MuzzleSmith", "import cbb_object; cbb_object.create()", icon="CBB_MuzzleSmith.png")
    if not hasattr(nuke, "cbb_updaters"): nuke.cbb_updaters = {}
    nuke.cbb_updaters["CBB_MuzzleSmith"] = update_ours
    if not hasattr(nuke, "cbb_shot_changed"): nuke.cbb_shot_changed = {}
    nuke.cbb_shot_changed["CBB_MuzzleSmith"] = camera.heard
    menu.addCommand("Update CBB nodes", "import cbb_object; cbb_object.renew()", icon="CBB_UpdateNodes.png")
    nuke.addKnobChanged(spots.moved, nodeClass="ReadGeo2")
    nuke.addBeforeRender(rendering, (True,)); nuke.addAfterRender(rendering, (False,))
