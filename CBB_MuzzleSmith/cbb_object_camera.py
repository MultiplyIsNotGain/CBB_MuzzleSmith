"""CBB MuzzleSmith - the camera plugged into cam. It is read once and kept in the node, because a camera linked to a CameraTracker
makes Nuke check the tracker, and all that feeds it, each time the gun moves."""
import hashlib
import math
import re

import nuke

import cbb_object_input as plugged
import cbb_shot as shot

LENS = "focal", "haperture"
LOOKS = "translate rotate scaling uniform_scale skew pivot xform_order rot_order useMatrix matrix focal haperture vaperture win_translate win_scale file read_from_file frame_rate".split()
FLAT = [1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0.]
_open = {}


def live(n): return bool(n.knob("cam_live") and n["cam_live"].value())


def held(n):
    """What was read from the camera that is plugged in, or None: no camera, not read yet, or live."""
    if not n.knob("cam_data") or live(n) or not n["cam_link"].value(): return None
    text = n["cam_data"].value(); name = n.fullName()
    if not text: return None
    if _open.get(name, ("",))[0] != text:
        import cbb_object_elements as elements
        _open[name] = text, elements.data(n, "cam")
    d = _open[name][1]; return d if d.get("place") else None


def at(d, key, f):
    """The value on frame f, which may be part way between two frames. Held still before the first and after the last."""
    v = d[key]; q = min(max(f - d["from"], 0), len(v) - 1); i = int(math.floor(q)); k = q - i
    if not k: return v[i]
    a, b = v[i], v[i + 1]; return [x + (y - x) * k for x, y in zip(a, b)] if key == "place" else a + (b - a) * k


def where(n, f):
    """The turn and place of the camera on frame f, or None without one."""
    d = held(n)
    if d: return plugged.split(at(d, "place", f))
    cam = plugged.camera_name(n)
    return plugged.where(cam, f) if cam and nuke.tcl("exists %s.world_matrix" % cam) == "1" else None


def mark(name):
    """A short mark that changes when the camera does. It reads what is typed or keyed, here and in whatever that is linked to, and works nothing out."""
    see, seen, h = [], set(), hashlib.sha1(); q = name
    while q and q not in seen:                          # the camera, and any axis above it
        seen.add(q); see += [(q, k) for k in LOOKS]; q = plugged.up(q, 0)
    done = set()
    while see and len(done) < 400:
        q, k = see.pop(0)
        if (q, k) in done: continue
        done.add((q, k))
        if nuke.tcl("exists %s.%s" % (q, k)) != "1": continue
        text = nuke.tcl("knob %s.%s" % (q, k)) or ""; h.update(("%s %s %s;" % (q, k, text)).encode("utf-8", "replace"))
        if len(text) < 2000:                            # links are short, keys are long
            home = q.rsplit(".", 1)[0]
            for path, knob in re.findall(r"((?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*)\.([A-Za-z_]\w*)", text):
                for p, w in ((path, knob), tuple((path + "." + knob).split(".")[:2])):          # Camera1.focal, or CameraTracker1.aperture.x
                    p = p if p.startswith("root.") else "%s.%s" % (home, p)
                    if nuke.tcl("exists %s" % p) == "1": see.append((p, w))
    return h.hexdigest()[:16]


def span(n):
    import cbb_object as c
    root = nuke.root(); fs = c.keys(n) + c.tracked(n); return min([int(root["first_frame"].value())] + fs), max([int(root["last_frame"].value())] + fs)


def link(n, name):
    """Follow the camera live."""
    for k in LENS: n[k].clearAnimated(); n[k].setExpression("%s.%s" % (name if "." not in name and "." not in n.fullName() else "root." + name, k))


def wear(n, d):
    """The lens that was read goes on the panel."""
    for k in LENS:
        v = d[k]; n[k].clearAnimated()
        if max(v) - min(v) < 1e-7: n[k].setValue(v[0])
        else: n[k].fromScript("{curve %s}" % " ".join("x%d %.9g" % (d["from"] + i, a) for i, a in enumerate(v)))


def read(n):
    """Read the camera on every frame and keep it. False if it was cancelled, which leaves the node following it live."""
    import cbb_object as c, cbb_object_elements as elements, cbb_object_shell as shell
    cam, name = plugged.camera(n), plugged.camera_name(n)
    if not cam: return False
    now = nuke.frame(); before = _last(n); lens = [n[k].getValueAt(now) for k in LENS]; a, b = span(n); place = cam.knob("world_matrix"); out = dict(cam=name, focal=[], haperture=[], place=[]); bar = nuke.ProgressTask("Reading the camera") if nuke.GUI else None
    moves = any(cam[k].isAnimated() or cam[k].hasExpression() for k in cam.knobs() if k in LOOKS) or plugged.up(name, 0) or nuke.tcl("exists %s.file" % name) == "1" and nuke.tcl("value %s.file" % name)
    if not moves: b = a
    try:
        for f in range(a, b + 1):
            if bar:
                if bar.isCancelled(): break
                if not (f - a) % 5: bar.setProgress(int(100 * (f - a) / max(1, b - a))); bar.setMessage("Frame %d of %d" % (f - a + 1, b - a + 1))
            for k in LENS: out[k].append(round(cam[k].getValueAt(f), 9))
            out["place"].append([float("%.10g" % place.getValueAt(f, i)) for i in range(12)] if place else FLAT)
    finally: del bar
    with c._Quiet(n), c._NoUndo():
        if len(out["place"]) < b - a + 1: n["cam_live"].setValue(True); link(n, name[5:]); shell.lens(n); note(n); return False
        out["from"], out["mark"], out["still"] = a, mark(name), not moves
        same = lambda d: d and all(d[k] == out[k] for k in ("from", "focal", "haperture", "place"))
        if before and before.get("cam") == name and not same(before): n["cam_rev"].setValue(int(n["cam_rev"].value()) + 1)          # solved smoke is out of date
        n["cam_live"].setValue(False); n["cam_data"].setValue(elements.pack(out)); wear(n, out); shell.lens(n); shell.camera_note(n); note(n)
    if before and before.get("cam") == name: lens = [at(before, k, now) for k in LENS]          # it was live in between
    if any(abs(n[k].getValueAt(now) - v) > 1e-6 for k, v in zip(LENS, lens)): c.refit(n)
    return True


def _last(n):
    import cbb_object_elements as elements
    return elements.data(n, "cam") if n["cam_data"].value() else None


def switch(n):
    """The live box was ticked or unticked."""
    import cbb_object as c, cbb_object_shell as shell
    name = n["cam_link"].value()
    if not name: return note(n)
    if not live(n): return read(n)
    with c._Quiet(n), c._NoUndo(): link(n, name); shell.lens(n); shell.camera_note(n); note(n)


def news(n):
    """Why the camera should be read again, or nothing."""
    d = held(n)
    if not d or lost(n): return ""
    if d["mark"] != mark(plugged.camera_name(n)): return "The camera has changed since it was read."
    a, b = span(n)
    if not d["still"] and (a < d["from"] or b > d["from"] + len(d["place"]) - 1): return "The script is longer than when the camera was read."
    return ""


def note(n):
    """The line at the top of the Camera tab."""
    if not n.knob("cam_state"): return
    lens_note(n)
    name = n["cam_link"].value(); d = held(n); why = news(n) if d else ""
    if not name: text = "No camera plugged in.<br>If you have one, plug it into cam before you pose the gun: its lens decides where the gun sits."
    elif why: text = "<b><font color='#ffa000'>OUT OF DATE</font></b>  %s Press Update camera." % why
    elif d: text = "Using %s%s, read and kept.%s" % (name, "" if plugged.wired(n) else ", registered with this plate (it has been deleted)" if lost(n) else ", registered with this plate", " It doesn't move." if d["still"] else " Frames %d to %d." % (d["from"], d["from"] + len(d["place"]) - 1))
    else: text = "<font color='#ffa000'>LIVE</font>  Following %s as you change it. This can be slow, so untick live when you are done." % name
    if n["cam_state"].value() != text: n["cam_state"].setValue(text)
    for k, on in (("cam_live", bool(name)), ("b_cam_read", bool(name))):
        if n[k].enabled() != on: n[k].setEnabled(on)


def sheet(n):
    """What the lens sheet in CBB Buddy says for this node's plate: {focal, sensor, name, unsure}, or {}. Another CBB tool may have brought in an older cbb_shot, which has no lens sheet."""
    if "." in n.fullName() or not hasattr(shot, "lens_for"): return {}
    d = shot.lens_for(n.name()); return d


def to_set(d):
    """The sheet's numbers, by the slider they go in."""
    return dict([("focal", float(d["focal"]))] if d.get("focal") else [], **({"haperture": float(d["sensor"][0])} if d.get("sensor") else {}))


def lens_note(n):
    """The line beside Use the lens sheet. Nothing is changed until the artist presses it, and a camera always wins."""
    if not n.knob("lens_say"): return
    d = {} if n["cam_link"].value() else sheet(n); to = to_set(d); text = " "; check = [w for q, w in (("focal", "focal length"), ("sensor", "sensor size")) if q in (d.get("unsure") or [])]
    if to:
        nums = " and ".join((["%g mm" % to["focal"]] if "focal" in to else []) + (["a %g mm wide sensor" % to["haperture"]] if "haperture" in to else [])); same = all(not n[k].isAnimated() and abs(n[k].value() - v) < .005 for k, v in to.items())
        text = ("Using CBB Buddy's lens sheet: %s." if same else "CBB Buddy's lens sheet says %s.") % nums
        if "haperture" in to: text += "<br>That width is only right if the plate isn't cropped."
        if check: text += "<br><font color='#ffa000'>Check on the sheet:</font> %s." % ", ".join(check)
    elif check: text = "<font color='#ffa000'>CBB Buddy's lens sheet needs checking first:</font> %s." % ", ".join(check)
    elif n["cam_link"].value(): text = "The lens comes from your camera."
    if n["lens_say"].value() != text: n["lens_say"].setValue(text)
    if n["b_lens_sheet"].enabled() != bool(to): n["b_lens_sheet"].setEnabled(bool(to))


def use_sheet(n):
    """Put the lens sheet's numbers in the sliders. One undo takes them back."""
    import cbb_object as c
    if n["cam_link"].value(): return nuke.message("The lens comes from your camera, so the lens sheet isn't needed.")
    to = to_set(sheet(n))
    if not to: return nuke.message("There's no focal length or sensor size on the lens sheet for this plate.")
    if any(n[k].isAnimated() for k in to) and not nuke.ask("The lens on this node is keyed. Replace the keys with the lens sheet's numbers?"): return
    nuke.Undo.begin("Use the lens sheet")
    try:
        with c._Quiet(n):
            for k, v in to.items(): n[k].clearAnimated(); n[k].setValue(v)
    finally: nuke.Undo.end()
    c.refit(n)
    with c._Quiet(n), c._NoUndo(): lens_note(n)


def heard():
    """A plate or its camera was registered or changed: every MuzzleSmith here takes a fresh look."""
    import cbb_object as c
    for name in (nuke.tcl("in root {set o {}; foreach q [nodes] {if {[exists $q.cam_data] && [exists $q.fl_status]} {lappend o [value $q.name]}}; set o}") or "").split(): c.link(nuke.toNode(name))


def lost(n):
    """The camera registered with this plate has been deleted, but what was read from it is still here."""
    if not n.knob("cam_data") or live(n) or not n["cam_link"].value() or not n["cam_data"].value() or "." in n.fullName() or plugged.camera_name(n): return False
    got = shot.plate_of(n.name()); return bool(got and any(x["type"] == "Camera Track" and x.get("name") for x in got[1]["items"]))


def name(n): return plugged.camera_name(n) or ("root." + n["cam_link"].value() if lost(n) else "")


def keep(node, mark):
    """An updated node stays registered."""
    if not mark: return
    if nuke.tcl("exists root.%s.%s" % (node, shot.MARK)) != "1": nuke.tcl("in root.%s {addUserKnob {1 %s +INVISIBLE}}" % (node, shot.MARK))
    nuke.tcl("knob root.%s.%s %s" % (node, shot.MARK, mark))


def feeds(n):
    """The dot that brings in the registered depth, if that is what is plugged into depth."""
    q = plugged.up("root." + n.fullName(), 5); return q[5:] if q and nuke.tcl("exists %s.cbb_feed" % q) == "1" else ""


def feed(n):
    """Take the depth from the plate this node works on, through a dot with a hidden wire. A depth pass the artist plugged in is left alone."""
    import cbb_object as c
    if "." in n.fullName() or not n.knob("li_spread"): return
    dot = feeds(n); want = shot.depth_for(n.name())
    if plugged.has(n, 5) and not dot or not want and not dot: return
    now = plugged.up("root." + dot, 0)[5:] if dot else ""
    ask = "root.%s.away" % want; away = (nuke.tcl("value " + ask) in ("1", "true") and "Bright" or "Dark") if want and nuke.tcl("exists " + ask) == "1" else ""
    said, own = ((nuke.tcl("value root.%s.cbb_feed" % dot) or "").split() + ["-", n["li_kind"].value(), ""])[:2] if dot else ("-", n["li_kind"].value())          # which way round Buddy said it was, and what the artist had before
    guess = away == "Dark" and nuke.tcl("exists root.%s.before" % want) == "1" and nuke.tcl("value root.%s.before" % want) != "own"; wide = 2. if guess else 1.          # depth an AI worked out has the right order but squashes the distances: a face came out 20 cm behind a gun held at arm's length
    if now == want and dot and said == (away or "-") and ((nuke.tcl("value root.%s.cbb_feed" % dot) or "").split() + ["", "", ""])[2] in ("", "%g" % wide): return          # a light that was graded before this was there keeps its look
    with c._Quiet(n), c._NoUndo():
        n["li_spread"].setValue(wide)
        if not want: n["li_kind"].setValue(own); n.setInput(5, None); nuke.tcl("delete root.%s" % dot); return
        if not dot:
            i = 1
            while nuke.exists("CBB_Depth_in%d" % i): i += 1
            dot = "CBB_Depth_in%d" % i
            nuke.tcl("in root {Dot {inputs 0 name %s hide_input true selected false label { depth} xpos %d ypos %d addUserKnob {20 User} addUserKnob {1 cbb_feed +INVISIBLE}}}" % (dot, n.xpos() + 130, n.ypos() - 30))
        nuke.tcl("in root {input %s 0 %s}" % (dot, want)); n.setInput(5, nuke.toNode(dot))
        n["li_kind"].setValue(away or own); nuke.tcl("knob root.%s.cbb_feed {%s %s %g}" % (dot, away or "-", own, wide))
