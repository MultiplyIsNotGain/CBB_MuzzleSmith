"""CBB MuzzleSmith - match the smoke, the cases and the flash to the shot. Plain measuring: it looks at the light in the scene, looks at what we drew, and sets the sliders so the two agree.

The scene is the background when there is one, plugged into env or registered in CBB Buddy, and the plate when there isn't."""
import os
import re
import struct
import tempfile

import nuke

import cbb_colour as colour
import cbb_object_input as plugged
import cbb_shot as shot

W, H = 160, 90                                           # plenty for judging light, and quick to read
SMOKE, BRASS = 3.4, 10.4                                 # how bright our white smoke comes out against the usual level of the scene, and the glints on our brass, which mirror the lights themselves. From a shot matched by eye
FLASH = .102                                             # the usual level of the plate the default flash was approved on
LUMA = (.2126, .7152, .0722)


FLAME_SMOKE = .486                                       # how bright the flash's own smoke is against the separate smoke, on that same shot


def lum(p): return sum(a * b for a, b in zip(p, LUMA))
def at(v, q): return v[min(len(v) - 1, int(q * len(v)))]
def near(v, a, b): return max(a, min(b, v))


# ---- the background ----
def feeds(n):
    """The dot that brings in the registered background, if that is what is plugged into env."""
    q = plugged.up("root." + n.fullName(), 4); return q[5:] if q and nuke.tcl("exists %s.cbb_back" % q) == "1" else ""


def gone(n):
    """The registered background it was using has been deleted."""
    dot = feeds(n); return bool(dot) and not plugged.up("root." + dot, 0)


def registered(n):
    """The background registered in CBB Buddy: the newest one that is still there."""
    if "." in n.fullName(): return ""
    rows = shot.data()["plates"]; held = shot.holders() if rows else {}
    for m, p in sorted(rows.items(), key=lambda q: -q[1]["num"]):
        q = shot.find(m, p.get("name", ""), held) if p["type"] == "Plate Background" else ""
        if q and q != n.name(): return q
    return ""


def feed(n):
    """Take the background from CBB Buddy through a dot with a hidden wire. Anything the artist plugged into env is left alone."""
    import cbb_object as c
    if not n.knob("bg_on"): return
    dot, want = feeds(n), registered(n)
    if not plugged.has(n, 4) and want or dot and (not want or plugged.up("root." + dot, 0)[5:] != want):
        with c._Quiet(n), c._NoUndo():
            if not want: n.setInput(4, None); nuke.tcl("delete root.%s" % dot); dot = ""
            else:
                if not dot:
                    i = 1
                    while nuke.exists("CBB_Background_in%d" % i): i += 1
                    dot = "CBB_Background_in%d" % i
                    nuke.tcl("in root {Dot {inputs 0 name %s hide_input true selected false label { background} xpos %d ypos %d addUserKnob {20 User} addUserKnob {1 cbb_back +INVISIBLE}}}" % (dot, n.xpos() + 130, n.ypos() - 60))
                nuke.tcl("in root {input %s 0 %s}" % (dot, want)); n.setInput(4, nuke.toNode(dot))
    on = plugged.has(n, 4)
    if bool(n["bg_on"].value()) != on:
        with c._Quiet(n), c._NoUndo(): n["bg_on"].setValue(on)


def gun_matte(n):
    """A matte of the gun registered in CBB Buddy with this plate. It goes by the name, since a matte of a person would throw the tracking off."""
    got = shot.plate_of(n.name()) if "." not in n.fullName() else None
    if not got: return ""
    held = shot.holders(); kinds = ("Matte High Quality", "Matte Roto", "Matte Outline", "Matte Key", "Matte Draft")
    for x in sorted((x for x in got[1]["items"] if x["type"] in kinds and re.search(r"(?i)gun|rifle|pistol|weapon|revolver|m4|ak", "%s %s" % (x.get("note", ""), x.get("name", "")))), key=lambda x: (kinds.index(x["type"]), -x["num"])):
        q = shot.find(x["node"], x.get("name", ""), held)
        if q and q != n.name(): return q
    return ""


def matte(n):
    """Take the gun's matte from CBB Buddy, if nothing else is plugged into matte, and note whether there is one."""
    import cbb_object as c
    if not n.knob("mt_on"): return
    q = plugged.up("root." + n.fullName(), 1); dot = q[5:] if q and nuke.tcl("exists %s.cbb_matte" % q) == "1" else ""; want = gun_matte(n)
    if want and not q or dot and (not want or plugged.up("root." + dot, 0)[5:] != want):
        with c._Quiet(n), c._NoUndo():
            if not want: n.setInput(1, None); nuke.tcl("delete root.%s" % dot)
            else:
                if not dot:
                    i = 1
                    while nuke.exists("CBB_Matte_in%d" % i): i += 1
                    dot = "CBB_Matte_in%d" % i
                    nuke.tcl("in root {Dot {inputs 0 name %s hide_input true selected false label { gun matte} xpos %d ypos %d addUserKnob {20 User} addUserKnob {1 cbb_matte +INVISIBLE}}}" % (dot, n.xpos() + 130, n.ypos()))
                nuke.tcl("in root {input %s 0 %s}" % (dot, want)); n.setInput(1, nuke.toNode(dot))
    on = plugged.has(n, 1)
    if bool(n["mt_on"].value()) != on:
        with c._Quiet(n), c._NoUndo(): n["mt_on"].setValue(on)


# ---- looking ----
def read(path):
    """Every pixel of an uncompressed half float EXR, as (r, g, b, a)."""
    b = open(path, "rb").read(); i, head = 8, {}
    while b[i]: j = b.index(0, i); k = b.index(0, j + 1); n = struct.unpack("<i", b[k + 1:k + 5])[0]; head[b[i:j].decode()] = b[k + 5:k + 5 + n]; i = k + 5 + n
    i += 1; names, q, c = [], 0, head["channels"]
    while c[q]: j = c.index(0, q); names.append(c[q:j].decode().split(".")[-1].lower()[0]); q = j + 17
    x0, y0, x1, y1 = struct.unpack("<4i", head["dataWindow"]); w, h = x1 - x0 + 1, y1 - y0 + 1; out = []
    for o in struct.unpack("<%dQ" % h, b[i:i + 8 * h]):
        v = struct.unpack("<%de" % (w * len(names)), b[o + 8:o + 8 + 2 * w * len(names)]); rows = {c: v[k * w:(k + 1) * w] for k, c in enumerate(names)}; out += zip(*(rows.get(c, (0.,) * w) for c in "rgba"))
    return [p for p in out if all(-1e4 < v < 1e4 for v in p)]


def look(n, what, frames, size=(W, H)):
    """What one of the nodes inside shows on these frames, made small."""
    got = []
    with tempfile.TemporaryDirectory(prefix="cbb_match_") as d:
        n.begin(); nuke.Undo.disable()          # the helper nodes stay out of the undo list
        try:
            nuke.tcl('Reformat {inputs 0 name CBB_tmp_small type "to box" box_width %d box_height %d box_fixed true resize distort filter impulse}' % size); nuke.tcl("input CBB_tmp_small 0 %s" % what)
            nuke.tcl("Write {inputs 0 name CBB_tmp_look channels rgba file {%s/f%%05d.exr} file_type exr raw true datatype {16 bit half} compression none}" % d.replace("\\", "/")); nuke.tcl("input CBB_tmp_look 0 CBB_tmp_small")
            for f in frames: nuke.tcl("execute CBB_tmp_look %d,%d" % (f, f)); got += read(os.path.join(d, "f%05d.exr" % f))
        finally:
            for k in ("CBB_tmp_look", "CBB_tmp_small"):
                if nuke.exists(k): nuke.tcl("delete %s" % k)
            nuke.Undo.enable(); n.end()
    return got


def round360(n):
    """A 360 picture in env is only for the brass: its brightness has nothing to do with this shot's."""
    q = "root.%s.env" % n.fullName(); w, h = [float(nuke.tcl("value %s.%s" % (q, k))) for k in ("width", "height")]; return abs(w / h - 2) < .02


def screen(n, what):
    """Does the picture it would be matched to look like a greenscreen or bluescreen? A forest or a sea can too, so this only leads to a question."""
    if n["bg_on"].value() and not round360(n): return False
    if what == "sh": lines = __import__("cbb_object_shell").data(n); return bool(lines) and scene(n, int(lines[0][0]), True)
    return scene(n, int(fired(n, what)[0]), True)


def scene(n, f, only=False):
    """The light in the scene on this frame: how bright its light parts and its middle are, and its colour."""
    back = bool(n["bg_on"].value()) and not round360(n); raw = [p[:3] for p in look(n, "env" if back else "plate", [f])]; kind = colour.kind(plugged.up("root." + n.fullName(), 4))[0] if back else __import__("cbb_object").plate_kind(n)[0]
    P = [tuple(max(0., v) for v in p) for p in raw]; P = [p if kind == "linear" else tuple(v ** 2.2 for v in p) for p in P]
    if not P or max(map(lum, P)) <= 1e-5: raise RuntimeError("There's nothing to measure on frame %d. Is the plate plugged in?" % f)
    if only: return not back and sum(p[1] > 1.35 * max(p[0], p[2]) and p[1] > .02 or p[2] > 1.7 * max(p[0], p[1]) and p[2] > .04 for p in P) > .3 * len(P)
    if n.knob("sm_clean") and n["sm_clean"].value():          # the smoke's own light leaves a green or blue screen's colour out, so this does too: see Clean inside Flashes and Smoke
        for i, p in enumerate(P): g = min(p[1], 1.15 * max(p[0], p[2])); b = min(p[2], 1.5 * max(p[0], g)); k = sum(p) / max(p[0] + g + b, 1e-5); P[i] = (p[0] * k, g * k, b * k)
    L = sorted(map(lum, P)); lo, hi = at(L, .35), at(L, .985); s, t = [0., 0., 0.], 0.
    for p in P:          # the colour of the light: from the lighter parts, and mostly the ones with little colour of their own
        l = lum(p)
        if lo <= l <= hi and l > 1e-5: w = 1 / (.08 + (max(p) - min(p)) / max(p)) ** 2; s = [a + w * b / l for a, b in zip(s, p)]; t += w
    s = [v / (t or 1) for v in s]; m = lum(s) or 1.; return dict(light=at(L, .8), usual=(max(1e-5, at(L, .5)) * max(1e-5, at(L, .8))) ** .5, colour=[near(v / m, .4, 2.2) ** .75 for v in s], back=back)


def ours(P, cover):
    """What we drew, without its edges: how bright its light parts are, and its colour."""
    P = [[v / p[3] for v in p[:3]] for p in P if p[3] > cover]
    if len(P) < 12: return None
    P.sort(key=lum); top = P[int(.6 * len(P)):]; s = [sum(p[i] for p in top) / len(top) for i in range(3)]; m = lum(s) or 1e-6; return dict(light=lum(P[int(.8 * len(P))]), colour=[v / m for v in s])


def fired(n, kind):
    import cbb_object_elements as elements
    got = [s["at"] for s in elements.data(n, kind).get("shots", [])]
    if not got: raise RuntimeError("Nothing has been solved yet. Press Solve everything first.")
    return got


# ---- setting ----
def smoke(n):
    was_clean = n["sm_clean"].value()
    if was_clean: return _smoke(n)
    import cbb_object as c
    with c._Quiet(n), c._NoUndo(): n["sm_clean"].setValue(True)          # measured the new way, then set with the rest so one undo takes it all back
    try: S, to = _smoke(n); return S, dict(to, sm_clean=True)
    finally:
        with c._Quiet(n), c._NoUndo(): n["sm_clean"].setValue(False)


def _smoke(n):
    at0 = fired(n, "sm"); f = int(at0[len(at0) // 2]) + 5; S = scene(n, f); was = [n["sm_tint"].value(i) for i in range(3)]; now = n["sm_bright"].value()
    P = ours(look(n, "Smoke", [f], (320, 180)), .12)
    if not P or P["light"] <= 1e-6: raise RuntimeError("The smoke is out of the picture on frame %d, so there's nothing to compare." % f)
    want = min(1., S["usual"] * SMOKE); new = round(near(now * want / P["light"], .1, 3.), 3)
    u = S["usual"]; along = round(near(FLAME_SMOKE * want * (1 + 5.12 * u) / (3.8 * u * new), .1, 10.), 3)          # that smoke is already lit by the scene, so don't dim it twice
    t = [w * a / max(1e-4, b) for w, a, b in zip(was, S["colour"], P["colour"])]; m = lum(t); return S, dict(sm_bright=new, sm_flash=along, sm_tint=[round(near(v / m, .5, 1.8), 3) for v in t])


def cases(n):
    import cbb_object_shell as shell
    d = shell.data(n)
    if not d: raise RuntimeError("Nothing has been solved yet. Press Solve everything first.")
    q = d[len(d) // 2]; best = None
    for k in (2, 4, 1, 6): 
        P = [p for p in look(n, "Shells", [int(q[0]) + k], (960, 540)) if p[3] > .5]
        if best is None or len(P) > len(best[1]): best = (int(q[0]) + k, P)
        if len(best[1]) >= 60: break
    f, P = best; S = scene(n, f); P = ours(P, .5)
    if not P: raise RuntimeError("The cases are too small or out of the picture around frame %d, so there's nothing to compare." % f)
    return S, dict(sh_lightcol=[round(v / max(S["colour"]), 3) for v in S["colour"]], sh_level=round(near(n["sh_level"].value() * S["usual"] * BRASS / max(1e-5, P["light"]), .2, 4.), 3))


def flash(n):
    f = int(fired(n, "fl")[0]); S = scene(n, f)          # a dark plate was shot with the lens open, so the same flash comes out brighter in it. Gently: a flame is far brighter than any scene
    return S, dict(fl_bright=round(near(1.5 * (FLASH / S["usual"]) ** .35, .6, 4.), 2))


def match(n, what):
    """One of the Match buttons. One undo takes it back."""
    if what in ("sm", "fl") and not n[what + "_bright"].enabled(): raise RuntimeError("Your own %s passed straight through, so there's nothing to match. Turn off \"pass through my own pictures\" first if you want the sliders to work on them." % ("smoke pictures are" if what == "sm" else "flashes are"))
    S, to = dict(sm=smoke, sh=cases, fl=flash)[what](n)          # all the looking comes first: undo has to be on from start to end of the step
    nuke.Undo.begin("Match the %s to the shot" % dict(sm="smoke", sh="cases", fl="flash")[what])
    try:
        for k, v in to.items(): n[k].setValue(v)
    finally: nuke.Undo.end()
    return "Matched to %s. Adjust the sliders from here." % ("your background" if S["back"] else "the plate")
