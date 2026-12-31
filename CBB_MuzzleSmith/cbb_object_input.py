"""CBB MuzzleSmith - models and cameras plugged into the node, from Nuke's older 3D system or the newer one."""
import hashlib
import os
import tempfile

import nuke

import cbb_object_pose as pose
import cbb_shot as shot

KEEP = os.path.join(os.path.expanduser("~"), ".nuke", "CBB_MuzzleSmith_geo")


# Nuke Indie counts every look at another node from Python, and after ten it gives nothing back without stopping. So the
# things we ask often are asked by name, in TCL, which isn't counted.

def up(path, i):
    """The full name of the node plugged into input i of this one, or nothing."""
    q = nuke.tcl("if {[catch {value %s.input%d.name} r]} {return {}} {return $r}" % (path, i)); return "%s.%s" % (path.rsplit(".", 1)[0], q) if q and q != "0" else ""


def has(n, i): return bool(up("root." + n.fullName(), i))


def camera_name(n):
    """The camera plugged into cam, looking up through dots and the like."""
    q = up("root." + n.fullName(), 3)
    for _ in range(50):
        if not q: break
        if nuke.tcl("exists %s.focal" % q) == "1" and nuke.tcl("exists %s.haperture" % q) == "1": return q
        q = up(q, 0)
    q = "" if "." in n.fullName() else shot.camera_for(n.name())          # nothing plugged in: the one registered with this plate
    return "root." + q if q else ""


def wired(n): return has(n, 3)


def camera(n): q = camera_name(n); return _held(q) if q else None


_cams = {}


def _held(name):
    """The camera with this name, looked up once and kept, so it only counts once."""
    try:
        if "root." + _cams[name].fullName() == name: return _cams[name]
    except (KeyError, ValueError): pass
    _cams.clear(); _cams[name] = nuke.toNode(name); return _cams[name]


def _stage(g):
    try: return g.getStage()
    except Exception: return None


def _new(g, f):
    """Points and faces from the newer 3D system, in world space on frame f."""
    from pxr import Usd, UsdGeom
    s = _stage(g); V, F = [], []
    if not s: return V, F
    at = Usd.TimeCode(f); place = UsdGeom.XformCache(at)
    for p in s.Traverse():
        m = UsdGeom.Mesh(p)
        if not m or UsdGeom.Imageable(p).ComputeVisibility(at) == "invisible": continue
        M = place.GetLocalToWorldTransform(p); k = len(V); q = m.GetPointsAttr().Get(at) or []; V += [list(M.Transform(type(M.ExtractTranslation())(*map(float, a)))) for a in q]; i = 0; ids = m.GetFaceVertexIndicesAttr().Get(at) or []
        for c in m.GetFaceVertexCountsAttr().Get(at) or []: F.append([k + a for a in ids[i:i + c]]); i += c
    return V, F


def _is_new(g):
    """Which 3D system this comes from. The older one has no stage, or an empty one."""
    return g.Class().startswith("Geo") or _stage(g) is not None and any(True for _ in _stage(g).Traverse())


def _old(g, folder, first, last):
    """The older 3D system: Nuke writes an OBJ for each frame. Plain TCL, so it works in every Nuke licence."""
    nuke.tcl("WriteGeo {inputs 0 name CBB_tmp_geo file {%s/g%%05d.obj} file_type obj}" % folder.replace("\\", "/"))
    try: nuke.tcl("input CBB_tmp_geo 0 {%s}" % g.fullName().split(".")[-1]); nuke.tcl("execute CBB_tmp_geo %d,%d" % (first, last))
    finally: nuke.tcl("delete CBB_tmp_geo")


def _read(path):
    V, F = [], []
    with open(path, errors="replace") as o:
        for l in o:
            if l.startswith("v "): V.append([float(a) for a in l.split()[1:4]])
            elif l.startswith("f "): q = [int(a.split("/")[0]) for a in l.split()[1:]]; F.append([a - 1 if a > 0 else len(V) + a for a in q])
    return V, F


def frames(g, first, last):
    """(frame, points, faces) for each frame, in world space."""
    if _is_new(g):
        was = nuke.frame()
        try:
            for f in range(first, last + 1): nuke.frame(f); yield (f,) + _new(g, f)
        finally: nuke.frame(was)
    else:
        with nuke.toNode(".".join(g.fullName().split(".")[:-1])) or nuke.root():
            with tempfile.TemporaryDirectory(prefix="cbb_objectgeo_") as d:
                _old(g, d, first, last)
                for f in range(first, last + 1): yield (f,) + _read(os.path.join(d, "g%05d.obj" % f))


def model(g, f):
    """Save the plugged-in model as it is on frame f. Gives the file, and how far it was moved to sit around 0 0 0."""
    _, V, F = next(iter(list(frames(g, f, f))))
    if not V or not F: raise RuntimeError("There is no mesh in what is plugged into geo.")
    lo, hi = [min(q) for q in zip(*V)], [max(q) for q in zip(*V)]; c = [0., 0., 0.] if all(a <= 1e-6 and b >= -1e-6 for a, b in zip(lo, hi)) else [(a + b) / 2 for a, b in zip(lo, hi)]
    text = "".join("v %.6f %.6f %.6f\n" % tuple(a - b for a, b in zip(p, c)) for p in V) + "".join("f %s\n" % " ".join(str(i + 1) for i in q) for q in F)
    os.makedirs(KEEP, exist_ok=True); path = os.path.join(KEEP, hashlib.sha1(text.encode()).hexdigest()[:16] + ".obj")
    if not os.path.exists(path):
        with open(path, "w") as o: o.write(text)
    return path.replace("\\", "/"), V, c


def corner(V, ids):
    """A set of axes fixed to three points of the model."""
    a, b, c = (V[i] for i in ids); unit = lambda v: (lambda L: [x / L for x in v])(sum(x * x for x in v) ** .5); cross = lambda u, v: [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    x = unit([q - p for p, q in zip(a, b)]); z = unit(cross(x, [q - p for p, q in zip(a, c)])); y = cross(z, x); return [list(r) for r in zip(x, y, z)], a


def three(V):
    """Three points of the model, far apart and not in a line."""
    d2 = lambda p, q: sum((x - y) ** 2 for x, y in zip(p, q)); a = max(range(len(V)), key=lambda i: d2(V[i], V[0])); b = max(range(len(V)), key=lambda i: d2(V[i], V[a])); L = d2(V[a], V[b]) or 1.
    def off(i): t = sum((V[i][k] - V[a][k]) * (V[b][k] - V[a][k]) for k in range(3)) / L; return sum((V[i][k] - V[a][k] - t * (V[b][k] - V[a][k])) ** 2 for k in range(3))
    c = max(range(len(V)), key=off)
    if off(c) < 1e-9 * L: raise RuntimeError("The model in geo is flat or empty, so its motion can't be read.")
    return a, b, c


def where(cam, f):
    """The turn and place of the camera with this name on frame f, without any scale."""
    k = _held(cam)["world_matrix"]; return split([k.getValueAt(f, i) for i in range(12)])


def split(m):
    """A matrix as a turn and a place, without its scale."""
    R = [[m[4 * r + c] for c in range(3)] for r in range(3)]; s = [sum(R[r][c] ** 2 for r in range(3)) ** .5 or 1. for c in range(3)]
    return [[R[r][c] / s[c] for c in range(3)] for r in range(3)], [m[3], m[7], m[11]]


def motion(g, cam, first, last, at, tell):
    """Read a finished track: the model's file on frame `at`, and its pose as the camera sees it on every frame."""
    path, V0, mid = model(g, at); ids = three(V0); A, a = corner(V0, ids); T = lambda R: [list(r) for r in zip(*R)]; out = {}
    for f, V, _ in frames(g, first, last):
        if len(V) != len(V0): raise RuntimeError("The model in geo changes its number of points on frame %d, so its motion can't be read." % f)
        B, b = corner(V, ids); R = pose.mul(B, T(A)); t = [p + q for p, q in zip(b, pose.turn(R, [m - x for m, x in zip(mid, a)]))]; C, c = where(cam, f); out[f] = pose.mul(T(C), R), pose.turn(T(C), [p - q for p, q in zip(t, c)]); tell(f)
    return path, out
