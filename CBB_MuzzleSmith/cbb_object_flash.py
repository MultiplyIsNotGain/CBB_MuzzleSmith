"""CBB MuzzleSmith - muzzle flashes: which frames fire, which way the gun faces there, and which flash goes on.

Only the firing frames are worked out and stored, so a long shot with five flashes keeps five answers."""
import math
import os
import re

import nuke

import cbb_object_camera as camera
import cbb_object_elements as elements
import cbb_object_input as plugged
import cbb_object_pose as pose
import cbb_object_shell as shell
import cbb_object_spots as spots

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = "front", "45 degree", "side"
FIELDS = {"Semi-automatic": ("f_single",), "Burst": ("f_burst", "burst_rounds", "burst_gap"), "Automatic": ("f_auto", "auto_gap")}
KEYED = "shot", "fl_on", "fl_pick", "fl_x", "fl_y", "fl_turn", "fl_flip", "fl_scale"


def frames(mode, text, rounds=3, gap=0):
    """The firing frames. gap is how many empty frames come between two shots, so 1 with a gap of 5 is followed by 7."""
    out = set(); step = max(0, int(gap)) + 1
    for bit in re.split(r"[,;\n]+", text or ""):
        bit = bit.strip()
        if not bit: continue
        m = re.match(r"^(-?\d+)(?:\s*-\s*(-?\d+))?$", bit)
        if not m: raise RuntimeError('"%s" isn\'t a frame%s.' % (bit, " range. Write it like 1-50" if mode == "Automatic" else " number"))
        a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else a
        if mode == "Automatic": out.update(range(min(a, b), max(a, b) + 1, step))
        elif m.group(2): raise RuntimeError("%s is a range. Ranges are for Automatic; here, type single frames separated by commas." % bit)
        elif mode == "Burst": out.update(a + i * step for i in range(max(1, int(rounds))))
        else: out.add(a)
    if not out: raise RuntimeError("Type the frames to fire on first.")
    if len(out) > 5000: raise RuntimeError("That is %d flashes. Please split it up." % len(out))
    return sorted(out)


def muzzle(n):
    """Where the flash comes out of the object, which way it goes, and how long a flash is. All at size 1."""
    at, way = spots.way(n, "muzzle"); return at, way, shell.gun(n).get("flash") or max(18. if not plugged.has(n, 2) else 0., .33 * spots.long_side(n)[3])


def solve_one(n, f, gun=None):
    """The flash on frame f. angle: 0 when the barrel points straight at the camera, 90 side on, 180 straight away."""
    import cbb_object as c
    at, way, long = gun or muzzle(n); s = c.scale(n); P = c.get(n, f); L = c.lens(n, f); at = c.grow(at, s); tip = [a + .02 * long * d for a, d in zip(at, way)]
    p, q = [[u + v for u, v in zip(pose.turn(P[0], x), P[1])] for x in (at, tip)]
    if p[2] > -1e-3: raise RuntimeError("The muzzle is behind the camera on frame %d." % f)
    d = [b - a for a, b in zip(p, q)]; angle = math.degrees(math.acos(max(-1, min(1, -sum(a * b for a, b in zip(p, d)) / (math.hypot(*p) * math.hypot(*d))))))
    side = min(angle, 180 - angle); pick = 0 if side < 22.5 else 1 if side < 67.5 else 2; x, y = pose.see(P, at, L); X, Y = pose.see(P, tip, L); aim = math.degrees(math.atan2(Y - y, X - x)); turn = aim if pick else 0.
    return dict(x=x, y=y, angle=angle, pick=pick, aim=aim, turn=turn, flip=-1 if abs(turn) > 90 else 1, scale=L[0] * long * s[max(range(3), key=lambda i: abs(way[i]))] / -p[2] / 400.)


def fields(n):
    """Show only the boxes that go with the way it fires."""
    mine = FIELDS[n["fire"].value()]
    for ks in FIELDS.values():
        for k in ks:
            if n[k].visible() != (k in mine): n[k].setVisible(k in mine)
    elements.fields(n)
    if n["other_end"].visible() != (plugged.has(n, 2)): n["other_end"].setVisible(plugged.has(n, 2))


def wanted(n):
    m = n["fire"].value()
    if m == "Burst": return frames(m, n["f_burst"].value(), n["burst_rounds"].value(), n["burst_gap"].value())
    if m == "Automatic": return frames(m, n["f_auto"].value(), 1, n["auto_gap"].value())
    return frames(m, n["f_single"].value())


def light(n, fs=None, gun=None):
    """Where the interactive light sits, as the camera sees it, on each firing frame. Cheap, so it also catches up nodes solved before there was a light."""
    import cbb_object as c
    fs = fs or shots(n)
    if not fs: return
    at, way, long = gun or muzzle(n); s = c.scale(n); at = c.grow(at, s); big = long * s[max(range(3), key=lambda i: abs(way[i]))]; rows = []
    for f in fs: P = c.get(n, f); rows.append((f, [a + b for a, b in zip(pose.turn(P[0], at), P[1])], [big * q for q in pose.turn(P[0], way)]))
    for k, i in (("li_m", 1), ("li_d", 2)):
        text = " ".join("{curve K %s}" % " ".join("x%d %.8g" % (r[0], r[i][j]) for r in rows) for j in range(3))
        if n[k].toScript() != text: n[k].fromScript(text)
    size = spots.long_side(n)[3] * max(s) if plugged.has(n, 2) else 30.; n["li_unit"].setValue(100. if size < 3 else .1 if size > 200 else 1.)          # a model of your own can be in metres or millimetres


def solve(n, fs=None):
    import cbb_object as c
    if "v%s," % c.VERSION not in n["version"].value(): raise RuntimeError("This node is from an older version. Choose CBB > Update CBB nodes first. Your work is kept.")
    done = set(c.keys(n)) | set(c.tracked(n))
    if not done: raise RuntimeError("Pose and track the object first, on the Object tab.")
    if camera.name(n):
        k = shell.camera_size(n) if n["cam_auto"].value() else 1
        if k and n["cam_auto"].value():
            with c._Quiet(n): n["cam_size"].setValue(k)
        shell.camera_note(n, not k)
    fs = fs or wanted(n); gun = muzzle(n); got = [(f, solve_one(n, f, gun)) for f in fs]
    made, notes = {}, []
    for k in elements.KINDS:                             # all of it before anything is changed, so a library that is missing changes nothing
        try: made[k], note = elements.solve(n, k, fs, gun)
        except RuntimeError as e:
            if elements.on(n, k): raise
            note = "%s Switched off, so the rest was still solved." % str(e).replace("\n", " ")
        if note: notes.append(note)
    shell.throw(n, fs)                                   # the same goes for the cases
    for k, d in made.items(): elements.write(n, k, d)
    col = {k: [] for k in KEYED}
    for i, (f, d) in enumerate(got):
        for k, v in zip(KEYED, (i + 1, 1, d["pick"], d["x"], d["y"], d["turn"], d["flip"], d["scale"])): col[k].append((f, v))
    on = {fs[0] - 1: 0}
    for f in fs: on[f] = 1; on.setdefault(f + 1, 0)
    col["fl_on"] = sorted(on.items())
    for k in KEYED: n[k].fromScript("{curve K %s}" % " ".join("x%d %.8g" % q for q in col[k]))          # each in one go, so one undo brings the old ones back
    light(n, fs, gun)
    lines = ["Frame %d: %s flash, gun is %d degrees from camera" % (f, KINDS[d["pick"]], round(d["angle"])) for f, d in got[:8]]
    if len(got) > 8: lines.append("and %d more" % (len(got) - 8))
    off = [f for f in fs if f not in done]
    if off: lines.append("No track on %s, so the nearest pose is used there." % ", ".join(map(str, off[:6])) + (" And %d more." % (len(off) - 6) if len(off) > 6 else ""))
    lines += notes + [q for q in [shell.note(n)] if q]; shell.solve(n, fs)
    say(n, "%d flash%s\n%s" % (len(got), "" if len(got) == 1 else "es", "\n".join(lines)))


def clear(n):
    for k in KEYED: n[k].fromScript("0")
    n["sh_data"].setValue("()"); shell.build(n); elements.clear(n)


def say(n, text):
    if n["fl_status"].value() != text: n["fl_status"].setValue(text)


def shots(n): return [int(k.x) for a in n["shot"].animations() if a for k in a.keys()]


def stale(n):
    """Has the track moved since the flashes were worked out?"""
    fs = shots(n)
    if not fs: return False
    near = lambda f, d: math.hypot(d["x"] - n["fl_x"].getValueAt(f), d["y"] - n["fl_y"].getValueAt(f)) < .5 and d["pick"] == n["fl_pick"].getValueAt(f) and abs(d["turn"] - n["fl_turn"].getValueAt(f)) < .5 and abs(d["scale"] / (n["fl_scale"].getValueAt(f) or 1) - 1) < .01
    try: gun = muzzle(n); return not all(near(f, solve_one(n, f, gun)) for f in fs)
    except RuntimeError: return True


BLANK = "Type the frames to fire on, then press Solve everything."
_seen = {}


def asked(n): return tuple(n[k].toScript() for k in ("fire", "f_single", "f_burst", "burst_rounds", "burst_gap", "f_auto", "auto_gap", "shot", "sh_data", "sh_case", "object", "cam_link", "cam_size", "sm_card", "spots", "fl_use", "sm_on", "sh_on", "li_on") + tuple(shell.MOTION) + ("fl_vary",) + (("fl_style",) if n.knob("fl_style") else ()) + tuple(elements.ASK["fl"] + elements.ASK["sm"]) + ("fl_data", "sm_data")) + (plugged.has(n, 5),)


def fits(n):
    shell.fits(n)
    for k in elements.KINDS: elements.build(n, k)


def look(n):
    """Cheap, for every redraw: only check again if something changed behind our back, such as an undo."""
    if n.knob("sm_flag") and n["stage"].value() and _seen.get(n.fullName()) != asked(n): fields(n); fits(n); check(n)


def check(n):
    """The flag by the Solve button: say so when the flashes on screen aren't what the panel asks for. It never solves by itself."""
    if not n.knob("cam_data"): return                        # a node from an older version, not updated yet
    fs = shots(n); why = ""; _seen[n.fullName()] = asked(n)
    if fs: light(n, fs)
    try:
        want = wanted(n)
        if not fs: why = "Not solved yet."
        elif want != fs: why = "The firing settings have changed."
        elif stale(n): why = "The track or the gun has changed."
        elif n["sh_on"].value() and shell.stale(n, fs): why = "The case settings have changed."
        else: why = elements.stale(n)
    except RuntimeError as e: why = str(e) if fs or any(n[k].value() for k in ("f_single", "f_burst", "f_auto")) else ""
    tell = "" if not n["li_on"].value() else "Uses the depth registered with this plate." if camera.feeds(n) else "Uses the depth pass plugged into the depth input." if plugged.has(n, 5) else "<font color='#ffa000'>Nothing is plugged into the depth input, so this is only a soft glow around the muzzle.</font>"
    if n["li_flag"].value() != tell: n["li_flag"].setValue(tell)
    import cbb_object_saved as saved; saved.look(n)
    text = "<b><font color='#ffa000'>OUT OF DATE</font></b>  %s Press Solve everything." % why if why and fs else "<font color='#ffa000'>%s Press Solve everything.</font>" % why if why else "Flashes are up to date." if fs else BLANK
    for k in ("fl_flag", "sm_flag", "sh_flag"):
        if n[k].value() != text: n[k].setValue(text)


def stage(n, on):
    """You went to the Muzzle flashes tab, or came back from it."""
    import cbb_object as c
    with c._Quiet(n), c._NoUndo():
        if bool(n["stage"].value()) != on: n["stage"].setValue(on)
        if on:
            fields(n); fits(n); check(n)
