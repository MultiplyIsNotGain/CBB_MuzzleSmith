"""Where CBB tools keep the maps and renders they make. Every tool carries this same file, so none needs another.

In order: the location set in CBB Buddy (saved in the script), the node's own folder, the studio's CBB_CACHE
environment variable, then a CBB_cache folder next to the script.
"""
import os
import re
import tempfile

import nuke

ROOT = "cbb_location"       # Buddy's setting, kept in the script itself


def tidy(text): return (text or "").strip().strip('"').replace("\\", "/")


def worked_out(text):
    """Studios can use $SHOT, %SHOT% or Nuke's own [ ] expressions in a location."""
    path = tidy(text)
    if not path: return ""
    path = tidy(os.path.expandvars(path))
    if "[" in path:
        try: path = tidy(nuke.tcl("subst", "-nobackslashes", path))
        except RuntimeError as e: raise RuntimeError("The CBB location doesn't work out: %s\n%s" % (path, e))
    if "$" in path or re.search(r"%\w+%", path): raise RuntimeError("Part of the CBB location isn't set on this computer: %s" % path)
    if not os.path.isabs(path) or (os.name == "nt" and not re.match(r"[A-Za-z]:/|//", path)):
        raise RuntimeError("The CBB location has to be a full path: %s" % path)
    return path if re.match(r"([A-Za-z]:)?/$", path) else path.rstrip("/")


def from_buddy():
    k = nuke.root().knob(ROOT)
    return tidy(k.value()) if k else ""


def script():
    path = tidy(nuke.root().name())
    return path if os.path.isabs(path) and os.path.isdir(os.path.dirname(path)) else ""


def stem(): return re.sub(r"\W+", "_", os.path.splitext(os.path.basename(script()))[0]) if script() else "unsaved"


def shared(own="", pushed=""):
    """(folder, who set it), or ("", "") when nobody has. A folder Buddy filled in doesn't count as the node's own."""
    own = "" if tidy(own) == tidy(pushed) else own
    for text, who in ((from_buddy(), "Buddy"), (own, "this node"), (os.environ.get("CBB_CACHE"), "your studio")):
        if tidy(text): return worked_out(text), who
    return "", ""


def home(own="", pushed=""):
    return shared(own, pushed)[0] or (os.path.dirname(script()) if script() else tidy(tempfile.gettempdir())).rstrip("/") + "/CBB_cache"


def make(path):
    try: os.makedirs(path)
    except OSError as e: raise RuntimeError("Can't make a folder in the CBB location.\n%s\n%s" % (path, e.strerror or e))
    return path


def new_folder(parts, own="", pushed=""):
    """Always a fresh folder, so two shots whose scripts share a name can't save over each other."""
    path = "/".join([home(own, pushed), stem()] + list(parts)); n, free = 1, path
    while os.path.exists(free): n += 1; free = "%s_%d" % (path, n)
    return make(free)


def for_node(g, word):
    import time
    own, pushed = (g.knob(k).value() if g.knob(k) else "" for k in ("keep_in", "keep_by"))
    path = new_folder([g.name(), time.strftime(word + "_%Y%m%d_%H%M%S")], own, pushed)
    if from_buddy() and g.knob("keep_in") and g.knob("keep_by"):
        for k in ("keep_in", "keep_by"): g[k].setValue(from_buddy())
    return path
