"""Exercise source IDs and packet-preserving edits across a Blender reload."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import document, formats, preview, ui

assert bpy.app.background and bpy.app.factory_startup
psx_obj.register()
if "--native" in sys.argv:
    ui._native = ui.Native(
        Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
    )


def load(path):
    assert bpy.ops.import_scene.psx_obj(filepath=str(path)) == {"FINISHED"}
    return bpy.context.object


def save(path):
    assert bpy.ops.export_scene.psx_document(filepath=str(path)) == {"FINISHED"}


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    path = root / "card.tmd"
    points = [(0, 0, 0), (100, 0, 0), (0, 100, 0), (100, 100, 0)]
    vertices = b"".join(pack("<3h2x", *v) for v in points)
    original = (
        pack("<10I", 65, 0, 1, 28, 4, 60, 1, 68, 2, 0)
        + vertices
        + pack("<3h2x", 0, 0, 4096)
    )
    original += (
        pack("<4B", 9, 7, 0, 44)
        + bytes.fromhex("01023412 ff007800 00ffabcd ffffabcd")
        + pack("<6H", 0, 0, 1, 2, 3, 555)
    )
    original += (
        pack("<4B", 7, 5, 0, 36)
        + bytes.fromhex("03043412 ff007800 00ffabcd")
        + pack("<4H", 0, 0, 1, 2)
    )
    path.write_bytes(original)
    obj = load(path)
    obj.name = "Renamed"
    binding = obj["psx_document"]
    blend = str(root / "session.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    obj = bpy.data.objects["Renamed"]
    assert obj["psx_document"] == binding
    mesh = obj.data
    assert mesh.has_custom_normals
    assert [(v, face.index) for v, face in list(preview.pieces(mesh))[:2]] == [
        ((0, 2, 1), 0),
        ((1, 2, 3), 0),
    ]
    scene = bpy.context.scene
    first = preview.snapshot(bpy.context, True)
    digest = hash(first)
    scene.camera.location.x += 1
    bpy.context.view_layer.update()
    moved = preview.snapshot(bpy.context, True)
    assert moved.view != first.view and moved.light == first.light
    scene.psx_light = (0, 1, 0)
    lit = preview.snapshot(bpy.context, True)
    assert moved.light != lit.light and moved.view == lit.view and digest == hash(first)
    assert [v.value for v in mesh.attributes["psx_packet"].data] == [80, 112]
    assert tuple(mesh.polygons[0].vertices) == (0, 2, 3, 1)
    uv = mesh.uv_layers["PSX UV"].data
    assert uv[0].uv.x == 1 / 256 and uv[4].uv.x == 3 / 256
    save(root / "same")
    assert (root / "same" / path.name).read_bytes() == original
    uv[4].uv.x = 5 / 256
    save(root / "edited")
    assert (root / "edited" / path.name).read_bytes() == original[
        :116
    ] + b"\5" + original[117:]
    try:
        document.Edit(0, "packet", 1, 112, ()).check("card.tmd", formats.tmd(original))
        raise AssertionError("incorrect decoded packet accepted")
    except ValueError as exc:
        assert "card.tmd object 0 packet 1 at byte 112" in str(exc)
    uv[4].uv.x = 3 / 256
    for key, offset, bit in (
        ("psx_semi", 83, 2),
        ("psx_double", 82, 2),
        ("psx_raw", 83, 1),
        ("psx_page", 90, 1),
        ("psx_clut", 86, 1),
    ):
        field = mesh.attributes[key].data[0]
        old = field.value
        field.value = old ^ bit if key in ("psx_page", "psx_clut") else True
        save(root / key)
        expected = bytearray(original)
        expected[offset] ^= bit
        assert (root / key / path.name).read_bytes() == expected, (
            key,
            (root / key / path.name).read_bytes()[80:92],
            expected[80:92],
        )
        mesh.attributes[key].data[0].value = old
    scene = bpy.context.scene
    scene.psx_primitive_limit = 1
    assert document.budget(scene, binding) == (2, 1, [("Renamed", 2, 4)])
    try:
        document.export(bpy.context, root / "budget")
        raise AssertionError("overrun accepted")
    except ValueError as error:
        assert "2 packets exceed 1 in Renamed" in str(error)
    assert not (root / "budget").exists()
    scene.psx_primitive_limit = 1000
    duplicate = obj.copy()
    bpy.context.collection.objects.link(duplicate)
    try:
        document.export(bpy.context, root / "duplicate")
        raise AssertionError("accepted duplicate")
    except ValueError as error:
        assert "duplicate" in str(error)
    bpy.data.objects.remove(duplicate, do_unlink=True)
    path = root / "flat.tmd"
    path.write_bytes(
        formats.encode_tmd(
            formats.Model(points, [(0, 1, 2)], [(34, 67, 123)]), [(0, 0, 4096)]
        )
    )
    load(path)
    save(root / "flat")
    assert (root / "flat" / path.name).read_bytes() == path.read_bytes()
    scaled = bytearray(path.read_bytes())
    scaled[36:40] = pack("<i", -1)
    path.write_bytes(scaled)
    assert load(path).data.vertices[1].co.x == 0.5
    save(root / "scaled")
    assert (root / "scaled" / path.name).read_bytes() == scaled
    path = root / "tri.pmd"
    packet = pack("<I4B12x", 0, 255, 0, 0, 32)
    path.write_bytes(
        pack("<6IHH", 66, 24, 80, 1, 1, 24, 1, 12)
        + packet * 2
        + pack("<3I", 0, 8, 16)
        + vertices[:24]
    )
    load(path)
    save(root / "pmd")
    assert (root / "pmd" / path.name).read_bytes() == path.read_bytes()
    path = root / "tri.rsd"
    files = {
        "tri.rsd": "@RSD940102\nPLY=a.ply\nMAT=a.mat\nGRP=a.grp\nCOD=a.cod\nNTEX=0",
        "a.ply": "@PLY940102\n3 1 1\n0 0 0\n100 0 0\n0 -100 0\n0 0 -1\n0 0 2 1 0 0 0 0 0",
        "a.mat": "@MAT940801\n1\n0 0 F C 255 0 0",
        "a.grp": "@GRP970401\n1\nface 1 1\n0 # opaque group",
        "a.cod": "@COD970401\nOGP=NULL\n1\n4096 0 0\n0 4096 0\n0 0 4096\n0 0 0\n0 0 0\n0\n0 3 0-2 # opaque coordinates",
    }
    for name, value in files.items():
        (root / name).write_text(value)
    load(path).name = "Renamed RSD"
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    save(root / "rsd")
    try:
        document.export(bpy.context, root / "rsd")
        raise AssertionError("occupied destination accepted")
    except FileExistsError:
        pass
    for name in files:
        assert (root / "rsd" / name).read_bytes() == (root / name).read_bytes()
    try:
        document.stage(
            document.members(path, ".rsd"),
            root / "bad",
            lambda d: (d / "a.mat").write_bytes(b"@M!"),
        )
        raise AssertionError("corruption passed")
    except ValueError as error:
        assert "a.mat differs at byte 2" in str(error)
    assert not (root / "bad").exists()
    (root / "a.grp").write_text("changed group")
    try:
        document.export(bpy.context, root / "stale")
        raise AssertionError("stale companion accepted")
    except ValueError as error:
        assert "companion changed" in str(error)
    print("Document round trips passed")
