"""
Put Jack's voice at a Borderlands 2 player character's level, in the live voice bank pack.

    python jack_voice_level.py            show the two actor-mixers as they are
    python jack_voice_level.py --write    change them (idempotent), then run delta_make.py

Measured 2026-09-29 (players: Jack's dialogue is too quiet): summing Volume along every voice sound's hierarchy and
its output bus chain, Gaige's lines sit at 0 dB (median) and Jack's at -7 dB. Jack in TPS was -4 dB: his
GD_Doppelganger_Streaming_SF_Voice hierarchy hangs off actor-mixer 0x110ae96e (968 of his 1070 voice sounds),
which carries Volume -4 and sends to bus 0x1ab4bffe (-3 dB in BL2's Init bank, 0 in TPS's); its child
0x2d0c9777 (the spoken lines) sends to 0x17c6e01b, the callouts sub-bus BL2's Player Callouts setting mutes. Both
mixers now send to Gaige's voice bus 0x1deae246 (0 dB, no callouts state, so the setting no longer silences him)
and 0x110ae96e's volume is 0, as Gaige's. The Digi-Jacks' own voice routes are left as they are.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wwise_bank_tool as w  # noqa: E402

PCK = r"D:\Steam\steamapps\common\Borderlands 2\DLC\Doppelganger\Compat\Audio\English(US)\Audio_Banks_doppelganger.pck"
VOICE_BANK = "GD_Doppelganger_Streaming_SF_Voice"
GAIGE_VOICE_BUS = 0x1DEAE246
TARGETS = {0x110AE96E: {"bus": GAIGE_VOICE_BUS, "volume": 0.0},     # Jack's voice root: -4 dB, bus 0x1ab4bffe
           0x2D0C9777: {"bus": GAIGE_VOICE_BUS}}                   # his spoken lines: the callouts sub-bus
ACTOR_MIXER = 7
PROP_VOLUME = 0


def fields(body: bytes):
    """(offset of the override bus, offset of the Volume float or None) in an actor-mixer's NodeBaseParams."""
    p = 1
    nfx = body[p]
    p += 1
    if nfx:
        p += 1 + nfx * 7
    bus_at = p
    p += 8 + 2
    n = body[p]
    ids = list(body[p + 1:p + 1 + n])
    vol_at = p + 1 + n + 4 * ids.index(PROP_VOLUME) if PROP_VOLUME in ids else None
    return bus_at, vol_at


def main(write: bool) -> None:
    pck = w.Pck(open(PCK, "rb").read())
    entry = next(e for e in pck.banks if w.Bank(e[2]).name == VOICE_BANK)
    bank = w.Bank(entry[2])
    changed = 0
    for k, (t, oid, body) in enumerate(bank.objects):
        want = TARGETS.get(oid)
        if want is None:
            continue
        assert t == ACTOR_MIXER, f"{oid:#x} is type {t}, not an actor-mixer"
        bus_at, vol_at = fields(body)
        bus = struct.unpack_from("<I", body, bus_at)[0]
        vol = struct.unpack_from("<f", body, vol_at)[0] if vol_at is not None else None
        print(f"{oid:#x}: bus {bus:#x}, volume {vol}")
        new = bytearray(body)
        struct.pack_into("<I", new, bus_at, want["bus"])
        if "volume" in want:
            if vol_at is None:
                raise SystemExit(f"{oid:#x} has no Volume property to set")
            struct.pack_into("<f", new, vol_at, want["volume"])
        if bytes(new) != body:
            bank.objects[k] = (t, oid, bytes(new))
            changed += 1
            print(f"   -> bus {want['bus']:#x}" + (f", volume {want['volume']}" if "volume" in want else ""))
    if not write:
        print("(dry run: --write changes the pack)")
        return
    if changed:
        pck.set_bank(entry[0], entry[1], bank.to_bytes())
        data = pck.to_bytes()
        tmp = PCK + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, PCK)
    print(f"{changed} actor-mixer(s) changed; run delta_make.py next")


if __name__ == "__main__":
    main("--write" in sys.argv[1:])
