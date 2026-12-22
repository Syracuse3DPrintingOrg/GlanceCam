"""Picture size and nominal frame rate from an H.264 or H.265 parameter set.

Only the fields up to the picture size are read (ITU-T H.264 7.3.2.1.1 and
H.265 7.3.2.2.1). A set that does not parse gives None: this feeds a report,
and a wrong size would be worse than none.
"""
from __future__ import annotations

from typing import Optional


class _Bits:
    def __init__(self, nal: bytes):
        # Drop the emulation prevention bytes (00 00 03 stands for 00 00).
        out = bytearray()
        zeros = 0
        for byte in nal:
            if zeros >= 2 and byte == 3:
                zeros = 0
                continue
            zeros = zeros + 1 if byte == 0 else 0
            out.append(byte)
        self.data, self.pos = bytes(out), 0

    def u(self, count: int) -> int:
        value = 0
        for _ in range(count):
            byte = self.data[self.pos >> 3]  # IndexError ends a short set
            value = value << 1 | (byte >> (7 - (self.pos & 7))) & 1
            self.pos += 1
        return value

    def ue(self) -> int:
        zeros = 0
        while not self.u(1):
            zeros += 1
            if zeros > 31:
                raise ValueError("bad exp-Golomb code")
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self) -> int:
        value = self.ue()
        return (value + 1) // 2 if value & 1 else -(value // 2)


def _scaling_lists(b: _Bits, count: int) -> None:
    for i in range(count):
        if not b.u(1):
            continue
        last = following = 8
        for _ in range(16 if i < 6 else 64):
            if following:
                following = (last + b.se() + 256) % 256
            last = following or last


def _h264(nal: bytes) -> list:
    b = _Bits(nal[1:])
    profile = b.u(8)
    b.u(16)  # constraint flags, level
    b.ue()
    chroma, separate = 1, 0
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135):
        chroma = b.ue()
        if chroma == 3:
            separate = b.u(1)
        b.ue(), b.ue()
        b.u(1)
        if b.u(1):
            _scaling_lists(b, 8 if chroma != 3 else 12)
    b.ue()
    order = b.ue()
    if order == 0:
        b.ue()
    elif order == 1:
        b.u(1), b.se(), b.se()
        for _ in range(b.ue()):
            b.se()
    b.ue(), b.u(1)
    width, units = (b.ue() + 1) * 16, b.ue() + 1
    frames_only = b.u(1)
    height = units * 16 * (2 - frames_only)
    if not frames_only:
        b.u(1)
    b.u(1)
    if b.u(1):
        plain = chroma == 0 or separate
        step_x = 1 if plain or chroma == 3 else 2
        step_y = (2 if chroma == 1 and not plain else 1) * (2 - frames_only)
        width -= (b.ue() + b.ue()) * step_x
        height -= (b.ue() + b.ue()) * step_y
    return [width, height]


def _h265(nal: bytes) -> list:
    b = _Bits(nal[2:])
    b.u(4)
    sub_layers = b.u(3)
    b.u(1)
    b.u(88), b.u(8)  # general profile and level
    present = [(b.u(1), b.u(1)) for _ in range(sub_layers)]
    if sub_layers:
        b.u(2 * (8 - sub_layers))
    for profile, level in present:
        b.u(88 if profile else 0), b.u(8 if level else 0)
    b.ue()
    chroma = b.ue()
    if chroma == 3:
        b.u(1)
    width, height = b.ue(), b.ue()
    if b.u(1):
        step_x = 2 if chroma in (1, 2) else 1
        step_y = 2 if chroma == 1 else 1
        width -= (b.ue() + b.ue()) * step_x
        height -= (b.ue() + b.ue()) * step_y
    return [width, height]


def picture_size(nal: bytes, codec: str) -> Optional[list]:
    """``[width, height]`` from a sequence parameter set, or None."""
    kind = nal[0] & 0x9F if nal and codec == "H264" else nal[0] >> 1 if nal else 0
    if kind != (7 if codec == "H264" else 33):
        return None
    try:
        size = _h264(nal) if codec == "H264" else _h265(nal)
    except (IndexError, ValueError):
        return None
    return size if all(16 <= n <= 16384 for n in size) else None
