"""Held TOD keys with a rotating parent and a local translation delta."""

import sys
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import ui, formats

assert bpy.app.factory_startup and bpy.app.background
psx_obj.register()
ui._native = ui.Native(
    Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
)
scene = bpy.context.scene
scene.render.fps = 30
parent = bpy.context.object
parent["psx_id"] = 0
child = parent.copy()
child["psx_id"] = 1
bpy.context.collection.objects.link(child)
child.select_set(True)


def sample(tick, code, angle, x):
    binding = pack("<HBBHH", 1, 3, 2, 0, 0) if tick == 0 else b""
    commands = binding + pack(
        "<HBB3iHBB3i", 0, 0x21, 4, 0, 0, angle * 4096, 1, code, 4, x, 0, 0
    )
    return pack("<HHI", 2 + len(commands) // 4, 2 + bool(binding), tick) + commands


with TemporaryDirectory() as tmp:
    path = Path(tmp) / "parent.tod"
    data = (
        pack("<BBHI", 80, 0, 2, 3)
        + sample(0, 129, 0, 100)
        + sample(2, 145, 90, 50)
        + sample(3, 145, 180, -25)
    )
    from scripts.scan_motion import candidates

    hits = list(candidates(b"prefix" + data + b"trailer", ui._native))
    assert any(
        hit["offset"] == 6
        and hit["format"] == "TOD"
        and hit["status"] == "decoded candidate"
        for hit in hits
    )
    path.write_bytes(data)
    assert bpy.ops.import_scene.psx_obj(filepath=str(path)) == {"FINISHED"}
    assert child.parent == parent and scene.frame_end == 4
    for frame in (1, 2, 3, 4, 2, 4, 1, 3):
        scene.frame_set(frame)
        expected = [(1, 0, 0), (1, 0, 0), (0, 0, -1.5), (-1.25, 0, 0)][frame - 1]
        assert (child.matrix_world.translation - Vector(expected)).length < 0.0001
        assert child.location.x == [1, 1, 1.5, 1.25][frame - 1]
    for off, value in ((20, 1), (42, 0x91)):
        bad = bytearray(data)
        bad[off] = value
        try:
            formats.tod(bad)
        except ValueError:
            continue
        raise AssertionError("invalid TOD accepted")
print("Parent, delta, hold and reverse seek passed")

if "--" in sys.argv:
    from scripts.compare_ticks import compare
    from scripts.gte_fixture import build
    from hashlib import sha256
    from struct import unpack_from
    import json

    folder = Path(sys.argv[sys.argv.index("--") + 1])
    receipt = json.loads((folder / "receipt.json").read_text())
    target = json.loads((folder / "target.json").read_text())
    assert receipt["status"] == "passed" and receipt["mission"]["name"] == "target"
    assert receipt["inputs"]["executable"]["sha256"] == sha256(build(True)).hexdigest()
    assert target["registers"]["pc"] == 0x80011000
    ram = (folder / "ram.bin").read_bytes()
    assert len(ram) == 2097152
    channels = ["joint.1.world." + axis for axis in "xyz"]
    expected = []
    observed = []
    for tick in range(4):
        scene.frame_set(1 + tick)
        x, y, z = child.matrix_world.translation
        observed.append(dict(zip(channels, (100 * x, -100 * z, 100 * y), strict=True)))
        expected.append(
            dict(
                zip(channels, unpack_from("<3i", ram, 0x120A0 + 12 * tick), strict=True)
            )
        )
    result = compare(expected, observed, dict.fromkeys(channels, 0.0001))
    print(result)
    assert result["status"] == "pass"

# Re-evaluate an already visited interval after changing the parent Action.
anim = parent.animation_data
bag = anim.action.layers[0].strips[0].channelbag(anim.action_slot)
curve = next(
    c for c in bag.fcurves if c.data_path == "rotation_euler" and c.array_index == 1
)
key = curve.keyframe_points[0]
before = key.co.y
for angle, expected in [
    (curve.keyframe_points[1].co.y, (0, 0, -1)),
    (before, (1, 0, 0)),
]:
    curve.keyframe_points[0].co.y = angle
    curve.update()
    anim.action.update_tag()
    for frame in (4, 2, 1, 3, 2):
        scene.frame_set(frame)
        position = (
            expected if frame < 3 else ((0, 0, -1.5) if frame == 3 else (-1.25, 0, 0))
        )
        assert (child.matrix_world.translation - Vector(position)).length < 0.0001
print("Edited and restored parent checkpoints passed")
