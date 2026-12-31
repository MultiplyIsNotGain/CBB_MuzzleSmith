"""Makes release/CBB_MuzzleSmith.zip: this tool, with CBB Buddy inside it. python build.py [Buddy folder]"""
import os, re, sys, zipfile
os.chdir(os.path.dirname(os.path.abspath(__file__)))
buddy = sys.argv[1] if len(sys.argv) > 1 else "../CBB_Buddy/CBB_Buddy"
os.makedirs("release", exist_ok=True)
with zipfile.ZipFile("release/CBB_MuzzleSmith.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
    for top, to in (("CBB_MuzzleSmith", "CBB_MuzzleSmith"), (buddy, "CBB_MuzzleSmith/CBB_Buddy")):
        for d, dirs, files in os.walk(top):
            dirs[:] = [k for k in dirs if k not in ("__pycache__",) and not (top != buddy and k == "CBB_Buddy")]
            for f in files:
                p = os.path.join(d, f)
                name = to + "/" + os.path.relpath(p, top).replace("\\", "/")
                if top == buddy and f == "README.txt":          # the bundled Buddy's own number
                    v = re.search(r'^VERSION = "(.+?)"', open(buddy + "/cbb_buddy.py", encoding="utf8").read(), re.M).group(1)
                    out.writestr(name, re.sub(r"^CBB Buddy v\S+", "CBB Buddy v" + v, open(p, encoding="utf8").read())); continue
                out.write(p, name)
print("%.1f MB" % (os.path.getsize("release/CBB_MuzzleSmith.zip") / 1e6))
