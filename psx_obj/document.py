"""Source-backed PlayStation meshes and verified, no-replace document exports."""

from hashlib import sha256
from dataclasses import dataclass
import json
from pathlib import Path
from struct import pack
import tempfile
from uuid import uuid4

from . import formats
from .objects import publish

SCHEMA = "psx.document/v1"


def members(path, kind):
    paths = [path]
    if kind == ".rsd":
        for key, name in formats.references(path).items():
            if key in {"PLY", "MAT", "GRP", "COD"} or key.startswith("TEX["):
                paths.append(path.parent / name)
    result = {}
    total = 0
    for item in paths:
        if item.is_symlink() or not item.is_file():
            raise ValueError(f"Missing local source {item.name}")
        total += item.stat().st_size
        if total > 64 << 20:
            raise ValueError("Document exceeds 64 MiB")
        result[item.name] = item.read_bytes()
    return result


def digests(files):
    return {name: sha256(data).hexdigest() for name, data in files.items()}


def binding(path, kind, unit, files):
    return json.dumps(
        dict(
            schema=SCHEMA,
            uuid=uuid4().hex,
            path=str(path.absolute()),
            kind=kind,
            unit=unit,
            digests=digests(files),
        ),
        sort_keys=True,
    )


def integers(mesh, name, domain, values):
    attr = mesh.attributes.new(name, "INT", domain)
    for data, value in zip(attr.data, values, strict=True):
        data.value = value


def attributes(mesh, model):
    integers(mesh, "psx_point", "POINT", range(len(mesh.vertices)))
    integers(mesh, "psx_face", "FACE", range(len(mesh.polygons)))
    integers(mesh, "psx_corner", "CORNER", range(len(mesh.loops)))
    if not model.packets:
        return
    integers(mesh, "psx_packet", "FACE", (p.offset for p in model.packets))
    integers(mesh, "psx_mode", "FACE", (p.mode for p in model.packets))
    integers(mesh, "psx_flags", "FACE", (p.flags for p in model.packets))
    integers(
        mesh,
        "psx_clut",
        "FACE",
        (p.texture[0][2] if p.texture else -1 for p in model.packets),
    )
    integers(
        mesh,
        "psx_page",
        "FACE",
        (p.texture[1][2] if p.texture else -1 for p in model.packets),
    )
    integers(mesh, "psx_length", "FACE", (p.length for p in model.packets))
    for name, values in (
        ("psx_double", (p.flags & 2 for p in model.packets)),
        ("psx_semi", (p.mode & 2 for p in model.packets)),
        ("psx_raw", (p.mode & 1 for p in model.packets)),
    ):
        attr = mesh.attributes.new(name, "BOOLEAN", "FACE")
        for item, value in zip(attr.data, values, strict=True):
            item.value = bool(value)
    corners = list(packet_corners(model))
    integers(
        mesh,
        "psx_normal",
        "CORNER",
        (p.normals[i % len(p.normals)] if p.normals else -1 for p, i in corners),
    )
    if any(p.texture for p in model.packets):
        uv = mesh.uv_layers.new(name="PSX UV")
        for loop, (p, i) in zip(uv.data, corners, strict=True):
            if p.texture:
                u, v, _ = p.texture[i]
                loop.uv = (u / 256, 1 - v / 256)
    if any(p.colors for p in model.packets):
        color = mesh.color_attributes.new(
            name="PSX RGB", type="BYTE_COLOR", domain="CORNER"
        )
        for item, (p, i) in zip(color.data, corners, strict=True):
            rgb = p.colors[i % len(p.colors)] if p.colors else (128, 128, 128)
            item.color_srgb = (*(c / 255 for c in rgb), 1)
    if any(p.vectors for p in model.packets):
        vectors = []
        for p, i in corners:
            x, y, z = p.vectors[i % len(p.vectors)] if p.vectors else (0, 0, 0)
            size = (x * x + y * y + z * z) ** 0.5 or 1
            vectors.append((x / size, z / size, -y / size))
        mesh.normals_split_custom_set(vectors)


def packet_corners(model):
    for packet, face in zip(model.packets, model.faces, strict=True):
        for index in (0, 2, 1) if len(face) == 3 else (0, 2, 3, 1):
            yield packet, index


def exact(value, low, high):
    v = round(value)
    if abs(v - value) > 0.003 or not low <= v <= high:
        raise ValueError(f"Unrepresentable source value {value}")
    return v


@dataclass(frozen=True)
class Edit:
    ident: int
    record: str
    index: int
    offset: int
    value: tuple

    def check(self, name, reopened):
        model = reopened[self.ident]
        if self.record == "vertex":
            actual = model.vertices[self.index]
        else:
            packet = model.packets[self.index]
            actual = (packet.flags, packet.mode, packet.texture, packet.colors)
        if actual != self.value:
            raise ValueError(
                f"{name} object {self.ident} {self.record} {self.index} at byte {self.offset} expected {self.value}, read {actual}"
            )


def patched(data, models, objects, unit, kind):
    edits = []
    writes = {}

    def claim(offset, payload):
        if offset < 0 or offset + len(payload) > len(data):
            raise ValueError(f"Invalid source field at byte {offset}")
        for i, value in enumerate(payload, offset):
            if writes.setdefault(i, value) != value:
                raise ValueError(f"Conflicting shared edits at byte {i}")

    for model, obj in zip(models, objects, strict=True):
        mesh = obj.data
        if (
            obj.mode != "OBJECT"
            or obj.modifiers
            or obj.parent
            or not obj.matrix_basis.is_identity
        ):
            raise ValueError(
                "Use original object transforms without modifiers in Object Mode"
            )
        if len(model.vertices) != len(mesh.vertices) or model.faces != [
            tuple(face.vertices) for face in mesh.polygons
        ]:
            raise ValueError(
                f"Topology change would relocate source packets on object {obj['psx_id']}"
            )
        for name, count in (
            ("psx_point", len(mesh.vertices)),
            ("psx_face", len(mesh.polygons)),
            ("psx_corner", len(mesh.loops)),
        ):
            attr = mesh.attributes.get(name)
            if not attr or [d.value for d in attr.data] != list(range(count)):
                raise ValueError(f"Missing or reordered {name} IDs")
        for i, vertex in enumerate(mesh.vertices):
            x, y, z = vertex.co
            source = (x, -z, y)
            if kind == ".rsd":
                if any(
                    abs(a - b) > max(1e-6, abs(b) * 1e-7)
                    for a, b in zip(source, model.vertices[i], strict=True)
                ):
                    raise ValueError("RSD export supports unchanged geometry only")
                continue
            vec = tuple(exact(c * model.units(unit), -32768, 32767) for c in source)
            claim(model.offsets[i], pack("<3h", *vec))
            edits.append(Edit(obj["psx_id"], "vertex", i, model.offsets[i], vec))
        if kind != ".tmd":
            continue
        color = mesh.color_attributes.get("PSX RGB")
        uv = mesh.uv_layers.get("PSX UV")
        fields = {}
        for ordinal, packet in enumerate(model.packets):

            def field(name):
                return mesh.attributes[name].data[ordinal].value

            if (
                field("psx_packet"),
                field("psx_mode"),
                field("psx_flags"),
                field("psx_length"),
            ) != (packet.offset, packet.mode, packet.flags, packet.length):
                raise ValueError(
                    f"Changed packet identity or layout at byte {packet.offset}"
                )
            flags = (packet.flags & ~2) | (int(field("psx_double")) << 1)
            mode = (packet.mode & ~2) | (int(field("psx_semi")) << 1)
            if packet.texture:
                mode = (mode & ~1) | int(field("psx_raw"))
                for name, delta in (("psx_clut", 6), ("psx_page", 10)):
                    claim(
                        packet.offset + delta, pack("<H", exact(field(name), 0, 65535))
                    )
            claim(packet.offset + 2, bytes((flags, mode)))
            tex = list(packet.texture)
            if tex:
                for i, key in enumerate(("psx_clut", "psx_page")):
                    tex[i] = (*tex[i][:2], field(key))
            fields[packet.offset] = (flags, mode, tex, list(packet.colors))
        for loop, (p, index) in enumerate(packet_corners(model)):
            if p.texture:
                if not uv:
                    raise ValueError("Restore PSX UV")
                u, v = uv.data[loop].uv
                values = (exact(256 * u, 0, 255), exact(256 * (1 - v), 0, 255))
                claim(p.offset + 4 + 4 * index, bytes(values))
                tex = fields[p.offset][2]
                tex[index] = (*values, tex[index][2])
            if p.colors:
                if not color:
                    raise ValueError("Restore PSX RGB")
                rgb = bytes(round(255 * c) for c in color.data[loop].color_srgb[:3])
                claim(p.offset + 4 + 4 * (len(p.texture) + index % len(p.colors)), rgb)
                fields[p.offset][3][index % len(p.colors)] = tuple(rgb)
        for ordinal, packet in enumerate(model.packets):
            flags, mode, tex, colors = fields[packet.offset]
            edits.append(
                Edit(
                    obj["psx_id"],
                    "packet",
                    ordinal,
                    packet.offset,
                    (flags, mode, tuple(tex), tuple(colors)),
                )
            )
    output = bytearray(data)
    for offset, value in writes.items():
        output[offset] = value
    return bytes(output), edits


def read(path, kind):
    from .ui import _native

    if kind == ".rsd":
        return _native.rsd(members(path, kind)) if _native else formats.rsd(path)

    if kind not in (".tmd", ".pmd"):
        raise ValueError("Unknown mesh document")
    parse = (
        _native.mesh if _native else {".tmd": formats.tmd, ".pmd": formats.pmd}[kind]
    )
    return parse(path.read_bytes())


def stage(files, dest, verify):
    dest = Path(dest)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Choose a new output directory")
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        staging = Path(temp) / "set"
        staging.mkdir()
        for name, data in files.items():
            if Path(name).name != name or name in ("", ".", ".."):
                raise ValueError("Expected a local filename")
            with (staging / name).open("xb") as stream:
                stream.write(data)
        verify(staging)
        for name, data in files.items():
            actual = (staging / name).read_bytes()
            if actual != data:
                at = next(
                    (i for i, (a, b) in enumerate(zip(actual, data)) if a != b),
                    min(len(actual), len(data)),
                )
                raise ValueError(f"{name} differs at byte {at}")
        publish(staging, dest)


def export(context, destination):
    obj = context.object
    raw = obj["psx_document"]
    meta = json.loads(raw)
    if meta["schema"] != SCHEMA:
        raise ValueError("Unsupported source manifest")
    count, limit, items = budget(context.scene, raw)
    if count > limit:
        raise ValueError(
            f"{count} packets exceed {limit} in "
            + ", ".join(name for name, _, _ in items)
        )
    path = Path(meta["path"])
    kind = meta["kind"]
    files = members(path, kind)
    if digests(files) != meta["digests"]:
        raise ValueError(
            "Original or companion changed. Reimport into a separate collection"
        )
    models = read(path, kind)
    bound = [o for o in context.scene.objects if o.get("psx_document") == raw]
    mapping = {o.get("psx_id"): o for o in bound}
    if len(mapping) != len(bound) or set(mapping) != set(range(len(models))):
        raise ValueError("Missing or duplicate object IDs")
    files[path.name], edits = patched(
        files[path.name],
        models,
        [mapping[i] for i in range(len(models))],
        meta["unit"],
        kind,
    )

    def verify(directory):
        reopened = read(directory / path.name, kind)
        if len(reopened) != len(models) or any(
            a.faces != b.faces for a, b in zip(models, reopened, strict=True)
        ):
            raise ValueError("Reopened packet order differs")
        for edit in edits:
            edit.check(path.name, reopened)
        if digests(members(path, kind)) != meta["digests"]:
            raise ValueError("Source changed during export")

    stage(files, destination, verify)


def budget(scene, raw):
    contributions = [
        (obj.name, len(obj.data.polygons), len(obj.data.vertices))
        for obj in scene.objects
        if obj.type == "MESH" and obj.get("psx_document") == raw
    ]
    return sum(n for _, n, _ in contributions), scene.psx_primitive_limit, contributions


def inspect_face(layout, scene, obj):
    count, limit, items = budget(scene, obj["psx_document"])
    box = layout.box()
    box.prop(scene, "psx_primitive_limit")
    box.alert = count > limit
    box.label(text=f"{count} / {limit} packets")
    for name, n, v in items:
        box.label(text=f"{name} · {n} faces · {v} points")
    mesh = obj.data
    if obj.mode != "OBJECT" or not mesh.attributes.get("psx_packet"):
        return
    box = layout.box()
    box.prop(obj, "psx_inspect_face")
    index = obj.psx_inspect_face
    if index >= len(mesh.polygons):
        box.label(text="Choose a valid face")
        return

    def attr(name):
        return mesh.attributes[name].data[index]

    try:
        mode = attr("psx_mode").value
        flags = attr("psx_flags").value
        box.label(
            text=f"Packet {index} · byte {attr('psx_packet').value} · {attr('psx_length').value} bytes"
        )
        if json.loads(obj["psx_document"])["kind"] != ".tmd":
            return
        box.label(
            text=("Gouraud" if mode & 16 else "Flat")
            + (" · unlit" if flags & 1 else " · lit")
        )
        box.prop(attr("psx_double"), "value", text="Double sided", toggle=True)
        box.prop(attr("psx_semi"), "value", text="Semitransparent", toggle=True)
        if mode & 4:
            box.prop(attr("psx_raw"), "value", text="Bypass modulation", toggle=True)
            box.prop(attr("psx_page"), "value", text="Page word")
            page = attr("psx_page").value
            box.label(
                text=f"Page origin ({64 * (page & 15)}, {256 * ((page >> 4) & 1)})"
            )
            if (page >> 7) & 3 < 2:
                box.prop(attr("psx_clut"), "value", text="CLUT word")
                clut = attr("psx_clut").value
                box.label(text=f"Palette ({16 * (clut & 63)}, {(clut >> 6) & 511})")
    except (KeyError, IndexError):
        box.label(text="Missing packet attributes")
