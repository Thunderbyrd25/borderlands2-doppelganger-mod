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
    vol_at = p + 1 + n + 4 * ids.index(w.PROP_VOLUME) if w.PROP_VOLUME in ids else None
    return bus_at, vol_at


def show(bank) -> None:
    for t, oid, body in bank.objects:
        if oid in w.JACK_VOICE_ROUTES:
            bus_at, vol_at = fields(body)
            vol = struct.unpack_from("<f", body, vol_at)[0] if vol_at is not None else None
            want = w.JACK_VOICE_ROUTES[oid]
            print(f"{oid:#x}: bus {struct.unpack_from('<I', body, bus_at)[0]:#x}, volume {vol}  (wanted: bus {want[0]:#x}"
                  + (f", volume {want[1]}" if want[1] is not None else "") + ")")


def main(write: bool) -> None:
    pck = w.Pck(open(PCK, "rb").read())
    entry = next(e for e in pck.banks if w.Bank(e[2]).name == VOICE_BANK)
    bank = w.Bank(entry[2])
    show(bank)
    before = bank.to_bytes()
    done = bank.apply_jack_voice_routes()           # the same routes assets.py gives the other languages' banks
    want = len(w.JACK_VOICE_ROUTES) + len(w.JACK_CALLOUT_CONTAINERS)
    assert len(done) == want, f"only {len(done)} of {want} nodes found"
    after = bank.to_bytes()
    if not write:
        print("(dry run: --write changes the pack)" if after != before else "already as wanted")
        return
    if after != before:
        pck.set_bank(entry[0], entry[1], after)
        tmp = PCK + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(pck.to_bytes())
        os.replace(tmp, PCK)
        print("changed; run delta_make.py next")
    else:
        print("already as wanted")
    show(w.Bank(w.Pck(open(PCK, "rb").read()).bank(entry[0])))


if __name__ == "__main__":
    main("--write" in sys.argv[1:])
