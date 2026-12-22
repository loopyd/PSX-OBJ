"""Synthetic two-coordinate HMD with one private textured triangle."""

import sys
from pathlib import Path
from struct import pack, pack_into
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import ui, hierarchy

assert bpy.app.background and bpy.app.factory_startup
psx_obj.register()
ui._native = ui.Native(
    Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
)
data = bytearray(pack("<9I", 80, 0, 49, 4, 0, 0, 53, 0, 2))
data.extend(bytes(160))
pack_into("<9h2x3i", data, 40, 0, -4096, 0, 4096, 0, 0, 0, 0, 4096, 100, 0, 0)
pack_into("<9h2x3i", data, 120, 4096, 0, 0, 0, 4096, 0, 0, 0, 4096, 200, 0, 0)
pack_into("<I", data, 192, 9)
data[185] = 0x53
data.extend(pack("<10I", 3, 59, 64, 70, 0xFFFFFFFF, 49, 0x80000001, 9, 0x80010002, 0))
data.extend(bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 0, 0, 0, 0, 2, 0, 1, 0, 0, 0]))
for xyz in ((0, 0, 0), (100, 0, 0), (0, 100, 0), (0, 0, 4096)):
    data.extend(pack("<3h2x", *xyz))
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    path = root / "test.hmd"
    from scripts.scan_motion import candidates

    hits = list(candidates(b"prefix" + data + b"trailer", ui._native))
    assert any(
        hit["offset"] == 6
        and hit["format"] == "HMD"
        and hit["status"] == "decoded candidate"
        for hit in hits
    )
    path.write_bytes(data)
    assert bpy.ops.import_scene.psx_obj(filepath=str(path), rig=True) == {"FINISHED"}
    rig = bpy.context.object
    child = rig.data.bones["Coord_1"]
    assert child.parent == rig.data.bones["Coord_0"]
    assert (child.head_local - Vector((1, 0, -2))).length < 1e-5
    (part,) = rig.children
    assert (part.matrix_world.translation - Vector((1, 0, -2))).length < 1e-5
    assert (part.matrix_world @ Vector((1, 0, 0)) - Vector((1, 0, -3))).length < 1e-5
    assert tuple(part.data.polygons[0].vertices) == (0, 2, 1)
    assert part.data.attributes["psx_packet"].data[0].value == 236
    assert bpy.ops.export_scene.psx_document(filepath=str(root / "same")) == {
        "FINISHED"
    }
    assert (root / "same" / path.name).read_bytes() == data
    part.data.vertices[0].co.x = 1
    assert bpy.ops.export_scene.psx_document(filepath=str(root / "edit")) == {
        "FINISHED"
    }
    pack_into("<h", data, 272, 100)
    assert (root / "edit" / path.name).read_bytes() == data
    target = rig.copy()
    target.data = rig.data.copy()
    bpy.context.collection.objects.link(target)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    target.data.bones["Coord_1"].name = "Hand"
    try:
        hierarchy.retarget(bpy.context, rig, target)
        raise AssertionError("accepted incomplete joint map")
    except ValueError as exc:
        assert "Missing target for Coord_1" in str(exc)
    assert not target.animation_data
    child.psx_target = "Hand"
    bpy.ops.object.mode_set(mode="EDIT")
    target.data.edit_bones["Hand"].roll += 1.57079632679
    bpy.ops.object.mode_set(mode="OBJECT")
    source = rig.pose.bones["Coord_1"]
    scene = bpy.context.scene
    scene.frame_end = 2
    source.keyframe_insert(data_path="location", frame=1)
    source.location.x = 1
    source.keyframe_insert(data_path="location", frame=2)
    scene.frame_set(1)
    assert bpy.ops.psx.retarget() == {"FINISHED"}
    assert scene.frame_current == 1
    scene.frame_set(2)
    hand = target.pose.bones["Hand"]
    assert (source.head - hand.head).length < 1e-5
    assert (source.location - hand.location).length > 0.1
    print("HMD rest hierarchy and inverse vertex edit passed")


def morph_fixture(raw=None):
    if raw is None:
        raw = bytearray(data)
    pack_into("<h", raw, 272, 0)

    def words(*values):
        index = len(raw) // 4
        raw.extend(pack(f"<{len(values)}I", *values))
        return index

    pack_into("<I", raw, 20, 53)
    weights = words(2048, 1024)
    originals = words(0, 0)
    for normal in (0, 1):
        start = 0 if normal else 2
        value = 4096 if normal else 100
        diff = words(
            0x20001, 3, 5, 9, 16, start, 65536, value, 0, start, 65536, value * 65536, 0
        )
        words(65536, start, 0, 65536)
        head = words(7, weights, 2, 4, diff, originals, 64, 70)
        reset = words(5, 4, diff, originals, 64, 70)
        for slot, header, code, index in (
            (16, head, 0x04010010, 0),
            (28, reset, 0x04010018, 13),
        ):
            from struct import unpack_from

            prev = unpack_from("<I", raw, slot)[0]
            pos = words(
                prev or 0xFFFFFFFF, header, 0x80000001, code + normal, 0x80010002, index
            )
            pack_into("<I", raw, slot, pos)
    return raw


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    path = root / "morph.hmd"
    raw = morph_fixture()
    path.write_bytes(raw)
    assert bpy.ops.import_scene.psx_obj(filepath=str(path), rig=True) == {"FINISHED"}
    rig = bpy.context.object
    assert len(rig.children) == 2
    import json

    records = json.loads(rig["psx_mime_records"])
    assert sum(len(record[3]) for record in records) == 2
    assert sum(len(record[5]) for record in records) == 4
    for frame, weight in [(1, 1), (3, 1)]:
        for i, base in enumerate((0.5, 0.25)):
            rig[f"MIMe_4_{i}"] = weight * base
            rig.keyframe_insert(data_path=f'["MIMe_4_{i}"]', frame=frame)
    scene.frame_set(2)
    assert bpy.ops.psx.reset_mime() == {"FINISHED"}
    for frame in (1, 2, 3, 1, 3, 2):
        scene.frame_set(frame)
        factor = 0 if frame == 2 else 1
        for part in rig.children:
            obj = part.evaluated_get(bpy.context.evaluated_depsgraph_get())
            assert (
                obj.data.vertices[0].co - Vector((0.5 * factor, 0, -1 - 0.25 * factor))
            ).length < 1e-5, obj.data.vertices[0].co
            if part["psx_id"] == 1:
                world = obj.matrix_world @ obj.data.vertices[0].co
                assert (
                    world - Vector((-0.25 * factor, 0, -2 - 0.5 * factor))
                ).length < 1e-5, world
            expected = Vector((0.5 * factor, 1, -0.25 * factor)).normalized()
            assert (hierarchy.morph_normals(obj)[0] - expected).length < 1e-5
    assert bpy.ops.export_scene.psx_document(filepath=str(root / "same")) == {
        "FINISHED"
    }
    assert (root / "same" / path.name).read_bytes() == raw
    rig.children[0].data.attributes["psx_point"].data[0].value = 5
    try:
        hierarchy.export(bpy.context, root / "bad", ui._native)
        raise AssertionError("lost point accepted")
    except ValueError as exc:
        assert "correspondence" in str(exc)
    pack_into("<I", raw, (72 + 2 + 2 + 17 + 6) * 4, 0)
    try:
        ui._native.hierarchy(bytes(raw))
        raise AssertionError("missing base accepted")
    except ValueError:
        pass
    print("MIMe shared positions and normal keys passed")


def motion_fixture():
    raw = bytearray(data)
    pack_into("<I", raw, 16, 78)
    raw.extend(pack("<6I", 5, 5, 90, 92, 95, 8))
    raw.extend(
        pack(
            "<9I",
            0xFFFFFFFF,
            72,
            0x80000001,
            0x03000000,
            0x80010008,
            0x04000015,
            0x80010007,
            0,
            4096,
        )
    )
    raw.extend(pack("<3I", 0, 0, 0))
    raw.extend(pack("<5I", 0x80000001, 1, 0, 0x00020003, 0xC0800000))
    raw.extend(pack("<6i", 200, 0, 0, 400, 0, 0))
    return raw


with TemporaryDirectory() as tmp:
    path = Path(tmp) / "move.hmd"
    raw = motion_fixture()
    path.write_bytes(raw)
    assert bpy.ops.import_scene.psx_obj(filepath=str(path), rig=True) == {"FINISHED"}
    rig = bpy.context.object
    scene.render.fps = 30
    assert bpy.ops.psx.sequence() == {"FINISHED"}
    assert scene.frame_end == 3
    for frame in (1, 2, 3, 2, 1, 3):
        scene.frame_set(frame)
        assert (
            rig.children[0].matrix_world.translation - Vector((1, 0, -1 - frame))
        ).length < 1e-5
    pack_into("<I", raw, 94 * 4, 0xC1000000)
    assert hierarchy.decode(bytes(raw), ui._native, 100)[3]
    opaque = path.with_name("unknown.hmd")
    opaque.write_bytes(raw)
    assert bpy.ops.import_scene.psx_obj(filepath=str(opaque), rig=True) == {"FINISHED"}
    unknown = bpy.context.object
    unknown.children[0].data.vertices.add(1)
    try:
        hierarchy.export(bpy.context, path.parent / "unsafe", ui._native)
        raise AssertionError("unsafe relocation accepted")
    except ValueError as exc:
        assert "blocked by unresolved section at byte 324" in str(exc), exc
    assert not (path.parent / "unsafe").exists()
    print("HMD sequence boundaries and unsupported control passed")

if "--" in sys.argv:
    from scripts.compare_ticks import compare
    from scripts.gte_fixture import build
    from hashlib import sha256
    from struct import unpack_from

    folder = Path(sys.argv[sys.argv.index("--") + 1])
    receipt = json.loads((folder / "receipt.json").read_text())
    target = json.loads((folder / "target.json").read_text())
    assert receipt["status"] == "passed" and receipt["mission"]["name"] == "target"
    assert (
        receipt["inputs"]["executable"]["sha256"]
        == sha256(build(sequence=True)).hexdigest()
    )
    assert target["registers"]["pc"] == 0x80011000
    ram = (folder / "ram.bin").read_bytes()
    assert len(ram) == 2097152
    channels = ["HMD.1.world." + axis for axis in "xyz"]
    expected = []
    observed = []
    for tick in range(3):
        scene.frame_set(1 + tick)
        x, y, z = rig.children[0].matrix_world.translation
        observed.append(dict(zip(channels, (100 * x, -100 * z, 100 * y), strict=True)))
        expected.append(
            dict(
                zip(channels, unpack_from("<3i", ram, 0x12100 + 12 * tick), strict=True)
            )
        )
    result = compare(expected, observed, dict.fromkeys(channels, 0.0001))
    print(result)
    assert result["status"] == "pass"


def shared_fixture():
    raw = motion_fixture()

    def append(*values):
        offset = len(raw) // 4
        raw.extend(pack(f"<{len(values)}I", *values))
        return offset

    calculated = append(*([0] * 8))
    header = append(5, 59, 64, calculated, 70, calculated + 6)
    shared = append(
        0xFFFFFFFF,
        header,
        0x80000002,
        0x01000000,
        0x80010007,
        3,
        0,
        0,
        1,
        0,
        0,
        0x01000009,
        0x80010002,
        0,
    )
    pack_into("<I", raw, 24, shared)
    pixels = append(0x8000001F)
    colors = append(*range(8))
    images = append(2, pixels, colors)
    transfer = append(
        0xFFFFFFFF,
        images,
        0x80000001,
        0x02000001,
        0x80010007,
        640,
        65538,
        0,
        704,
        65552,
        0,
    )
    pack_into("<I", raw, 28, transfer)
    return raw, pixels, colors


with TemporaryDirectory() as tmp:
    raw, pixels, colors = shared_fixture()
    nodes, worlds, models, unknown, morphs, tracks, images = hierarchy.decode(
        bytes(raw), ui._native, 100
    )
    assert models[1].offsets == [272, 264, 256]
    packet = models[1].packets[0]
    assert (packet.offset, packet.length, packet.normal_offsets) == (236, 20, (280,))
    assert [row[2:] for row in images] == [
        (pixels * 4, 0, 640, 0, 2, 1),
        (colors * 4, 1, 704, 0, 16, 1),
    ]
    assert not unknown and tracks
    path = Path(tmp) / "shared.hmd"
    path.write_bytes(raw)
    assert bpy.ops.import_scene.psx_obj(filepath=str(path), rig=True) == {"FINISHED"}
    assert bpy.ops.psx.sequence() == {"FINISHED"}
    assert bpy.ops.export_scene.psx_document(filepath=str(Path(tmp) / "copy")) == {
        "FINISHED"
    }
    assert (Path(tmp) / "copy" / path.name).read_bytes() == raw
    print("Shared HMD indices, image references and clip passed")


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    raw, pixels, colors = shared_fixture()
    mixed = morph_fixture(raw)
    path = root / "mixed.hmd"
    path.write_bytes(mixed)
    assert bpy.ops.import_scene.psx_obj(filepath=str(path), rig=True) == {"FINISHED"}
    rig = bpy.context.object
    assert len(rig.children) == 2 and all(obj.data.shape_keys for obj in rig.children)
    assert bpy.ops.psx.sequence() == {"FINISHED"}
    assert bpy.ops.export_scene.psx_document(filepath=str(root / "same")) == {
        "FINISHED"
    }
    assert (root / "same" / path.name).read_bytes() == mixed
    records = json.loads(rig["psx_mime_records"])
    for i, (key, values, offset, fmt) in enumerate(
        [
            ("joint/0/translation", [125, 0, 0], 60, "3i"),
            ("packet/1/0/uv", [4, 6], 236, "2B"),
            ("packet/1/0/normal/0", [1, 0, 4096], 280, "3h"),
            ("track/0/1/translation", [415, 0, 0], 98 * 4, "3i"),
            ("difference/0/0", [12, 0, 0], records[0][5][0][2], "3h"),
            ("upload/1", [32768], colors * 4, "H"),
        ]
    ):
        rig["psx_hmd_edits"] = json.dumps([[key, 0, values]])
        folder = root / str(i)
        assert bpy.ops.export_scene.psx_document(filepath=str(folder)) == {"FINISHED"}
        expected = bytearray(mixed)
        pack_into("<" + fmt, expected, offset, *values)
        assert (folder / path.name).read_bytes() == expected
    bpy.ops.import_scene.psx_obj(filepath=str(folder / path.name), rig=True)
    assert bpy.context.object["psx_sequences"] == "[0]"
    print("Mixed HMD inverse edits and reimport passed")
