"""Check the packaged Blender add-on against local WORLD00/AREA001.EMI."""

from importlib import import_module
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

import bpy
import numpy as np

assert bpy.app.factory_startup and not bpy.app.background and not bpy.data.filepath
archive, source = sys.argv[sys.argv.index("--") + 1 :]
scratch = TemporaryDirectory()
with ZipFile(archive) as package:
    assert all(Path(name).name == name for name in package.namelist())
    package.extractall(Path(scratch.name) / "psx_obj")
sys.path.insert(0, scratch.name)
psx_obj = import_module("psx_obj")
assert Path(psx_obj.__file__).parent == Path(scratch.name) / "psx_obj"
objects = import_module("psx_obj.objects")
preview = import_module("psx_obj.preview")

psx_obj.register()
context = bpy.context
view = next(a for a in context.screen.areas if a.type == "VIEW_3D")
region = next(r for r in view.regions if r.type == "WINDOW")
item = objects.original(source)
files, records = objects.load(item)
entries = json.loads(files["objects.json"])["sources"][0]["entries"]
data = item[2]


def expected(bank, u, v):
    byte = 2048 * ((v // 32) * 16 + 12 + u // 128) + 64 * (v % 32) + (u % 128) // 2
    index = (data[entries[7]["offset"] + byte] >> (4 * (u % 2))) & 15
    address = entries[8]["offset"] + bank * 32 + index * 2
    word = int.from_bytes(data[address : address + 2], "little")
    return [(word >> shift) & 31 for shift in (0, 5, 10)] if word else [31, 0, 31]


def check():
    with context.temp_override(
        area=view, region=region, region_data=view.spaces.active.region_3d
    ):
        for obj in context.scene.objects:
            obj.hide_set(True)
        context.preferences.view.smooth_view = 0
        assert bpy.ops.import_scene.psx_area(
            filepath=str(Path(source).absolute()), selector=0, entry=13
        ) == {"FINISHED"}
        assert view.spaces.active.shading.color_type == "TEXTURE"
        obj = context.object
        context.view_layer.update()
        assert (view.spaces.active.region_3d.view_location - obj.location).length < 4
        assert bpy.ops.view3d.psx_preview() == {"FINISHED"}
        frames = []
        draw = preview.interactive

        def record(frame, cache):
            frames.append(frame)
            return draw(frame, cache)

        preview.interactive = record
        try:
            bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=3)
        finally:
            preview.interactive = draw
        cache = preview.areas[view.as_pointer()]
        assert "texture" in cache and "error" not in cache
        rows = frames[-1].rows
        assert len(rows) == 60 and all(row[3] for row in rows)
        materials = {
            next(n.image.name for n in m.node_tree.nodes if n.type == "TEX_IMAGE"): m[
                "bof3_palette"
            ]
            for m in obj.data.materials
        }
        seen = set()
        count = 0
        for bank in materials.values():
            row = max(
                (r for r in rows if materials[r[3]] == bank),
                key=lambda r: abs(np.linalg.det(np.column_stack((r[4], np.ones(3))))),
            )
            test = (1, ((0, 0), (320, 0), (0, 240)), (1, 1, 1), row[3], row[4])
            texture = preview.interactive(
                SimpleNamespace(rows=[test], sky=(1, 0, 1)), {}
            )
            frame = np.array(texture.read().to_list()).reshape(240, 320, 4)
            for y in range(7, 220, 11):
                for x in range(9, 300, 13):
                    a, b = (x + 0.5) / 320, (y + 0.5) / 240
                    if a + b >= 0.97:
                        continue
                    u, v = np.dot((1 - a - b, a, b), row[4]) * 256
                    if min(abs(u - round(u)), abs(v - round(v))) < 0.002:
                        continue
                    rgb = expected(bank, int(u), 255 - int(v))
                    assert np.array_equal(np.rint(frame[y, x, :3] * 31), rgb), (
                        x,
                        y,
                        bank,
                        rgb,
                        frame[y, x],
                    )
                    count += 1
                    seen.add(tuple(rgb))
        assert count > 300 and len(seen) > 5
        print("AREA GPU samples", count, "colors", len(seen), flush=True)
        from mathutils import Vector

        camera = context.scene.camera
        center = obj.matrix_world @ (
            sum((Vector(corner) for corner in obj.bound_box), Vector()) / 8
        )
        camera.location = center + Vector((6, -7, 4))
        camera.rotation_euler = (
            (center - camera.location).to_track_quat("-Z", "Y").to_euler()
        )
        context.scene.psx_camera_preview = True
        context.view_layer.update()
        result = Path(scratch.name) / "textured.rgb555"
        assert bpy.ops.export_scene.psx_frames(filepath=str(result)) == {"FINISHED"}
        words = np.fromfile(result, dtype="<u2").reshape(240, 320)
        assert np.unique(words).size > 20
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
        assert cache["key"][0] and "error" not in cache
        assert np.array_equal(words, cache["words"])
        surface = np.array(cache["texture"].read().to_list()).reshape(240, 320, 4)
        channels = np.rint(surface[::-1, :, :3] * 31).astype(np.uint16)
        assert np.array_equal(
            words & 32767,
            channels[:, :, 0] | (channels[:, :, 1] << 5) | (channels[:, :, 2] << 10),
        )
        print(
            "AREA camera and export agree", np.unique(words).size, "words", flush=True
        )
        preview.stop()
    psx_obj.unregister()
    scratch.cleanup()
    bpy.app.timers.register(finish, first_interval=0.3)


def finish():
    bpy.ops.wm.quit_blender()


check()
