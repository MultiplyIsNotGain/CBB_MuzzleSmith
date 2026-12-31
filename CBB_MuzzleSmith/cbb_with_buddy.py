"""Loads the CBB Buddy that comes inside this tool, unless Nuke already has one that is as new or newer."""
import os
import re
import nuke

MINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "CBB_Buddy").replace("\\", "/")


def version(folder):
    """The version of the Buddy in this folder, such as (0, 2). None if there isn't one."""
    try:
        with open(os.path.join(folder, "cbb_buddy.py"), encoding="utf8") as f:
            found = re.search(r'^VERSION = "([\d.]+)"', f.read(), re.M)
    except OSError:
        return None
    return tuple(int(k) for k in found.group(1).split(".")) if found else (0,)


def load():
    mine, others = version(MINE), [version(p) for p in nuke.pluginPath()]
    if mine is None or any(v is not None and v >= mine for v in others):
        return False
    nuke.pluginAddPath(MINE)          # goes in front, so an older Buddy's menu entry opens this one
    menu = nuke.menu("Nodes").addMenu("CBB", icon="CBB.png")
    if not menu.findItem("CBB_Buddy"):
        menu.addCommand("CBB_Buddy", "import cbb_buddy_panel; cbb_buddy_panel.show()", icon="CBB_Buddy.png")
    return True
