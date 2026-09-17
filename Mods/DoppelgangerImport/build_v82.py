"""v82: the three flavour quotes that live inside a SkillDescription (Optimism, Compound Interest, Supply
and Demand) become card lines like the other ten: an AttributePresentationDefinition with TPS's orange
<font> prefix/suffix appended to the skill's SkillEffectPresentations (cloned from Merger's), and the
"<br><br>quote" dropped from the description text. A <font> tag inside the description itself coloured
the per-rank stat lines below it (why the tags were stripped on 2026-09-13)."""
import os
import shutil
import subprocess
import sys

D = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\DoppelgangerImport"
B = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\upk backups\DLC_Tulip_Content"
src = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v81.upk")
dst = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v82.upk")
LQ, RQ = chr(0x201C), chr(0x201D)
QUOTES = {
    "Quince_Doppel_FreeEnterprise.Skills.CompoundInterest": LQ + "The most powerful force in the universe is compound interest." + RQ,
    "Quince_Doppel_GreaterGood.Skills.Optimism": LQ + "Believing in yourself is only good advice if you're me.  And you're not.  So stop wasting your time, kiddo." + RQ,
    "Quince_Doppel_FreeEnterprise.Skills.SupplyAndDemand": LQ + "The greatest achievement of mankind was the realization that voluntary exchange enables both parties to profit; not one at the expense of the other.  The pie is not fixed, nor has it ever been." + RQ,
}
TEMPLATE = "Quince_Doppel_FreeEnterprise.Skills.Merger.AttributePresentationDefinition_16"
LEAF = "AttributePresentationDefinition_9"


def run(*args, tail=1):
    r = subprocess.run([sys.executable] + list(args), cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("FAILED:", args[0], args[1:3], chr(10), r.stdout[-3000:], chr(10), r.stderr[-2000:])
        sys.exit(1)
    for l in r.stdout.strip().splitlines()[-tail:]:
        print("  ", l[:200])


a, b = os.path.join(B, "v82_a.upk"), os.path.join(B, "v82_b.upk")
shutil.copyfile(src, a)


def step(tool, *args):
    global a, b
    run(tool, a, b, *args)
    a, b = b, a


step("digijack_shadercache.py")
step("upk_clone_exports.py", *[f"{TEMPLATE}|AttributePresentationDefinition|{skill}|{LEAF}" for skill in QUOTES])
step("digijack_shadercache.py")
for skill, quote in QUOTES.items():
    step("upk_set_str.py", f"{skill}.{LEAF}", "Description", quote)
    step("digijack_shadercache.py")
    step("upk_append_array.py", skill, "SkillEffectPresentations", f"{skill}.{LEAF}|AttributePresentationDefinition")
    step("digijack_shadercache.py")
    step("upk_set_str.py", skill, "SkillDescription", "--sub", "<br><br>" + quote, "")
    step("digijack_shadercache.py")
step("upk_compact.py")
step("digijack_shadercache.py")
shutil.copyfile(a, dst)
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
print("wrote", dst, os.path.getsize(dst))
