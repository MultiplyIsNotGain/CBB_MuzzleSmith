"""CBB MuzzleSmith - empty cases: one is thrown from the ejection port for each shot, and falls and tumbles in 3D.

Only one line is kept per shot: when it leaves, from where, how fast and which way it spins. Nuke works out the rest, so blur is real."""
import contextlib
import hashlib
import json
import math
import os
import random

import nuke

import cbb_object_camera as camera
import cbb_object_input as plugged
import cbb_object_pose as pose
import cbb_object_spots as spots
import cbb_object_view as view

HERE = os.path.dirname(os.path.abspath(__file__))
MOTION = "sh_speed sh_spread sh_spin sh_gravity sh_inherit sh_delay sh_life sh_seed".split()
KEEP = MOTION + "sh_on sh_case sh_size sh_shutter sh_samples sh_proxy sh_lightcol sh_key sh_soft lit_x lit_y lit_z dot_x dot_y rm_col rm_key rm_soft sh_sat rm_sat rim_x rim_y rim_z rdot_x rdot_y sh_shadow sh_env sh_refl sh_turn sh_polish sh_level sh_tone sh_out sh_hold sh_cut out_what sh_data sh_flag".split()
MOST = 60                                                # cases in the air at once


def cases():
    with open(os.path.join(HERE, "shells", "shells.json")) as o: return json.load(o)


def case(n):
    """The case this gun throws, unless the artist picked another."""
    import cbb_object as c
    want = n["sh_case"].value(); own = "5.56 x 45"
    if not plugged.has(n, 2): own = c.library()[n["object"].value()].get("ammo", own)
    title = own if want.startswith("The gun") else want; return next((s for s in cases() if s["title"] == title), cases()[0])


def gun(n):
    """What the library says about the gun, or nothing for a model of your own."""
    import cbb_object as c
    return {} if plugged.has(n, 2) else c.library()[n["object"].value()]


def note(n):
    """A line about guns that don't throw a case with every shot."""
    if not n["sh_on"].value(): return ""
    how = gun(n).get("ejects"); own = n["sh_case"].value().startswith("The gun")
    if how == "no" and own: return "A revolver keeps its empty cases, so none are thrown. Pick a case on the Shells tab to throw them anyway."
    return "This gun is worked by hand, so each case comes out half a second after its shot." if how == "late" else ""


def world(n, f):
    """Where the camera is on frame f. With no camera plugged in it stays at 0, looking down minus z."""
    got = camera.where(n, f)
    if not got: return [[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0, 0, 0]
    C, q = got; k = n["cam_size"].value() if n.knob("cam_size") else 1.; return C, [k * a for a in q]


def camera_size(n):
    """How many centimetres one unit of the camera is, from the gun, whose real size we know. None if it can't be told.

    With the right size, the camera's own moves and shakes no longer show up in the gun's path. Only sideways moves count:
    how far away the gun is, is the shakiest part of a track. Several gaps between frames have to agree."""
    import cbb_object as c
    cam = camera.name(n); fs = sorted(set(c.tracked(n)) | set(c.keys(n)))
    if not cam or len(fs) < 12: return None
    E = {f: camera.where(n, f) for f in fs}; G = {f: pose.turn(E[f][0], c.get(n, f)[1]) for f in fs}; got = []
    for gap in (1, 2, 4, 8, 16):
        rows = []
        for f in fs:
            if f + gap not in E: continue
            C, o = E[f + gap]; a, b = ([u - v for u, v in zip(p, q)] for p, q in ((G[f + gap], G[f]), (o, E[f][1])))
            rows.append([sum(C[i][j] * v[i] for i in range(3)) for v in (a, b) for j in (0, 1)])
        w = [1.] * len(rows); k = 0.
        for _ in range(40):
            down = sum(q * (r[2] ** 2 + r[3] ** 2) for q, r in zip(w, rows))
            if down < 1e-12: return None
            k = -sum(q * (r[0] * r[2] + r[1] * r[3]) for q, r in zip(w, rows)) / down; w = [1 / max(math.hypot(r[0] + k * r[2], r[1] + k * r[3]), .05) for r in rows]
        got.append(k)
    got.sort(); k = got[len(got) // 2]
    if k <= 0 or sum(k / 1.5 < q < k * 1.5 for q in got) < 4: return None
    return 1. if .8 < k < 1.25 else float("%.3g" % k)


def travel(n):
    """How far the camera goes in this shot, in centimetres: its longest side."""
    import cbb_object as c
    cam = camera.name(n); fs = sorted(set(c.tracked(n)) | set(c.keys(n)))
    if not cam or not fs: return None
    at = [camera.where(n, f)[1] for f in fs[::max(1, len(fs) // 60)] + fs[-1:]]; return n["cam_size"].value() * max(max(q) - min(q) for q in zip(*at))


def camera_note(n, lost=False):
    d = travel(n); on = d is not None
    text = "" if not on else "The camera travels about %s in this shot." % ("%.1f m" % (d / 100) if d >= 100 else "%d cm" % round(d))
    if lost: text += "\nIts size can't be worked out from this gun, so set it by hand: bigger if the smoke slides less than the background."
    if n["cam_note"].value() != text: n["cam_note"].setValue(text)
    for k in "cam_size", "cam_auto":
        if n[k].enabled() != bool(n["cam_link"].value()): n[k].setEnabled(bool(n["cam_link"].value()))


def port(n, f, at):
    import cbb_object as c
    R, t = c.get(n, f); C, q = world(n, f); p = [a + b for a, b in zip(pose.turn(R, at), t)]; return pose.mul(C, R), [a + b for a, b in zip(pose.turn(C, p), q)]


def throw(n, fs):
    """One line per shot, everything in world space and per frame: [start, place, speed, turn, spin, fall]."""
    import cbb_object as c
    how = gun(n).get("ejects")
    if how == "no" and n["sh_case"].value().startswith("The gun"): return []
    fps = float(nuke.root()["fps"].value()) or 24.; late = round(fps / 2) if how == "late" else 0; size = n["size"].value(); s = c.scale(n); at, way = spots.way(n, "eject"); at = c.grow(at, s); out = []
    fall = -981. * n["sh_gravity"].value() / fps ** 2 * size; fast = n["sh_speed"].value() * 100. / fps * size
    for f in fs:
        r = random.Random("%d %d" % (n["sh_seed"].value(), f)); go = f + late + n["sh_delay"].value(); R, p = port(n, go, at); _, was = port(n, go - 1, at)
        d = pose.turn(R, way); u = pose.turn(R, [1, 0, 0]); w = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]]          # somewhere in a cone round the arrow
        a, b = r.uniform(0, 2 * math.pi), math.tan(math.radians(min(80, n["sh_spread"].value()))) * math.sqrt(r.random()); d = [x + b * (math.cos(a) * y + math.sin(a) * z) for x, y, z in zip(d, u, w)]; k = math.hypot(*d)
        push = fast * r.uniform(.88, 1.12) / k; v = [x * push + n["sh_inherit"].value() * (y - z) for x, y, z in zip(d, p, was)]
        turn = pose.to_angles(pose.mul(R, pose.about("x", r.uniform(-.6, .6) - math.pi / 2)))              # it starts along the gun, and tumbles end over end
        spin = 360. * n["sh_spin"].value() / fps * r.uniform(.7, 1.3) * (1 if r.random() < .8 else -1)
        out.append([round(go, 3), [round(x, 4) for x in p], [round(x, 5) for x in v], [round(x, 3) for x in turn], round(spin, 3), round(fall, 6)])
    return out


def data(n): import cbb_object as c; return c.read(n, "sh_data", "[]")


def share(lines, life):
    """Hand the shots out to as few cases as will do. If more than MOST are in the air, the oldest goes early."""
    free = []
    for s in sorted(lines, key=lambda s: s[0]):
        q = next((q for q in free if q[-1][0] + life <= s[0]), None)
        if q is None and len(free) >= MOST: q = min(free, key=lambda q: q[-1][0])
        if q is None: q = []; free.append(q)
        q.append(s)
    return free


ORDER = "l s w g px py pz vx vy vz ox oy oz".split()


@contextlib.contextmanager
def inside(g):
    """Run TCL inside a group, without Python ever holding the group. Gives the function to run it with."""
    yield lambda text: nuke.tcl("in %s {%s}" % (g, text))


@contextlib.contextmanager
def entered(g):
    """Work inside a group in Python, then go back to where we were. Nuke itself would leave us in the group's parent."""
    was = nuke.thisGroup().fullName(); g.begin()
    try: yield
    finally:
        g.end(); (nuke.root() if was == "root" else nuke.toNode("root." + was)).begin()


REACH = 10.                                              # cm from the middle of a case that surely holds all of it


def seen(n, lines, life):
    """Where in the picture the cases are: {frame: (left, bottom, right, top, room around them)}. Frames without any are left out."""
    W, H = n.width(), n.height(); size = n["size"].value(); eyes, out = {}, {}
    def eye(f):
        if f not in eyes: eyes[f] = world(n, f) + (n["focal"].getValueAt(f) / n["haperture"].getValueAt(f) * W,)
        return eyes[f]
    for go, p, v, _, _, fall in lines:
        for f in range(int(math.floor(go)) - 1, int(math.ceil(go + life)) + 2):
            box = None
            for q in (f - 1, f, f + 1):                  # a frame either side, for the blur
                C, o, zoom = eye(q); t = min(max(q - go, 0), life); d = [a + b * t - c for a, b, c in zip(p, v, o)]; d[1] += fall * t * t / 2
                X, Y, Z = (sum(C[i][k] * d[i] for i in range(3)) for k in range(3)); room = REACH * size * zoom / max(-Z, 1e-6)
                if -Z < REACH * size * 1.5: box = (0, 0, W, H, 0) if Z < REACH * size else box; break          # right at the lens: draw it all
                x, y = W / 2. + X / -Z * zoom, H / 2. + Y / -Z * zoom; box = (x, y, x, y, room) if box is None else (min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y), max(box[4], room))
            if box is None or box[2] < -3 * box[4] or box[3] < -3 * box[4] or box[0] > W + 3 * box[4] or box[1] > H + 3 * box[4]: continue
            was = out.get(f); out[f] = box if was is None else tuple(g(a, b) for g, a, b in zip((min, min, max, max, max), was, box))
    return out


def by_gun(n, f, box, deep):
    """Whether the gun could be in front of a case on this frame. If not, there is no need to cut it out, which is slow. deep is how far from the camera the furthest part of the cases is."""
    import cbb_object as c
    s, W = c.scale(n), n.width(); V, T = c.mesh(n); V = [c.grow(p, s) for p in V]; room = .45 * box[4] * max(1, n["sh_size"].value()) + .01 * W          # the longest case is under 9 of the 20 cm that box[4] allows for
    l, b, r, t = box[0] - room, box[1] - room, box[2] + room, box[3] + room
    for q in (f - 1, f, f + 1):
        P, L = c.get(n, q), c.lens(n, q); X = []
        for p in V:
            z = -(pose.turn(P[0], p)[2] + P[1][2])
            if z <= 1e-3: return True
            X.append(tuple(pose.see(P, p, L)[:2]) + (z,))
        for i, j, k in T:                                # each face of the gun, by the box round it
            A, B, C = X[i], X[j], X[k]
            if min(A[2], B[2], C[2]) < deep and min(A[0], B[0], C[0]) < r and max(A[0], B[0], C[0]) > l and min(A[1], B[1], C[1]) < t and max(A[1], B[1], C[1]) > b: return True
    return False


def behind(n, f, line, life, gun):
    """Whether this case is further from the camera than the gun is, where it is in the picture. gun keeps what was worked out for a frame."""
    import cbb_object as c
    go, p, v, _, _, fall = line; t = min(max(f - go, 0), life); C, o = world(n, f); d = [a + b * t - q for a, b, q in zip(p, v, o)]; d[1] += fall * t * t / 2
    X, Y, Z = (sum(C[i][k] * d[i] for i in range(3)) for k in range(3))
    if f not in gun: s = c.scale(n); P = c.get(n, f); gun[f] = [(a / max(-z, 1e-3), b / max(-z, 1e-3), -z) for a, b, z in ([a + b for a, b in zip(pose.turn(P[0], c.grow(q, s)), P[1])] for q in c.mesh(n)[0])]
    near = sorted(gun[f], key=lambda q: (q[0] - X / max(-Z, 1e-3)) ** 2 + (q[1] - Y / max(-Z, 1e-3)) ** 2)[:24]          # the parts of the gun closest to it in the picture
    return int(-Z > (min(q[2] for q in near) + max(q[2] for q in near)) / 2) if near else 0


def streak(n, lines, life, f):
    """How far the cases go in the picture in one whole frame, in pixels, with the ends swinging round, and how far off the furthest part of them is."""
    W = n.width(); size = n["size"].value(); far = deep = 0.
    for go, p, v, _, spin, fall in lines:
        if not go - 2 <= f <= go + life + 2: continue
        spots = []
        for q in (f - 1, f, f + 1):
            C, o = world(n, q); zoom = n["focal"].getValueAt(q) / n["haperture"].getValueAt(q) * W; t = min(max(q - go, 0), life); d = [a + b * t - c for a, b, c in zip(p, v, o)]; d[1] += fall * t * t / 2
            X, Y, Z = (sum(C[i][k] * d[i] for i in range(3)) for k in range(3)); z = max(-Z, REACH * size); spots.append((X / z * zoom, Y / z * zoom, zoom / z)); deep = max(deep, -Z + REACH * size * max(1, n["sh_size"].value()))
        swing = math.radians(min(abs(spin), 720)) * 3.5 * size * max(1, n["sh_size"].value()) * max(s[2] for s in spots)
        far = max(far, swing + max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(spots, spots[1:])))
    return far, deep


def flying(n, f, lines=None):
    """The newest case in the picture on frame f: which way it is turned in the world, and the way from the camera to it, as the camera has it. None if there isn't one."""
    life = max(1., n["sh_life"].value()); C, o = world(n, f); wide = n["haperture"].getValueAt(f) / n["focal"].getValueAt(f) / 2
    for go, p, v, turn, spin, fall in sorted(data(n) if lines is None else lines, key=lambda s: -s[0]):
        if not go <= f < go + life: continue
        t = f - go; d = [a + b * t - c for a, b, c in zip(p, v, o)]; d[1] += fall * t * t / 2; X, Y, Z = pose.turn([list(r) for r in zip(*C)], d)
        if Z >= 0 or abs(X) > -Z * wide * 1.1 or abs(Y) > -Z * wide * 1.1 * n.height() / n.width(): continue
        k = math.hypot(X, Y, Z); return pose.from_angles(turn[0], turn[1], turn[2] + spin * t), [X / k, Y / k, Z / k]
    return None


def gate(n, g, lines, life):
    """Draw brass only on the frames that have some, and only where it is: every other frame costs nothing."""
    if nuke.tcl("exists %s.air" % g) != "1": return
    box = seen(n, lines, life); nuke.tcl("; ".join("knob %s.%s 0" % (g, k) for k in ("air", "box_l", "box_b", "box_r", "box_t", "near", "look_x", "look_y", "look_z", "guns", "path")))
    if not box: return
    on = sorted(set(box) | {f + 1 for f in box} | {min(box) - 1}); nuke.tcl("knob %s.air {{curve K %s}}" % (g, " ".join("x%d %d" % (f, f in box) for f in on if f in box and f - 1 not in box or f not in box)))
    for i, k in enumerate(("box_l", "box_b", "box_r", "box_t", "near")): nuke.tcl("knob %s.%s {{curve K %s}}" % (g, k, " ".join("x%d %.1f" % (f, box[f][i]) for f in sorted(box))))
    nuke.tcl("knob %s.model %s" % (g, "near" if max(b[4] for b in box.values()) * n["sh_size"].value() > 600 else "fast"))          # past this the corners of the simple one would show
    ways = {f: streak(n, lines, life, f) for f in sorted(box)}
    nuke.tcl("knob %s.path {{curve K %s}}" % (g, " ".join("x%d %.1f" % (f, ways[f][0]) for f in ways))); nuke.tcl("knob %s.guns {{curve K %s}}" % (g, " ".join("x%d %d" % (f, by_gun(n, f, box[f], ways[f][1])) for f in ways)))
    looks = {}
    for f in sorted(box):
        q = flying(n, f, lines); looks[f] = pose.turn(world(n, f)[0], [-v for v in q[1]] if q else [0, 0, 1])
    for i, k in enumerate(("look_x", "look_y", "look_z")): nuke.tcl("knob %s.%s {{curve K %s}}" % (g, k, " ".join("x%d %.5f" % (f, looks[f][i]) for f in looks)))


def brass(do, i, x, y):
    """The picture that goes on a case: what each spot of it mirrors to the camera. It holds 16 moments of the frame, 8 across and 2 up, so the reflections turn with the case through the motion blur. A case has its own, so the gun can shade one and not the next.
    Nuke's own way is an Environment node, but that crashes now and then with motion blur. Nothing here asks a 3D node where it is, only the case's own numbers."""
    c = "Case%d." % i; knob = lambda k, v: "addUserKnob {7 %s} %s {{%s}}" % (k, k, v); tile = "(floor(x/256)+8*floor(y/64))"
    around = "((x%256+.5)/256-.03)/.94*2*pi"; tilt = "((y%64-5)/52-.5)*pi"          # the edges of each part run on a little, so its neighbour never shows
    own = " ".join([knob(w + q, "%s(%so%s*pi/180)" % (w, c, q)) for w in ("sin", "cos") for q in "xy"] + [knob("from", c + "oz*pi/180"), knob("spin", c + "w*pi/180"), knob("start", c + "s")])
    do("Constant {inputs 0 name Blank%d format {2048 128 0 0 2048 128 1 cbb_blur}}" % i)
    do("Expression {inputs 0 name Face%d addUserKnob {20 User} %s temp_name0 at temp_expr0 {frame-start+%s/16-(%s>=8)} temp_name1 la temp_expr1 {%s} temp_name2 nx temp_expr2 {sin(la)*cos(from+spin*at)-cos(la)*sin(%s)*sin(from+spin*at)} temp_name3 ny temp_expr3 {sin(la)*sin(from+spin*at)+cos(la)*sin(%s)*cos(from+spin*at)} "
       "expr0 {cosy*nx+siny*(sinx*ny+cosx*cos(la)*cos(%s))} expr1 {cosx*ny-sinx*cos(la)*cos(%s)} expr2 {-siny*nx+cosy*(sinx*ny+cosx*cos(la)*cos(%s))} expr3 at}" % ((i, own, tile, tile, tilt) + (around,) * 5))          # which way it faces, and when
    own = " ".join([knob("p" + q, "ShellCam.matrix.%d-%sp%s" % (k, c, q)) for q, k in (("x", 3), ("y", 7), ("z", 11))] + [knob("v" + q, "%sv%s" % (c, q)) for q in "xyz"] + [knob("fall", c + "g/2")])
    k = "2*(r*ex+g*ey+b*ez)/away"
    do("Expression {inputs 0 name Way%d addUserKnob {20 User} %s temp_name0 ex temp_expr0 {px-vx*a} temp_name1 ey temp_expr1 {py-vy*a-fall*a*a} temp_name2 ez temp_expr2 {pz-vz*a} temp_name3 away temp_expr3 {sqrt(ex*ex+ey*ey+ez*ez)} "
       "expr0 {atan2(%s*r-ex/away,-(%s*b-ez/away))/(2*pi)+.5} expr1 {asin(clamp(%s*g-ey/away,-1,1))/pi+.5} expr2 0 expr3 1}" % (i, own, k, k, k))          # where that mirrors to, in the 360 picture
    do("STMap {inputs 0 name Skin%d uv rgb channels all}; Multiply {inputs 0 name Shine%d channels all value {{Case%d.lit}}}; Expression {inputs 0 name Side%d channel0 {-shells.red -shells.green -shells.blue shells.alpha} expr0 {Case%d.behind} channel1 none channel2 none channel3 none}; ApplyMaterial {inputs 0 name Coat%d}" % ((i,) * 6))
    do("input Case%d 0 Moment; input Face%d 0 Blank%d; input Way%d 0 Face%d; input Skin%d 0 Maps; input Skin%d 1 Way%d; input Shine%d 0 Skin%d; input Coat%d 0 Case%d; input Side%d 0 Shine%d; input Coat%d 1 Side%d; input Cases %d Coat%d" % ((i,) * 18))
    for j, q in enumerate(("Blank", "Face", "Way", "Skin", "Shine", "Side")): do("knob %s%d.xpos %d; knob %s%d.ypos %d" % (q, i, x - 900 + 110 * j, q, i, y - 1200))
    do("knob Coat%d.xpos %d; knob Coat%d.ypos %d" % (i, x, i, y + 50))


def build(n, again=False):
    """Set the cases in the node's own 3D scene to match what was solved."""
    import cbb_object as c
    text = n["sh_data"].value(); life = max(1., n["sh_life"].value()); mark = hashlib.sha1(("%s %s %s %s %s" % (text, life, n["focal"].value(), n["haperture"].value(), n["size"].value())).encode()).hexdigest()
    g = "root.%s.Shells" % n.fullName()
    if nuke.tcl("exists %s.model" % g) != "1" or not again and nuke.tcl("value %s.made" % g) == mark: return
    rows = share(data(n), life); guns = {}
    with inside(g) as do:                                # all in TCL: Indie lets Python touch only ten nodes
        have = int(float(nuke.tcl("value %s.cases" % g))); alive = "(frame>=s&&frame<s+l)"
        for i in range(have, len(rows)):
            own = " ".join("addUserKnob {7 %s}" % k for k in ORDER) + " addUserKnob {7 lit} lit 1 addUserKnob {7 behind} behind 0"
            do("TransformGeo {inputs 0 name Case%d rot_order ZXY addUserKnob {20 User} %s "
                     "translate {{%s?px+vx*(frame-s):0} {%s?py+vy*(frame-s)+g*(frame-s)*(frame-s)/2:0} {%s?pz+vz*(frame-s):1e6}} "
                     "rotate {{ox} {oy} {oz+w*(frame-s)}} uniform_scale {{%s?parent.parent.sh_size*parent.parent.size:.0001}} xpos %d ypos %d}" % (i, own, alive, alive, alive, alive, -780 - 110 * (i % 7), -40 - 130 * (i // 7)))
            brass(do, i, -780 - 110 * (i % 7), 10 - 130 * (i // 7))
        for i in range(max(have, len(rows))):
            q = rows[i] if i < len(rows) else []; do("knob Case%d.l %g" % (i, life if q else 0))
            if not q: continue
            do("knob Case%d.behind {{curve K %s}}" % (i, " ".join("x%d %d" % (f, v) for f, v in sorted({f: behind(n, f, s, life, guns) for s in q for f in range(int(math.floor(s[0])), int(math.ceil(s[0] + life)) + 1)}.items()))))
            flat = [[s[0], s[4], s[5]] + s[1] + s[2] + s[3] for s in q]
            for j, k in enumerate(ORDER[1:]): do("knob Case%d.%s {{curve K %s}}" % (i, k, " ".join("x%g %.7g" % (d[0], d[j]) for d in flat)))
        gate(n, g, data(n), life); nuke.tcl("knob %s.cases %d; knob %s.made %s" % (g, max(have, len(rows)), g, mark))
    shade(n, True)
    lens(n)


_shades, _waiting = {}, set()


def shade_key(n): return "%s %s" % (n["sh_data"].value(), [round(n[k].value(), 4) for k in ("lit_x", "lit_y", "lit_z", "sh_soft", "sh_key", "rim_x", "rim_y", "rim_z", "rm_soft", "rm_key", "sh_refl", "sh_shadow", "sh_life")])


def shade_soon(n):
    """The light may have moved. Work out the gun's shadow again a moment after it stops."""
    name = n.fullName()
    if not n.knob("sh_shadow") or name in _waiting or not data(n) or _shades.get(name) == shade_key(n): return
    if not nuke.GUI: return shade(n)
    _waiting.add(name)
    def go(was):
        m = nuke.toNode("root." + name)
        if m is None: _waiting.discard(name); return
        now = shade_key(m)
        if now != was: return view.later(lambda: go(now), 200)          # still being dragged
        _waiting.discard(name)
        try: shade(m)
        except Exception as e: nuke.tprint("CBB MuzzleSmith: %s" % e)
    view.later(lambda k=shade_key(n): go(k), 200)


def hidden(o, rays, V, T, near):
    """How much of the light the gun keeps from this spot, 0 to 1. Everything is in the gun's own space; near is how close a surface has to be to be let off, as a case starts inside the port."""
    n = 0
    for d in rays:
        for i, j, k in T:                                # does this ray go through this triangle?
            a, b, c = V[i], V[j], V[k]; e = b[0] - a[0], b[1] - a[1], b[2] - a[2]; g = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            h = d[1] * g[2] - d[2] * g[1], d[2] * g[0] - d[0] * g[2], d[0] * g[1] - d[1] * g[0]; q = e[0] * h[0] + e[1] * h[1] + e[2] * h[2]
            if -1e-9 < q < 1e-9: continue
            s = o[0] - a[0], o[1] - a[1], o[2] - a[2]; u = (s[0] * h[0] + s[1] * h[1] + s[2] * h[2]) / q
            if u < 0 or u > 1: continue
            r = s[1] * e[2] - s[2] * e[1], s[2] * e[0] - s[0] * e[2], s[0] * e[1] - s[1] * e[0]; v = (d[0] * r[0] + d[1] * r[1] + d[2] * r[2]) / q
            if v < 0 or u + v > 1: continue
            if (g[0] * r[0] + g[1] * r[1] + g[2] * r[2]) / q > near: n += 1; break
    return n / float(len(rays))


def shade(n, again=False):
    """Darken each case on the frames where the gun is between it and the light. Only near the gun: further off it makes no odds."""
    import cbb_object as c
    key = shade_key(n); name = n.fullName(); g = "root.%s.Shells" % name
    if not again and _shades.get(name) == key: return
    _shades[name] = key; lines = data(n); life = max(1., n["sh_life"].value()); dark = min(1, max(0, n["sh_shadow"].value())); lamps = [([n[w + k].value() for k in "xyz"], n[soft].value(), max(0, n[key].value())) for w, soft, key in (("lit_", "sh_soft", "sh_key"), ("rim_", "rm_soft", "rm_key"))]; lamps = [l for l in lamps if l[2] > 0]; total = sum(l[2] for l in lamps) + .15 * max(0, n["sh_refl"].value())
    if nuke.tcl("exists %s.Case0.lit" % g) != "1": return
    if len(share(lines, life)) > int(float(nuke.tcl("value %s.cases" % g))): return _shades.pop(name)          # the cases aren't built yet, and building them comes back here
    V, T = c.mesh(n); s = c.scale(n); V = [c.grow(p, s) for p in V]; mid = [(min(q) + max(q)) / 2 for q in zip(*V)]; reach = 1.2 * max(max(q) - min(q) for q in zip(*V)); size = n["size"].value()
    cross = lambda a, b: [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; back = lambda R: [list(r) for r in zip(*R)]; guns, beams = {}, []
    for L, soft, bright in lamps:                        # a few rays for each light, spread as wide as it is soft
        X = cross(L, [0, 1, 0] if abs(L[1]) < .9 else [1, 0, 0]); k = math.hypot(*X) or 1.; X = [v / k for v in X]; Y = cross(L, X); wide = .12 + .5 * soft
        beams.append(([L] + [[l + wide * (math.cos(a) * x + math.sin(a) * y) for l, x, y in zip(L, X, Y)] for a in (0, 1.047, 2.094, 3.142, 4.189, 5.236)], bright / total))
    def gun_at(f):
        if f not in guns: R, t = c.get(n, f); C, o = world(n, f); guns[f] = back(pose.mul(C, R)), [a + b for a, b in zip(pose.turn(C, t), o)]
        return guns[f]
    with c._NoUndo():
        for i, q in enumerate(share(lines, life)):
            keys = {}
            for go, p, v, _, _, fall in q:
                f = int(math.floor(go)); keys[f - 1] = 1.
                while dark and f <= go + life:
                    t = max(0, f - go); at = [a + b * t for a, b in zip(p, v)]; at[1] += fall * t * t / 2; B, o = gun_at(f); at = pose.turn(B, [a - b for a, b in zip(at, o)])
                    if math.dist(at, mid) > reach: break
                    keys[f] = 1 - dark * sum(share_ * hidden(at, [pose.turn(B, d) for d in rays], V, T, 2. * size) for rays, share_ in beams); f += 1
                keys[f] = 1.
            nuke.tcl("knob %s.Case%d.lit {{curve K %s}}" % (g, i, " ".join("x%d %.3f" % (f, keys[f]) for f in sorted(keys))))


def lens(n):
    """Follow the camera plugged into cam, or stay at 0 without one."""
    name = plugged.camera_name(n); name = name[5:] if name and nuke.tcl("exists %s.world_matrix" % name) == "1" else n["cam_link"].value() if camera.lost(n) else ""; d = camera.held(n) if name else None; sign = "%s %s" % (name, hashlib.sha1(n["cam_data"].value().encode()).hexdigest()[:12]) if d else name
    for q in ("ShellCam", "GunWorld"):                   # TCL again, for the ten node limit
        t = "root.%s.Shells.%s" % (n.fullName(), q)
        if nuke.tcl("value %s.follows" % t) == sign: continue
        cell = lambda i: ("%d" % (i == 15) if i > 11 else "%.10g" % d["place"][0][i] if d["still"] else "{curve %s}" % " ".join("x%d %.10g" % (d["from"] + j, m[i]) for j, m in enumerate(d["place"]))) if d else "{root.%s.world_matrix.%d}" % (name, i) if name else "%d" % (i % 5 == 0)
        nuke.tcl("knob %s.matrix {%s}; knob %s.useMatrix %s; knob %s.follows {%s}" % (t, " ".join("{%s}" % " ".join(cell(4 * r + k) for k in range(4)) for r in range(4)), t, "true" if name else "false", t, sign))


def old_light(old, new):
    """Up to v0.18 the light was a lamp at a place in 3D. Keep the side it came from."""
    lines = data(old)
    if new.knob("lit_x") and old.knob("light_set") and old["light_set"].value() and lines:
        d = [old["light_" + q].value() - v for q, v in zip("xyz", lines[0][1])]; k = math.hypot(*d) or 1.
        for q, v in zip("xyz", d): new["lit_" + q].setValue(v / k)


def solve(n, fs):
    import cbb_object as c
    lines = throw(n, fs); c.write(n, "sh_data", lines)
    with c._NoUndo(): n["sh_file"].setValue(os.path.join(HERE, "shells", case(n)["file"]).replace("\\", "/")); n["sh_dir"].setValue(os.path.join(HERE, "surroundings").replace("\\", "/")); build(n, True)


def stale(n, fs):
    """Would solving now give anything different?"""
    import cbb_object as c
    try: return json.dumps(throw(n, fs)) != json.dumps(data(n))
    except Exception: return True


def fits(n):
    """Things that need no solving but do need setting: which case, and the 3D scene after an undo or an update."""
    if not n.knob("sh_data"): return
    f = os.path.join(HERE, "shells", case(n)["file"]).replace("\\", "/")
    if n["sh_file"].value() != f: n["sh_file"].setValue(f)
    f = os.path.join(HERE, "surroundings").replace("\\", "/")
    if n["sh_dir"].value() != f: n["sh_dir"].setValue(f)
    build(n)
