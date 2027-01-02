"""CBB MuzzleSmith - the button that splits the elements into streams of their own, for grading or lens work, and merges them back over the plate."""
import nuke

import cbb_object_spots as spots
import cbb_shot as shot
import cbb_object_shell as shell, cbb_object_flash as flash

PARTS = (("light", "light", "Interactive light"), ("cases", "shells", "Empty cases"), ("smoke", "smoke", "Smoke"), ("flashes", "flashes", "Muzzle flashes"))          # in the order they go over the plate
GAP, TALL = 220, 1300          # how far the streams are from the plate's line, and how much room they take under this node


def box(q):
    """Where a node is: its left, top, width and height. Nuke only knows the size of one it has drawn."""
    v = lambda k, d: int(float(nuke.tcl("value %s.%s" % (q, k)) or d)); dot = nuke.tcl("class " + q) == "Dot"; w, h = (12, 12) if dot else (80, 18)
    try: a, b = [int(float(nuke.tcl("%s %s" % (k, q)))) for k in ("full_width", "full_height")]
    except (RuntimeError, ValueError): a, b = 0, 0
    return v("xpos", 0), v("ypos", 0), a or w, b or h


def places(n, plate):
    """Where everything goes: the plate's own line straight down under the plate, and this node with its streams to the right of it. Only this node moves. Gives the middle of the line, and the node's corner.
    If there are other nodes under the plate, the line steps to the right until it finds room."""
    px, py, pw, ph = box(plate); x, y, w, h = box(n.name()); mid = px + pw // 2; top = max(y, py + ph + 70); boxes = []
    for q in nuke.tcl("set o {}; foreach q [nodes] {lappend o [value $q.name]}; set o").split():
        if q in (plate, n.name()) or nuke.tcl("class " + q) in ("BackdropNode", "Viewer"): continue
        try: boxes.append(box(q))
        except (RuntimeError, ValueError): pass
    taken = lambda m: any(a + c > m - 50 and a < m + GAP + 4 * 220 and b + d > top - 40 and b < top + TALL or a + c > m - 6 and a < m + 6 and b + d > py + ph and b < top for a, b, c, d in boxes)
    for _ in range(200):
        if not taken(mid): break
        mid += 110
    return mid, mid + GAP - w // 2, top


def renew(n):
    """Streams split before v0.31 only add the flash as light. The flashes now have smoke of their own, so they go over the plate like the rest."""
    end = "%s_end_flashes" % n.name()
    with spots.around(n):
        if not nuke.exists(end): return
        for q in nuke.tcl("nodes").split():
            if nuke.tcl("class " + q) != "Merge2" or nuke.tcl("value %s.operation" % q) != "plus" or not nuke.tcl("value %s.name" % q).startswith("AddFlashes"): continue
            if nuke.tcl("value [input %s 1].name" % q) == end: nuke.tcl("knob %s.operation over; knob %s.Achannels rgba" % (q, q))


def split(n):
    """Plain Nuke nodes, made in TCL for the ten node limit. The plate comes straight from the plate input, so the node itself can go on showing everything together."""
    if n.input(0) is None: raise RuntimeError("Plug your plate in first.")
    name = n.name(); dot = lambda z: "%s_%s" % (name, z)          # dots don't show their names, so theirs say which node they belong to
    with spots.around(n):
        if nuke.exists(dot("elements")): raise RuntimeError("This node is already split into streams. To make them again, delete the old ones first.")
        i = 1
        while any(nuke.exists("%s%s%d" % (a, z.title(), i)) for z, _, _ in PARTS for a in ("", "Only", "Add", "Back", "Stack")) or nuke.exists("AddStack%d" % i): i += 1
        def q(z): a, _, b = z.partition("_"); return "%s%s%d" % (a.title(), b.title(), i) if a in ("only", "add", "back", "stack") or a in [k for k, _, _ in PARTS] else dot(z)
        plate = n.input(0).name(); line, nx, ny = places(n, plate); L, x, y = line - 40, line + GAP - 40, ny + 90; px, py, pw, ph = box(plate); mid = ny + box(name)[3] // 2; do = nuke.tcl; made = []
        def add(kind, z, text, X, Y, *ins):
            do("%s {inputs 0 name %s %s xpos %d ypos %d selected false}" % (kind, q(z), text, X, Y)); made.append(q(z))
            for a, k in enumerate(ins): do("input %s %d %s" % (q(z), a, k))
        nuke.Undo.begin("Split into streams")
        try:
            for j, (z, layer, title) in enumerate(PARTS):
                X = x + j * 220
                do('BackdropNode {inputs 0 name %s xpos %d ypos %d bdwidth 200 bdheight 400 tile_color 0x3f5f4fff note_font_size 18 label "%s\\nyour nodes go here"}' % (q("back_" + z), X - 60, y + 60, title)); made.append(q("back_" + z))
            was = plate
            if line != px + pw // 2: add("Dot", "corner", "", line - 6, py + ph // 2 - 6, plate); was = q("corner")          # something is under the plate, so its line goes across first
            add("Dot", "feed", "", line - 6, mid - 6, was); do("knob %s.xpos %d; knob %s.ypos %d; input %s 0 %s" % (name, nx, name, ny, name, q("feed"))); add("Dot", "plate", 'label "  the plate"', L + 34, y, q("feed")); add("Dot", "elements", "", x + 34, y, name); was, bus, stack = q("plate"), q("elements"), ""
            for j, (z, layer, title) in enumerate(PARTS):
                X = x + j * 220
                if j: add("Dot", "bus%d" % j, "", X + 34, y, bus); bus = q("bus%d" % j)
                add("Shuffle", z, "in %s" % layer, X, y + 130, bus); add("Remove", "only_" + z, "operation keep channels rgba", X, y + 170, q(z)); add("Dot", "end_" + z, "", X + 34, y + 520 + j * 80, q("only_" + z))
                if z == "light": add("Merge2", "add_light", "operation screen bbox B output rgb", L, y + 514, was, q("end_light")); was = q("add_light")          # it falls on the plate itself, so it goes there and not through a lens
                elif stack: add("Merge2", "stack_" + z, "operation over", x + 220, y + 514 + j * 80, stack, q("end_" + z)); stack = q("stack_" + z)
                else: stack = q("end_" + z)
            do('BackdropNode {inputs 0 name %s xpos %d ypos %d bdwidth 200 bdheight 190 tile_color 0x33414fff note_font_size 18 label "All the elements\\nyour nodes go here"}' % (q("back_stack"), x + 160, y + 810)); made.append(q("back_stack"))
            add("Dot", "stack_end", "", x + 254, y + 1030, stack); add("Merge2", "add_stack", "operation over bbox B output rgb", L, y + 1024, was, q("stack_end")); was = q("add_stack")
            add("Dot", "together", 'label "  everything together"', L + 34, y + 1100, was)
            if focus(n): made += lens(n, False)
        finally: nuke.Undo.end()
        if nuke.GUI:
            do("foreach q [nodes] {knob $q.selected false}")
            for k in made: do("knob %s.selected true" % k)
            nuke.zoomToFitSelected()


def focus(n):
    """CBB Buddy's focus for the plate this node works on, once it has been found, or nothing. It is only read by its knobs, so Buddy doesn't have to be installed."""
    q = shot.made(n.name(), "Lens Focus") if "." not in n.fullName() else ""
    ok = q and all(nuke.tcl("exists %s.%s" % (q, k)) == "1" for k in ("focus", "high", "low", "blur", "clicks")) and nuke.tcl("value %s.clicks" % q)
    return q if ok else ""


# The distance is worked out from the node's own numbers and the depth at the gun, never read from the picture. When both come down one wire, Bokeh asks for the distance first and Nuke draws every element along with it on one core: ten times slower.
# @ is the MuzzleSmith node and # is Buddy's focus. Every link to them sits on the group itself: Nuke doesn't mend links inside a group when a node is renamed. A flash is a card along the barrel: one divided by the distance of a card runs evenly across the picture. Shells.near is how big the nearest case looks, so it gives how far away it is.
KNOBS = [('long', 'max(1e-9,sqrt(@.li_d.x*@.li_d.x+@.li_d.y*@.li_d.y+@.li_d.z*@.li_d.z))'), ('way', 'max(1e-9,sqrt(@.li_m.x*@.li_m.x+@.li_m.y*@.li_m.y+@.li_m.z*@.li_m.z))'), ('va', '(@.li_m.x*@.li_d.x+@.li_m.y*@.li_d.y+@.li_m.z*@.li_d.z)/(long*way)'), ('nx', '@.li_m.x/way-va*@.li_d.x/long'), ('ny', '@.li_m.y/way-va*@.li_d.y/long'), ('nz', '@.li_m.z/way-va*@.li_d.z/long'), ('nm', 'nx*@.li_m.x+ny*@.li_m.y+nz*@.li_m.z'), ('mz', 'max(1e-4,-@.li_m.z)'), ('tip', 'mz/max(mz*.15,-(@.li_m.z+@.li_d.z*@.fl_size))'), ('foc', '@.focal/@.haperture'), ('u', '@.li_m.x/mz*foc+.5'), ('v', '@.li_m.y/mz*foc*@.width/@.height+.5'), ('held', '@.Flashes.Put0.s'), ('kind', '@.li_kind'), ('w', '@.width'), ('h', '@.height'), ('near', '@.Shells.near'), ('big', '@.size'), ('high', '#.high'), ('low', '#.low')]
CARD = ("(parent.nx*(x+.5-width/2)/(parent.foc*width)+parent.ny*(y+.5-height/2)/(parent.foc*width)-parent.nz)", "clamp(abs(parent.nm)<.02*parent.way?1:parent.mz*k/parent.nm,.8*min(1,parent.tip),max(1,parent.tip))")
CASE = ("0", "(parent.near>0?parent.mz*parent.near/(%g*parent.big*parent.foc*width):1)" % shell.REACH)
GROUP = """Group {inputs 0 name %s label "how far away" xpos %d ypos %d selected false disable {{%s}} addUserKnob {20 User} %s}
Input {inputs 0 name Depth number 1 xpos 200 ypos 0}
FrameHold {name Fired first_frame {{parent.held}} xpos 200 ypos 60}
Expression {name Take expr0 "max(0,depth.Z!=0?depth.Z:r)" expr1 0 expr2 0 expr3 0 xpos 200 ypos 110}
Expression {name AtGun expr0 "parent.kind?max(max(max(max(r(parent.u*width+(0)*width,parent.v*height+(0)*width),r(parent.u*width+(0.0073)*width,parent.v*height+(0)*width)),r(parent.u*width+(-0.0073)*width,parent.v*height+(0)*width)),r(parent.u*width+(0)*width,parent.v*height+(0.0073)*width)),r(parent.u*width+(0)*width,parent.v*height+(-0.0073)*width)):min(min(min(min(r(parent.u*width+(0)*width,parent.v*height+(0)*width),r(parent.u*width+(0.0073)*width,parent.v*height+(0)*width)),r(parent.u*width+(-0.0073)*width,parent.v*height+(0)*width)),r(parent.u*width+(0)*width,parent.v*height+(0.0073)*width)),r(parent.u*width+(0)*width,parent.v*height+(-0.0073)*width))" expr1 0 expr2 0 expr3 0 xpos 200 ypos 160}
Reformat {name Big type "to box" box_width {{parent.w}} box_height {{parent.h}} box_fixed true resize distort filter impulse xpos 200 ypos 210}
Expression {name Far temp_name0 k temp_expr0 "%s" temp_name1 q temp_expr1 "%s" expr0 "%s" xpos 200 ypos 260}
Input {inputs 0 name Picture xpos 0 ypos 0}
Copy {inputs 2 name Join from0 rgba.red to0 depth.Z bbox B xpos 0 ypos 320}
Remove {name Out operation keep channels rgba channels2 depth xpos 0 ypos 380}
Output {name Output1 xpos 0 ypos 440}
end_group"""


def beside(n, z):
    """A small dot next to a stream's Bokeh, with a hidden wire back to the depth, so no wire runs across the script."""
    import cbb_object_camera as camera
    do, d, dot, feed = nuke.tcl, "%s_far_%s" % (n.name(), z), "%s_depth_%s" % (n.name(), z), camera.feeds(n)
    if nuke.exists(dot) or not feed or (camera.plugged.up("root." + d, 1)[5:] or feed) != feed: return False          # a depth the artist plugged in stays
    do('Dot {inputs 0 name %s label "depth" note_font_size 12 hide_input true xpos %d ypos %d selected false}' % (dot, int(float(do("value %s.xpos" % d))) + 120, int(float(do("value %s.ypos" % d))) + 4))
    do("input %s 0 %s" % (dot, feed)); do("input %s 1 %s" % (d, dot)); return True


def lens(n, step=True):
    """A Bokeh on each element, just before they are put together. Two nodes each: a small group that works out the depth in CBB Buddy's own units, and an ordinary Bokeh."""
    import cbb_object_camera as camera
    name, F, do = n.name(), focus(n), nuke.tcl
    with spots.around(n):
        if not nuke.exists(name + "_elements"): raise RuntimeError("Press Split into streams first. It adds the Bokehs too.")
        if not F: raise RuntimeError("Find the focus of this plate in CBB Buddy first, then press this again.")
        if not camera.feeds(n): raise RuntimeError("The depth input has your own depth plugged in, and the focus is in CBB Buddy's. Unplug it, so this node uses Buddy's depth.")
        todo = [z for z in ("cases", "smoke", "flashes") if nuke.exists("%s_end_%s" % (name, z)) and not nuke.exists("%s_bokeh_%s" % (name, z))]
        have = [z for z in ("cases", "smoke", "flashes") if nuke.exists("%s_far_%s" % (name, z)) and not nuke.exists("%s_depth_%s" % (name, z))]
        if not todo:
            if step: nuke.Undo.begin("Tidy the depth wires")
            try: tidied = [z for z in have if beside(n, z)]
            finally:
                if step: nuke.Undo.end()
            if tidied: return ["%s_depth_%s" % (name, z) for z in tidied]
            raise RuntimeError("Each stream has its Bokeh already.")
        flash.light(n); away = do("value %s.away" % F) in ("1", "true"); guess = not away and do("exists %s.before" % F) == "1" and do("value %s.before" % F) != "own"          # see feed() in cbb_object_camera.py
        far = lambda v: ("20-10*(1/max(%s,N.low/2)-1/N.high)/(1/N.low-1/N.high)" % v if away else "2*N.high-%s" % v).replace("N.", F + ".")          # Bokeh wants depth that counts up, evenly with the blur
        wide = "10" if away else "(%s.high-%s.low)" % (F, F); made = []
        if step: nuke.Undo.begin("Add Bokehs")
        try:
            for z in todo:
                end = "%s_end_%s" % (name, z); src = do("value %s.input0.name" % end)
                v = "r" + ("/q" if away else "*sqrt(q)" if guess else "*q")
                x, y = int(float(do("value %s.xpos" % end))) - 34, int(float(do("value %s.ypos" % end))); d, b = "%s_far_%s" % (name, z), "%s_bokeh_%s" % (name, z); off = "%s.%s<1" % (name, dict(cases="Shells.air", smoke="Smoke.live", flashes="Flashes.live")[z])
                k, q = CASE if z == "cases" else CARD; do((GROUP % (d, x, y - 92, off, " ".join("addUserKnob {7 %s +INVISIBLE} %s {{%s}}" % (a, a, e) for a, e in KNOBS), k, q, far(v).replace(F + ".", "parent."))).replace("@", name).replace("#", F)); beside(n, z); do("input %s 0 %s" % (d, src))
                do('Bokeh {inputs 0 name %s depthStyle Real focalPlane {{"%s"}} focusRegionSize {{"2*%s"}} multiplier {{"%s.blur>0?2*%s.blur*%s:20"}} disable {{%s}} xpos %d ypos %d selected false}' % (b, far(F + ".focus"), wide, F, F, wide, off, x, y - 46)); do("input %s 0 %s" % (b, d)); do("input %s 0 %s" % (end, b)); made += [d, b, "%s_depth_%s" % (name, z)]
        finally:
            if step: nuke.Undo.end()
    return made
