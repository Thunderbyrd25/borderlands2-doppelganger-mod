"""
Cooked-file decompression shared by the delta tools and the in-game builder: the same bytes on the
developer's machine (where the deltas are made) and on the player's (where they are applied).

* A package is inflated to the layout upk_decompress.py describes: every LZO chunk at its
  uncompressed offset, the summary with a cleared CompressionFlags/ChunkCount and no chunk table,
  PKG_StoreCompressed off. Whole-file compressed packages (a single FCompressedChunk around an
  ordinary package; BL2's Startup.upk) are unwrapped first.
* A texture file cache is a run of FCompressedChunks (one per streamed mip); it inflates to the
  chunks' payloads back to back, with an index of where each landed so a builder that needs only a
  few mips inflates only those.

LZO comes from the C module when there is one (the tools), else from pylzo (the game's Python).
"""
import struct

try:
    import lzo as _lzo

    def lzo_decompress(data: bytes, out_len: int) -> bytes:
        return _lzo.decompress(bytes(data), False, out_len)
except ImportError:                                           # pragma: no cover - the game's interpreter
    try:
        from .pylzo import lzo1x_decompress as _py_lzo
    except ImportError:
        from pylzo import lzo1x_decompress as _py_lzo

    def lzo_decompress(data: bytes, out_len: int) -> bytes:
        return _py_lzo(bytes(data), out_len)

TAG = 0x9E2A83C1
PKG_STORE_COMPRESSED = 0x02000000


def fstring_len(t, p):
    n = struct.unpack_from("<i", t, p)[0]
    return p + 4 + (-2 * n if n < 0 else n)


def inflate_chunk(c: bytes, at: int = 0):
    """One FCompressedChunk at `at`: (payload, bytes consumed)."""
    tag, bsz, csz, usz = struct.unpack_from("<IIII", c, at)
    if tag != TAG:
        raise ValueError(f"no chunk at {at}")
    nblk = (usz + bsz - 1) // bsz
    q = at + 16 + 8 * nblk
    out = bytearray()
    for k in range(nblk):
        bcs, bus = struct.unpack_from("<II", c, at + 16 + 8 * k)
        out += lzo_decompress(c[q:q + bcs], bus)
        q += bcs
    if len(out) != usz:
        raise ValueError(f"chunk at {at} inflated to {len(out)} B, expected {usz}")
    return bytes(out), q - at


def _summary_positions(t: bytes):
    p = fstring_len(t, 12)
    p += 48 + 16
    gens, = struct.unpack_from("<i", t, p)
    p += 4 + 12 * gens
    p += 8
    return p                                                  # CompressionFlags


def package_chunks(t: bytes):
    """(cflags_pos, [(uncompressed offset, uncompressed size, compressed offset, compressed size)])."""
    cflags_pos = _summary_positions(t)
    cflags, nchunks = struct.unpack_from("<Ii", t, cflags_pos)
    if cflags == 0 or nchunks == 0:
        return cflags_pos, []
    return cflags_pos, [struct.unpack_from("<iiii", t, cflags_pos + 8 + 16 * k) for k in range(nchunks)]


def decompressed_summary(t: bytes, cflags_pos: int, nchunks: int, name_off: int) -> bytes:
    table_end = cflags_pos + 8 + 16 * nchunks
    first_co = min(struct.unpack_from("<iiii", t, cflags_pos + 8 + 16 * k)[2] for k in range(nchunks))
    tail = t[table_end:first_co]
    out = bytearray(t[:cflags_pos]) + struct.pack("<Ii", 0, 0) + tail
    if len(out) != name_off:
        raise ValueError(f"summary is {len(out)} B but the name table starts at {name_off}")
    p0 = fstring_len(t, 12)
    flags = struct.unpack_from("<I", out, p0)[0]
    struct.pack_into("<I", out, p0, flags & ~PKG_STORE_COMPRESSED)
    return bytes(out)


def unwrap_whole_file(t: bytes) -> bytes:
    """A whole-file compressed package -> the package inside; anything else unchanged."""
    if struct.unpack_from("<I", t, 0)[0] != TAG:
        raise ValueError("not a package")
    bsz, csz, usz = struct.unpack_from("<III", t, 4)
    if bsz == 0x20000 and csz == len(t) - 16 - 8 * ((usz + bsz - 1) // bsz):
        payload, _ = inflate_chunk(t, 0)
        return payload
    return t


def inflate_package(t: bytes, only=None) -> bytes:
    """The decompressed package. With `only` (an iterable of (offset, length) ranges of the
    decompressed file) just the chunks those ranges touch are inflated; the rest stays zero."""
    t = unwrap_whole_file(t)
    cflags_pos, chunks = package_chunks(t)
    if not chunks:
        return t
    total = max(uo + us for uo, us, co, cs in chunks)
    out = bytearray(total)
    header_end = min(uo for uo, us, co, cs in chunks)
    out[:header_end] = decompressed_summary(t, cflags_pos, len(chunks), header_end)
    wanted = None
    if only is not None:
        wanted = list(only)
    for uo, us, co, cs in chunks:
        if wanted is not None and not any(a < uo + us and a + n > uo for a, n in wanted):
            continue
        payload, _ = inflate_chunk(t, co)
        if len(payload) != us:
            raise ValueError(f"chunk at {uo} inflated to {len(payload)} B, expected {us}")
        out[uo:uo + us] = payload
    return bytes(out)


def tfc_index(t: bytes):
    """[(inflated offset, file offset, inflated size, file size)] for every chunk of a texture cache."""
    index = []
    p = 0
    off = 0
    n = len(t)
    while p + 16 <= n:
        if struct.unpack_from("<I", t, p)[0] != TAG:
            q = t.find(struct.pack("<I", TAG), p + 1)     # a raw mip between chunks: skipped (nothing of ours came from one)
            if q < 0:
                break
            p = q
            continue
        tag, bsz, csz, usz = struct.unpack_from("<IIII", t, p)
        nblk = (usz + bsz - 1) // bsz
        size = 16 + 8 * nblk + csz
        index.append((off, p, usz, size))
        off += usz
        p += size
    return index


def inflate_tfc(t: bytes, only=None, index=None) -> bytes:
    """The cache's chunk payloads back to back (zero where `only` does not reach)."""
    index = index or tfc_index(t)
    total = sum(e[2] for e in index)
    out = bytearray(total)
    wanted = list(only) if only is not None else None
    for off, p, usz, size in index:
        if wanted is not None and not any(a < off + usz and a + n > off for a, n in wanted):
            continue
        payload, _ = inflate_chunk(t, p)
        out[off:off + usz] = payload
    return bytes(out)
