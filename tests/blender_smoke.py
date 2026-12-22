"""Run only in a disposable factory-startup Blender process."""

from pathlib import Path
import sys
import tempfile
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import preview, ui
from psx_obj.native import Native
from struct import pack

assert bpy.app.background and bpy.app.factory_startup
psx_obj.register()
scene = bpy.context.scene
obj = bpy.context.object
with tempfile.TemporaryDirectory() as tmp:

    def state():
        return (
            tuple(scene.objects),
            tuple(bpy.context.selected_objects),
            bpy.context.object,
            scene.frame_current,
            scene.frame_end,
            scene.render.fps,
        )

    library = (
        Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
    )
    for reader in [None, Native(library)] if library.exists() else [None]:
        ui._native = reader
        for name, raw in [
            ("missing.rsd", b"@RSD940102\nPLY=absent.ply"),
            ("broken.tod", pack("<8I", 80, 1, 7, 3, 9, 0, 0, 0)),
            ("bad.tmd", pack("<10I", 65, 0, 1, 120, 1, 0, 0, 0, 0, 0)),
        ]:
            bad = Path(tmp) / name
            bad.write_bytes(raw)
            before = state()
            try:
                result = bpy.ops.import_scene.psx_obj(filepath=str(bad))
            except RuntimeError as exc:
                assert "Cannot load" in str(exc)
            else:
                assert result == {"CANCELLED"}
            assert state() == before
        disguised = Path(tmp) / "model.tod"
        disguised.write_bytes(pack("<8I", 80, 1, 7, 3, 0, 0, 0, 0))
        assert bpy.ops.import_scene.psx_obj(filepath=str(disguised)) == {"FINISHED"}
        assert state() == before

    def owned():
        return tuple(
            tuple(block.as_pointer() for block in group)
            for group in (
                bpy.data.collections,
                bpy.data.objects,
                bpy.data.meshes,
                bpy.data.materials,
                bpy.data.actions,
            )
        )

    before = state(), owned()
    original_xyz = ui.xyz
    calls = []

    def interrupted(v, unit):
        if len(calls) == 3:
            raise InterruptedError("interrupt")
        calls.append(v)
        return original_xyz(v, unit)

    valid = ui.formats.Model(
        [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], [(255, 64, 0)]
    )
    ui.xyz = interrupted
    try:
        ui.create_models(bpy.context, Path(tmp) / "broken.tmd", [valid, valid], 100)
    except InterruptedError:
        pass
    else:
        raise AssertionError("interruption ignored")
    finally:
        ui.xyz = original_xyz
    assert (state(), owned()) == before
    mesh = str(Path(tmp) / "cube.tmd")
    if ui._native:
        words = [80, 0, 49, 4, 50, 50, 0, 50, 2] + [0] * 40
        words[48] = 9
        words.extend([0, 0xFFFFFFFF, 49, 0x80000001, 0x0F000000, 0x80010002, 0x1234])
        assert ui._native.inspect(pack("<56I", *words)) == ".hmd"
        words[28] = 29
        cycle = Path(tmp) / "cycle.hmd"
        cycle.write_bytes(pack("<56I", *words))
        before = state()
        try:
            bpy.ops.import_scene.psx_obj(filepath=str(cycle))
        except RuntimeError as exc:
            assert "coordinate cycle" in str(exc)
        else:
            raise AssertionError("cyclic HMD accepted")
        assert state() == before
        scene.frame_end = 2
        scene.frame_set(1, subframe=0.25)
        before = state(), scene.camera, scene.frame_subframe
        scene.psx_camera_preview = True
        raw = preview.camera_frame(bpy.context)
        assert raw.shape == (240, 320) and raw.min() != raw.max()
        path = Path(tmp) / "still.rgb555"
        assert bpy.ops.export_scene.psx_frames(filepath=str(path)) == {"FINISHED"}
        assert path.read_bytes() == raw.astype("<u2").tobytes()
        assert bpy.ops.export_scene.psx_frames(filepath=str(path), animation=True) == {
            "FINISHED"
        }
        assert (Path(tmp) / "still.000001.rgb555").read_bytes() == path.read_bytes()
        import json

        ntsc = json.loads(path.with_suffix(".rgb555.json").read_text())
        assert ntsc["field_rate"] == "60000/1001" and ntsc["field"] == -1
        scene.psx_region = "PAL"
        scene.psx_interlace = True
        assert bpy.ops.export_scene.psx_frames(
            filepath=str(Path(tmp) / "pal.rgb555"), animation=True, fields=True
        ) == {"FINISHED"}
        pal = json.loads((Path(tmp) / "pal.000001.rgb555.json").read_text())
        assert (
            pal["field_rate"] == "50" and pal["field"] == 1 and pal["seconds"] == "1/50"
        )
        assert pal["sha256"] == ntsc["sha256"]
        scene.psx_camera_preview = False
        assert (state(), scene.camera, scene.frame_subframe) == before
        scene.frame_set(1)
    obj.scale.x = 8.5
    obj.location.x = 0.004
    scene.frame_set(1, subframe=0.375)
    before = state()
    data, summary, errors = ui.bake_motion(bpy.context, 100)
    assert (
        data is None
        and any("Overflow" in error for error in errors)
        and "translation.X" in summary
        and "-> 0 " in summary
    )
    assert state() == before and scene.frame_subframe == 0.375
    obj.scale.x = 1
    obj.location.x = 0
    scene.frame_set(1)
    motion = str(Path(tmp) / "cube.tod")
    scene.render.fps = 30
    scene.frame_end = 3
    for prop, value in [
        ("location", (1, 2, 3)),
        ("rotation_euler", (0.4, 0.3, 0.2)),
        ("scale", (2, 0.5, 1)),
    ]:
        obj.keyframe_insert(data_path=prop, frame=1)
        setattr(obj, prop, value)
        obj.keyframe_insert(data_path=prop, frame=3)
    scene.frame_set(3)
    expected = obj.matrix_world.copy()
    assert bpy.ops.export_scene.psx_tod(filepath=motion) == {"FINISHED"}
    action = obj.animation_data.action
    replay = Path(tmp) / "repeat.tod"
    assert bpy.ops.export_scene.psx_tod(filepath=str(replay)) == {"FINISHED"}
    assert Path(motion).read_bytes() == replay.read_bytes()
    assert action == obj.animation_data.action and obj.select_get()
    assert scene.frame_current == 3
    assert bpy.ops.export_scene.psx_obj(filepath=mesh) == {"FINISHED"}
    assert bpy.ops.import_scene.psx_obj(filepath=mesh) == {"FINISHED"}
    target = bpy.context.object
    assert len(target.data.polygons) == 12 and target != obj
    assert bpy.ops.import_scene.psx_obj(filepath=motion) == {"FINISHED"}
    assert scene.frame_end == 3 and scene.render.fps == 30
    scene.frame_set(1, subframe=0.5)
    assert target.location.length < 0.001
    scene.frame_set(3)
    assert all((a - b).length < 0.001 for a, b in zip(expected, target.matrix_world))
    anim = target.animation_data
    first = anim.action
    second = first.copy()
    second.name = "Edited clip"
    curve = next(
        c
        for c in second.layers[0].strips[0].channelbag(second.slots[0]).fcurves
        if c.data_path == "location" and c.array_index == 0
    )
    curve.keyframe_points[1].co.y = 4.125
    curve.update()
    ids = [(a["psx_source_id"], a["psx_track_id"]) for a in (first, second)]
    anim.action = None
    track = anim.nla_tracks.new()
    track.strips.new("First", 1, first)
    strip = track.strips.new("Second", 4, second)
    strip.scale = 2
    scene.frame_end = 8
    scene.frame_set(6)
    assert abs(target.location.x - 4.125) < 0.0001, target.location.x
    data, _, errors = ui.bake_motion(bpy.context, 100)
    assert not errors
    ticks, _, keys, _ = ui.formats.tod(data)
    assert ticks == 2 and keys[5][2]["location"][0] == 412
    assert ids == [(a["psx_source_id"], a["psx_track_id"]) for a in (first, second)]
    assert scene.frame_current == 6 and scene.render.fps == 30
    rows = [(1, [(0, 0), (0, 10), (10, 0)], (1, 0, 0))]
    image = preview.raster(rows, (0, 0, 0))
    assert (
        image.shape == (240, 320, 4) and image[1, 1, 0] == 1 and image[11, 11, 0] == 0
    )
psx_obj.unregister()
print("PSX Blender smoke passed")
