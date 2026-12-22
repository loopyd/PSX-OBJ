"""Little-endian PlayStation codecs. Coordinates stay in file space here."""

from dataclasses import dataclass, field
from math import isfinite
from struct import pack, Struct


@dataclass(frozen=True)
class Packet:
    offset: int
    flags: int
    mode: int
    texture: tuple
    colors: tuple
    normals: tuple
    vectors: tuple
    length: int = 0
    normal_offsets: tuple = ()


@dataclass
class Model:
    vertices: list = field(default_factory=list)
    faces: list = field(default_factory=list)
    colors: list = field(default_factory=list)
    offsets: list = field(default_factory=list, compare=False)
    packets: list = field(default_factory=list, compare=False)

    exponent: int = 0

    def units(self, unit):
        if abs(self.exponent) > 31:
            raise ValueError("Scale exponent exceeds editable range")
        return unit / (2.0**self.exponent)

    def polygon(self, indices, rgb):
        if len(set(indices)) != len(indices) or any(
            i < 0 or i >= len(self.vertices) for i in indices
        ):
            raise ValueError("Invalid polygon vertex indices")
        # Sony quads use strip order. Reverse the winding for Blender.
        order = (0, 2, 1) if len(indices) == 3 else (0, 2, 3, 1)
        self.faces.append(tuple(indices[i] for i in order))
        self.colors.append(tuple(rgb))


def read(data, pos, fmt):
    layout = Struct("<" + fmt)
    if pos < 0 or pos + layout.size > len(data):
        raise ValueError(f"Truncated record at byte {pos}")
    return layout.unpack_from(data, pos)


def tmd(data):
    ident, flags, count = read(data, 0, "III")
    if ident != 65 or flags or not 1 <= count <= 4096 or 12 + 28 * count > len(data):
        raise ValueError("Expected an unmapped TMD object table")
    models = []
    total = 0
    for i in range(count):
        v, n, norm, nn, p, np, _ = read(data, 12 + 28 * i, "7I")
        total += n + np
        if total > 1000000 or n > 65536:
            raise ValueError("TMD exceeds preview budget")
        for start, size in ((v, n * 8), (norm, nn * 8)):
            if size and (start < 28 * count or start + 12 + size > len(data)):
                raise ValueError("Invalid TMD array")
        if p < 28 * count:
            raise ValueError("Invalid TMD primitive offset")
        m = Model([read(data, 12 + v + j * 8, "3h") for j in range(n)])
        m.exponent = read(data, 36 + 28 * i, "i")[0]
        m.offsets = [12 + v + 8 * j for j in range(n)]
        p += 12
        for _ in range(np):
            out, length, flag, mode = read(data, p, "4B")
            if mode & 0xE0 != 0x20 or flag & ~7:
                raise ValueError("Expected TMD polygon")
            k = 4 if mode & 8 else 3
            smooth = bool(mode & 16)
            unlit = flag & 1
            uv = k if mode & 4 else 0
            colors = k if flag & 4 or (unlit and smooth) else int(not uv or bool(unlit))
            normals = 0 if unlit else k if smooth else 1
            if (
                out != k + uv + (k if smooth else 1)
                or length != uv + colors + (k + normals + 1) // 2
                or p + 4 + 4 * length > len(data)
            ):
                raise ValueError("Bad TMD packet length")
            indices = read(data, p + 4 + 4 * (uv + colors), f"{k + normals}H")
            if normals == k:
                normal_ids, vertices = indices[::2], indices[1::2]
            else:
                normal_ids, vertices = indices[:normals], indices[normals:]
            if any(x >= nn for x in normal_ids):
                raise ValueError("Bad TMD normal index")
            texture = tuple(read(data, p + 4 + 4 * j, "BBH") for j in range(uv))
            rgb = tuple(read(data, p + 4 + 4 * (uv + j), "3B") for j in range(colors))
            vectors = tuple(read(data, 12 + norm + 8 * j, "3h") for j in normal_ids)
            m.packets.append(
                Packet(p, flag, mode, texture, rgb, normal_ids, vectors, 4 + 4 * length)
            )
            m.polygon(vertices, rgb[0] if rgb else (128, 128, 128))
            p += 4 + 4 * length
        models.append(m)
    return models


def encode_tmd(model, normals):
    """Single object with flat lit F3 packets."""
    n, k = len(model.vertices), len(model.faces)
    if not 0 < n <= 65536 or not 0 < k <= 65536:
        raise ValueError("Expected 1–65536 vertices and triangles")
    arrays = bytearray()
    for vec in [*model.vertices, *normals]:
        if any(not -32768 <= x <= 32767 for x in vec):
            raise ValueError("TMD vector outside signed 16-bit range")
        arrays.extend(pack("<3h2x", *vec))
    for i, ((a, b, c), rgb, _) in enumerate(
        zip(model.faces, model.colors, normals, strict=True)
    ):
        arrays.extend(pack("<8B4H", 4, 3, 0, 32, *rgb, 32, i, a, c, b))
    return pack("<10I", 65, 0, 1, 28, n, 28 + 8 * n, k, 28 + 8 * (n + k), k, 0) + arrays


def pmd(data):
    ident, base, shared, count = read(data, 0, "4I")
    if ident != 66 or not 1 <= count <= 4096 or not 16 <= base < len(data):
        raise ValueError("Invalid PMD header")
    cursor = 16
    models = []
    total = 0
    for _ in range(count):
        (groups,) = read(data, cursor, "I")
        cursor += 4
        if cursor + 4 * groups > base:
            raise ValueError("Invalid PMD table")
        m = Model()
        ids = {}
        for _ in range(groups):
            (pos,) = read(data, cursor, "I")
            cursor += 4
            if pos < base:
                raise ValueError("Expected file-relative PMD group pointers")
            num, kind = read(data, pos, "HH")
            total += num
            if total > 250000 or kind & ~63 or not kind & 4:
                raise ValueError("Expected untextured PMD within preview budget")
            k = 3 + (kind & 1)
            packet = 4 * (1 + k + (k if kind & 2 else 1))
            pos += 4
            for _ in range(num):
                m.packets.append(
                    Packet(
                        pos,
                        0,
                        kind,
                        (),
                        (),
                        (),
                        (),
                        2 * packet + k * (4 if kind & 8 else 8),
                    )
                )
                rgb = read(data, pos + 4, "3B")
                pos += 2 * packet
                vertices = []
                for _ in range(k):
                    if kind & 8:
                        (offset,) = read(data, pos, "I")
                        if not shared or offset % 8:
                            raise ValueError("Invalid shared vertex")
                        address = shared + offset
                        pos += 4
                    else:
                        address = pos
                        pos += 8
                    if address not in ids:
                        ids[address] = len(m.vertices)
                        m.offsets.append(address)
                        m.vertices.append(read(data, address, "3h2x"))
                    vertices.append(ids[address])
                m.polygon(vertices, rgb)
        models.append(m)
    return models


def hmd(data):
    ident, mapped, header, count = read(data, 0, "4I")
    if (
        ident != 80
        or mapped not in (0, 1)
        or not 2 <= count <= 4098
        or not 16 + 4 * count <= header * 4 <= len(data) - 4
    ):
        raise ValueError("Invalid or relocated HMD header")
    blocks = read(data, 16, f"{count}I")
    for index, pointer in enumerate(blocks):
        if pointer and not 16 + 4 * count <= pointer * 4 <= len(data) - 4:
            raise ValueError(f"Invalid HMD block {index} at byte {16 + 4 * index}")
    return header * 4, blocks


def binary_type(data):
    (ident,) = read(data, 0, "I")
    if ident in (65, 66):
        return ".tmd" if ident == 65 else ".pmd"
    if ident & 65535 != 80:
        raise ValueError("Unknown binary signature")
    matches = []
    errors = []
    for name, parse in ((".hmd", hmd), (".tod", tod)):
        try:
            parse(data)
        except ValueError as exc:
            errors.append(str(exc))
        else:
            matches.append(name)
    if len(matches) != 1:
        raise ValueError("Ambiguous HMD/TOD" if matches else ", ".join(errors))
    return matches[0]


def tod(data):
    ident, version, ticks, count = read(data, 0, "BBHI")
    if ident != 80 or version or not 1 <= count <= 100000:
        raise ValueError("Invalid TOD header")
    return motion(ticks, _frames(data, count))


def _frames(data, count):
    pos = 8
    last = -1
    for _ in range(count):
        words, num, frame = read(data, pos, "HHI")
        end = pos + 4 * words
        pos += 8
        if frame <= last or end > len(data) or end < pos:
            raise ValueError("Bad TOD frame")
        last = frame
        yield frame, num, data[pos:end]
        pos = end
    if pos != len(data):
        raise ValueError("Trailing TOD data")


def motion(ticks, frames):
    keys = []
    skipped = set()
    translations = {}
    parents = {}
    last = -1
    for frame, num, data in frames:
        last = frame
        pos = 0
        end = len(data)
        for _ in range(num):
            obj, code, size = read(data, pos, "HBB")
            stop = pos + 4 * size
            pos += 4
            if not size or stop > end:
                raise ValueError("Bad TOD packet")
            if len(keys) >= 100000:
                raise ValueError("TOD exceeds 100000 samples")
            if code & 15 == 1:
                if code & 16 and code != 0x91:
                    raise ValueError("Differential TOD rotation or scale unsupported")
                values = {}
                for bit, name, fmt, length in [
                    (32, "rotation_euler", "3i", 12),
                    (64, "scale", "3h", 8),
                    (128, "location", "3i", 12),
                ]:
                    if code & bit:
                        values[name] = read(data, pos, fmt)
                        pos += length
                if pos != stop or not values:
                    raise ValueError("Invalid TOD transform length")
                if "location" in values:
                    if code & 16:
                        if obj not in translations:
                            raise ValueError(
                                "Differential TOD needs a previous translation"
                            )
                        values["location"] = tuple(
                            a + b
                            for a, b in zip(
                                translations[obj], values["location"], strict=True
                            )
                        )
                        if any(
                            not -(1 << 31) <= x < (1 << 31) for x in values["location"]
                        ):
                            raise ValueError("Differential TOD translation overflow")
                    translations[obj] = values["location"]
                if len(keys) >= 100000:
                    raise ValueError("TOD exceeds 100,000 samples")
                keys.append((frame, obj, values))
            elif code == 0 and size == 3:
                mask, value = read(data, pos, "II")
                if not mask & 0x80000000:
                    keys.append((frame, obj, {"hidden": bool(value & 0x80000000)}))
                if mask & 0x7FFFFFFF != 0x7FFFFFFF:
                    skipped.add(0)
            elif code in (8, 24) and size == 1:
                keys.append((frame, obj, {"hidden": code == 24}))
            elif code in (0x26, 0x46, 0x66):
                props = {}
                if code & 32:
                    props["direction"] = read(data, pos, "3i")
                    pos += 12
                if code & 64:
                    props["tint"] = read(data, pos, "3B")
                    pos += 4
                if pos != stop:
                    raise ValueError("Invalid light packet")
                keys.append((frame, ("LIGHT", obj), props))
            elif code == 0x47 and size == 7:
                keys.append((frame, ("CAMERA", obj), {"view": read(data, pos, "6i")}))
            elif code == 3:
                if size != 2 or frame != 0:
                    raise ValueError("Expected initial TOD parent binding")
                parent = read(data, pos, "H")[0]
                if parents.setdefault(obj, parent) != parent:
                    raise ValueError("Conflicting TOD parent bindings")
            else:
                skipped.add(code & 15)
            pos = stop
        if pos != end:
            raise ValueError("TOD frame size mismatch")
    if not keys:
        raise ValueError("Expected a complete TOD with supported tracks")
    if parents:
        tracks = {i for _, i, _ in keys}
        if not (parents.keys() | set(parents.values())) <= tracks:
            raise ValueError("Missing TOD parent or child transform track")
        resolved = set()
        for start in parents:
            seen = set()
            node = start
            while node in parents and node not in resolved:
                if node in seen:
                    raise ValueError("TOD parent cycle")
                seen.add(node)
                node = parents[node]
            resolved.update(seen)
        for _, i, values in keys:
            if i in parents:
                values["parent_id"] = parents.pop(i)
    return ticks or 1, last, keys, skipped


def lines(path, magic):
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Expected a regular file up to 32 MiB")
    rows = [line.split("#")[0].strip() for line in path.read_text("ascii").splitlines()]
    rows = [line for line in rows if line]
    if not rows or not rows[0].startswith("@" + magic):
        raise ValueError(f"Expected {magic} signature")
    return rows[1:]


def references(path):
    refs = {}
    for line in lines(path, "RSD"):
        key, value = (part.strip() for part in line.split("=", 1))
        if key in refs:
            raise ValueError(f"Duplicate RSD reference {key}")
        refs[key] = value
    for key, name in refs.items():
        if key in {"PLY", "MAT", "GRP", "COD"} or key.startswith("TEX["):
            resource = path.parent / name
            if (
                not name
                or any(c in name for c in "/\\:")
                or name in (".", "..")
                or resource.is_symlink()
                or not resource.is_file()
            ):
                raise ValueError(f"Invalid or missing {key} companion {name!r}")

    return refs


def rsd(path):
    refs = references(path)

    def companion(key):
        candidate = (path.parent / refs[key].strip()).resolve()
        if candidate.parent != path.parent.resolve():
            raise ValueError("RSD companions must be siblings")
        return lines(candidate, key)

    ply = companion("PLY")
    n, nn, k = map(int, ply[0].split())
    if min(n, nn, k) < 0 or n + nn + k != len(ply) - 1:
        raise ValueError("Bad PLY counts")
    m = Model()
    for row in ply[1 : n + 1]:
        xyz = tuple(map(float, row.split()))
        if len(xyz) != 3 or not all(map(isfinite, xyz)):
            raise ValueError("Bad PLY coordinate")
        m.vertices.append(xyz)
    mat = companion("MAT")
    if int(mat[0]) != k or len(mat) != k + 1:
        raise ValueError("Bad MAT count")
    palette = {}
    for row in mat[1:]:
        index, flags, shade, kind, *values = row.split()
        if kind not in ("C", "G"):
            raise ValueError("Only untextured MAT colors supported")
        palette[int(index)] = bytes(map(int, values[:3]))
    for i, row in enumerate(ply[n + nn + 1 :]):
        kind, *indices = map(int, row.split())
        if kind not in (0, 1) or len(indices) != 8 or len(palette[i]) != 3:
            raise ValueError("Invalid RSD face")
        m.polygon(indices[: 3 + kind], palette[i])
    return [m]


def encode_tod(frames, ticks):
    """Bake one absolute RST packet per object per sample."""
    if not 1 <= ticks <= 65535 or not 1 <= len(frames) <= 100000:
        raise ValueError("Invalid TOD timing")
    output = bytearray(pack("<BBHI", 80, 0, ticks, len(frames)))
    for number, objects in enumerate(frames):
        if not 1 <= len(objects) <= 4096:
            raise ValueError("Expected 1 to 4096 TOD objects")
        output.extend(pack("<HHI", 2 + 9 * len(objects), len(objects), number))
        for ident, (rotation, scale, location) in objects.items():
            if (
                not 0 <= ident <= 65535
                or any(not -32768 <= v <= 32767 for v in scale)
                or any(
                    not -2147483648 <= v <= 2147483647 for v in (*rotation, *location)
                )
            ):
                raise ValueError("TOD ID or transform out of range")
            output.extend(
                pack("<HBB3i3h2x3i", ident, 0xE1, 9, *rotation, *scale, *location)
            )
    return output
