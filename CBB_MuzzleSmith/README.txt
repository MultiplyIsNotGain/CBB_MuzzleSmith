CBB MuzzleSmith v0.57
Tracks the gun in your shot, then adds muzzle flashes, smoke, empty cases and interactive light that follow it.
An early test version, made in Nuke Indie 17.1 on Windows.

INSTALL
1. Open your .nuke folder. On Windows, press Windows + R and enter %USERPROFILE%\.nuke
2. If you have an older CBB_MuzzleSmith folder in there, delete it first. Keep your own elements folder if you put it inside.
3. Copy the CBB_MuzzleSmith folder into it. You want the one with this README directly inside it.
4. Open init.py in .nuke, or make a new text file with that name. Add these lines:

   import nuke
   nuke.pluginAddPath('./CBB_MuzzleSmith')

5. Restart Nuke. CBB_MuzzleSmith is under CBB in the node toolbar.

CBB BUDDY
All CBB tools are designed to work with CBB Buddy, their companion app. If you use any of them, we strongly suggest installing it. It's a separate download.
Get it at couldbebetter.art. MuzzleSmith also works without it.
Up to v0.52, a copy of Buddy came inside this folder. If that was your only Buddy, download it on its own now.

GOOD TO KNOW
Save your script before you start. The empty cases are saved in a CBB_cache folder beside it.
It has its own tracker and its own copy of NumPy, whose licence is in the vendor folder.
Only Windows has been tested, and the tracker's NumPy is for Windows.

How it all works: couldbebetter.art

Free under the MIT licence. Made by Mark Gordon, couldbebetter.art
