"""
Describe every shipped game file as copies out of the player's own TPS / BL2 files plus our own
bytes, so the release carries no TPS content (decided 2026-09-17).

    python delta_make.py [--out <dir>] [--version <v>] [--only <substring>]

For each target (the live install's copy of a shipped file) the tool finds every run of 128+ bytes
that exists verbatim in one of the SOURCES (TPS and BL2 files, inflated the way upkinflate.py
does it on the player's machine: packages to their decompressed layout, texture caches to their
chunk payloads) and writes a .delta: a zlib stream of COPY(source, offset, length) and
LITERAL(bytes) ops. assets_manifest.json lists the targets (path, size, sha1, delta or copy),
the sources they need (store, path, size, sha1, kind, and for a texture cache its chunk index) and
which byte ranges of each source a target reads, so the in-game builder inflates only those chunks.
The report at the end says how many bytes of each target are ours.

Matching: every source is indexed by the hash of each 64-byte block at a 64-byte stride; the
target is probed at every byte offset and a hit is extended both ways. A copied run of at least
two blocks always contains an aligned block, shorter runs stay literal.
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upkinflate  # noqa: E402

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
TPS = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
BLOCK = 64
MIN_COPY = 1024          # shorter runs stay literal: a 130-byte copy out of a package the player would otherwise never open is not worth the dependency
MAGIC = b"DGD1"

# id -> (store, [relative paths, alternatives in order], kind). Order is priority: a block found in
# several sources is credited to the first, so the ones every build needs anyway come first.
SOURCES = {}


def _src(store, rel, kind, alts=()):
    SOURCES[f"{store}:{rel}"] = (store, [rel] + list(alts), kind)


for rel in ("DLC/Quince/Compat/Content/Quince_Doppel_Streaming_SF.upk", "DLC/Quince/Compat/Content/Quince_Startup_SF.upk",
            "DLC/Quince/Compat/Content/GD_Quince_Dialog_SF.upk"):
    _src("tps", rel, "package")
# No source under WillowGame/CookedPCConsole: the base game's own packages are not the same bytes on
# every install (a player on the Epic Handsome Collection failed the check on GD_Siren_Streaming_SF,
# as two others had on the Tulip audio pack), and all seven of them together only ever contributed
# 0.43 MB, which now travels as literal bytes instead. The DLC packages below have matched on every
# store so far; if one ever does not, drop it the same way (2026-09-22).
for rel in ("DLC/Tulip/Compat/Content/GD_Tulip_Mechro_Streaming_SF.upk", "DLC/Tulip/Compat/Content/Tulip_Startup_SF.upk",
            "DLC/Flax/Compat/Content/CD_Soldier_Head_Pumpkin_SF.upk", "DLC/Nasturtium/Compat/Content/CD_Soldier_Head_SoldierE_SF.upk",
            "DLC/Nasturtium/Compat/Content/CD_Soldier_Head_SoldierVday_SF.upk"):
    _src("bl2", rel, "package")
# Sponsored By's large HUD slot (Doppelganger_HUD.upk): three textures of TPS's own HUD and the Flash
# tags of its SubroutineAlert clip, from the base game's Startup.upk with UI_HUD.HUD's movie body
# inflated behind it. A base-game package can differ between store builds (the reason nothing else
# comes from a CookedPCConsole file), so this source feeds that one target and nothing else (its own
# group below), and the target is optional to the builder: a mismatch costs the slot, not Jack.
_src("tps", "WillowGame/CookedPCConsole/Startup.upk", "package+swf:UI_HUD.HUD")
for rel in ("DLC/Quince/Compat/Audio/Audio_Banks_quince.pck", "DLC/Quince/Compat/Audio/Audio_Streaming_quince.pck",
            "DLC/Quince/Compat/Audio/English(US)/Audio_Banks_quince.pck", "DLC/Quince/Compat/Audio/English(US)/Audio_Streaming_quince.pck"):
    _src("tps", rel, "raw")
for rel in ("DLC/Tulip/Compat/Audio/Audio_Banks_tulip.pck", "DLC/Tulip/Compat/Audio/Audio_Streaming_tulip.pck",
            "DLC/Tulip/Compat/Audio/English(US)/Audio_Banks_tulip.pck", "DLC/Tulip/Compat/Audio/English(US)/Audio_Streaming_tulip.pck"):
    _src("bl2", rel, "raw")
# TPS's own customization packages, one per head / skin, from every DLC that has some (the licensed
# folder first, the compat copy of the same file as the alternative)
for dlc, subs in (("Quince", ("Compat",)), ("Marigold", ("Compat", "Lic")), ("Petunia", ("Compat", "Lic")), ("Crocus", ("Compat", "Lic"))):
    seen = set()
    for sub in subs:
        d = os.path.join(TPS, "DLC", dlc, sub, "Content")
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.startswith("CD_Doppel_") and f not in seen:
                seen.add(f)
                alts = [f"DLC/{dlc}/{s2}/Content/{f}" for s2 in subs if s2 != sub and os.path.isfile(os.path.join(TPS, "DLC", dlc, s2, "Content", f))]
                _src("tps", f"DLC/{dlc}/{sub}/Content/{f}", "package", alts)
# BL2's Mechromancer customization packages: the templates ours were built on
_BL2_CD = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content")
for f in sorted(os.listdir(_BL2_CD)):
    if f.startswith("CD_Mechro_"):
        _src("bl2", "DLC/Tulip/Compat/Content/" + f, "package")
# DLC texture caches only, for the same reason as the packages above: the base game's two caches gave
# 0.65 MB between them, not worth a source that can differ per store (2026-09-22)
TPS_TFC_DIRS = [os.path.join(TPS, "DLC", d, "Compat", "Textures") for d in ("Quince", "Marigold", "Petunia", "Crocus")]

# shipped files that are ours outright (no TPS bytes): carried in the release as they are
OURS_VERBATIM = ("DLC/Tulip/Compat/Content/GuidCache_doppelganger.upk", "DLC/Doppelganger/Compat/contver.bin",
                 "DLC/Doppelganger/Compat/Config/WillowDlc.ini", "DLC/Doppelganger/Compat/Localization/INT/WillowGame.int")
# shipped files that are a TPS file unchanged
COPIES = {"DLC/Doppelganger/Compat/Textures/CharTextures_doppelganger.tfc": "tps:DLC/Quince/Compat/Textures/CharTextures_quince.tfc"}
# The subtitles of Jack's echo lines (Inspire's "inspired" / "disappointed" lines are dialog echo events; TPS's
# Ake_Quince_VOBD localization holds exactly those 40 lines' text), per language both games have. Borderlands 2
# looks them up by the AkEvents' package name, which is still Ake_Quince_VOBD (players: no subtitles, 2026-09-29).
SUBTITLE_LANGS = (("INT", "int"), ("DEU", "DEU"), ("ESN", "ESN"), ("FRA", "FRA"), ("ITA", "ITA"), ("JPN", "JPN"), ("KOR", "KOR"))
# ... and the speaker's name those subtitles carry (WillowDialogNameTag.CallerName of DialogName_PL_Doppel, TPS's
# GD_Quince_Dialog_Player localization; GD_Quince_DialogName's with it): the lines had no text in game even with the
# subtitle file in place (user, 2026-09-29), and a nameless caller is the one piece of the subtitle still missing
# ... and the story lines' (2026-10-02, storylines.py, dev-only): the AkEvents it makes live in a package named after
# the TPS one. They are described only while the live English voice bank carries the story events (story_audio.py
# --deploy / --remove), so the manifest follows whichever state the install is in and a release leaves them out.
def _story_in_live() -> bool:
    from wwise_bank_tool import Bank, Pck, fnv1_32
    pck = os.path.join(GAME, "DLC", "Doppelganger", "Compat", "Audio", "English(US)", "Audio_Banks_doppelganger.pck")
    try:
        with open(pck, "rb") as fh:
            bank = Bank(Pck(fh.read()).bank(fnv1_32("GD_Doppelganger_Streaming_SF_Voice")))
    except OSError:
        return False
    probe = fnv1_32("play_dlc_quince_vo_ep1_pt01_0520_doppelganger")
    return any(t == 4 and oid == probe for t, oid, _ in bank.objects)


STORY_IN_LIVE = _story_in_live()
# every TPS story package a line in storylines.LINES is filed under (2026-10-05: the user's chosen spots)
STORY_SUBTITLE_PACKAGES = tuple(f"Ake_Quince_VO_Episode_{n:02d}" for n in range(1, 10)) + ("Ake_Quince_VOSQ_Sidequests", "Ake_Quince_VOCT_Contextuals")
SUBTITLE_PACKAGES = ("Ake_Quince_VOBD", "GD_Quince_Dialog_Player", "GD_Quince_DialogName") + (STORY_SUBTITLE_PACKAGES if STORY_IN_LIVE else ())
SUBTITLE_FILES = tuple(f"Localization/{lang}/{name}.{ext}" for lang, ext in SUBTITLE_LANGS for name in SUBTITLE_PACKAGES)
for _rel in SUBTITLE_FILES:
    COPIES[f"DLC/Doppelganger/Compat/{_rel}"] = f"tps:DLC/Quince/Compat/{_rel}"


def targets():
    """Every game file the release ships, as (relative path, absolute path), from the live install."""
    out = []
    tulip = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content")
    for f in sorted(os.listdir(tulip)):
        if f.startswith(("CD_Doppelganger_", "Doppelganger_", "GD_Doppelganger_", "GuidCache_doppelganger")) and f.endswith(".upk"):
            out.append((f"DLC/Tulip/Compat/Content/{f}", os.path.join(tulip, f)))
    out.append(("WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk", os.path.join(GAME, "WillowGame", "CookedPCConsole", "GD_Doppelganger_UI.upk")))
    for rel in ("Compat/contver.bin", "Compat/Config/WillowDlc.ini", "Compat/Localization/INT/WillowGame.int",
                "Compat/Textures/CharTextures_doppelganger.tfc",
                "Compat/Audio/Audio_Banks_doppelganger.pck", "Compat/Audio/Audio_Streaming_doppelganger.pck",
                "Compat/Audio/English(US)/Audio_Banks_doppelganger.pck", "Compat/Audio/English(US)/Audio_Streaming_doppelganger.pck")             + tuple(f"Compat/{r}" for r in SUBTITLE_FILES):
        out.append((f"DLC/Doppelganger/{rel}", os.path.join(GAME, "DLC", "Doppelganger", *rel.split("/"))))
    return out


def sha1_bytes(b):
    return hashlib.sha1(b).hexdigest()


def sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Source:
    def __init__(self, sid, store, rels, kind, chunks=None):
        self.id, self.store, self.rels, self.kind = sid, store, rels, kind
        root = TPS if store == "tps" else GAME
        self.path = next((os.path.join(root, *r.split("/")) for r in rels if os.path.isfile(os.path.join(root, *r.split("/")))), None)
        if self.path is None:
            raise FileNotFoundError(f"{sid}: none of {rels}")
        self.chunks = None
        self.used = []                   # (offset, length) ranges any target copies
        if kind == "tfc":
            # a texture cache: only the chunks our textures came from, back to back, with their file
            # positions and the sha1 of each chunk's compressed bytes (the builder verifies those, not
            # a 1.5 GB file)
            fh = open(self.path, "rb")
            self.size = os.path.getsize(self.path)
            self.sha1 = None
            data = bytearray()
            self.chunks = []
            for off, size in sorted(chunks):
                fh.seek(off)
                raw = fh.read(size)
                payload, used = upkinflate.inflate_chunk(raw, 0)
                if used != size:
                    raise ValueError(f"{sid}: chunk at {off} is {used} B, texture said {size}")
                self.chunks.append([len(data), off, len(payload), size, sha1_bytes(raw)])
                data += payload
            self.data = bytes(data)
            return
        raw = open(self.path, "rb").read()
        self.size, self.sha1 = len(raw), sha1_bytes(raw)
        if kind.startswith("package"):
            self.data = upkinflate.inflate_source(raw, kind)
        else:
            self.data = raw

    def describe(self):
        d = {"store": self.store, "paths": self.rels, "kind": self.kind, "size": self.size, "sha1": self.sha1, "inflated": len(self.data)}
        if self.chunks is not None:
            d["chunks"] = self.chunks
        return d


def tfc_references(sources):
    """{tfc file relative path: {(file offset, size)}} over every streamed mip of every texture in the
    TPS package sources given: the chunks a texture of ours can have been inlined from."""
    from upk_reinline_from_tps import parse_texture
    from upk_dump_props import Pkg
    refs = {}
    tmp = os.path.join(os.environ.get("TEMP", "."), "delta_make_src.tmp")
    for s in sources:
        if s.kind != "package" or s.store != "tps":
            continue
        open(tmp, "wb").write(s.data)
        k = Pkg(tmp)
        for i in range(1, len(k.exports) + 1):
            if not k.class_of(i).endswith("Texture2D"):
                continue
            _, _, tfc, mips, _ = parse_texture(k, i)
            if not tfc:
                continue
            for flags, elems, sod, off, payload, sx, sy in mips:
                if payload is None and elems > 0 and not flags & 0x20:
                    for d in TPS_TFC_DIRS:
                        cand = os.path.join(d, tfc + ".tfc")
                        if os.path.isfile(cand):
                            rel = os.path.relpath(cand, TPS).replace(os.sep, "/")
                            refs.setdefault(rel, set()).add((off, sod))
                            break
    if os.path.exists(tmp):
        os.remove(tmp)
    return refs


class Index:
    def __init__(self, sources):
        self.sources = sources
        self.map = {}
        t0 = time.time()
        for si, s in enumerate(sources):
            d = s.data
            m = self.map
            for p in range(0, len(d) - BLOCK + 1, BLOCK):
                key = hash(d[p:p + BLOCK])
                if key not in m:
                    m[key] = (si, p)
        print(f"index: {len(self.map)} blocks from {len(sources)} sources in {time.time() - t0:.0f}s")

    def find(self, t, p):
        """(source index, source offset) of a block equal to t[p:p+BLOCK], or None."""
        hit = self.map.get(hash(t[p:p + BLOCK]))
        if hit is None:
            return None
        si, q = hit
        if self.sources[si].data[q:q + BLOCK] != t[p:p + BLOCK]:
            return None
        return hit


def extend(t, p, s, q, lit_start):
    """Grow a match around t[p]==s[q]: back to lit_start at most, forward as far as it holds."""
    # forward, in big steps then small
    n, m = len(t), len(s)
    e = BLOCK
    step = 1 << 16
    while step >= 1:
        while p + e + step <= n and q + e + step <= m and t[p + e:p + e + step] == s[q + e:q + e + step]:
            e += step
        step >>= 1
    # backward
    b = 0
    step = 1 << 12
    while step >= 1:
        while p - b - step >= lit_start and q - b - step >= 0 and t[p - b - step:p - b] == s[q - b - step:q - b]:
            b += step
        step >>= 1
    return p - b, q - b, e + b


def make_delta(t, index):
    """[(kind, ...)] ops covering t: ("copy", si, off, len) / ("lit", start, len)."""
    ops = []
    n = len(t)
    p = 0
    lit = 0
    while p + BLOCK <= n:
        hit = index.find(t, p)
        if hit is None:
            p += 1
            continue
        si, q = hit
        start, soff, length = extend(t, p, index.sources[si].data, q, lit)
        if length < MIN_COPY:
            p += 1
            continue
        if start > lit:
            ops.append(("lit", lit, start - lit))
        ops.append(("copy", si, soff, length))
        p = lit = start + length
    if lit < n:
        ops.append(("lit", lit, n - lit))
    return ops


def encode(ops, t, src_ids):
    """The .delta bytes: MAGIC, zlib(op stream). Op stream: b'L' u32 len bytes | b'C' u16 src u64 off u32 len."""
    out = bytearray()
    for op in ops:
        if op[0] == "lit":
            _, start, length = op
            out += b"L" + struct.pack("<I", length) + t[start:start + length]
        else:
            _, si, off, length = op
            out += b"C" + struct.pack("<HQI", src_ids[si], off, length)
    return MAGIC + zlib.compress(bytes(out), 9)


def groups():
    """(name, target predicate, source ids): one index per group keeps memory sane (a single index
    over every source is ~7M blocks)."""
    # The Pre-Sequel's Petunia content packages are out, the same way BL2's Tulip audio pack is: a
    # player's CD_Doppel_Head_JackPet_SF.upk failed its hash and took the whole head with it, and
    # both copies of it here, Compat and Lic, are byte-identical, so it is their build of the DLC
    # that differs rather than which path resolved (Discord, 2026-09-22). The two of them together
    # only contributed 132 KB, which now travels as literal bytes. The Petunia texture cache stays:
    # it is matched chunk by chunk, those chunks did match for that player, and it is 8.4 MB.
    petunia = {sid for sid in SOURCES if "/Petunia/" in sid and sid.endswith(".upk")}
    tps_cd = sorted((sid for sid in SOURCES if "/CD_Doppel_" in sid and sid not in petunia),
                    key=lambda sid: "/Lic/" in sid)   # licensed-only files last
    bl2_cd = [sid for sid in SOURCES if "/CD_Mechro_" in sid or "/CD_Soldier_" in sid]
    # caches: Jack's own DLC first (every TPS install has its Compat content), then the base game's,
    # then the other DLCs' (a chunk found in several is credited to the first)
    order = ("DLC/Quince/", "WillowGame/", "DLC/Petunia/", "DLC/Marigold/", "DLC/Crocus/")
    tfcs = sorted((sid for sid, v in SOURCES.items() if v[2] == "tfc"), key=lambda sid: next((k for k, o in enumerate(order) if o in sid), 9))
    audio = [sid for sid in SOURCES if sid.endswith(".pck")]
    # The SFX bank pack takes nothing from BL2's Tulip bank pack: that file is not the same on every
    # install (two of the first three players after release failed its hash check, on Steam and Epic
    # alike, while the English(US) pair matched), so the Init-bank bytes it contributed travel as
    # literal bytes instead (2026-09-21).
    audio_sfx = [sid for sid in audio if sid != "bl2:DLC/Tulip/Compat/Audio/Audio_Banks_tulip.pck"]
    # petunia has to come out here too: dropping it from tps_cd alone only moved it into this group,
    # and Doppelganger_Customs.upk went on reading the very file that failed
    main_pkgs = [sid for sid, v in SOURCES.items()
                 if v[2] == "package" and sid not in tps_cd and sid not in bl2_cd and sid not in petunia]
    hudslot = [sid for sid, v in SOURCES.items() if v[2].startswith("package+swf:")]
    return [
        ("hudslot", lambda rel: rel.endswith("/Doppelganger_HUD.upk"), hudslot),
        ("audio-sfx", lambda rel: rel == "DLC/Doppelganger/Compat/Audio/Audio_Banks_doppelganger.pck", audio_sfx),
        ("audio", lambda rel: rel.endswith(".pck"), audio),
        ("customs", lambda rel: "/CD_Doppelganger_" in rel, tps_cd + bl2_cd + tfcs + ["tps:DLC/Quince/Compat/Content/Quince_Doppel_Streaming_SF.upk"]),
        ("main", lambda rel: True, main_pkgs + tfcs),
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "assets"))
    ap.add_argument("--version", default="dev")
    ap.add_argument("--only", default=None)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()
    all_targets = [(rel, path) for rel, path in targets() if not args.only or args.only in rel]
    manifest = {"version": args.version, "block": BLOCK, "sources": {}, "targets": []}
    report = []
    total_ship = 0
    loaded = {}
    for sid, (store, rels, kind) in list(SOURCES.items()):
        loaded[sid] = Source(sid, store, rels, kind)
    print(f"{len(loaded)} package / raw sources loaded ({sum(len(x.data) for x in loaded.values()) / 1e6:.0f} MB) in {time.time() - t0:.0f}s")
    refs = tfc_references(loaded.values())
    for rel, chunks in sorted(refs.items()):
        sid = "tps:" + rel
        SOURCES[sid] = ("tps", [rel], "tfc")
        loaded[sid] = Source(sid, "tps", [rel], "tfc", chunks)
        print(f"   {rel}: {len(chunks)} chunks, {len(loaded[sid].data) / 1e6:.1f} MB inflated")
    describe = {}
    used_any = set()
    done = set()
    for gname, pred, sids in groups():
        todo = [(rel, path) for rel, path in all_targets if rel not in done and pred(rel)]
        if not todo:
            continue
        sources = [loaded[sid] for sid in sids]
        print(f"== group {gname}: {len(todo)} targets, {len(sources)} sources ({sum(len(s.data) for s in sources) / 1e6:.0f} MB inflated)")
        index = Index(sources)
        for rel, path in todo:
            done.add(rel)
            t = open(path, "rb").read()
            entry = {"path": rel, "size": len(t), "sha1": sha1_bytes(t)}
            if rel in OURS_VERBATIM:
                name = rel.replace("/", "__")
                open(os.path.join(args.out, name), "wb").write(t)
                entry["file"] = name
                total_ship += len(t)
                report.append((rel, len(t), len(t), "ours"))
            elif rel in COPIES:
                sid = COPIES[rel]
                s = loaded.get(sid)
                if s is None:
                    store, rel2 = sid.split(":", 1)
                    s = loaded[sid] = Source(sid, store, [rel2], "raw")
                if s.sha1 is None:
                    s.sha1 = sha1_file(s.path)
                assert sha1_bytes(t) == s.sha1, f"{rel} is not a copy of {sid}"     # the raw file, not the inflated stream
                entry["copy"] = sid
                used_any.add(sid)
                report.append((rel, len(t), 0, f"copy of {sid}"))
            else:
                t1 = time.time()
                ops = make_delta(t, index)
                used = {}
                ranges = {}
                lit = 0
                for op in ops:
                    if op[0] == "lit":
                        lit += op[2]
                    else:
                        _, si, off, length = op
                        used[si] = used.get(si, 0) + length
                        ranges.setdefault(si, []).append([off, length])
                src_ids = {si: k for k, si in enumerate(sorted(used))}
                blob = encode(ops, t, src_ids)
                name = rel.replace("/", "__").replace("(", "").replace(")", "") + ".delta"   # two shipped files share a basename (the audio banks)
                open(os.path.join(args.out, name), "wb").write(blob)
                entry["delta"] = name
                entry["sources"] = [sources[si].id for si in sorted(used)]
                needs = sorted({sources[si].rels[0].split("/")[1] for si in used if all("/Lic/" in r for r in sources[si].rels)})
                if needs:
                    entry["requires_tps_dlc"] = needs        # built only when the player owns it on TPS
                entry["ranges"] = {sources[si].id: sorted(ranges[si]) for si in sorted(used)}
                used_any.update(entry["sources"])
                total_ship += len(blob)
                top = ", ".join(f"{sources[si].rels[0].split('/')[-1]} {n / 1e6:.1f}MB" for si, n in sorted(used.items(), key=lambda kv: -kv[1])[:4])
                report.append((rel, len(t), lit, f"delta {len(blob)} B, {len(ops)} ops, {time.time() - t1:.0f}s; {top}"))
            manifest["targets"].append(entry)
        del index
    for sid in sorted(used_any):
        manifest["sources"][sid] = loaded[sid].describe()
    json.dump(manifest, open(os.path.join(args.out, "assets_manifest.json"), "w"), indent=1)
    print(f"{chr(10)}{'target':70s} {'size':>11s} {'ours':>10s}")
    for rel, size, lit, note in report:
        print(f"{rel:70s} {size:>11d} {lit:>10d}  {note}")
    print(f"{chr(10)}{len(report)} targets, {sum(r[1] for r in report) / 1e6:.1f} MB shipped before, {total_ship / 1e6:.1f} MB of deltas + own files now; "
          f"{len(manifest['sources'])} sources needed; {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
