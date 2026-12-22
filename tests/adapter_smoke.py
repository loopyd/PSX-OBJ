"""Run in Blender with a module directory and the two original EMI paths after --."""

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import json
import hashlib
import sys
from types import SimpleNamespace

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj.native import object_adapter
from psx_obj import formats, objects, ui

assert bpy.app.background and bpy.app.factory_startup
directory, first, second = sys.argv[sys.argv.index("--") + 1 :]
key = "psx_obj._bof3"
fixture = formats.Model([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], [(1, 2, 3)])
for module in (None, SimpleNamespace(abi_version=lambda: 2)):
    sys.modules[key] = module
    assert object_adapter()[0] is None
    assert formats.tmd(formats.encode_tmd(fixture, [(0, 0, 4096)])) == [fixture]
del sys.modules[key]
psx_obj.__path__.append(directory)
adapter, message = object_adapter()
assert adapter, message
inputs = [
    (0, "BIN/WORLD00/" + Path(path).name, Path(path).read_bytes())
    for path in (first, second)
]
before = tuple(bpy.context.scene.objects)
try:
    adapter.request("export", inputs, budget=1)
except MemoryError:
    pass
else:
    raise AssertionError("output budget ignored")
for bad in ([], [(0, "bad", b"")], [(0, "x", b"a")] * 2):
    try:
        adapter.request("export", bad)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted bad source")
selection = json.loads(
    adapter.request(
        "query", inputs, b'{"object":0,"source":"BIN/WORLD00/AREA001.EMI"}'
    )["catalog.json"]
)
assert selection["selection"]["object"]["geometry"]["kind"] == "mesh"
package = adapter.request("export", inputs)
manifest = package["objects.json"]
doc = json.loads(manifest)
assert doc["schema"] == "bof3.objects/v1"
edits = {
    "schema": doc["schema"],
    "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
    "edits": [],
}


def submit():
    args = (
        inputs
        + [(1, name, data) for name, data in package.items()]
        + [(1, "edits.json", json.dumps(edits).encode())]
    )
    rebuilt = adapter.request("import", args)
    report = json.loads(
        adapter.request("verify", args + [(2, k, v) for k, v in rebuilt.items()])[
            "verification.json"
        ]
    )
    assert report["accepted"]
    return rebuilt


assert submit() == {name: data for _, name, data in inputs}
source = doc["sources"][0]
entry, quad = next(
    (e, o)
    for e in source["entries"]
    for o in e["objects"]
    if o["geometry"]["kind"] == "quad"
    and len(doc["links"]["consumers"][o["record"]["id"]]) > 1
)
edits["edits"] = [
    {
        "record": quad["record"]["id"],
        "field": "texture-uv",
        "element": 0,
        "value": 0x1234,
    },
    {"record": quad["record"]["id"], "field": "v", "element": 0, "value": 0},
]
try:
    submit()
except ValueError:
    pass
else:
    raise AssertionError("accepted conflicting packed UV")
edits["edits"][1]["value"] = 0x12
packed = submit()
at = entry["offset"] + quad["record"]["offset"] + 32
assert packed[source["name"]][at : at + 2] == bytes([0x34, 0x12])
edits["edits"] = [
    {
        "field": "vertex-x",
        "element": 0,
        "value": quad["geometry"]["vertices"][0][0] ^ 1,
        "record": quad["record"]["id"],
    }
]
result = submit()
expected = bytearray(inputs[0][2])
expected[entry["offset"] + quad["record"]["offset"] + 2] ^= 1
assert result[source["name"]] == expected and result[inputs[1][1]] == inputs[1][2]
assert tuple(bpy.context.scene.objects) == before
print(
    "Blender BOF3 adapter passed",
    hashlib.sha256(manifest).hexdigest(),
    hashlib.sha256(expected).hexdigest(),
)


def check_images(obj, source, raw):
    import numpy as np

    mesh = obj.data
    assert obj["bof3_unresolved_faces"] == 0
    assert mesh.materials and all(mat.node_tree for mat in mesh.materials)
    image_base = source["entries"][7]["offset"]
    palette_base = source["entries"][8]["offset"]
    v, u = np.indices((256, 256))
    offsets = 2048 * ((v // 32) * 16 + 12 + u // 128) + 64 * (v % 32) + (u % 128) // 2
    indices = (
        np.frombuffer(raw, dtype=np.uint8)[image_base + offsets] >> (4 * (u % 2))
    ) & 15
    checked = set()
    for face in mesh.polygons:
        bank = mesh.attributes["psx_palette"].data[face.index].value
        mat = mesh.materials[face.material_index]
        assert mat["bof3_palette"] == bank
        if bank in checked:
            continue
        checked.add(bank)
        tex = next(n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE")
        assert tex.interpolation == "Closest" and tex.inputs["Vector"].is_linked
        assert tex.outputs["Color"].is_linked and tex.outputs["Alpha"].is_linked
        from psx_obj.preview import camera_page

        page = camera_page(tex.image.name)
        assert page[0] == 4 and len(page) == 32801
        assert np.array_equal(
            np.frombuffer(page[1:-32], dtype=np.uint8).reshape(256, 128),
            indices[:, ::2] | (indices[:, 1::2] << 4),
        )
        assert (
            page[-32:] == raw[palette_base + bank * 32 : palette_base + bank * 32 + 32]
        )
        assert tex.image.packed_file and tuple(tex.image.size) == (256, 256)
        words = np.frombuffer(
            raw, dtype="<u2", offset=palette_base + bank * 32, count=16
        )[indices]
        actual = np.empty(256 * 256 * 4, dtype=np.float32)
        tex.image.pixels.foreach_get(actual)
        rgba = actual.reshape(256, 256, 4)[::-1]
        for i in range(3):
            assert np.array_equal(np.rint(rgba[:, :, i] * 31), (words >> (i * 5)) & 31)
        assert np.array_equal(rgba[:, :, 3], words != 0)
    assert len(checked) == len(mesh.materials)
    print(source["name"], "verified source texels", len(checked) * 65536)


psx_obj.register()
with TemporaryDirectory() as scratch:
    root = Path(scratch)
    wm = bpy.context.window_manager
    folder = root / "BIN/WORLD00"
    folder.mkdir(parents=True)
    for _, filename, data in inputs:
        (root / filename).write_bytes(data)
    (folder / "AREA000.EMI").write_bytes(
        Path(first).with_name("AREA000.EMI").read_bytes()
    )
    (folder / "AREA999.EMI").write_bytes(b"invalid")
    os.environ["BOF3_DISC_ROOT"] = scratch
    from unittest.mock import patch

    assert bpy.ops.psx.catalog() == {"FINISHED"}
    ui.stop_catalog()
    with patch.object(bpy.utils, "user_resource", return_value=scratch):
        while ui.scan_step() is not None:
            pass
    assert wm.psx_status == "Ready", wm.psx_status
    assert [Path(row.path).name for row in wm.psx_archives] == [
        Path(first).name,
        Path(second).name,
    ]
    seen = []
    for row in wm.psx_archives:
        mesh = next(m for m in json.loads(row.details) if m["selector"] == 0)
        assert mesh["quads"] and not mesh["missing"]
        seen.append((row.digest, mesh["placements"][0]["id"], mesh["entry"]))
    assert all(a != b for a, b in zip(*seen, strict=True))
    (root / inputs[1][1]).write_bytes(b"invalid")
    with patch.object(objects, "mesh_list", wraps=objects.mesh_list) as decoded:
        refreshed = [
            path.name
            for _, _, path, _, meshes in objects.catalog(root, root / "area-v1.json")
            if meshes
        ]
        assert refreshed == [Path(first).name]
        assert inputs[0][1] not in [call.args[0][1] for call in decoded.call_args_list]
        assert inputs[1][1] in [call.args[0][1] for call in decoded.call_args_list]
    try:
        objects.create(bpy.context, first, 0, 13, seen[1][0])
    except ValueError as exc:
        assert "changed" in str(exc)
    else:
        raise AssertionError("changed source accepted")
    assert tuple(bpy.context.scene.objects) == before
    assert bpy.ops.import_scene.psx_area(
        filepath=str(Path(first).absolute()), selector=0, entry=13
    ) == {"FINISHED"}
    target = bpy.context.object
    assert all(
        0 <= v.value <= 15 for v in target.data.attributes["psx_source_index"].data
    )
    check_images(target, doc["sources"][0], inputs[0][2])
    alt = objects.create(bpy.context, second, 0, -1)
    check_images(alt, doc["sources"][1], inputs[1][2])
    bpy.context.view_layer.objects.active = target
    source = objects.original(first)
    _, records = objects.load(source)
    rows = objects.quads(records, json.loads(target["bof3_source"])["mesh"])
    from mathutils import Vector
    from math import pi

    assert (target.data.vertices[0].co - Vector((-0.24, -0.96, 1.44))).length < 1e-5
    assert (target.dimensions - Vector((2.4, 4.32, 1.92))).length < 1e-5
    assert target.data.polygons[0].normal.y > 0.99
    for axis, field, step in [
        (0, "vertex-x", 1),
        (1, "vertex-y", -1),
        (2, "vertex-z", -1),
    ]:
        pos = target.data.vertices[0].co
        old = pos[axis]
        pos[axis] += 0.01
        (change,) = objects.changes(target.data, rows)
        assert (
            change["field"] == field
            and change["value"] == rows[0]["geometry"]["vertices"][0][axis] + step
        )
        pos[axis] = old
    assert target["bof3_placement"] == seen[0][1]
    assert (target.location - Vector((-117.12, 140.8, 3.52))).length < 2e-5
    assert abs(target.rotation_euler.z + pi) < 1e-5
    assert (
        len(
            next(
                m for m in json.loads(wm.psx_archives[0].details) if m["selector"] == 2
            )["placements"]
        )
        == 1
    )
    for path, selector, location, angle in [
        (first, 0, (-117.12, 140.8, 3.52), -pi),
        (first, 3, (-129.92, 136.32, 3.20), -1.5 * pi),
        (second, 0, (-36.48, 147.2, 3.84), -pi),
    ]:
        definitions = objects.mesh_list(objects.original(path))
        definition = next(m for m in definitions if m["selector"] == selector)
        (anchor,) = definition["placements"]
        assert bpy.ops.import_scene.psx_area(
            filepath=str(Path(path).absolute()),
            selector=selector,
            entry=definition["entry"],
            placement=anchor["id"],
        ) == {"FINISHED"}
        placed = bpy.context.object
        bpy.context.view_layer.update()
        assert (placed.location - Vector(location)).length < 2e-5, (
            placed.location,
            location,
        )
        assert abs(placed.rotation_euler.z - angle) < 1e-5
        if selector == 0 and path == first:
            assert (
                (placed.matrix_world @ placed.data.vertices[0].co)
                - Vector((-116.88, 141.76, 4.96))
            ).length < 2e-5
            objects.replace(placed, root / "placed")
            assert (root / "placed" / Path(first).name).read_bytes() == inputs[0][2]
    try:
        objects.create(bpy.context, first, 0, 13, placement=anchor["id"])
    except ValueError as exc:
        assert "does not reference" in str(exc)
    else:
        raise AssertionError("accepted foreign placement")
    bpy.context.view_layer.objects.active = target
    print("AREA axes, winding, placement, signed edits and EMI filtering passed")
    import copy

    broken = copy.deepcopy(rows)
    broken[0]["record"]["dependencies"] = []
    mesh = target.data.copy()
    assert objects.bind_materials(mesh, source, broken) == 1
    assert mesh.materials[mesh.polygons[0].material_index]["bof3_missing"]
    bpy.data.meshes.remove(mesh)
    bank = target.data.attributes["psx_palette"].data[0].value
    for face in target.data.polygons:
        face.select = face.index == 0
    assert bpy.ops.psx.area_palette(bank=(bank + 1) % 16) == {"FINISHED"}
    check_images(target, doc["sources"][0], inputs[0][2])
    assert [e["field"] for e in objects.changes(target.data, rows)] == ["palette"]
    target.data.attributes["psx_palette"].data[0].value = bank
    assert bpy.ops.psx.area_materials() == {"FINISHED"}
    assert objects.changes(target.data, rows) == []
    name = target.name
    saved = root / "roundtrip.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(saved))
    bpy.ops.wm.open_mainfile(filepath=str(saved))
    target = bpy.data.objects[name]
    check_images(target, doc["sources"][0], inputs[0][2])
    old = target["bof3_source"]
    try:
        objects.relink(target, second)
    except ValueError:
        assert target["bof3_source"] == old
    else:
        raise AssertionError("wrong archive accepted")
    moved = root / "moved.EMI"
    moved.write_bytes(inputs[0][2])
    objects.relink(target, moved)
    assert json.loads(target["bof3_source"])["mesh"] == json.loads(old)["mesh"]
    dest = root / "unchanged"
    objects.replace(target, dest)
    assert (dest / Path(first).name).read_bytes() == inputs[0][2]
    target.data.vertices[0].co.x += 0.01
    report = objects.replace(target, root / "edited")
    assert report["sources"][inputs[0][1]]["intended_edits"] == "passed"
    for output, abort in [(dest, False), (root / "cancelled", True)]:
        try:
            objects.replace(target, output, lambda: abort)
        except (ValueError, FileExistsError):
            pass
        else:
            raise AssertionError("unsafe publication")
    try:
        objects.replace(target, root / "missing", required=["missing-motion"])
    except ValueError as exc:
        assert "missing-motion" in str(exc)
    else:
        raise AssertionError("unverified replacement")

    def alter():
        target.data.vertices[0].co.x += 0.01
        return False

    try:
        objects.replace(target, root / "stale", cancelled=alter)
    except ValueError as exc:
        assert "mesh changed" in str(exc)
    else:
        raise AssertionError("stale mesh")
    assert not any((root / name).exists() for name in ("cancelled", "stale", "missing"))
    assert not list(root.glob(".psx-*"))
    assert (dest / Path(first).name).read_bytes() == inputs[0][2]
psx_obj.unregister()
print("BOF3 Blender mesh round trip passed")
