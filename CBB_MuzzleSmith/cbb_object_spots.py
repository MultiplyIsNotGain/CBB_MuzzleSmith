"""CBB MuzzleSmith - the two spots on the object that things come out of: the muzzle and the ejection port.

Each has a place and a turn, on the object at size 1. The library gives them, and an artist can move them in Nuke's 3D view."""
import os

import nuke

import cbb_object_input as plugged
import cbb_object_pose as pose
import cbb_object_view as view

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = {"muzzle": [-1, 0, 0], "eject": [0, 0, -1]}        # the way each marker's arrow goes before it is turned
_due = set()


def whose(n): return "geo%d" % n["other_end"].value() if plugged.has(n, 2) else n["object"].value()


def long_side(n):
    import cbb_object as c
    V = c.mesh(n)[0]; box = [(min(q), max(q)) for q in zip(*V)]; a = max(range(3), key=lambda i: box[i][1] - box[i][0]); return V, box, a, box[a][1] - box[a][0]


def rest(n):
    """Where they are before anyone moves them."""
    import cbb_object as c
    if not plugged.has(n, 2): d = c.library()[n["object"].value()]; return {"muzzle": [d["muzzle"], d.get("muzzle_turn", [0, 0, 0])], "eject": [d["eject"], d.get("eject_turn", [20, -20, 0])]}
    V, box, a, size = long_side(n); ends = []                        # someone's own model: the barrel is the thinner end of its longest side
    for k in (0, 1):
        q = [p for p in V if abs(p[a] - box[a][k]) < .04 * size]; r = [(min(x), max(x)) for x in zip(*q)]
        at = [(lo + hi) / 2 for lo, hi in r]; at[a] = box[a][k]; ends.append((max(hi - lo for i, (lo, hi) in enumerate(r) if i != a), at, k))
    ends.sort(key=lambda e: e[0]); _, at, k = ends[1 if n["other_end"].value() else 0]
    turn = {(0, 0): [0, 0, 0], (0, 1): [0, 180, 0], (1, 0): [0, 0, 90], (1, 1): [0, 0, -90], (2, 0): [0, -90, 0], (2, 1): [0, 90, 0]}[a, k]
    mid = [(lo + hi) / 2 for lo, hi in box]; R = pose.from_angles(*turn); side = pose.turn(R, [0, 0, -1]); port = [m + s * (hi - lo) / 2 for m, s, (lo, hi) in zip(mid, side, box)]
    return {"muzzle": [at, turn], "eject": [port, list(pose.to_angles(pose.mul(R, pose.from_angles(20, -20, 0))))]}


def get(n):
    import cbb_object as c
    d = c.read(n, "spots", "{}"); return {k: d[k] for k in OUT} if d.get("for") == whose(n) else rest(n)


def way(n, k): at, turn = get(n)[k]; return at, pose.turn(pose.from_angles(*turn), OUT[k])


def put(n, k, at, turn):
    import cbb_object as c
    d = dict(get(n)); d[k] = [[round(v, 4) for v in at], [round(v, 4) for v in turn]]; d["for"] = whose(n)
    with c._Quiet(n), c._NoUndo(): c.write(n, "spots", d)


def around(n):
    """The graph this node sits in. A button runs inside its own node, so say where new nodes should go."""
    p = n.fullName().rpartition(".")[0]; return nuke.toNode("root." + p) if p else nuke.root()


def stand(n):
    """The 3D stand that is open for this node, if there is one."""
    g = nuke.toNode("root." + n.fullName() + "_Locators")
    return g if g is not None and g.knob("cbb_for") else None


def pick(g, which):
    """Nuke draws its drag handles on the selected node, so select this marker and not the other."""
    for k in OUT:
        m = nuke.toNode("root.%s.%s" % (g.fullName(), k))
        if m is not None: m.setSelected(k == which)
    nuke.toNode("root.%s.%s" % (g.fullName(), which)).showControlPanel(); view.later(lambda: view.turn_to("ReadGeo", "Transform"))


def show(n, which="muzzle", again=False):
    """Put the object and its two markers in the 3D viewer, with this one ready to be moved."""
    import cbb_object as c
    g, v = stand(n), nuke.activeViewer()
    if g is not None and v and not again:
        q = v.node().input(v.activeInput() or 0)
        if q is not None and q.fullName() == g.fullName() and nuke.toNode("root.%s.%s" % (g.fullName(), which)) is not None: return pick(g, which)
    if not n["geo_file"].value(): raise RuntimeError("Pick an object first.")
    c.mesh(n); old = stand(n); back = "" if old is None else old["back"].value()
    if old is not None: nuke.delete(old)
    size = long_side(n)[3] / 90.; d = get(n); num = lambda q: " ".join("%.5g" % v for v in q); q = lambda p: '"%s"' % p.replace("\\", "/")
    v = nuke.activeViewer(); i = (v.activeInput() or 0) if v else 0
    if v and not back: q0 = v.node().input(i); back = n.fullName() if q0 is None else q0.fullName()
    with c._NoUndo(), around(n):
        g = nuke.nodes.Group(name=n.name() + "_Locators", label="only for moving things.\nEverything is saved on\n" + n.name(), tile_color=0xff8a00ff); g.setXYpos(n.xpos() + 160, n.ypos())
        for k, t in (("cbb_for", n.fullName()), ("back", back)): b = nuke.String_Knob(k, k); g.addKnob(b); b.setValue(t); b.setFlag(nuke.INVISIBLE)
        with g:
            t = ["ReadGeo2 {inputs 0 file %s name Object display wireframe selectable false}" % q(n["geo_file"].value())]       # Indie lets Python hold only ten nodes, so these are made without it
            for k, rgb in (("muzzle", "1 .45 0"), ("eject", "0 .7 1")):
                t += ["Constant {inputs 0 color {%s 1} channels rgba name C_%s}" % (rgb, k), "ReadGeo2 {inputs 1 file %s name %s translate {%s} rotate {%s} uniform_scale %.4g display textured}" % (q(os.path.join(HERE, "locators", k + ".obj")), k, num(d[k][0]), num(d[k][1]), size)]
            nuke.tcl("; ".join(t + ["Scene {inputs 3 name All}", "Output {name Output1}"]))
    if not v: return
    with around(n): nuke.connectViewer(i, g); nuke.activeViewer().activateInput(i)
    pick(g, which); view.later(frame, 500)


def frame():
    """Zoom the 3D view to the object."""
    try: nuke.menu("Viewer").findItem("Focus All").invoke()
    except Exception: pass


def look_back(n):
    """The temporary group was deleted by hand, which is fine: give an empty viewer the node to show."""
    v = nuke.activeViewer()
    q = v.node().input(v.activeInput() or 0) if v else None
    if v and (q is None or n.input(0) is not None and q.fullName() == n.input(0).fullName()):
        with around(n): nuke.connectViewer(v.activeInput() or 0, n)


def close(n):
    g = stand(n)
    if g is None: return look_back(n)
    back = nuke.toNode("root." + g["back"].value()); back = n if back is None else back; v = nuke.activeViewer()
    if v:
        i = v.activeInput() or 0
        with around(n): nuke.connectViewer(i, n if back.fullName() == g.fullName() else back)
    import cbb_object as c
    with c._NoUndo(), around(n): nuke.delete(g)
    n.showControlPanel()


def moved():
    """Somebody moved a marker in the 3D view: keep its new place, and shift the flashes with it."""
    k = nuke.thisKnob().name(); m = nuke.thisNode()
    import cbb_object_grade as grade
    if k not in ("translate", "rotate") or m.name() not in OUT and m.name() not in grade.MARKS: return
    g = nuke.toNode("root." + m.fullName().rpartition(".")[0])
    n = nuke.toNode("root." + g["cbb_for"].value()) if g is not None and g.knob("cbb_for") else None
    if n is None or not n.knob("spots"): return
    if m.name() in grade.MARKS: return grade.moved3(n, g, m)
    put(n, m.name(), m["translate"].value(), m["rotate"].value())
    if n.fullName() not in _due: _due.add(n.fullName()); view.later(lambda name=n.fullName(): again(name), 250)


def again(name):
    import cbb_object as c, cbb_object_flash as flash
    _due.discard(name); n = nuke.toNode("root." + name)
    if n is None or not flash.shots(n): return
    with c._Quiet(n), c._NoUndo():
        try: flash.solve(n, flash.shots(n)); flash.check(n)
        except RuntimeError as e: flash.say(n, str(e))
