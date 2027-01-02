"""CBB MuzzleSmith - the empty cases played back from disk. Drawing them in 3D with motion blur is slow, so once they look right they can be saved and read back. The panel always says which of the two is showing."""
import hashlib
import os
import re

import nuke

import cbb_object_input as plugged
import cbb_object_shell as shell
import cbb_place as place

KEEP = "sc_file sc_live sc_on sc_sign sc_first sc_last".split()
LOOK = [k for k in shell.KEEP if k not in ("sh_cut", "sh_on", "sh_out", "out_what", "sh_flag", "sh_proxy")] + "object geo_file size stretch translate rotate focal haperture cam_data cam_link cam_size".split()          # what changes how the cases look
OLD = "<b><font color='#ffa000'>%s</font></b>"


def sign(n):
    cut = "\nmatte " + plugged.up("root." + n.fullName(), 1) if n.knob("sh_cut") and n["sh_cut"].getValue() == 0 and n["mt_on"].value() else ""
    return hashlib.sha1(("\n".join("%s %s" % (k, n[k].toScript()) for k in LOOK if n.knob(k)) + cut).encode("utf8", "replace")).hexdigest()


def look(n):
    """Which cases are showing, and a line that says so. Cheap, so it runs at every change."""
    if not n.knob("sc_file"): return
    has = n["sc_file"].value(); play = 1 if has and not n["sc_live"].value() else 0; span = "%d to %d" % (n["sc_first"].value(), n["sc_last"].value())
    if n["sc_on"].value() != play: n["sc_on"].setValue(play)
    if n["sc_live"].enabled() != bool(has): n["sc_live"].setEnabled(bool(has))
    if not has: text = "Showing the live cases. Happy with them? Save them for quick playback."
    elif not os.path.isdir(os.path.dirname(has)): text = OLD % "THE SAVED CASES ARE GONE" + "  Tick show live cases, or save them again."
    else:
        new = sign(n) != n["sc_sign"].value()
        if play: text = OLD % ("PLAYING SAVED CASES" + (", SETTINGS CHANGED SINCE" if new else "")) + "<br>Frames %s. Changes won't show until you tick show live cases." % span
        else: text = "Showing the live cases. " + ("They have changed since you saved them: save them again when you're happy." if new else "The saved ones still match: untick show live cases to play them.")
    if n["sc_flag"].value() != text: n["sc_flag"].setValue(text)


def runs(fs):
    """[3, 4, 5, 9] as [(3, 5), (9, 9)]."""
    out = []
    for f in fs:
        if out and out[-1][1] == f - 1: out[-1][1] = f
        else: out.append([f, f])
    return out


def folder(n):
    """A new one each time, so an older script still finds its own. It goes in the location set in CBB Buddy or by the studio, or beside the script when there is none."""
    if place.shared()[0]: return place.new_folder([n.fullName().replace(".", "_"), "cases"])
    script = nuke.root().name()
    if script in ("", "Root") or not os.path.isabs(script): raise RuntimeError("Save your script first. The cases are saved in a folder beside it, unless you set a location in CBB Buddy.")
    base = os.path.join(os.path.dirname(script), "CBB_cache", "%s_%s_cases" % (re.sub(r"\.\w+$", "", os.path.basename(script)), n.fullName().replace(".", "_"))); i = 1
    while os.path.exists("%s_%03d" % (base, i)): i += 1
    return place.make("%s_%03d" % (base, i))


def save(n):
    """Draw the live cases once, at full quality, and play them from disk from then on."""
    import cbb_object as c
    if not n["sh_on"].value(): raise RuntimeError("Turn on add empty cases first.")
    a, b = c.clip(n); air = "root.%s.Shells.air" % n.fullName(); fs = [f for f in range(a, b + 1) if float(nuke.tcl("expression {%s(%d)}" % (air, f)) or 0) > 0]
    if not fs: raise RuntimeError("There are no cases to save yet. Press Solve everything first.")
    where = folder(n).replace("\\", "/"); path = where + "/cases.%04d.exr"; root = nuke.root(); small = root["proxy"].value()
    with c._Quiet(n), c._NoUndo():
        try:
            if small: root["proxy"].setValue(False)
            n["sh_full"].setValue(True); n.begin()
            try:
                nuke.tcl("Write {inputs 0 name CBB_tmp_cases channels rgba file {%s} file_type exr raw true datatype {16 bit half} compression {Zip (1 scanline)}}" % path); nuke.tcl("input CBB_tmp_cases 0 Shells")
                for p, q in runs(fs): nuke.tcl("execute CBB_tmp_cases %d,%d,1" % (p, q))
            finally:
                if nuke.exists("CBB_tmp_cases"): nuke.tcl("delete CBB_tmp_cases")
                n.end()
        except RuntimeError as e: raise RuntimeError("The cases weren't saved, so you still see what you had. %s" % e)
        finally:
            n["sh_full"].setValue(False)
            if small: root["proxy"].setValue(True)
        lost = [f for f in fs if not os.path.exists(path % f)]
        if lost: raise RuntimeError("The cases weren't saved, so you still see what you had. %d frames are missing, from %d." % (len(lost), lost[0]))
        n["sc_file"].setValue(path); n["sc_first"].setValue(fs[0]); n["sc_last"].setValue(fs[-1]); n["sc_sign"].setValue(sign(n)); n["sc_live"].setValue(False); look(n)
    return len(fs)
