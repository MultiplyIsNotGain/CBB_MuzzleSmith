"""CBB MuzzleSmith - the picture elements: muzzle flashes and smoke, from a library of folders.

    library folder / gun / angle / pictures          such as   flashes / Rifle, M4 type / 45 / flash_a.0001.exr

The gun folder is named like the gun in the object menu, and the angle folders 0, 45 and 90: how far the barrel is turned from
the camera. "Any gun" is used for guns with no folder of their own. Pictures are sequences, or single images: a menu says which.

What was picked is kept as one line per shot. All the pictures used sit one after the other on one long reel, and each shot
plays its own stretch of it.

An elements folder holds both kinds: elements folder / gun / flash_45_angle and smoke_45_angle, and so on."""
import base64
import bisect
import hashlib
import json
import math
import os
import random
import re
import zlib

import nuke

import cbb_object_input as plugged
import cbb_object_pose as pose
import cbb_object_shell as shell

HERE = os.path.dirname(os.path.abspath(__file__))
BUILT_IN = os.path.join(HERE, "library").replace("\\", "/")
NEWER = os.path.join(HERE, "looks").replace("\\", "/")          # a second set that comes with the tool, laid out like an elements folder. It is looked in first, and the tool works without it
FLAMES = os.path.join(HERE, "flames").replace("\\", "/")          # its flashes since v0.52, as plain light. The ones in looks stay for scripts that are still on an older version
SET = {"fl": FLAMES, "sm": NEWER}


def real(q):
    """The whole path of a picture that comes with the tool. The node keeps a short one, so a script still works on a computer with the tool somewhere else."""
    return BUILT_IN + q[1:] if q.startswith("@") else (FLAMES if "/flash_" in q else NEWER) + q[1:] if q.startswith("~/") else q
KINDS = {"fl": dict(group="Flashes", folder="flashes", slots=1, word="flash"), "sm": dict(group="Smoke", folder="smoke", slots=12, word="smoke")}
OWN, ANY = "The gun's own", "Any gun"
STYLES = ("Classic", "", ""), ("Fire jet", "fire jet", "Rifle, fire jet"), ("Night", "night", "Rifle, AK type, night"), ("Grey gas", "grey gas", "Rifle, AK type, grey gas"), ("Soft focus", "soft focus", "Rifle, M4 type, soft focus")          # the styles that come with the tool: the name in the menu, the end of its folder name, and the folder for a gun with none of its own
PLAYS = "Image sequences", "Single images, at random", "Single images, in order"
TYPES = ".exr .png .tif .tiff .dpx .jpg .jpeg .tga .hdr .sgi".split()
ASK = {"fl": "fl_lib fl_set fl_play fl_len fl_seed".split(), "sm": "sm_lib sm_set sm_play sm_len sm_seed sm_delay sm_turn".split()}          # sm_card counts too, when there is a camera: see asked
LOOKS = {"fl": "fl_pass fl_glow fl_spark_on fl_sparks fl_faces fl_ax fl_ay fl_tint fl_gamma fl_sat fl_dark fl_smoke fl_alpha".split(), "sm": "sm_pass sm_faces sm_ax sm_ay sm_tint sm_gamma sm_sat sm_size sm_bright sm_flash sm_opacity sm_fade sm_rise sm_grow sm_alpha".split()}
GRADES = {"fl": "fl_bright fl_glow fl_spark_on fl_sparks fl_dark fl_smoke sm_flash fl_tint fl_gamma fl_sat".split(), "sm": "sm_bright sm_glow sm_opacity sm_fade sm_tint sm_gamma sm_sat".split()}          # what "pass through" leaves out
SWITCH = {"fl": "fl_use", "sm": "sm_on"}
KEEP = ["sm_card", "fl_style", "fl_vary", "fl_time", "sm_clean"] + ASK["fl"] + LOOKS["fl"] + ASK["sm"] + LOOKS["sm"] + ["fl_use", "sm_on", "fl_data", "sm_data", "sm_flag"]


# ---- the folders ----

def degrees(name, fold=True):
    """0 to 90 for an angle folder such as 45, 45deg, angle_45, front or side. None if it isn't one. Our own smoke has views from behind too, up to 180."""
    m = re.match(r"^(?:(front|face|face[ _-]?on|angle|side)[ _-]*)?(\d{1,3})?[ _-]*(?:deg|degs|degree|degrees|\u00b0)?$", name.strip().lower())
    if not m or not (m.group(1) or m.group(2)): return None
    if m.group(2): a = int(m.group(2)); return None if a > 180 else min(a, 180 - a) if fold else a
    return {"angle": 45, "side": 90}.get(m.group(1), 0)


def listing(folder):
    try: return sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError: return []


MOMENTS = {"early": .3, "late": .3, "missed": .15, "half": .2}          # how often each is caught, with the variety all the way up. The rest are full flashes


def moment(q):
    """Which moment of the shot a picture shows, by a word in its name, such as flash_late_a.0001.exr. Without one it is a full flash."""
    m = re.search(r"(?:^|[ _.-])(early|half|late|missed)(?=[ _.-]|$)", os.path.basename(q).lower()); return m.group(1) if m else ""


PARTS = (0, "to_camera"), (45, "angle"), (90, "side")


def sides(folder, kind, fold=True):
    """The angle folders in a gun folder: the ones marked for this kind, such as flash_45_angle, or plain ones such as 45."""
    mine, bare = {}, {}
    for q in listing(folder):
        if not q.is_dir(): continue
        m = re.match(r"^(flash(?:es)?|smokes?)[ _-]*(\d{1,3})(?!\d)", q.name.strip().lower())
        if m: mine.setdefault(m.group(1)[:5], {})[degrees(m.group(2))] = q.path.replace("\\", "/")
        elif degrees(q.name, fold) is not None: bare[degrees(q.name, fold)] = q.path.replace("\\", "/")
    return mine.get(KINDS[kind]["word"], {}) if mine else bare


def lent(folder, kind):
    """Pictures one gun borrows from another: a line in its size.txt such as "smoke from Rifle, M4 type". The path goes by way of its own folder, so its own size counts."""
    try:
        with open(folder + "/size.txt") as f: m = re.search(r"(?mi)^\s*%s\s+from\s+(\S.*?)\s*$" % KINDS[kind]["word"], f.read())
    except (OSError, ValueError): return {}
    return sides("%s/../%s" % (folder.replace("\\", "/"), m.group(1)), kind) if m else {}


def guns(lib, kind, depth=3, under=""):
    """Every gun in a library: its name, and its angle folders. Guns may be sorted into folders, such as Rifles / AK."""
    out = {}
    for e in listing(lib):
        if not e.is_dir() or e.name.startswith("."): continue
        name = under + e.name; mine = sides(e.path, kind, not lib.startswith(BUILT_IN)) or lent(e.path, kind)
        if mine: out[name] = mine
        elif depth > 1: out.update(guns(e.path, kind, depth - 1, name + "/"))
    return out


def clips(folder, play):
    """The pictures in an angle folder, and in folders one level inside it: [path, first frame, last frame]."""
    files = [q for e in listing(folder) for q in ([e] if e.is_file() else listing(e.path) if e.is_dir() else [])]
    files = [q.path.replace("\\", "/") for q in files if q.is_file() and os.path.splitext(q.name)[1].lower() in TYPES and not q.name.startswith(".")]
    if folder.replace("\\", "/").startswith(BUILT_IN) and (any(q.endswith(".exr") for q in files) or "/smoke/" in folder.replace("\\", "/")): files = [q for q in files if q.endswith(".exr")]          # the flat pictures from before v0.31, and the drawn smoke from before v0.33, left behind by an update
    if play != PLAYS[0]: return [[q, 1, 1] for q in files]
    runs, out = {}, []
    for q in files:
        m = re.match(r"^(.*?)(\d+)(\.\w+)$", os.path.basename(q))
        if m: runs.setdefault((os.path.dirname(q), m.group(1), m.group(3)), []).append((m.group(2), q))
        else: out.append([q, 1, 1])
    for (d, stem, ext), got in runs.items():
        if len(got) == 1: out.append([got[0][1], 1, 1]); continue
        wide = {len(a) for a, _ in got}; pad = "%%0%dd" % min(wide) if len(wide) == 1 or any(a[0] == "0" and len(a) > 1 for a, _ in got) else "%d"
        nums = [int(a) for a, _ in got]; out.append(["%s/%s%s%s" % (d, stem, pad, ext), min(nums), max(nums)])
    return sorted(out)


plain = lambda s: re.sub(r"[^a-z0-9]+", "", s.lower())


def library(n, kind):
    """The library folder this node uses, and whether it is the one that comes with the tool."""
    mine = n[kind + "_lib"].evaluate() if n[kind + "_lib"].value() else ""
    return (mine.replace("\\", "/").rstrip("/"), False) if mine else ("%s/%s" % (BUILT_IN, KINDS[kind]["folder"]), True)


def style(n):
    """Which of STYLES the flashes use. 0 is the gun's own. It is only for the flashes that come with the tool."""
    return int(n["fl_style"].getValue()) if n.knob("fl_style") and library(n, "fl")[1] else 0


def styled(names, s, brake=True):
    """The folders to look in for a style, best first: this gun's own version of it, then one for its kind of gun, then the one any gun can use. brake: no for a gun with nothing on the barrel to push the fire out sideways, so it never borrows the star of one that has."""
    if not brake: names = names[:1]
    return ["%s, %s" % (q, STYLES[s][1]) for q in names] + ["%s, %s" % (q.split(",")[0].split()[-1].capitalize(), STYLES[s][1]) for q in names] + [STYLES[s][2]]


def angles(n, kind):
    """The angle folders to use for this gun: {degrees: its pictures}, and a line about it if it isn't the gun's own."""
    import cbb_object as c
    lib, ours = library(n, kind); play, want = n[kind + "_play"].value(), n[kind + "_set"].value(); word = KINDS[kind]["word"]
    if not os.path.isdir(lib): raise RuntimeError("Can't find the %s library folder:\n%s" % (word, lib))
    full = lambda d: {a: q for a, q in ((a, clips(f, play)) for a, f in d.items()) if q}
    have = guns(lib, kind); by = {plain(g): g for g in have}; by.update({plain(g.split("/")[-1]): g for g in have}); names, note, q = [], "", {}
    if want != OWN: names = [want]
    elif not plugged.has(n, 2): t = n["object"].value(); q = c.library()[t]; names = [t, os.path.splitext(q["file"])[0]] + ([q["flashes"]] if isinstance(q.get("flashes"), str) else q.get("flashes", []))
    s = style(n) if kind == "fl" else 0
    if s: names = styled(names, s, q.get("brake") != "no") + names
    new = {} if not ours or kind == "fl" and want == OWN and not s and heavy(n) > 1 else {plain(g): d for g, d in guns(SET[kind], kind).items()}          # black powder keeps its own look
    for q in names:
        got = full(new.get(plain(q), {}))
        if got: return got, ""
    for q in names:
        got = full(have[by[plain(q)]]) if plain(q) in by else {}
        if got: return got, ""
    if want != OWN and not ours: raise RuntimeError('There are no pictures in the "%s" folder of the %s library.' % (want, word))
    if not ours and names: note = "The %s library has nothing for \"%s\", so " % (word, names[0])
    got = full(have[by[plain(ANY)]]) if plain(ANY) in by else {}
    if got: return got, note and note + 'its "Any gun" folder is used.'
    if ours: raise RuntimeError("The %s pictures that come with the tool are missing. Install it again." % word)
    have = guns("%s/%s" % (BUILT_IN, KINDS[kind]["folder"]), kind); by = {plain(g): g for g in have}; got = next((q for q in (full(have[by[plain(g)]]) for g in names + [ANY] if plain(g) in by) if q), {})
    return got, (note or "The %s library has no \"Any gun\" folder, so " % word) + "the ones that come with the tool are used."


README = """This folder was set up by CBB MuzzleSmith. It holds your own muzzle flashes and smoke.

Every gun has six folders. Put your pictures in the ones you have elements for:

  flash_00_to_camera   smoke_00_to_camera   the gun points at the camera
  flash_45_angle       smoke_45_angle       the gun is turned about halfway
  flash_90_side        smoke_90_side        the gun is seen from the side

Use image sequences, such as shot_a.0001.exr. Several in one folder is good: each shot gets one of them at random.
A word in the name says which moment of the shot a flash shows: early, half, late or missed, such as flash_late_a.0001.exr.
"Shot variety" then mixes them in among the full ones.
Guns with nothing in their folders use "Any gun", and if that is empty too, the pictures that come with the tool.

In every shot: set "library folder" on the Muzzle flashes and Muzzle smoke tabs to this folder, or press
"Set up the elements folder" and give it this path. That never changes or removes anything that is already here.

Elements that come out too small: put a text file called size.txt in that gun's folder, with a line such as "flash 2.5"
or "smoke 2". A picture is fitted to a square with the muzzle in the middle, so this lets a long flash fill it.

Elements that are off centre or turned: press "Open the flash nodes" (or smoke). Every picture for that gun has its own
Read there. Put a Transform, a mask or a Grade under it, so the muzzle is in the middle and it fires to the right.
Those fixes are kept in the node, so save or copy that node for others to start from.
"""


def sized(q, kind, word=None):
    """How much bigger to draw this picture, from a size.txt in the gun's folder with a line such as "flash 2.5". 1 without one."""
    d = q.split("/../")[0] + "/-" if "/../" in q else os.path.dirname(q)          # borrowed pictures: the size is the borrower's
    for _ in range(3):
        d = os.path.dirname(d)
        try:
            with open(d + "/size.txt") as f: m = re.search(r"(?mi)^\s*%s\s*[:= ]\s*(\d*\.?\d+)" % (word or KINDS[kind]["word"]), f.read())
        except (OSError, ValueError): continue
        return max(.05, min(20., float(m.group(1)))) if m else 1.
    return 1.


def told(q):
    """What the size.txt of this picture's gun says."""
    try:
        with open(os.path.dirname(os.path.dirname(q)) + "/size.txt") as f: return f.read()
    except OSError: return ""


def make_show(n, path):
    """One folder for everybody: a folder for every gun, with three for flashes and three for smoke in each. Only adds what is missing."""
    import cbb_object as c
    path = (path or "").strip().strip("\"'").strip().replace("\\", "/"); path = path if re.match(r"^(\w:)?/$", path) else path.rstrip("/")
    if not path: raise RuntimeError("Type or paste the path of the elements folder first.")
    if not re.match(r"^(\w:/|/)", path): raise RuntimeError("Give the whole path, starting with the drive or the server:\n%s" % path)
    if path.lower().startswith(BUILT_IN.lower()): raise RuntimeError("That is the tool's own folder. Choose one of your own.")
    made = 0
    try:
        for g in [ANY] + list(c.library()):
            for word in "flash", "smoke":
                have = sides("%s/%s" % (path, g), {"flash": "fl", "smoke": "sm"}[word])          # a folder somebody renamed, such as flash_45, still counts
                for a, l in PARTS:
                    if a not in have: os.makedirs("%s/%s/%s_%02d_%s" % (path, g, word, a, l), exist_ok=True); made += 1
        if not os.path.exists(path + "/read me.txt"):
            with open(path + "/read me.txt", "w") as f: f.write(README)
    except OSError as e: raise RuntimeError("Couldn't make the folders in:\n%s\n%s" % (path, e.strerror or e))
    for kind in KINDS: n[kind + "_lib"].setValue(path); fill(n, kind)
    return "%s in %s\nPut your flashes and smoke in them, then press Solve everything." % ("%d folders made" % made if made else "All the folders were there already", path)


def fill(n, kind):
    """Put the library's gun folders in the menu."""
    k = n[kind + "_set"]; now = k.value(); want = [OWN] + [g for g in guns(library(n, kind)[0], kind) if plain(g) != plain(ANY)]
    if library(n, kind)[1]: want += [g for g in guns(SET[kind], kind) if g not in want]
    if kind == "fl" and library(n, kind)[1]: want = [g for g in want if not g.lower().endswith(tuple(", " + s[1] for s in STYLES[1:]))]          # those are in the style menu
    if now not in want: want.append(now)
    if list(k.values()) != want: k.setValues(want); k.setValue(now)


# ---- working it out ----

def pack(v): return base64.b64encode(zlib.compress(json.dumps(v).encode())).decode()          # brackets and backslashes in paths would upset Nuke


def data(n, kind):
    try: return json.loads(zlib.decompress(base64.b64decode(n[kind + "_data"].value())))
    except Exception: return {}


def asked(n, kind): return [n[k].toScript() + (" style %s" % STYLES[style(n)][0] if k == "fl_set" and style(n) else "") for k in ASK[kind]] + [n["object"].toScript(), n["cam_link"].toScript() + (" size %s %s%s" % (n["cam_size"].toScript(), n["sm_card"].value(), " read %d" % n["cam_rev"].value() if n["cam_rev"].value() else "") if kind == "sm" and n["cam_link"].value() else ""), n["spots"].toScript()] + ([n["fl_vary"].toScript(), n["fl_time"].toScript()] if kind == "fl" else [])


def spot(n, f, g, gun, stay):
    """Where the element goes on frame g, for a shot on frame f. A flash stays on the gun. Smoke stays in the air where the shot was."""
    import cbb_object as c
    import cbb_object_flash as flash
    if not stay: return flash.solve_one(n, g, gun)
    d = flash.solve_one(n, f, gun)
    if g == f: return d
    P = c.get(n, f); L, M = c.lens(n, f), c.lens(n, g); at = c.grow(gun[0], c.scale(n)); p = [a + b for a, b in zip(pose.turn(P[0], at), P[1])]
    C, q = shell.world(n, f); D, r = shell.world(n, g); w = [a + b for a, b in zip(pose.turn(C, p), q)]; w = [a - b for a, b in zip(w, r)]
    p2 = [sum(D[i][j] * w[i] for i in range(3)) for j in range(3)]
    if p2[2] > -1e-3: return dict(d, scale=0.)
    x, y = pose.see(([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0, 0, 0]), p2, M); return dict(d, x=x, y=y, scale=d["scale"] * M[0] / L[0] * p[2] / p2[2])


def card(n, f, d, gun, last):
    """The puff as a card left in the air, just as the camera saw it on frame f. Gives where four points around it were then, and where
    they are on every frame after, up to the first one where the card is behind the camera or on its edge."""
    import cbb_object as c
    R, t = c.get(n, f); at = [a + b for a, b in zip(pose.turn(R, c.grow(gun[0], c.scale(n))), t)]; L = c.lens(n, f); C, q = shell.world(n, f); z = -at[2]
    r = max(8., 200. * d["scale"]); from_ = [(d["x"] + a * r, d["y"] + b * r) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    P = [[a + b for a, b in zip(pose.turn(C, [(x - L[1] / 2.) * z / L[0], (y - L[2] / 2.) * z / (L[0] * L[3]), -z]), q)] for x, y in from_]; rows = []
    for g in range(f, last):
        D, o = shell.world(n, g); M = c.lens(n, g); p = [[sum(D[i][j] * (v[i] - o[i]) for i in range(3)) for j in range(3)] for v in P]
        if max(v[2] for v in p) > -1: break
        s = [pose.see(([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0, 0, 0]), v, M) for v in p]
        if sum(s[i][0] * s[(i + 1) % 4][1] - s[(i + 1) % 4][0] * s[i][1] for i in range(4)) < .02 * 8 * r * r: break          # seen from the side, or from behind
        row = [round(v, 3) for w in s for v in w]
        if not rows or rows[-1][1:] != row: rows.append([g] + row)
    else: g = last
    return dict(from_=[round(v, 3) for w in from_ for v in w], to=rows, end=g)


def on(n, kind): return bool(n[SWITCH[kind]].value())


def heavy(n):
    """Black powder makes a much bigger cloud than the modern kind."""
    import cbb_object as c
    q = {} if plugged.has(n, 2) else c.library().get(n["object"].value(), {}); return 1.35 if "Old West" in str(q.get("flashes", "")) else 1.


def solve(n, kind, fs, gun):
    """Choose the pictures for each shot, and where they go. Gives what to keep, and a line to show if something needs saying."""
    import cbb_object_flash as flash
    have, note = angles(n, kind); play = n[kind + "_play"].value(); stay = kind == "sm"; reel, shots, last = [], [], {}
    ours = any(q[0].startswith(BUILT_IN) for them in have.values() for q in them); puff = stay and ours; big = heavy(n) if puff else 1.
    vary = 0. if stay else max(0., min(1., n["fl_vary"].value())); timing = 0. if stay else max(0., min(1., n["fl_time"].value())); delay = int(n["sm_delay"].value()) if stay else 0; alone = max(1, int(n[kind + "_len"].value()))
    for i, f in enumerate(fs):
        d = flash.solve_one(n, f, gun); side = min(d["angle"], 180 - d["angle"]); a = min(have, key=lambda q: abs(q - (d["angle"] if puff else side))); them = have[a]; late = {}
        r = random.Random("%s %d %d" % (kind, n[kind + "_seed"].value(), f))
        when = [moment(q[0]) for q in them] if not stay else [""] * len(them); luck = random.Random("vary %d %d" % (n[kind + "_seed"].value(), f)); size = gain = 1.
        newer = not stay and them[0][0].startswith(FLAMES); caught = ""
        if newer:                                        # evenly spread, so a short burst gets its share of each. The first shot is always full
            at = (random.Random("timing %d" % n[kind + "_seed"].value()).random() + i * .618034) % 1; caught = next((w for w, much in (("early", .2), ("small", .36), ("half", .6), ("late", .8), ("missed", .93)) if i and at < much * timing), ""); w = caught; now = w if w in when else ""
        elif any(when) and not all(when) and play != PLAYS[2]:                                  # the shutter doesn't always catch the best moment
            at = luck.random(); now = ""
            for w, much in MOMENTS.items():
                if at < much * timing and w in when: now = w; break
                at -= much * timing
        else: now = None
        if vary and not newer and (any(when) or not ours): size = 1 + .35 * vary * luck.uniform(-1, 1); gain = 2 ** (1.1 * vary * luck.uniform(-1, .6))
        mine = [q for q in range(len(them)) if now is None or when[q] == now]
        if play == PLAYS[2]: j = mine[i % len(mine)]
        else: j = r.choice([q for q in mine if q != last.get(a)] or mine)          # not the same one twice running
        last[a] = j; q = them[j]
        if newer:                                        # no two shots quite alike
            u = random.Random("shape %d %d" % (n[kind + "_seed"].value(), f)); size = 1 + .22 * vary * u.uniform(-1, 1); late = dict(dim=2 ** (.8 * vary * u.uniform(-1, .6)), tilt=(9 if d["pick"] else 25) * vary * u.uniform(-1, 1), over=-1 if u.random() < .5 * vary else 1, stay=int(sized(q[0], kind, "stays") if "stays" in told(q[0]) else 0))
            if caught in ("small", "missed"): size *= .6 if caught == "small" else .8; late.update(dim=late["dim"] * (.8 if caught == "small" else .07), shape=.2 if caught == "small" else .5, thin=.45 if caught == "small" else .35)          # a full flash that stayed small, or one the shutter all but missed
            elif caught and not now: size *= .7; late.update(dim=late["dim"] * (.8 if caught == "early" else .35), shape=.2 if caught == "early" else .8, thin=.6)          # a set with no pictures of that moment, such as the silencer
        if q not in reel: reel.append(q)
        if not ours: size *= sized(q[0], kind)
        long = q[2] - q[1] + 1; go = f + delay; shots.append(dict(at=go, clip=reel.index(q), long=alone if long == 1 else long, deg=a, face=int(a > 0 if puff else d["pick"] > 0), from_=f, size=round(size, 4), gain=round(gain, 4), **{k: round(v, 4) for k, v in late.items() if k not in ("stay",)}))
        if late.get("stay"): shots[-1].update(long=late["stay"], linger=late["stay"])
    for s, after in zip(shots, shots[1:] + [None]):
        end = s["at"] + s["long"]
        if not stay and after: end = min(end, after["at"])                                   # a new flash takes over from the last one
        way = []; left = stay and n["cam_link"].value() and n["sm_card"].value().startswith("Frozen")
        if left:
            s["card"] = card(n, s["from_"], flash.solve_one(n, s["from_"], gun), gun, end)
            if s["card"]["end"] < end: way.append([s["card"]["end"], 0, 0, 0, 1, 0.])
        for g in [s["at"]] if left else range(s["at"], end):
            d = spot(n, s["from_"], s["from_"] if left else g, gun, stay or g > s["at"] and bool(s.get("linger")))
            if puff: d.update(pick=int(s["deg"] > 0), turn=d["aim"] if s["deg"] else 0., scale=d["scale"] * big); d["flip"] = -1 if abs(d["turn"]) > 90 else 1          # every view but head on follows the barrel
            turn = 0. if d["pick"] == 0 or stay and not n["sm_turn"].value() else d["turn"]
            row = [g, round(d["x"], 3), round(d["y"], 3), round(turn + s.get("tilt", 0), 3), (d["flip"] if turn or d["pick"] else 1) * s.get("over", 1), round(d["scale"] * s["size"], 6)]
            if left: way.insert(0, row)
            elif not way or way[-1][1:] != row[1:]: way.append(row)
        s["long"] = end - s["at"]; s["way"] = way
    return dict(clips=[["@" + q[len(BUILT_IN):] if q.startswith(BUILT_IN) else "~" + q[len(NEWER):] if q.startswith(NEWER + "/") else "~" + q[len(FLAMES):] if q.startswith(FLAMES + "/") else q, a, b] for q, a, b in reel], shots=shots, asked=asked(n, kind)), note


def write(n, kind, d): n[kind + "_data"].setValue(pack(d)); build(n, kind)


def old_style(n):
    """Up to v0.56 the styles were picked by hand under "use the set for". Move that choice to the style menu, so the same pictures play."""
    was = n["fl_set"].value(); s = next((i for i, q in enumerate(STYLES) if i and was.lower().endswith(", " + q[1])), 0)
    if not s or not library(n, "fl")[1]: return
    d = data(n, "fl"); same = d and not stale(n).startswith("The flash library"); base = was[:-len(STYLES[s][1]) - 2]
    n["fl_style"].setValue(s); fill(n, "fl"); n["fl_set"].setValue(base if base in n["fl_set"].values() else OWN); fill(n, "fl")
    if same: d["asked"] = asked(n, "fl"); n["fl_data"].setValue(pack(d))


def restyle(n):
    """Another style was picked. If the flashes were up to date before that, put the new pictures in straight away: nothing else has to be worked out again."""
    import cbb_object_flash as flash
    d = data(n, "fl"); fs = flash.shots(n); plain_ = lambda a: [q.split(" style ")[0] if i == 1 else q for i, q in enumerate(a)]
    if not d or not fs or not on(n, "fl") or plain_(d["asked"]) != plain_(asked(n, "fl")) or flash.wanted(n) != fs or flash.stale(n): return
    write(n, "fl", solve(n, "fl", fs, flash.muzzle(n))[0])


def clear(n):
    for kind in KINDS: n[kind + "_data"].setValue(""); build(n, kind)


def stale(n):
    """Would the panel now ask for something else than what was solved?"""
    for kind, what in ("fl", "flash library"), ("sm", "smoke"):
        if not on(n, kind): continue                     # switched off, so nothing on screen is wrong
        d = data(n, kind)
        now = asked(n, kind); was = d["asked"] if d else now
        if len(was) > len(now) and was[0] == "true": was = was[1:]                           # up to v0.12 the smoke switch was in here too
        if kind == "fl" and len(now) - 3 < len(was) < len(now): was = was + now[len(was):]                   # solved before v0.36, when there was no variety slider, or v0.56, when there was no timing slider
        if was != now: return "The %s settings have changed." % what
        if not d: return "The %s hasn't been solved yet." % what
        if kind == "sm" and any(q[0].startswith("@") and q[0].endswith(".png") for q in d.get("clips", [])): return "There is new smoke, drawn from more sides."
        if kind == "sm" and any(q[0].startswith("~/") and q[2] == 14 for q in d.get("clips", [])): return "There is new smoke, which hangs in the air for longer."
    return ""


# ---- the nodes ----

def share(shots, slots):
    """Give each shot a place to play in. If all are busy, the one that started first ends early."""
    rows = [[] for _ in range(slots)]; end = lambda q: q[-1]["at"] + q[-1]["long"] if q else -1e9
    for s in sorted(shots, key=lambda s: s["at"]):
        q = next((q for q in rows if end(q) <= s["at"]), None)
        if q is None: q = min(rows, key=lambda q: q[-1]["at"]); q[-1] = dict(q[-1], long=max(0, s["at"] - q[-1]["at"]))
        q.append(s)
    return rows


def longer(reel, shots):
    """Shots solved before v0.50 have the short smoke. Point them at the new puffs, at the size the new pictures need. A shot worked out for a moving camera only knew its old length, so it keeps that until the next solve."""
    out, new = list(reel), {}
    for i, (q, a, b) in enumerate(reel):
        if not (q.startswith("~/") and "/smoke_" in q and b == 14): continue
        gun, part, name = q[2:].rsplit("/", 2); here = "%s/%s" % (NEWER, gun); folder = sides(here, "sm").get(degrees(part[6:8])) or lent(here, "sm").get(degrees(part[6:8]))
        have = len([e for e in listing(folder) if e.name.startswith(name.split("%")[0])]) if folder else 0
        if have > b: path = "%s/%s" % (folder, name); out[i] = ["~" + path[len(NEWER):], 1, have]; new[i] = (have, sized(path, "sm") / 2.5)
    if not new: return reel, shots
    return out, [s if s["clip"] not in new else dict(s, long=new[s["clip"]][0] if len(s["way"]) == 1 and not s.get("card") else s["long"], way=[w[:5] + [w[5] * new[s["clip"]][1]] for w in s["way"]]) for s in shots]


def renamed(reel, shots):
    """Shots solved before v0.31 name the old single pictures. Give them the new ones, which are three frames long, so nothing needs solving again."""
    reel, shots = longer(reel, shots); out, new = [], set()
    if any(q.startswith("@/smoke/") and q.endswith(".png") for q, _, _ in reel):          # the drawn smoke from before v0.33. The nearest of the new puffs stands in until the next solve
        for q, a, b in reel:
            m = re.match(r"@/smoke/[^/]+/(\d+)/.*_([ab])\.%04d\.png$", q); r = "@/smoke/Any gun/%s/puff_%03d_%s.%%04d.exr" % (m.group(1), int(m.group(1)), m.group(2)) if m else q; k = m and len(listing(os.path.dirname(BUILT_IN + r[1:])) and [e for e in listing(os.path.dirname(BUILT_IN + r[1:])) if e.name.startswith(os.path.basename(r)[:11])]); out.append([r, 1, k] if k else [q, a, b])
        return out, [dict(s, long=max(s["long"], out[s["clip"]][2])) if len(s["way"]) == 1 else s for s in shots]          # with a moving camera it was only worked out for the old length
    for i, (q, a, b) in enumerate(reel):
        r = re.sub(r"[._]?(%0\d+d|#+)$", "", q[:-4]) + ".%04d.exr"
        if q.startswith("@") and q.endswith(".png") and os.path.exists(BUILT_IN + r[1:].replace("%04d", "0001")): out.append([r, 1, 3]); new.add(i)
        else: out.append([q, a, b])
    after = [s["at"] for s in shots[1:]] + [1e9]
    return out, [dict(s, long=int(min(3, max(1, e - s["at"])))) if s["clip"] in new else s for s, e in zip(shots, after)]


def key(q, lib):
    """Which element this is: its place in the library, so it is still the same one if the library moves to another drive."""
    return "k" + hashlib.sha1((q[len(lib):] if q.startswith(lib + "/") else q).lower().encode()).hexdigest()[:16]


def fixed(do, i): return do("if {[catch {value Reel.input%d.name} r]} {set r {}} {set r}" % i) != "Clip%d" % i          # the artist put nodes between this picture and the reel


def branches(do, reel, lib, starts=None):
    """A branch into the reel for every picture. One that is there already keeps its place, so the artist's fixes stay with their own picture. Gives each one's place."""
    now = {}
    for i in range(int(do("value Reel.inputs"))):
        if do("exists Clip%d" % i) == "1": now[i] = do("if {[catch {value Clip%d.src} r]} {set r {}} {set r}" % i)
    by = {k: i for i, k in now.items()}; at = [by.get(key(q, lib)) for q, _, _ in reel]; keep = set(at)
    if starts:                                           # a solve: clear out what isn't used any more, unless the artist worked on it
        for i in [i for i in now if i not in keep and not fixed(do, i)]: do("input Reel %d 0; delete Clip%d" % (i, i)); del now[i]
    for j, (q, a, b) in enumerate(reel):
        i = at[j]
        if i is None:
            i = at[j] = next(k for k in range(len(now) + 1) if k not in now); now[i] = key(q, lib)
            do("Read {inputs 0 name Clip%d frame_mode {start at} before black after black on_error black xpos %d ypos -420 addUserKnob {20 User} addUserKnob {1 src +INVISIBLE} src %s}; input Reel %d Clip%d" % (i, i * 110, now[i], i, i))
        q = real(q).replace("[", "\\[").replace("]", "\\]")
        do("knob Clip%d.file {%s}; knob Clip%d.first %d; knob Clip%d.last %d; knob Clip%d.origfirst %d; knob Clip%d.origlast %d" % (i, q, i, a, i, b, i, a, i, b))
        do("knob Clip%d.label {%s}" % (i, "" if q.startswith(BUILT_IN) else re.sub(r"[{}\[\]\\\\]", "", " / ".join(q.split("/")[-3:-1]))))
        if starts: do("knob Clip%d.frame %d" % (i, starts[j]))
    do("knob Section1.bdwidth %d" % max(580, 110 * (max(now, default=0) + 1) + 60)); return at


def build(n, kind):
    """Set the nodes inside to match what was solved. Plain TCL, as Nuke Indie lets Python hold only ten nodes."""
    import cbb_object as c
    if "v%s," % c.VERSION not in n["version"].value(): return          # from an older version: it stays as it is until it is updated
    K = KINDS[kind]; mark = hashlib.sha1((n[kind + "_data"].value() + HERE).encode()).hexdigest(); g = "root.%s.%s" % (n.fullName(), K["group"])
    if nuke.tcl("exists " + g) != "1" or nuke.tcl("value %s.made" % g) == mark: return
    d = data(n, kind); reel, shots = renamed(d.get("clips", []), d.get("shots", [])); starts, t = [], 1
    for _, a, b in reel: starts.append(t); t += b - a + 1
    curve = lambda rows: "{{curve K %s}}" % " ".join("x%g %.7g" % q for q in rows) if rows else "0"
    with shell.inside(g) as do:
        at = branches(do, reel, library(n, kind)[0], starts)
        do("knob Alpha.mine %d" % (bool(reel) and not any(q[0].startswith(("@", "~/")) for q in reel)))
        if kind == "fl": do("knob Alpha.keep %d" % any(q[0].startswith("~/") for q in reel))          # the newer set always covers what is behind it
        if kind == "fl": do("knob Sparks.file {%s/sparks/spark_%%02d.exr}" % HERE.replace("\\", "/"))
        do("knob Reel.which %s" % curve(list(zip(starts, at))))
        if kind == "sm":                                 # filmed on black, with no alpha in the file: use the brightness
            black = lambda i: do("if {[catch {channels Clip%d} r]} {expr 0} {expr {[string first red $r]>=0 && [string first alpha $r]<0}}" % i) == "1"
            do("knob Alpha.bare %s" % curve([(t, int(not q[0].startswith("@") and black(i))) for t, q, i in zip(starts, reel, at)]))
        for i, row in enumerate(share(shots, K["slots"])):
            put = lambda k, rows: do("knob Put%d.%s %s" % (i, k, curve(rows)))
            put("s", [(s["at"], s["at"]) for s in row]); put("l", [(s["at"], s["long"]) for s in row]); put("r", [(s["at"], starts[s["clip"]]) for s in row]); put("d", [(s["at"], reel[s["clip"]][2] - reel[s["clip"]][1] + 1) for s in row])
            put("solid", [(s["at"], int(reel[s["clip"]][0].startswith("@") and reel[s["clip"]][0].endswith(".exr"))) for s in row]); put("face", [(s["at"], s.get("face", 1)) for s in row])
            for k, v in (("thin", 1), ("dim", 1), ("shape", 0), ("linger", 0), ("deg", 90)) if kind == "fl" else (): put(k, [(s["at"], s.get(k, v)) for s in row] or [(0, v)])          # which moment the shutter caught, and smoke that stays
            put("gain", [(s["at"], sized(real(reel[s["clip"]][0]), kind, "light") if reel[s["clip"]][0].startswith("~/") else s.get("gain", 1)) for s in row] or [(0, 1)])          # the newer flashes have their variety in the pictures
            for j, k in enumerate(("px", "py", "turn", "flip", "size"), 1): put(k, [(w[0], w[j]) for s in row for w in s["way"] if w[0] < s["at"] + max(1, s["long"])])
            if kind == "sm":                             # the frozen cards. A curve that says "off" when there are none keeps old solves as they were
                cards = [s for s in row if s.get("card")]; do("knob Card%d.disable %s" % (i, curve([(s["at"], int(not s.get("card"))) for s in row]) if cards else "true"))
                for q in range(4) if cards else ():
                    do("knob Card%d.from%d {%s}" % (i, q + 1, " ".join(curve([(s["at"], s["card"]["from_"][2 * q + j]) for s in cards])[1:-1] for j in (0, 1))))
                    do("knob Card%d.to%d {%s}" % (i, q + 1, " ".join(curve([(w[0], w[1 + 2 * q + j]) for s in cards for w in ([[s["at"]] + next((v for v in reversed(s["card"]["to"]) if v[0] <= s["at"]), s["card"]["to"][0])[1:]] + [v for v in s["card"]["to"] if s["at"] < v[0] < s["at"] + max(1, s["long"])])])[1:-1] for j in (0, 1))))
        live = {}
        for s in shots:
            for f in range(s["at"], s["at"] + s["long"]): live[f] = 1; live.setdefault(f + 1, 0)
        nuke.tcl("knob " + g + ".live 0")
        if live: live.setdefault(min(live) - 1, 0); live = sorted(live.items()); live = [q for i, q in enumerate(live) if not i or live[i - 1][1] != q[1] or live[i - 1][0] != q[0] - 1]; nuke.tcl("knob " + g + ".live " + curve(live))
        nuke.tcl("knob %s.made %s" % (g, mark))
    passes(n, kind)


def passes(n, kind):
    """Grey out the sliders that do nothing while the artist's own pictures pass straight through."""
    if not n.knob(kind + "_pass"): return
    reel = data(n, kind).get("clips", []); mine = not any(q[0].startswith(("@", "~/")) for q in reel) if reel else not library(n, kind)[1]; on_ = not (mine and n[kind + "_pass"].value())
    if n[kind + "_pass"].enabled() != mine: n[kind + "_pass"].setEnabled(mine)
    for k in GRADES[kind]:
        use = on_ and (k != "fl_sparks" or bool(n["fl_spark_on"].value()))
        if n[k].enabled() != use: n[k].setEnabled(use)


def fields(n):
    for kind in KINDS:
        one = n[kind + "_play"].value() != PLAYS[0]
        if n[kind + "_len"].visible() != one: n[kind + "_len"].setVisible(one)
        passes(n, kind)
        if kind == "fl" and n.knob("fl_style") and n["fl_style"].enabled() != library(n, kind)[1]: n["fl_style"].setEnabled(library(n, kind)[1])
        if not n["b_%s_folders" % kind].enabled(): n["b_%s_folders" % kind].setEnabled(True)


# ---- opening the nodes, and the artist's own grades ----

SPOT = "GradeIn", "GradeOut"


def open_nodes(n, group):
    """Open the group in the node graph, on the place for grades, with the node before it selected so a new Grade lands there.
    With the artist's own library, every picture it has for this gun is in there too, each with a branch of its own to line it up in."""
    kind = next((k for k in KINDS if KINDS[k]["group"] == group), None)
    if kind and not library(n, kind)[1]:
        try: all_ = [q for a, them in sorted(angles(n, kind)[0].items()) for q in them if not q[0].startswith(BUILT_IN)]
        except RuntimeError: all_ = []
        with shell.inside("root.%s.%s" % (n.fullName(), group)) as do: branches(do, all_, library(n, kind)[0])
    g = nuke.toNode("root.%s.%s" % (n.fullName(), group))
    with shell.entered(g):
        nuke.tcl("foreach q [nodes] {knob $q.selected false}; knob GradeIn.selected true"); x, y = [float(nuke.tcl("value GradeIn." + k)) for k in ("xpos", "ypos")]
    nuke.showDag(g)
    import cbb_object_view as view
    view.later(lambda: nuke.zoom(.5, [x + 880, y - 520]) if group == "Shells" else nuke.zoom(1, [x + 40, y + 90]), 250)          # the case has passes, so show them all


def boxes(top):
    """The marked places for the artist's own nodes in this group, each as its first and last node."""
    return [q for q in [SPOT] + [(k + "In", k + "Out") for k in ("Reflection", "Diffuse", "KeySpecular", "RimSpecular")] if nuke.tcl("exists %s.%s" % (top, q[1])) == "1"]


def own(n, group): return [q for b in boxes("root.%s.%s" % (n.fullName(), group)) for q in grades(n, group, b)]


def grades(n, group, box=SPOT):
    """The artist's own nodes in one marked place: everything from its last node back up to its first. Gives their names."""
    top = "root.%s.%s" % (n.fullName(), group); out, see = [], [box[1]]
    with shell.inside(top) as do:
        while see:
            q = see.pop()
            for i in range(int(do("value %s.inputs" % q))):
                name = do("if {[catch {value %s.input%d.name} r]} {set r {}} {set r}" % (q, i))
                if name and name not in box and name not in out and name != "0": out.append(name); see.append(name)
    return out


def move_grades(old, new, group, folder):
    """Carry the artist's nodes from an older version of the node to its replacement."""
    done = 0; there = boxes("root.%s.%s" % (new.fullName(), group))
    for box in boxes("root.%s.%s" % (old.fullName(), group)):
        names = grades(old, group, box) if box in there else []
        if names: move(old, new, group, folder, box, names); done += len(names)
    return done


def move_fixes(old, new, group, folder):
    """Carry over what the artist put on single pictures, between a picture and the reel. The new node has to be built already."""
    a, b = ["root.%s.%s" % (q.fullName(), group) for q in (old, new)]; path = os.path.join(folder, "cbb_fixes" + (".nkind" if nuke.env.get("indie") else ".nknc" if nuke.env.get("nc") else ".nk")).replace("\\", "/"); done = 0
    with shell.inside(a) as do:
        if do("if {[catch {value Clip0.src} r]} {set r {}} {set r}") == "": return 0          # from before v0.35, when a branch wasn't tied to one picture
        todo = [(i, do("value Clip%d.src" % i), do("if {[catch {value Reel.input%d.name} r]} {set r {}} {set r}" % i)) for i in range(int(do("value Reel.inputs"))) if do("exists Clip%d" % i) == "1" and fixed(do, i)]
    for i, src, last in todo:
        if not last or last == "0": continue
        names, see = [], [last]
        with shell.inside(a) as do:
            while see:                                   # everything from the reel back up to the picture, side branches too
                q = see.pop()
                if q in names or q == "Clip%d" % i or re.match(r"^(Clip\d+|Reel|plate)$", q): continue
                names.append(q)
                for j in range(int(do("value %s.inputs" % q))):
                    r = do("if {[catch {value %s.input%d.name} r]} {set r {}} {set r}" % (q, j))
                    if r and r != "0": see.append(r)
        with shell.entered(nuke.toNode(a)):
            nuke.tcl("foreach q [nodes] {knob $q.selected false}; foreach q {%s Clip%d} {knob $q.selected true}; knob %s.name cbb_last; knob Clip%d.name cbb_clip" % (" ".join(names), i, last, i))
            try: nuke.nodeCopy(path)
            finally: nuke.tcl("knob cbb_last.name %s; knob cbb_clip.name Clip%d" % (last, i))
        with shell.entered(nuke.toNode(b)):
            have = {nuke.tcl("value Clip%d.src" % j): j for j in range(int(nuke.tcl("value Reel.inputs"))) if nuke.tcl("exists Clip%d" % j) == "1"}
            j = have.get(src); frame = "1"
            if j is None: j = next(k for k in range(len(have) + 1) if k not in have.values())
            else: frame = nuke.tcl("value Clip%d.frame" % j); nuke.tcl("delete Clip%d" % j)
            nuke.tcl("foreach q [nodes] {knob $q.selected false}"); nuke.nodePaste(path)
            nuke.tcl("input Reel %d cbb_last; knob cbb_clip.name Clip%d; knob Clip%d.frame {%s}; knob cbb_last.name %s" % (j, j, j, frame, last)); done += 1
        os.remove(path)
    return done


def move(old, new, group, folder, box, names):
    first, last = box; path = os.path.join(folder, "cbb_grades" + (".nkind" if nuke.env.get("indie") else ".nknc" if nuke.env.get("nc") else ".nk")).replace("\\", "/"); a, b = [nuke.toNode("root.%s.%s" % (q.fullName(), group)) for q in (old, new)]
    with shell.entered(a):
        nuke.tcl("foreach q [nodes] {knob $q.selected false}; foreach q {%s} {knob $q.selected true}" % " ".join(names + list(box))); nuke.nodeCopy(path)
    with shell.entered(b):
        before = nuke.tcl("value %s.input0.name" % first); at = [int(float(nuke.tcl("value %s.%s" % (first, k)))) for k in ("xpos", "ypos")]
        after = nuke.tcl("set o {}; foreach q [nodes] {for {set i 0} {$i<[value $q.inputs]} {incr i} {if {![catch {value $q.input$i.name} r] && $r == {%s}} {lappend o $q $i}}}; set o" % last).split()
        nuke.tcl("delete %s; delete %s; foreach q [nodes] {knob $q.selected false}" % box); nuke.nodePaste(path)
        nuke.tcl("set dx [expr %d-int([value %s.xpos])]; set dy [expr %d-int([value %s.ypos])]; foreach q [nodes] {if {[value $q.selected]} {knob $q.xpos [expr int([value $q.xpos])+$dx]; knob $q.ypos [expr int([value $q.ypos])+$dy]}}" % (at[0], first, at[1], first))
        nuke.tcl("input %s 0 %s" % (first, before))
        for q, i in zip(after[::2], after[1::2]): nuke.tcl("input %s %s %s" % (q, i, last))
    os.remove(path)
