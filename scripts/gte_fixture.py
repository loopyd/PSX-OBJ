"""Build a small PS-X EXE for bounded PCSX-Redux projection and lighting checks."""

from pathlib import Path
from struct import pack, pack_into
import sys

PROJECTION = (
    [(1, -1, 512, x) for x in (0, 32767, 32768, 65535)]
    + [(3, -4, z, 0) for z in (127, 128, 129, 301, -1)]
    + [(32767, -32768, 256, 0)]
)
LIGHTS = [(z, fog) for z in (4096, -4096) for fog in (0, 2048)]


def build(hierarchy=False, sequence=False):
    instructions = [0x40086000, 0, 0x3C094000, 0x01094025, 0x40886000, 0, 0, 0x3C0A8001]

    def cop(index, value, control=True):
        instructions.extend(
            [
                0x3C080000 | ((value >> 16) & 65535),
                0x35080000 | (value & 65535),
                (0x48C80000 if control else 0x48880000) | (index << 11),
            ]
        )

    def save(index, offset, control=False):
        instructions.extend(
            [
                (0x48480000 if control else 0x48080000) | (index << 11),
                0,
                0xAD480000 | (0x2000 + offset),
            ]
        )

    def matrix(index, z):
        for i, value in enumerate((4096, 0, 4096, 0, z)):
            cop(index + i, value)

    matrix(0, 4096)
    for i in (5, 6, 7, 25, 27, 28):
        cop(i, 0)
    cop(26, 256)
    for i, (x, y, z, pan) in enumerate(PROJECTION):
        cop(24, pan)
        cop(0, (x & 65535) | (y << 16), False)
        cop(1, z, False)
        instructions.extend([0, 0, 0x4A180001])
        save(14, 12 * i)
        save(19, 12 * i + 4)
        save(31, 12 * i + 8, True)
    matrix(16, 4096)
    for i in range(3):
        cop(13 + i, 1024)
        cop(21 + i, 16 * (i + 1) * 16)
    cop(0, 0, False)
    cop(1, 4096, False)
    cop(6, 0x00806040, False)
    for i, (light, fog) in enumerate(LIGHTS):
        matrix(8, light)
        cop(8, fog, False)
        for j, op in enumerate((0x4AE80413, 0x4A780010)):
            instructions.extend([0, 0, op])
            save(22, 128 + 8 * i + 4 * j)
    if hierarchy:
        for tick, (cosine, sine, x) in enumerate(
            ((4096, 0, 100), (4096, 0, 100), (0, 4096, 150), (-4096, 0, 125))
        ):
            for index, value in enumerate(
                ((cosine & 65535) | (-sine << 16), sine << 16, cosine & 65535, 0, 4096)
            ):
                cop(index, value)
            cop(0, x, False)
            cop(1, 0, False)
            instructions.extend([0, 0, 0x4A080012])
            for axis in range(3):
                save(25 + axis, 160 + 12 * tick + 4 * axis)
    if sequence:
        for index, value in enumerate((-4096 << 16, 4096 << 16, 0, 0, 4096, 100)):
            cop(index, value)
        for tick, x in enumerate((200, 300, 400)):
            cop(0, x, False)
            cop(1, 0, False)
            instructions.extend([0, 0, 0x4A080012])
            for axis in range(3):
                save(25 + axis, 256 + 12 * tick + 4 * axis)
    code = pack(f"<{len(instructions)}I", *instructions)
    if len(code) > 4096:
        raise ValueError("Program exceeds reserved space")
    header = bytearray(2048)
    header[:8] = b"PS-X EXE"
    pack_into("<4I", header, 16, 0x80010000, 0, 0x80010000, 6144)
    return header + code.ljust(4096, b"\0") + pack("<I", 0x08004400).ljust(2048, b"\0")


if __name__ == "__main__":
    with Path(sys.argv[1]).open("xb") as out:
        out.write(build("--hierarchy" in sys.argv[2:], "--sequence" in sys.argv[2:]))
