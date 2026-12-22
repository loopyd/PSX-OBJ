"""TIM uploads in file order. Coordinates and widths use 16-bit VRAM words."""

from hashlib import sha256
from pathlib import Path
from struct import pack_into, unpack_from

import bpy
from bpy.props import (
    BoolProperty,
    IntProperty,
    IntVectorProperty,
    StringProperty,
    PointerProperty,
)
from bpy_extras.io_utils import ImportHelper, ExportHelper

from . import document


class PSX_PG_upload(bpy.types.PropertyGroup):
    path: StringProperty()
    digest: StringProperty()
    depth: IntProperty()
    image: IntVectorProperty(size=4)
    palette: IntVectorProperty(size=4)
    share: BoolProperty(name="Share identical transfers")
    bank: IntProperty(name="Preview palette", min=0)
    index: IntProperty(name="Color index", min=0)
    word: IntProperty(name="RGB555 + high bit", min=0, max=65535)
    edit: BoolProperty(name="Replace this word")
    window: IntVectorProperty(name="Mask XY / offset XY", size=4, min=0, max=31)
    replacement: PointerProperty(type=bpy.types.Image, name="Replacement")
    quantize: BoolProperty(name="Quantize to existing format")
    preview: PointerProperty(type=bpy.types.Image)


def conflicts(scene):
    occupied = []
    if scene.psx_reserve:
        occupied.append(("Framebuffer", (0, 0, 320, 240), None))
    for n, item in enumerate(scene.psx_uploads):
        for name, rect in (("palette", item.palette), ("image", item.image)):
            x, y, w, h = rect
            if not w and name == "palette":
                continue
            label = f"{n} {Path(item.path).name} {name}"
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1024 or y + h > 512:
                yield f"{label} outside VRAM"
            if name == "palette" and x % 16:
                yield f"{label} needs 16-word alignment"
            key = (
                (
                    item.digest,
                    name,
                    item.edit,
                    item.index if item.edit else 0,
                    item.word if item.edit else 0,
                    item.bank if item.edit else 0,
                )
                if item.share and not item.replacement
                else None
            )
            for other, prior, alias in occupied:
                a, b, c, d = prior
                left, top, right, bottom = (
                    max(a, x),
                    max(b, y),
                    min(a + c, x + w),
                    min(b + d, y + h),
                )
                if (
                    left < right
                    and top < bottom
                    and not (key and alias == key and prior == tuple(rect))
                ):
                    yield f"{label} overlaps {other} at [{left},{right}) × [{top},{bottom})"
            occupied.append((label, tuple(rect), key))


def source(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32 << 20:
        raise ValueError("Select a local TIM up to 32 MiB")
    return path.read_bytes()


def prepare(item, native):
    import numpy as np

    raw = source(Path(item.path))
    if sha256(raw).hexdigest() != item.digest:
        raise ValueError("TIM source changed")
    info = native.tim(raw)
    if (item.depth, *item.image[2:], *item.palette[2:]) != (
        info[0],
        *info[3:5],
        *info[7:],
    ):
        raise ValueError("TIM layout changed")
    if any(v < 0 or v > 65535 for v in (*item.image, *item.palette)):
        raise ValueError("Invalid TIM coordinates")
    data = bytearray(raw)
    has_palette = bool(item.palette[2])
    start = 8 + unpack_from("<I", raw, 8)[0] if has_palette else 8
    if has_palette:
        pack_into("<HH", data, 12, *item.palette[:2])
    pack_into("<HH", data, start + 4, *item.image[:2])
    w, h = item.image[2:]
    words = np.frombuffer(data, "<u2", w * h, start + 12)
    if item.depth < 16:
        size = 1 << item.depth
        count = item.palette[2] * item.palette[3]
        if (item.bank + 1) * size > count:
            raise ValueError("Missing or incomplete palette")
        colors = np.frombuffer(data, "<u2", size, 20 + 2 * item.bank * size)
    else:
        colors = words
    if not 0 <= item.index < len(colors):
        raise ValueError("Word index outside transfer")
    if item.edit:
        colors[item.index] = item.word
    if item.replacement:
        if not item.quantize:
            raise ValueError("Enable quantization to replace true-color pixels")
        replace_pixels(item, words, colors)
    native.tim(bytes(data))
    return bytes(data), words, colors


def derive(item, native):
    import numpy as np

    _, words, colors = prepare(item, native)
    width, height = item.image[2:]
    if item.depth < 16:
        shift = np.arange(0, 16, item.depth, dtype=np.uint16)
        words = colors[((words[:, None] >> shift) & (len(colors) - 1)).ravel()]
    pixels = words.reshape(height, -1)
    mx, my, ox, oy = item.window

    def axis(n, mask, offset):
        return ((np.arange(n) & ~(mask << 3)) | ((mask & offset) << 3)) % n

    pixels = pixels[np.ix_(axis(height, my, oy), axis(pixels.shape[1], mx, ox))][::-1]
    rgba = np.empty((*pixels.shape, 4), dtype=np.float32)
    for i in range(3):
        rgba[:, :, i] = ((pixels >> (5 * i)) & 31) / 31
    rgba[:, :, 3] = pixels != 0
    image = item.preview
    if (
        not image
        or not image.get("psx_derived")
        or tuple(image.size) != pixels.shape[::-1]
    ):
        image = bpy.data.images.new(
            "PSX " + Path(item.path).stem,
            *pixels.shape[::-1],
            alpha=True,
            float_buffer=True,
        )
        image["psx_derived"] = True
        item.preview = image
    image.pixels.foreach_set(rgba.ravel())
    image.update()
    return int(colors[item.index])


class PSX_OT_tim(bpy.types.Operator, ImportHelper):
    bl_idname = "psx.tim"
    bl_label = "Load TIM transfer"
    bl_options = {"UNDO"}
    filter_glob: StringProperty(default="*.tim", options={"HIDDEN"})

    def execute(self, context):
        from .ui import _native

        scene = context.scene
        try:
            path = Path(self.filepath).absolute()
            data = source(path)
            info = _native.tim(data)
            item = scene.psx_uploads.add()
            try:
                item.path = str(path)
                item.digest = sha256(data).hexdigest()
                item.depth = info[0]
                item.image = info[1:5]
                item.palette = info[5:]
                item.word = derive(item, _native)
            except BaseException:
                scene.psx_uploads.remove(len(scene.psx_uploads) - 1)
                raise
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_transfer(bpy.types.Operator):
    bl_idname = "psx.transfer"
    bl_label = "Update TIM preview"
    bl_options = {"UNDO"}
    slot: IntProperty(min=0)
    remove: BoolProperty(default=False)

    def execute(self, context):
        from .ui import _native

        items = context.scene.psx_uploads
        if self.slot >= len(items):
            return {"CANCELLED"}
        if self.remove:
            items.remove(self.slot)
        else:
            try:
                item = items[self.slot]
                item.word = derive(item, _native)
            except (ValueError, OSError, RuntimeError) as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_save_tim(bpy.types.Operator, ExportHelper):
    bl_idname = "psx.save_tim"
    bl_label = "Export TIM directory"
    filename_ext = ""
    check_extension = False

    def execute(self, context):
        from .ui import _native

        try:
            problem = next(conflicts(context.scene), None)
            if problem:
                raise ValueError(problem)
            files = {}
            for i, item in enumerate(context.scene.psx_uploads):
                files[f"{i:03d}_{Path(item.path).name}"] = prepare(item, _native)[0]
            if not files:
                raise ValueError("Load a TIM first")

            def check(path):
                for name in files:
                    _native.tim((path / name).read_bytes())

            document.stage(files, self.filepath, check)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def panel(layout, scene):
    layout.operator("psx.tim")
    if not scene.psx_uploads:
        return
    layout.prop(scene, "psx_reserve")
    for i, item in enumerate(scene.psx_uploads):
        box = layout.box()
        box.label(text=f"{i} {Path(item.path).name} · {item.depth} bpp")
        for key in ("image", "palette"):
            x, y, w, h = getattr(item, key)
            if w:
                row = box.row()
                row.label(text=f"{key} {w}×{h}")
                row.prop(item, key, index=0, text="X")
                row.prop(item, key, index=1, text="Y")
        if item.depth < 16:
            box.prop(item, "bank")
        box.prop(
            item, "index", text="Palette index" if item.depth < 16 else "Pixel index"
        )
        box.prop(item, "edit")
        row = box.row()
        row.enabled = item.edit
        row.prop(item, "word")
        box.prop(item, "replacement")
        if item.replacement:
            box.prop(item, "quantize")
        box.prop(item, "window")
        box.prop(item, "share")
        box.operator("psx.transfer").slot = i
        remove = box.operator("psx.transfer", text="Remove transfer")
        remove.slot = i
        remove.remove = True
    problem = next(conflicts(scene), None)
    if problem:
        layout.label(text=problem, icon="ERROR")
    row = layout.row()
    row.enabled = not problem
    row.operator("psx.save_tim")


def replace_pixels(item, words, colors):
    import numpy as np

    image = item.replacement
    width, height = item.image[2:]
    width *= 16 // item.depth
    if (
        image == item.preview
        or tuple(image.size) != (width, height)
        or image.channels != 4
    ):
        raise ValueError(f"Use a separate {width} × {height} RGBA image")
    rgba = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(rgba)
    if not np.isfinite(rgba).all():
        raise ValueError("Non-finite replacement pixels")
    pixels = rgba.reshape(height, width, 4)[::-1].reshape(-1, 4)
    rgb = np.rint(np.clip(pixels[:, :3], 0, 1) * 31).astype(np.int32)
    transparent = pixels[:, 3] < 0.5
    shift = np.array([0, 5, 10])
    if item.depth == 16:
        packed = np.sum(rgb << shift, axis=1)
        words[:] = np.where(
            transparent, 0, packed | np.where(packed == 0, 32768, words & 32768)
        )
        return
    if transparent.any() and not (colors == 0).any():
        raise ValueError("Palette lacks transparent black")
    if (~transparent).any() and not colors.any():
        raise ValueError("Palette lacks an opaque color")
    palette = (colors[:, None] >> shift) & 31
    bits = np.arange(0, 16, item.depth, dtype=np.uint16)
    indices = ((words[:, None] >> bits) & (len(colors) - 1)).ravel()
    for start in range(0, len(indices), 2048):
        span = slice(start, start + 2048)
        target = indices[span]
        distance = np.sum((rgb[span, None, :] - palette[None, :, :]) ** 2, axis=2)
        distance[transparent[span, None] != (colors == 0)[None, :]] = 10000
        best = np.argmin(distance, axis=1)
        rows = np.arange(len(target))
        change = distance[rows, best] < distance[rows, target]
        target[change] = best[change]
    words[:] = np.bitwise_or.reduce(indices.reshape(len(words), -1) << bits, axis=1)
