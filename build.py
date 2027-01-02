"""Makes release/CBB_MuzzleSmith.zip from the CBB_MuzzleSmith folder, once every version number agrees. python build.py"""
import os, re, sys, zipfile
os.chdir(os.path.dirname(os.path.abspath(__file__)))
read = lambda p: open(p, encoding="utf8").read()
version = re.search(r'^VERSION = "(.+?)"', read("CBB_MuzzleSmith/cbb_object.py"), re.M).group(1)
for path, want in (("README.md", "(v%s)"), ("CBB_MuzzleSmith/README.txt", "CBB MuzzleSmith v%s\n"), ("CBB_MuzzleSmith/nodes/CBB_MuzzleSmith.nk", "CBB MuzzleSmith v%s,"), ("CBB_MuzzleSmith/nodes/CBB_MuzzleSmith.nk", "ver_no v%s\n")):
    if want % version not in read(path): sys.exit("%s doesn't say v%s" % (path, version))
os.makedirs("release", exist_ok=True)
with zipfile.ZipFile("release/CBB_MuzzleSmith.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
    for d, dirs, files in os.walk("CBB_MuzzleSmith"):
        dirs[:] = [k for k in dirs if k not in ("__pycache__", "CBB_Buddy")]
        for f in files: out.write(os.path.join(d, f))
print("v%s, %.1f MB" % (version, os.path.getsize("release/CBB_MuzzleSmith.zip") / 1e6))
