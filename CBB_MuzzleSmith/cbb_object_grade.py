"""CBB MuzzleSmith - grade mode: one big case, standing still, over a dimmed plate. Drag a dot to move its light, and Shift+drag to look round the case.

What you see is a small group next to the node, drawn with the same reflections as the real cases. It holds no settings: those are all on the node."""
import math
import os
import tempfile

import nuke

import cbb_object_pose as pose
import cbb_object_spots as spots

HERE = os.path.dirname(os.path.abspath(__file__))
LIGHTS = {1: ("lit_x lit_y lit_z".split(), ("dot_x", "dot_y"), "sh_lightcol", "sh_key", (-.6516, .5923, .4739)),          # the key light: which way it comes from in the world, its spot in the picture, colour, strength, and where it starts
          2: ("rim_x rim_y rim_z".split(), ("rdot_x", "rdot_y"), "rm_col", "rm_key", (.6, .36, -.7144))}                   # the rim light starts behind
PLACE = [k for l in LIGHTS.values() for k in list(l[0]) + list(l[1])]
RING = .475                                              # the ring round the case, in half picture heights. Inside it the light is in front, outside it is behind
FAR = 1.97                                               # as far out as a dot goes. At 2 it would be exactly behind, and which side it was dragged to would be lost
FLIP = lambda R: [list(r) for r in zip(*R)]
_from = {}                                               # where the light was when a drag began


_held = {}


def hold(n, g):
    """Keep this group at hand while a drag lasts, so nothing has to look it up."""
    _held.clear()
    if g is not None: _held[n.fullName()] = g


def stand(n):
    g = _held.get(n.fullName()) if _held else None
    if g is not None:
        try: g.fullName(); return g
        except ValueError: _held.clear()                 # it was deleted
    g = nuke.toNode("root." + n.fullName() + "_Grade"); return g if g is not None and g.knob("cbb_grade") else None


def flight(n):
    """The case in the air on the frame grade mode was opened on, or None: grade mode shows that one, just as the shot's camera sees it."""
    import cbb_object_shell as shell
    g = stand(n); return shell.flying(n, nuke.frame() if g is None else int(g["at"].value())) if n["sh_on"].value() else None


def camera(n):
    """Which way the camera looks to see the case, on the frame grade mode was opened on. A case off to one side is seen at a slant, which moves its highlights. The light stays put in the world, not on the camera."""
    import cbb_object_shell as shell
    g = stand(n); C = shell.world(n, nuke.frame() if g is None else int(g["at"].value()))[0]; q = flight(n)
    if q is None: return C
    x, y, z = q[1]; return pose.mul(C, pose.mul(pose.about("y", math.atan2(-x, -z)), pose.about("x", math.asin(max(-1., min(1., y))))))


def view(n):
    """Which way we are looking in grade mode: the camera's way, swung round the case by Shift+drag."""
    g = stand(n); C = camera(n)
    return C if g is None else pose.mul(C, pose.mul(pose.about("y", g["yaw"].value()), pose.about("x", g["pitch"].value())))


def to_way(x, y):
    """From a spot in the picture to the side the light comes from, as we are looking. The whole ball is laid out flat: the middle is towards us, the ring is side on, and twice as far out is right behind."""
    r = min(FAR, math.hypot(x, y) / RING); q = r if r <= 1 else 2 - r; k = q / (math.hypot(x, y) or 1.); z = math.sqrt(max(0., 1 - q * q)); return [x * k, y * k, z if r <= 1 else -z]


def to_spot(d):
    q = math.hypot(d[0], d[1]); r = q if d[2] >= 0 else 2 - q
    return (0., 0. if d[2] >= 0 else 2 * RING) if q < 1e-6 else (d[0] / q * r * RING, d[1] / q * r * RING)


def sync(n):
    """Put the dots where the lights are, such as after swinging round, an undo or a move to another frame."""
    import cbb_object as c
    back = FLIP(view(n))
    for way, dot, _, _, _ in LIGHTS.values():
        at = to_spot(pose.turn(back, [n[k].value() for k in way]))
        if sum(abs(n[k].value() - v) for k, v in zip(dot, at)) > .004:
            with c._Quiet(n), c._NoUndo():
                for k, v in zip(dot, at): n[k].setValue(v)


def put(n, x, y, which=1):
    """This light goes to this spot in the picture."""
    import cbb_object as c
    way, dot = LIGHTS[which][:2]; r = math.hypot(x, y); k = min(1., FAR * RING / r) if r else 1.; x, y = x * k, y * k
    with c._Quiet(n):
        for q, v in zip(list(dot) + list(way), [x, y] + pose.turn(view(n), to_way(x, y))): n[q].setValue(v)


def reset(n):
    import cbb_object as c
    C = camera(n)
    with c._Quiet(n):
        for way, _, _, _, first in LIGHTS.values():
            for q, v in zip(way, pose.turn(C, first)): n[q].setValue(v)
    sync(n)


def look(n):
    """Set the group's camera, case and gun for the way we are looking."""
    g = stand(n)
    if g is None: return
    V = view(n); C = camera(n); at = pose.turn(V, [0, 0, -56]); q = flight(n); held = pose.to_angles(pose.mul(FLIP(C), q[0])) if q else (20, -55, 12); top = "root." + g.fullName(); G = pose.mul(FLIP(V), C)
    gun = [[float(v) for v in r.split()] for r in g["gun"].value().split(";")]; R = pose.mul(G, [r[:3] for r in gun]); t = pose.turn(G, [r[3] for r in gun])
    cells = lambda M, t: " ".join("{%s}" % " ".join("%.6g" % v for v in list(M[i]) + [t[i]]) for i in range(3)) + " {0 0 0 1}"
    for q, M, t0 in (("Eye", V, [0, 0, 0]), ("Seen", C, at), ("GunSeen", R, [t[0], t[1], t[2] - 7])): nuke.tcl("knob %s.%s.matrix {%s}" % (top, q, cells(M, t0)))
    nuke.tcl("knob %s.Held.rotate {%s}" % (top, " ".join("%.6g" % v for v in held))); sync(n)


def swing(n, g, dx, dy):
    """Shift+drag: go round the case. dx and dy are in picture heights."""
    import cbb_object as c
    with c._NoUndo(): g["yaw"].setValue((g["yaw"].value() - dx * math.pi) % (2 * math.pi)); g["pitch"].setValue(max(-1.55, min(1.55, g["pitch"].value() + dy * math.pi))); look(n)


def face(n):
    """Back to the camera's own view."""
    import cbb_object as c
    g = stand(n)
    if g is None: return show(n)
    _aside.pop(n.fullName(), None)
    with c._NoUndo():
        for k in ("yaw", "pitch", "off_x", "off_y"): g[k].setValue(0)
        look(n)


def listening(v):
    """The node being graded in this viewer, and the group that is on show."""
    if nuke.tcl("exists root.%s" % v.name()) != "1": return None
    top = nuke.tcl("if {[catch {value root.%s.input%d.name} r]} {return {}} {return $r}" % (v.name(), int(v["input_number"].value())))
    if not top or nuke.tcl("exists root.%s.cbb_grade" % top) != "1": return None
    n = nuke.toNode("root." + nuke.tcl("value root.%s.cbb_for" % top)); g = nuke.toNode("root." + top); return (n, g) if n is not None and n.knob("dot_x") else None


_aside = {}


def middle(g): return g.width() / 2. + g["off_x"].value() * g.height() / 2, g.height() / 2. + g["off_y"].value() * g.height() / 2


def inside(g, xy): m = middle(g); return math.hypot(xy[0] - m[0], xy[1] - m[1]) <= RING * g.height() / 2


def push(n, g, dx, dy):
    """Middle-drag: move the case, the ring and the dots out of the way of the plate. dx and dy are in picture heights."""
    import cbb_object as c
    wide = .95 * g.width() / g.height(); x, y = max(-wide, min(wide, g["off_x"].value() + 2 * dx)), max(-.95, min(.95, g["off_y"].value() + 2 * dy)); _aside[n.fullName()] = x, y
    with c._NoUndo(): g["off_x"].setValue(x); g["off_y"].setValue(y)


def grab(n, g, xy, near):
    """The mouse went down here. The dot under it is the one to move. Gives how far off its middle the mouse is, or None on empty picture."""
    (X, Y), H = middle(g), g.height(); on = [i for i, l in LIGHTS.items() if i == 1 or n[l[3]].value() > 0]
    far = {i: math.hypot(X + n[LIGHTS[i][1][0]].value() * H / 2 - xy[0], Y + n[LIGHTS[i][1][1]].value() * H / 2 - xy[1]) for i in on}; i = min(far, key=far.get)
    if far[i] > max(near, .04 * H): return None
    import cbb_object as c
    _from[n.fullName()] = [n[q].value() for q in PLACE]
    with c._NoUndo(): g["which"].setValue(i)
    return X + n[LIGHTS[i][1][0]].value() * H / 2 - xy[0], Y + n[LIGHTS[i][1][1]].value() * H / 2 - xy[1]


def drag(n, g, xy):
    import cbb_object as c
    (X, Y), H = middle(g), g.height()
    with c._NoUndo(): put(n, (xy[0] - X) * 2 / H, (xy[1] - Y) * 2 / H, int(g["which"].value()))


def drop(n):
    """The drag is over: make all of it one step of undo."""
    import cbb_object as c, cbb_object_shell as shell
    was = _from.pop(n.fullName(), None); now = [n[q].value() for q in PLACE]
    if was is None or was == now: return
    def go(v):
        for q, x in zip(PLACE, v): n[q].setValue(x)
    with c._Quiet(n):
        with c._NoUndo(): go(was)
        nuke.Undo.begin("Move the light")
        try: go(now)
        finally: nuke.Undo.end()
    shell.shade_soon(n)


def ask(n, which=1):
    """The button: put the plate on show and wait for a click on the colour. Pressed again, it gives up."""
    if n.input(0) is None: raise RuntimeError("Plug your plate in first.")
    g = stand(n); v = nuke.activeViewer(); q = v.node().input(v.activeInput() or 0) if v else None; on = g is not None and g["picking"].value() == which
    if g is None or q is None or q.fullName() != g.fullName(): show(n); g = stand(n); on = False
    g["picking"].setValue(0 if on else which); g["plain"].setValue(int(not on))


def colour(n, g, xy):
    """The colour of the plate round this spot, as bright as it goes: strength says how bright the light is."""
    p = g.input(0); c = [max(0., p.sample(q, xy[0], xy[1], 9, 9)) for q in ("red", "green", "blue")]; return [q / max(c) for q in c] if max(c) > 1e-5 else None


def pick(n, g, xy, done=False, k=None):
    import cbb_object as o
    k = n[k or LIGHTS[int(g["picking"].value())][2]]; name = n.fullName()
    if name not in _from: _from[name] = k.toScript()
    c = colour(n, g, xy)
    with o._Quiet(n):
        if c and not done:
            with o._NoUndo(): k.setValue(c)
        if done:
            now, was = k.toScript(), _from.pop(name)
            with o._NoUndo(): k.fromScript(was); g["picking"].setValue(0); g["plain"].setValue(0)
            nuke.Undo.begin("Pick the colour")
            try: k.fromScript(now)
            finally: nuke.Undo.end()


def peek(on):
    """Nuke's own eyedropper was turned on or off: while it is on, show the plate with nothing in front of it."""
    v = nuke.activeViewer(); lit = listening(v.node()) if v else None
    if lit and not lit[1]["picking"].value() and lit[1]["plain"].value() != on: lit[1]["plain"].setValue(int(on))


def side(V, T):
    """1 if the model's surfaces face outwards, -1 if they face in. A model that faces in is lit from the wrong side, so its light is put opposite."""
    six = 0.
    for i, j, k in T: (a, b, c), (d, e, f), (g, h, m) = V[i], V[j], V[k]; six += a * (e * m - f * h) - b * (d * m - f * g) + c * (d * h - e * g)
    return -1 if six < 0 else 1


def text(n):
    """The group, filled in for this node and this frame."""
    import cbb_object as c, cbb_object_shell as shell
    f = nuke.frame(); V = c.mesh(n)[0]; s = c.scale(n); R = c.get(n, f)[0]; box = [(min(q), max(q)) for q in zip(*[c.grow(p, s) for p in V])]; size = 2.1 / max(sum((b - a) ** 2 for a, b in box) ** .5, 1e-6)
    at = [-v * size for v in pose.turn(R, [(a + b) / 2 for a, b in box])]; gun = ";".join(" ".join("%.6g" % v for v in [R[i][j] * s[j] * size for j in range(3)] + [at[i]]) for i in range(3))
    with open(n["sh_file"].value()) as o: X = [float(l.split()[1]) for l in o if l.startswith("v ")]
    with open(os.path.join(HERE, "nodes", "CBB_Grade.nk")) as o: t = o.read()
    for a, b in (("@HERE@", HERE.replace("\\", "/")), ("@NODE@", "root." + n.fullName()), ("@FOR@", n.fullName()), ("@NAME@", n.name() + "_Grade"), ("@AT@", "%d" % f), ("@GUN@", gun), ("@SIDE@", "%d" % side(*c.mesh(n))), ("@SIZE@", "%.5g" % (1.9 / (max(X) - min(X))))): t = t.replace(a, b)
    return t


def show(n):
    import cbb_object as c, cbb_object_shell as shell
    if not n["geo_file"].value(): raise RuntimeError("Pick an object first.")
    if spots.stand(n) is not None: spots.close(n)
    if stand3(n) is not None: close(n)
    old = stand(n); v = nuke.activeViewer(); i = (v.activeInput() or 0) if v else 0; back = "" if old is None else old["back"].value()
    if v and not back: q = v.node().input(i); back = n.fullName() if q is None else q.fullName()
    if old is not None:
        with c._NoUndo(), spots.around(n): nuke.delete(old)
    with c._Quiet(n), c._NoUndo(): shell.fits(n)
    p = os.path.join(tempfile.gettempdir(), "cbb_grade_%d.nk" % os.getpid())
    with open(p, "w") as o: o.write(text(n))
    try:
        with c._NoUndo(), spots.around(n):
            nuke.tcl("foreach q [nodes] {knob $q.selected false}"); nuke.nodePaste(p.replace("\\", "/")); g = nuke.selectedNode(); g.setXYpos(n.xpos() + 160, n.ypos() + 40); g["back"].setValue(back); g.setSelected(False)
            for a, b in ((0, 0), (1, 4)): g.setInput(a, n.input(b))
            for k, z in zip(("off_x", "off_y"), _aside.get(n.fullName(), (0, 0))): g[k].setValue(z)
            look(n)
            if v: nuke.connectViewer(i, g); nuke.activeViewer().activateInput(i)
    finally: os.remove(p)


# ---- the 3D view ----

MARKS = {"key_light": 1, "rim_light": 2}
_making = []


def stand3(n):
    g = nuke.toNode("root." + n.fullName() + "_Lights"); return g if g is not None and g.knob("cbb_for") else None


def cells(M, t): return " ".join("{%s}" % " ".join("%.7g" % v for v in list(M[i]) + [t[i]]) for i in range(3)) + " {0 0 0 1}"


def beam(a, b, r):
    """A thin rod from a to b."""
    d = [q - p for p, q in zip(a, b)]; k = math.sqrt(sum(v * v for v in d)) or 1.; x = [v / k for v in d]; u = [0, 1, 0] if abs(x[1]) < .9 else [1, 0, 0]
    cross = lambda p, q: [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]; y = cross(u, x); m = math.sqrt(sum(v * v for v in y)); y = [v / m for v in y]; z = cross(x, y)
    return cells([[d[i], y[i] * r, z[i] * r] for i in range(3)], a)


def three(n):
    """The gun, the case, the camera and the lights in Nuke's own 3D view, as they are on this frame."""
    import cbb_object as c, cbb_object_shell as shell
    if not n["geo_file"].value(): raise RuntimeError("Pick an object first.")
    if spots.stand(n) is not None: spots.close(n)
    if stand(n) is not None or stand3(n) is not None: close(n)
    with c._Quiet(n), c._NoUndo(): shell.fits(n)
    f = nuke.frame(); s = c.scale(n); R, t = c.get(n, f); C, o = shell.world(n, f); T = [a + b for a, b in zip(pose.turn(C, t), o)]; _, at = shell.port(n, f, c.grow(spots.get(n)["eject"][0], s)); W = pose.mul(C, R)
    long = spots.long_side(n)[3] * max(s); v = nuke.activeViewer(); i = (v.activeInput() or 0) if v else 0; back = n.fullName()
    if v and v.node().input(i) is not None: back = v.node().input(i).fullName()
    q = lambda p: '"%s"' % p.replace("\\", "/"); here = lambda z: q(os.path.join(HERE, "locators", z)); num = lambda z: " ".join("%.7g" % k for k in z); top = "root." + n.fullName()
    lines = ["ReadGeo2 {inputs 0 file %s name Gun display solid+wireframe selectable false useMatrix true matrix {%s}}" % (q(n["geo_file"].value()), cells([[W[a][b] * s[b] for b in range(3)] for a in range(3)], T)),
             "ReadGeo2 {inputs 0 file %s name Case display solid+wireframe selectable false useMatrix true matrix {%s}}" % (q(n["sh_file"].value()), cells([[W[a][b] * n["size"].value() * n["sh_size"].value() for b in range(3)] for a in range(3)], at)),
             "Camera2 {inputs 0 name ShotCamera useMatrix true matrix {%s} focal %g haperture %g selectable false}" % (cells(C, o), n["focal"].value(), n["haperture"].value())]; used = 3
    for name, which in MARKS.items():
        way, _, col, key, _ = LIGHTS[which]
        if which == 2 and n[key].value() <= 0: continue
        p = [a + .9 * long * n[k].value() for a, k in zip(at, way)]; hue = " ".join("{max(0,1+(%s.%s.%s/max(.0001,max(%s.%s.r,max(%s.%s.g,%s.%s.b)))-1)*%s.%s)}" % (top, col, z, top, col, top, col, top, col, top, {1: "sh_sat", 2: "rm_sat"}[which]) for z in "rgb")
        lines += ["Constant {inputs 0 color {%s 1} channels rgba name C_%s}" % (hue, name), "ReadGeo2 {inputs 1 file %s name %s translate {%s} uniform_scale %.5g display textured}" % (here("light.obj"), name, num(p), .035 * long),
                  "Constant {inputs 0 color {%s 1} channels rgba name B_%s}" % (hue, name), "ReadGeo2 {inputs 1 file %s name beam_%s display textured selectable false useMatrix true matrix {%s}}" % (here("beam.obj"), name, beam(at, p, .003 * long))]; used += 2
    _making.append(1)
    try:
        with c._NoUndo(), spots.around(n):
            g = nuke.nodes.Group(name=n.name() + "_Lights", label="only for moving the lights.\nEverything is saved on\n" + n.name(), tile_color=0xff8a00ff); g.setXYpos(n.xpos() + 160, n.ypos() + 40)
            for k, z in (("cbb_for", n.fullName()), ("back", back), ("at", num(at)), ("long", "%.7g" % long)): b = nuke.String_Knob(k, k); g.addKnob(b); b.setValue(z); b.setFlag(nuke.INVISIBLE)
            with g: nuke.tcl("; ".join(lines + ["Scene {inputs 0 name All}"] + ["input All %d %s" % (j, z) for j, z in enumerate(["Gun", "Case", "ShotCamera"] + [w + m for m in MARKS if any("name %s " % m in l for l in lines) for w in ("", "beam_")])] + ["Output {inputs 0 name Output1}", "input Output1 0 All"]))
            if v: nuke.connectViewer(i, g); nuke.activeViewer().activateInput(i)
    finally: _making.pop()
    if v:
        import cbb_object_view as view
        m = nuke.toNode("root.%s.key_light" % g.fullName()); m.setSelected(True); m.showControlPanel(); view.later(lambda: view.turn_to("ReadGeo", "Transform")); view.later(spots.frame, 500)


def moved3(n, g, m):
    """A light was moved in the 3D view: keep the side it comes from now."""
    import cbb_object as c, cbb_object_shell as shell
    at = [float(v) for v in g["at"].value().split()]; p = m["translate"].value(); d = [a - b for a, b in zip(p, at)]; k = math.sqrt(sum(v * v for v in d))
    if _making or k < 1e-6: return
    with c._Quiet(n):
        for q, v in zip(LIGHTS[MARKS[m.name()]][0], d): n[q].setValue(v / k)
    nuke.tcl("knob root.%s.beam_%s.matrix {%s}" % (g.fullName(), m.name(), beam(at, p, .003 * float(g["long"].value())))); sync(n); shell.shade_soon(n)


def close(n):
    import cbb_object as c
    g = stand(n) or stand3(n)
    if g is None: return spots.look_back(n)
    back = nuke.toNode("root." + g["back"].value()); v = nuke.activeViewer()
    if v:
        with spots.around(n): nuke.connectViewer(v.activeInput() or 0, n if back is None or back.fullName() == g.fullName() else back)
    with c._NoUndo(), spots.around(n): nuke.delete(g)
