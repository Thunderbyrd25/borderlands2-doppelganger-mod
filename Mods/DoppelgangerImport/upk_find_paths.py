"""
List exports of a (decompressed) package whose leaf name contains any of the keywords.

    python upk_find_paths.py <package.upk> <keyword> [<keyword> ...]

Prints "<export index> <class leaf> <full object path>"; used to find where a BL2 object
is cooked (Startup.upk vs a *_Dynamic map package) and to spot shadow copies.
"""
import sys
sys.path.insert(0, r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\DoppelgangerImport")
from upk_dump_props import Pkg
pkg = Pkg(sys.argv[1])
for j in range(len(pkg.exports)):
    p = pkg.obj_path(j + 1)
    leaf = p.split(".")[-1].split(":")[-1]
    if any(k.lower() in leaf.lower() for k in sys.argv[2:]):
        print(j + 1, pkg.class_of(j + 1).split(".")[-1], p)
