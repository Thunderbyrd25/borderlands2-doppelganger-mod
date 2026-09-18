"""LZO1X decompression in plain Python (no C extension), for the SDK's embedded interpreter."""


def lzo1x_decompress(src: bytes, out_len: int) -> bytes:
    out = bytearray(out_len)
    ip = 0
    op = 0
    n = len(src)

    def copy_match(m_pos, length):
        nonlocal op
        if m_pos < 0:
            raise ValueError("lookbehind underrun")
        if m_pos + length <= op:
            out[op:op + length] = out[m_pos:m_pos + length]
        else:                                   # overlapping: repeat the tail
            span = op - m_pos
            chunk = out[m_pos:op]
            reps, rem = divmod(length, span)
            out[op:op + length] = chunk * reps + chunk[:rem]
        op += length

    t = src[ip]
    state = 0                                   # 0 = loop, 1 = first_literal_run, 2 = match, 3 = match_next
    if t > 17:
        ip += 1
        t -= 17
        if t < 4:
            out[op:op + t] = src[ip:ip + t]; op += t; ip += t
            t = src[ip]; ip += 1
            state = 2
        else:
            out[op:op + t] = src[ip:ip + t]; op += t; ip += t
            state = 1
    while True:
        if state == 0:
            t = src[ip]; ip += 1
            if t >= 16:
                state = 2
                continue
            if t == 0:
                while src[ip] == 0:
                    t += 255; ip += 1
                t += 15 + src[ip]; ip += 1
            t += 3
            out[op:op + t] = src[ip:ip + t]; op += t; ip += t
            state = 1
            continue
        if state == 1:
            t = src[ip]; ip += 1
            if t >= 16:
                state = 2
                continue
            m_pos = op - (1 + 0x0800) - (t >> 2) - (src[ip] << 2); ip += 1
            copy_match(m_pos, 3)
            # match_done
            t = src[ip - 2] & 3
            if t == 0:
                state = 0
                continue
            state = 3
            continue
        if state == 2:
            if t >= 64:
                m_pos = op - 1 - ((t >> 2) & 7) - (src[ip] << 3); ip += 1
                length = (t >> 5) - 1 + 2
                copy_match(m_pos, length)
            elif t >= 32:
                t &= 31
                if t == 0:
                    while src[ip] == 0:
                        t += 255; ip += 1
                    t += 31 + src[ip]; ip += 1
                m_pos = op - 1 - ((src[ip] | (src[ip + 1] << 8)) >> 2); ip += 2
                copy_match(m_pos, t + 2)
            elif t >= 16:
                m_pos = op - ((t & 8) << 11)
                t &= 7
                if t == 0:
                    while src[ip] == 0:
                        t += 255; ip += 1
                    t += 7 + src[ip]; ip += 1
                m_pos -= (src[ip] | (src[ip + 1] << 8)) >> 2; ip += 2
                if m_pos == op:
                    break                       # end marker
                m_pos -= 0x4000
                copy_match(m_pos, t + 2)
            else:
                m_pos = op - 1 - (t >> 2) - (src[ip] << 2); ip += 1
                copy_match(m_pos, 2)
            t = src[ip - 2] & 3
            if t == 0:
                state = 0
                continue
            state = 3
            continue
        if state == 3:
            out[op:op + t] = src[ip:ip + t]; op += t; ip += t
            t = src[ip]; ip += 1
            state = 2
            continue
    if op != out_len:
        raise ValueError(f"decompressed {op} bytes, expected {out_len}")
    return bytes(out)
