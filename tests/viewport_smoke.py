"""Run in an isolated foreground Blender with factory settings and no user files."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import preview, ui

assert bpy.app.factory_startup and not bpy.app.background and not bpy.data.filepath
root = Path(__file__).resolve().parents[1]

ui._native = ui.Native(root / "native/target/release/libpsx_bridge.so")
psx_obj.register()
ctx = bpy.context


def views():
    return [area for area in ctx.screen.areas if area.type == "VIEW_3D"]


def operate(area, operator, **kwargs):
    with ctx.temp_override(
        area=area, region=next(r for r in area.regions if r.type == "WINDOW")
    ):
        assert operator(**kwargs) == {"FINISHED"}


def redraw():
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
    assert all(
        "batch" in item and "key" in item and "error" not in item
        for item in preview.areas.values()
    )


def smoke():
    extra = next(a for a in ctx.screen.areas if a.type == "PROPERTIES")
    extra.type = "VIEW_3D"
    first, second = views()
    before = [v.spaces.active.shading.type for v in views()]
    toggle = bpy.ops.view3d.psx_preview
    operate(first, toggle)
    operate(first, bpy.ops.view3d.psx_scale, factor=0.5)
    assert second.as_pointer() not in preview.areas
    operate(second, toggle)
    redraw()
    assert [preview.areas[a.as_pointer()]["scale"] for a in views()] == [0.5, 1.0]
    assert [v.spaces.active.shading.type for v in views()] == before
    assert len(preview.areas) == 2
    from types import SimpleNamespace
    import numpy as np

    image = bpy.data.images.new("Affine card", width=4, height=1, float_buffer=True)
    image.pixels[:] = [1, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 1, 1, 1, 1]
    image.update()
    card = (
        1,
        ((0, 0), (320, 0), (0, 240)),
        (1, 1, 1),
        image.name,
        ((0, 0), (1, 0), (0, 1)),
    )
    overlap = (1, card[1], (1, 0, 1), None, ())

    def sample(rows):
        surface = preview.interactive(SimpleNamespace(rows=rows, sky=(0, 0, 0)), {})
        return np.array(surface.read().to_list()).reshape(240, 320, 4)[10, 120, :3]

    assert np.allclose(sample([overlap, card]), (0, 1, 0))
    assert np.allclose(sample([card, overlap]), (1, 0, 1))
    from mathutils import Vector

    cam = ctx.scene.camera
    projection = cam.calc_matrix_camera(ctx.evaluated_depsgraph_get(), x=320, y=240)
    mesh = bpy.data.meshes.new("Tilted")
    points = [
        cam.matrix_world
        @ Vector((x * d / projection[0][0], y * d / projection[1][1], -d))
        for x, y, d in ((-1, -1, 2), (1, -1, 8), (-1, 1, 2))
    ]
    mesh.from_pydata(points, [], [(0, 1, 2)])
    layer = mesh.uv_layers.new()
    for corner, value in zip(layer.data, card[4], strict=True):
        corner.uv = value
    mat = bpy.data.materials.new("Tilted")
    mat.use_nodes = True
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = image
    mesh.materials.append(mat)
    obj = bpy.data.objects.new("Tilted", mesh)
    ctx.collection.objects.link(obj)
    ctx.view_layer.update()
    (tilted,) = [
        r for r in preview.snapshot(ctx, True, textured=True).rows if r[3] == image.name
    ]
    assert tilted[1] == card[1]
    direct = ui._native.frame([card], (0, 0, 0), preview.camera_page)
    assert direct[230, 120] == 31 << 5
    red, green, blue = sample([tilted])
    assert green > 0 and red == blue == 0
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.meshes.remove(mesh)
    bpy.data.materials.remove(mat)
    bpy.data.images.remove(image)
    ctx.scene.psx_camera_preview = True
    redraw()
    assert all(item["key"][0] for item in preview.areas.values())
    import numpy as np

    with ctx.temp_override(
        area=first, region=next(r for r in first.regions if r.type == "WINDOW")
    ):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "camera.rgb555"
            assert bpy.ops.export_scene.psx_frames(filepath=str(path)) == {"FINISHED"}
            expected = np.fromfile(path, dtype="<u2").reshape(240, 320)
            texture = preview.areas[first.as_pointer()]["texture"]
            data = np.array(texture.read().to_list()).reshape(240, 320, 4)
            channels = np.rint(data[::-1, :, :3] * 31).astype(np.uint16)
            assert np.array_equal(
                expected,
                channels[:, :, 0]
                | (channels[:, :, 1] << 5)
                | (channels[:, :, 2] << 10),
            )

    tick = ctx.scene.frame_current_final
    ctx.scene.psx_crt = True
    ctx.scene.psx_interlace = True
    ctx.scene.psx_region = "PAL"
    operate(first, bpy.ops.view3d.psx_scale, factor=0.75)
    redraw()
    assert (
        np.array_equal(expected, preview.camera_frame(ctx))
        and tick == ctx.scene.frame_current_final
    )
    operate(first, toggle)
    assert (
        first.as_pointer() not in preview.areas and second.as_pointer() in preview.areas
    )
    from psx_obj import formats, document, vram

    with TemporaryDirectory() as folder:
        root = Path(folder)
        path = root / "pair.tmd"
        model = formats.Model(
            [(0, 0, 0), (100, 0, 0), (0, 100, 0), (100, 100, 0)],
            [(0, 1, 2), (1, 3, 2)],
            [(255, 0, 0), (0, 255, 0)],
        )
        original = formats.encode_tmd(model, [(0, 0, 4096)] * 2)
        path.write_bytes(original)
        assert bpy.ops.import_scene.psx_obj(filepath=str(path)) == {"FINISHED"}
        transfer = ctx.scene.psx_uploads.add()
        transfer.palette = (320, 0, 16, 1)
        transfer.image = (640, 0, 4, 1)
        bpy.ops.ed.undo_push(message="linked")
        ctx.object.data.vertices[1].co.x = 2
        ctx.scene.psx_uploads[0].palette[0] = 16
        assert "Framebuffer" in next(vram.conflicts(ctx.scene))
        bpy.ops.ed.undo_push(message="edited")
        document.export(ctx, root / "edited")
        assert formats.tmd((root / "edited" / path.name).read_bytes())[0].vertices[
            1
        ] == (200, 0, 0)
        bpy.ops.ed.undo()
        assert not list(vram.conflicts(ctx.scene))
        document.export(ctx, root / "original")
        assert (root / "original" / path.name).read_bytes() == original
        bpy.ops.ed.redo()
        assert ctx.object.data.vertices[1].co.x == 2
        bpy.ops.ed.undo()
    bpy.ops.ed.undo_push(message="before")
    ctx.object.location.x = 1
    bpy.ops.ed.undo_push(message="after")
    bpy.ops.ed.undo()
    assert all("key" not in item for item in preview.areas.values())
    redraw()
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "views.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        assert not preview.areas
        with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
            operate(views()[0], toggle)
        psx_obj.unregister()
        assert not preview.areas
    print("PSX viewport smoke passed", flush=True)


smoke()


def finish():
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(finish, first_interval=0.3)
