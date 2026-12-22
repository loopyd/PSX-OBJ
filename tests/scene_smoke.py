"""Exercise TOD object, light and camera namespaces and timeline crossings."""

from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import ui, preview

assert bpy.app.background and bpy.app.factory_startup
psx_obj.register()
ui._native = ui.Native(
    Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
)
scene = bpy.context.scene
scene.render.fps = 30
cube = bpy.context.object
camera = scene.camera
light = bpy.data.objects["Light"]
for obj in (camera, cube, light):
    obj["psx_id"] = 0
    obj.select_set(True)


def frame(t):
    data = pack("<HBB3i", 0, 129, 4, 100 * t, 0, 0)
    data += pack("<HBBII", 0, 0, 3, 0x7FFFFFFF, 0x80000000 if t else 0)
    data += pack("<HBB6i", 0, 0x47, 7, 100 * t, 0, -500, 0, 0, 0)
    data += pack("<HBB3i4B", 0, 0x66, 5, 100 * t, 0, 4096, 255, 0, 40 * t, 0)
    return pack("<HHI", 2 + len(data) // 4, 4, t) + data


with TemporaryDirectory() as tmp:
    path = Path(tmp) / "scene.tod"
    path.write_bytes(pack("<BBHI", 80, 0, 2, 2) + frame(0) + frame(4))
    assert bpy.ops.import_scene.psx_obj(filepath=str(path)) == {"FINISHED"}
    assert scene.frame_end == 5 and scene.psx_tod_light == light
    scene.timeline_markers.new("PSX:flash", frame=4)
    preview.begin_playback(scene)
    for f in [2, 3, 4, 5, 1, 2, 3, 4, 5]:
        scene.frame_set(f)
        assert cube.hide_render == (f == 5)
        assert camera.location.x == (4 if f == 5 else 0)
        assert abs(light.color[2] - (160 / 255 if f == 5 else 0)) < 1e-5
    assert preview.playbacks[scene.as_pointer()]["counts"] == {"flash": 2}
    preview.end_playback(scene)
    scene.frame_set(2)
    assert not cube.hide_render and light.color[2] == 0 and camera.location.x == 0
    scene.frame_set(5)
    assert not preview.playbacks
    print("TOD scene tracks, event loops and seeking passed")
