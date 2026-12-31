CBB MuzzleSmith v0.49
Tracks the gun in your shot, then adds muzzle flashes, smoke, empty cases and interactive light that follow it.
An early test version, made in Nuke Indie 17.1 on Windows.

INSTALL
1. Open your .nuke folder. On Windows, press Windows + R and enter %USERPROFILE%\.nuke
2. Copy the CBB_MuzzleSmith folder into it. You want the one with this README directly inside it.
3. Open init.py in .nuke, or make a new text file with that name. Add these lines:

   import nuke
   nuke.pluginAddPath('./CBB_MuzzleSmith')

4. Restart Nuke. CBB_MuzzleSmith is under CBB in the node toolbar.

CBB BUDDY COMES WITH IT
CBB Buddy 0.2 is inside this folder and loads by itself. It keeps track of your plate, camera and depth.
If you already have the same Buddy or a newer one, yours is used.

GOOD TO KNOW
Save your script before you start. The empty cases are saved in a CBB_cache folder beside it.
It has its own tracker and its own copy of NumPy, whose licence is in the vendor folder.
Only Windows has been tested, and the tracker's NumPy is for Windows.
The Make depth button in Buddy needs a separate set-up that isn't in this download. A depth pass of your own works.

How it all works: couldbebetter.art

Free under the MIT licence. Made by Mark Gordon, couldbebetter.art
