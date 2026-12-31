"""Is this picture linear? For any CBB tool that hands a plate to a tracker or an AI model: those want sRGB, and a working script is normally linear.
Nuke can't tell from the pixels, so this follows the wire up to the Read and notes what each step does to the colours. No other CBB file is needed.

    kind(name)      "linear", "sRGB" or "log" for what comes out of the node with this full name, and a few words on why"""
import nuke

FLOAT = (".exr", ".hdr", ".sxr")                             # files that are linear unless somebody says otherwise


def ask(path, knob):
    try: return nuke.tcl("value {%s.%s}" % (path, knob)) or ""          # TCL, since Nuke Indie counts every node Python looks at
    except RuntimeError: return ""


def space(name):
    """What a colour space's name says about it."""
    q = name.lower()
    if any(k in q for k in ("linear", "acescg", "aces2065", "scene_lin", "interchange", "lin_", "lin ")) or q in ("lin", "aces", "rgb", "cie-xyz"): return "linear"          # Nuke's Colorspace node calls linear RGB
    if any(k in q for k in ("log", "cineon", "acescc", "pq", "st2084", "hlg", "s-log", "v-log", "redlog")): return "log"
    return "" if any(k in q for k in ("raw", "data", "none", "reference", "default", "hsv", "hsl", "ypbpr", "ycbcr", "cie-")) or not q else "sRGB"


def kind(name):
    at, top = name, []
    for _ in range(400):
        if not at: break
        try: what = nuke.tcl("class {%s}" % at)
        except RuntimeError: break
        if ask(at, "disable") not in ("1", "true"):
            out = ""
            if what == "Colorspace": out = space(ask(at, "colorspace_out"))
            elif what == "OCIOColorSpace": out = space(ask(at, "out_colorspace"))
            elif what == "OCIODisplay": out = "linear" if ask(at, "invert") in ("1", "true") else "sRGB"
            elif what == "OCIOLogConvert": out = "log" if ask(at, "operation").endswith("log") else "linear"
            elif what == "Log2Lin": out = "log" if ask(at, "operation") == "lin2log" else "linear"
            if out: return out, "%s makes it %s" % (at.split(".")[-1], out)
        if what == "Read":
            file = ask(at, "file").lower(); raw = ask(at, "raw") in ("1", "true"); chosen = ask(at, "colorspace"); label = at.split(".")[-1]
            same = raw or space(chosen) in ("linear", "") and not chosen.startswith("default")          # the numbers come in just as they are in the file
            if not same or file.endswith(FLOAT): return "linear", "%s reads it as linear" % label
            return ("log" if file.endswith((".dpx", ".cin")) else "sRGB"), "%s reads it without converting" % label
        try: up = nuke.tcl("if {[catch {value {%s.input0.name}} r]} {return {}} {return $r}" % at) or ""
        except RuntimeError: up = ""
        at = "%s.%s" % (at.rsplit(".", 1)[0], up) if up and up != "0" and "." in at else up if up != "0" else ""
    return "linear", "nothing says otherwise"


def power(what): return ".4545" if what == "linear" else "1"          # sRGB and log are both already close to how the eye sees it
