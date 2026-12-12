"""Yay0 compression (Nintendo's LZ77 variant with three separate streams).

Layout of a Yay0 block (all big-endian):
    0x00  "Yay0"
    0x04  decompressed size
    0x08  offset of the link table (16-bit entries)
    0x0C  offset of the literal/extra-length byte stream
    0x10  flag words, 32 flags each, most significant bit first
          flag 1: copy one byte from the byte stream
          flag 0: read a 16-bit link NDDD: distance = DDD + 1,
                  length = N + 2, or if N == 0, next byte-stream byte + 18

The encoder is deterministic: the same input always yields the same bytes.
It does not try to reproduce Nintendo's original compressor bit for bit; the
builder copies existing archives verbatim and only encodes new data.
"""

from __future__ import annotations

import struct

MAGIC = b"Yay0"
WINDOW = 0x1000
MIN_MATCH = 3
MAX_MATCH = 0xFF + 18


class Yay0Error(ValueError):
    pass


def compressed_size(buf: bytes, offset: int = 0) -> int:
    """Number of bytes the Yay0 block at `offset` occupies (unpadded)."""
    _, end = _decode(buf, offset)
    return end - offset


def decode(buf: bytes, offset: int = 0) -> bytes:
    return _decode(buf, offset)[0]


def _decode(buf: bytes, offset: int) -> tuple[bytes, int]:
    if buf[offset : offset + 4] != MAGIC:
        raise Yay0Error("missing Yay0 magic at 0x%X" % offset)
    size, link_off, chunk_off = struct.unpack_from(">3I", buf, offset + 4)
    mask_pos = offset + 0x10
    link_pos = offset + link_off
    chunk_pos = offset + chunk_off
    out = bytearray(size)
    n = 0
    mask = 0
    bits = 0
    try:
        while n < size:
            if bits == 0:
                mask = struct.unpack_from(">I", buf, mask_pos)[0]
                mask_pos += 4
                bits = 32
            if mask & 0x80000000:
                out[n] = buf[chunk_pos]
                chunk_pos += 1
                n += 1
            else:
                link = (buf[link_pos] << 8) | buf[link_pos + 1]
                link_pos += 2
                dist = (link & 0xFFF) + 1
                count = link >> 12
                if count == 0:
                    count = buf[chunk_pos] + 18
                    chunk_pos += 1
                else:
                    count += 2
                src = n - dist
                if src < 0 or n + count > size:
                    raise Yay0Error("corrupt Yay0 stream at 0x%X" % offset)
                if dist >= count:
                    out[n : n + count] = out[src : src + count]
                else:
                    for i in range(count):
                        out[n + i] = out[src + i]
                n += count
            mask = (mask << 1) & 0xFFFFFFFF
            bits -= 1
    except (IndexError, struct.error) as exc:
        raise Yay0Error("truncated Yay0 stream at 0x%X" % offset) from exc
    return bytes(out), max(mask_pos, link_pos, chunk_pos)


def _longest_match(data: bytes, pos: int, end: int) -> tuple[int, int]:
    """Longest match for data[pos:] starting inside the window. Returns (length, distance)."""
    limit = min(MAX_MATCH, end - pos)
    if limit < MIN_MATCH:
        return 0, 0
    lo = max(0, pos - WINDOW)
    best_len = MIN_MATCH - 1
    best_pos = -1
    cand_hi = pos  # candidates must start before this index
    while best_len < limit:
        # Find the nearest earlier occurrence that beats the current best.
        needle = data[pos : pos + best_len + 1]
        cand = data.rfind(needle, lo, cand_hi + best_len)
        if cand < 0:
            break
        length = best_len + 1
        while length < limit and data[cand + length] == data[pos + length]:
            length += 1
        best_len, best_pos = length, cand
        cand_hi = cand
    if best_pos < 0:
        return 0, 0
    return best_len, pos - best_pos


def encode(data: bytes) -> bytes:
    data = bytes(data)
    end = len(data)
    masks: list[int] = []
    links = bytearray()
    chunks = bytearray()
    cur = 0
    nbits = 0
    pos = 0
    while pos < end:
        length, dist = _longest_match(data, pos, end)
        if length >= MIN_MATCH:
            # One step of lazy matching: prefer a clearly longer match one byte later.
            nlen, _ = _longest_match(data, pos + 1, end)
            if nlen > length + 1:
                length = 0
        cur <<= 1
        if length >= MIN_MATCH:
            if length >= 18:
                links += struct.pack(">H", dist - 1)
                chunks.append(length - 18)
            else:
                links += struct.pack(">H", ((length - 2) << 12) | (dist - 1))
            pos += length
        else:
            cur |= 1
            chunks.append(data[pos])
            pos += 1
        nbits += 1
        if nbits == 32:
            masks.append(cur)
            cur = 0
            nbits = 0
    if nbits:
        masks.append(cur << (32 - nbits))
    link_off = 0x10 + 4 * len(masks)
    chunk_off = link_off + len(links)
    out = bytearray(MAGIC)
    out += struct.pack(">3I", end, link_off, chunk_off)
    out += struct.pack(">%dI" % len(masks), *masks)
    out += links
    out += chunks
    return bytes(out)
