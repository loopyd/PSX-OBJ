"""Check word geometry, collisions and indexed TIM edits in a clean scene."""

from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import ui, vram

assert bpy.app.background and bpy.app.factory_startup
psx_obj.register()
ui._native = ui.Native(
    Path(__file__).resolve().parents[1] / "native/target/release/libpsx_bridge.so"
)
scene = bpy.context.scene


def block(x, y, values):
    return pack("<I4H", 12 + 2 * len(values), x, y, len(values), 1) + pack(
        f"<{len(values)}H", *values
    )


with TemporaryDirectory() as folder:
    root = Path(folder)
    for mode, width in ((8, 4), (9, 8), (2, 16)):
        size = 16 if mode == 8 else 256
        palette = block(320, mode, [31, 32799] + [0] * (size - 2)) if mode != 2 else b""
        data = (
            pack("<II", 16, mode)
            + palette
            + block(640, mode, [0x10 if mode == 8 else 0x100] * width)
        )
        path = root / f"{mode}.tim"
        path.write_bytes(data)
        assert bpy.ops.psx.tim(filepath=str(path)) == {"FINISHED"}
        item = scene.psx_uploads[-1]
        assert item.image[2] == width and tuple(item.preview.size) == (16, 1)
        assert vram.prepare(item, ui._native)[0] == data
    first = scene.psx_uploads[0]
    assert not list(vram.conflicts(scene))
    first.palette[0] = 0
    assert "Framebuffer at [0,16) × [8,9)" in next(vram.conflicts(scene))
    first.palette[0] = 320
    assert not list(vram.conflicts(scene))
    assert bpy.ops.psx.tim(filepath=str(root / "8.tim")) == {"FINISHED"}
    assert list(vram.conflicts(scene))
    scene.psx_uploads[0].share = scene.psx_uploads[-1].share = True
    assert not list(vram.conflicts(scene))
    scene.psx_uploads.remove(3)
    first = scene.psx_uploads[0]
    first.index = 1
    assert bpy.ops.psx.transfer(slot=0) == {"FINISHED"}
    assert first.word == 32799
    first.word = 992
    first.edit = True
    assert bpy.ops.psx.transfer(slot=0) == {"FINISHED"}
    assert tuple(first.preview.pixels[:8]) == (1, 0, 0, 1, 0, 1, 0, 1)
    assert bpy.ops.psx.save_tim(filepath=str(root / "export")) == {"FINISHED"}
    original = (root / "8.tim").read_bytes()
    assert (root / "export/000_8.tim").read_bytes() == original[:22] + pack(
        "<H", 992
    ) + original[24:]
    assert (root / "export/002_2.tim").read_bytes() == (root / "2.tim").read_bytes()
    first.edit = False
    replacement = bpy.data.images.new(
        "True color", width=16, height=1, float_buffer=True
    )
    replacement.pixels[:] = [1, 0, 0, 1] * 16
    first.replacement = replacement
    try:
        vram.prepare(first, ui._native)
        raise AssertionError("implicit quantization accepted")
    except ValueError as exc:
        assert "quantization" in str(exc)
    first.quantize = True
    assert vram.prepare(first, ui._native)[0] == original
    replacement.pixels[:] = [0, 0, 0, 0] + [1, 0, 0, 1] * 15
    result = vram.prepare(first, ui._native)[0]
    assert result[:-8] == original[:-8] and result[-8] == 0x12
    print("TIM transfer and collision checks passed")
psx_obj.unregister()
