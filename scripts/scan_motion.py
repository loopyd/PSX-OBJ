"""Locate possible inline, unmapped Sony HMD and multi-frame TOD records."""

from argparse import ArgumentParser
from pathlib import Path
from struct import unpack_from
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from psx_obj.native import Native

LIMIT = 32 << 20


def hmd_table(data, start, pointer, count):
    words = min(LIMIT, len(data) - start) // 4
    if not (2 <= count <= 4098 and count + 4 <= pointer < words):
        return False
    return all(
        value == 0 or count + 4 <= value < words
        for value in unpack_from(f"<{count}I", data, start + 16)
    )


def motion_end(data, start, frames):
    if not 2 <= frames <= 100000:
        return None
    stop = min(len(data), start + LIMIT)
    tick = -1
    pos = start + 8
    for _ in range(frames):
        if pos + 8 > stop:
            return None
        words, packets, current = unpack_from("<HHI", data, pos)
        if current <= tick or words < 2 + packets:
            return None
        tick = current
        pos += 4 * words
    return pos if pos <= stop else None


def candidates(data, native):
    pos = -1
    while True:
        pos = data.find(b"P\0", pos + 1)
        if pos < 0 or pos + 16 > len(data):
            return
        ident, flags, pointer, count = unpack_from("<4I", data, pos)
        if ident == 80 and flags == 0 and hmd_table(data, pos, pointer, count):
            try:
                native.hierarchy(data[pos : pos + LIMIT])
            except ValueError:
                yield {"offset": pos, "format": "HMD", "status": "table only"}
            else:
                yield {"offset": pos, "format": "HMD", "status": "decoded candidate"}
        end = motion_end(data, pos, flags)
        if end is not None:
            try:
                native.tod(data[pos:end])
            except ValueError:
                continue
            yield {
                "offset": pos,
                "end": end,
                "format": "TOD",
                "status": "decoded candidate",
            }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error("Choose an extracted disc directory")
    native = Native(
        Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
    )
    files = size = hits = 0
    for path in sorted(args.root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        files += 1
        size += len(data)
        for hit in candidates(data, native):
            hits += 1
            print(json.dumps(dict(hit, file=str(path.relative_to(args.root)))))
    print(json.dumps(dict(files=files, bytes=size, candidates=hits)))


if __name__ == "__main__":
    main()
