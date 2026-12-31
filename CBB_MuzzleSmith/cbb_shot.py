"""What the CBB tools know about this shot: its plates, and everything made from each of them. It is saved in the script.

CBB Buddy fills it in and the other tools read it, each with its own copy of this file, so no tool needs another to be there.

    plate_of(tool)                  (the plate's node, its record): the plate it's registered to, else the one it's wired below, or None
    camera_for(tool)                the camera registered with that plate, or ""
    depth_for(tool)                 its depth, or ""
    made(node, "Utility Depth")     anything else registered with that plate, by its type, or ""
    record(tool, thing, ...)        list a matte that is saved on disk under its plate, with its level. It needs no node
    nuke.cbb_shot_changed           a dict of functions to call when any of it changes

Nodes are found by a hidden mark of their own, so they can be renamed. A copied node carries the same mark, so it counts as the same
thing until it is registered by itself. TCL throughout: Nuke Indie lets Python touch only ten nodes."""
import base64
import json
import uuid

import nuke

KNOB, MARK = "cbb_shot", "cbb_id"
PLATES = ("Plate Main", "Plate Element", "Plate Background", "Plate Clean", "Plate Reference")
SAVED = ("Matte Garbage", "Matte Draft", "Matte High Quality")               # these can be files on disk, one row for each thing at each level
TOPS = PLATES + ("Comp Element", "Shot Geo", "Shot Lighting", "Shot Look")
UNDER = ("Camera Track", "Geo Object", "Geo Projection", "Lens Aberration", "Lens Details", "Lens Distortion", "Lens Focus", "Lens Grain", "Matte Draft", "Matte Garbage", "Matte High Quality",
         "Matte Key", "Matte Outline", "Matte Roto", "Tool MuzzleSmith", "Tool Other", "Tool Outline", "Track Planar", "Track Point", "Utility Depth", "Utility Motion", "Utility Normals", "Utility Position")


# ---- the record: {"plates": {mark: {type, num, note, name, on, items: [{type, num, note, name, node: mark}]}}}. A camera also has disk (its file: its own, or the Alembic Buddy wrote) and range.
# A saved matte has file ({path, first, last, word}) and source ([the tool's mark, its own id for the thing]). Its node is "" until it's brought into the script ----
def data():
    k = nuke.root().knob(KNOB)
    try: d = json.loads(base64.b64decode(k.value()).decode("utf-8")) if k and k.value() else {}
    except ValueError: d = {}
    d.setdefault("plates", {})
    for p in d["plates"].values(): p.setdefault("items", []); p.setdefault("type", PLATES[0]); p.setdefault("num", 1)
    return d


def save(d):
    root = nuke.root()
    if not root.knob(KNOB): k = nuke.String_Knob(KNOB, ""); k.setFlag(nuke.INVISIBLE); root.addKnob(k)
    root[KNOB].setValue(base64.b64encode(json.dumps(d).encode("utf-8")).decode("ascii"))
    for tell in list(getattr(nuke, "cbb_shot_changed", {}).values()):                      # every tool can ask to hear about it
        try: tell()
        except Exception as e: nuke.tprint("CBB: a tool couldn't read the change. %s" % e)


def title(x): return "%s %d" % (x["type"], x["num"])


# ---- marks ----
def mark_of(name): return nuke.tcl("value root.%s.%s" % (name, MARK)) if nuke.tcl("exists root.%s.%s" % (name, MARK)) == "1" else ""


def marked(name, fresh=False):
    """This node's hidden mark, made the first time."""
    if fresh or not mark_of(name):
        if nuke.tcl("exists root.%s.%s" % (name, MARK)) != "1": nuke.tcl("in root.%s {addUserKnob {1 %s +INVISIBLE}}" % (name, MARK))
        nuke.tcl("knob root.%s.%s %s" % (name, MARK, uuid.uuid4().hex[:12]))
    return mark_of(name)


def holders():
    """{mark: the names of the nodes that carry it}"""
    out = {}
    for line in (nuke.tcl("in root {set o {}; foreach q [nodes] {if {[exists $q.%s]} {append o [value $q.%s] { } [value $q.name] \\n}}; return $o}" % (MARK, MARK)) or "").split("\n"):
        if len(line.split()) == 2: m, n = line.split(); out.setdefault(m, []).append(n)
    return out


def find(mark, name="", held=None):
    """The node with this mark, by name, or "" if it has gone. When there are copies, the one it was registered with comes first."""
    got = (holders() if held is None else held).get(mark, []) if mark else []
    return name if name in got else got[-1] if got else ""


# ---- registering ----
def number(rows, kind): return max([x["num"] for x in rows if x["type"] == kind] or [0]) + 1       # numbers stay put when something is removed


def register(name, kind, plate="", note=""):
    """Register a node. Anything under a plate needs that plate's mark. Returns its record."""
    d = data(); plates = d["plates"]
    if kind in TOPS:
        m = mark_of(name)
        if m in plates and find(m, plates[m].get("name", "")) == name: p = plates[m]; p["num"] = p["num"] if p["type"] == kind else number(plates.values(), kind); p["type"] = kind; p["note"] = note or p.get("note", "")
        else: m = marked(name, m in plates); p = plates[m] = {"type": kind, "num": number(plates.values(), kind), "note": note, "name": name, "on": plate if kind == "Comp Element" else "", "items": []}
        save(d); return p
    if plate not in plates: raise RuntimeError("Register its plate first.")
    m = mark_of(name); used = [x for p in plates.values() for x in p["items"] if m and x["node"] == m]
    if m and used and find(m, used[0].get("name", "")) != name: m = ""
    m = m or marked(name, bool(used)); items = plates[plate]["items"]; x = next((x for x in items if x["node"] == m and x["type"] == kind), None)
    if x is None: x = {"type": kind, "num": number(items, kind), "note": "", "node": m}; items.append(x)
    x["name"] = name; x["note"] = note or x["note"]; save(d); return x


def record(tool, thing, kind, plate, name, path, first, last, word=""):
    """List a matte saved on disk under its plate. The same thing at the same level keeps its row, which then points at the newest files. Returns its record.

    tool    the node that made it. thing: that node's own steady id for what the matte is of
    kind    one of SAVED. plate: the plate's mark. name: what to call it, such as gun
    path    with %04d for the frame. word: anything to know about it, in a short sentence"""
    if kind not in SAVED: raise RuntimeError("A saved matte is one of: %s." % ", ".join(SAVED))
    d = data()
    if plate not in d["plates"]: raise RuntimeError("Register its plate first.")
    m = mark_of(tool); rows = [x for p in d["plates"].values() for x in p["items"] if x.get("source")]; by = next((x["by"] for x in rows if x["source"][0] == m), "")
    if not m or (by and by != tool and by in holders().get(m, [])): m = marked(tool, bool(m))                      # a copied tool makes mattes of its own
    x = next((x for x in rows if x["source"] == [m, str(thing)] and x["type"] == kind), None)
    if x is None: items = d["plates"][plate]["items"]; x = {"type": kind, "num": number(items, kind), "note": name, "node": "", "source": [m, str(thing)]}; items.append(x)
    for q in rows + [x]:
        if q["source"][0] == m: q["by"] = tool
    x["file"] = {"path": path.replace("\\", "/"), "first": int(first), "last": int(last), "word": word}; save(d); return x


# ---- what other tools ask ----
def plate_above(name):
    """The registered plate this node gets through its main input, as (name, its record), or None."""
    plates = data()["plates"]; q = name
    for _ in range(200 if plates else 0):
        q = nuke.tcl("if {[catch {value root.%s.input0.name} r]} {return {}} {return $r}" % q)
        if not q or q == "0": return None
        p = plates.get(mark_of(q))
        if p and not p["type"].startswith("Shot"): return q, p
    return None


def plate_of(name):
    """The plate a tool works on: the one it is registered to, or else the one it's wired below. (node or "", record) or None."""
    d = data()["plates"]; m = mark_of(name); mine = [(k, p) for k, p in d.items() if m and any(x["node"] == m for x in p["items"])]
    up = plate_above(name) if len(mine) != 1 else None
    if not mine or (up and mark_of(up[0]) in [k for k, _ in mine]): return up
    return find(mine[0][0], mine[0][1].get("name", "")), mine[0][1]


def made(name, kind):
    """The node registered as this type with the tool's plate. The newest one that is still there. A comp element falls back on the plate it goes on."""
    got = plate_of(name); p = got[1] if got else None; held = holders() if p else {}
    for p in (p, data()["plates"].get(p.get("on")) if p else None):
        for x in sorted((x for x in p["items"] if x["type"] == kind), key=lambda x: -x["num"]) if p else ():
            q = find(x["node"], x.get("name", ""), held)
            if q and q != name: return q
    return ""


def camera_for(name): return made(name, "Camera Track")


def depth_for(name):
    """Buddy's own node when the plate has been analysed: depth in depth.Z, and its "away" knob says if it counts up with distance. Else the depth pass that was registered."""
    return made(name, "Lens Focus") or made(name, "Utility Depth")
