from math import degrees, radians, ceil
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    CollectionProperty,
    IntProperty,
    FloatProperty,
    FloatVectorProperty,
    StringProperty,
    PointerProperty,
)
from bpy_extras.io_utils import ImportHelper, ExportHelper
from mathutils import Euler, Matrix, Vector
from . import document, formats, hierarchy, preview, vram
from .native import Native, object_adapter

_library = Path(__file__).with_name("libpsx_bridge.so")
_native = Native(_library) if _library.is_file() else None


def xyz(v, unit=1):
    x, y, z = v
    return x / unit, z / unit, -y / unit


def color(obj, index):
    mat = (
        obj.material_slots[index].material if index < len(obj.material_slots) else None
    )
    return tuple(mat.diffuse_color[:3]) if mat else (0.65, 0.65, 0.65)


def create_models(context, path, models, unit, manifest=None):
    if any(len(set(model.colors)) > 4096 for model in models):
        raise ValueError("More than 4096 materials per model")
    if not models:
        raise ValueError("Empty model set")
    active = context.view_layer.objects.active
    selected = tuple(context.selected_objects)
    collection = bpy.data.collections.new("COL_" + path.stem)
    materials = {}
    objects = []
    meshes = []
    try:
        for i, model in enumerate(models):
            mesh = bpy.data.meshes.new(f"{path.stem}_{i}")
            meshes.append(mesh)
            mesh.from_pydata(
                [xyz(v, model.units(unit)) for v in model.vertices], [], model.faces
            )
            mesh.update()
            obj = bpy.data.objects.new("SM_" + mesh.name, mesh)
            objects.append(obj)
            collection.objects.link(obj)
            obj["psx_id"] = i
            if manifest:
                obj["psx_document"] = manifest
                document.attributes(mesh, model)
            slots = {}
            for poly, rgb in zip(mesh.polygons, model.colors, strict=True):
                if rgb not in materials:
                    mat = bpy.data.materials.new("MAT_PSX_" + bytes(rgb).hex())
                    materials[rgb] = mat
                    mat.diffuse_color = (*(x / 255 for x in rgb), 1)
                if rgb not in slots:
                    slots[rgb] = len(slots)
                    mesh.materials.append(materials[rgb])
                poly.material_index = slots[rgb]
        context.collection.children.link(collection)
        for obj in selected:
            obj.select_set(False)
        for obj in collection.objects:
            obj.select_set(True)
        if collection.objects:
            context.view_layer.objects.active = collection.objects[0]
    except BaseException:
        for obj in objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(collection, do_unlink=True)
        for mesh in meshes:
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        for mat in materials.values():
            if mat.users == 0:
                bpy.data.materials.remove(mat)
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
        raise


def animate(context, clip, unit, source_id):
    ticks, last, keys, skipped = clip
    scene = context.scene
    targets = context.selected_objects
    ids = {key[1] for key in keys}
    mapping = {
        (obj.type, obj.get("psx_id", 0))
        if obj.type in ("CAMERA", "LIGHT")
        else obj.get("psx_id"): obj
        for obj in targets
    }
    if (
        len(targets) == len(ids) == 1
        and isinstance(next(iter(ids)), int)
        and targets[0].type not in ("LIGHT", "CAMERA")
    ):
        mapping = {next(iter(ids)): targets[0]}
    if not ids <= mapping.keys() or len(mapping) != len(targets):
        raise ValueError("Select one object or matching unique psx_id targets")
    lights = [mapping[i] for i in ids if isinstance(i, tuple) and i[0] == "LIGHT"]
    cameras = [mapping[i] for i in ids if isinstance(i, tuple) and i[0] == "CAMERA"]
    if len(lights) > 1 or len(cameras) > 1:
        raise ValueError("Preview supports one TOD camera and one directional light")
    old_camera, old_light = scene.camera, scene.psx_tod_light
    if any(mapping[i].parent for i in ids):
        raise ValueError("Absolute TOD preview requires unparented objects")
    if any(obj.animation_data or obj.library for obj in targets):
        raise ValueError("Use local targets without existing animation")
    rate = preview.timeline_rate(scene) / 60
    spacing = ticks * rate
    end = ceil((last + 1) * spacing)
    if end > 1048574:
        raise ValueError("Clip exceeds Blender timeline")
    previous = [
        (
            mapping[i],
            mapping[i].rotation_mode,
            mapping[i].matrix_basis.copy(),
            mapping[i].matrix_parent_inverse.copy(),
            (mapping[i].hide_viewport, mapping[i].hide_render, tuple(mapping[i].color)),
        )
        for i in ids
    ]
    existing = {a.as_pointer() for a in bpy.data.actions}
    timeline = (
        scene.frame_start,
        scene.frame_end,
        scene.frame_current,
        scene.frame_subframe,
    )
    try:
        basis = Matrix.Rotation(-radians(90), 3, "X")
        for frame, ident, values in keys:
            obj = mapping[ident]
            for prop, v in values.items():
                if prop == "hidden":
                    for field in ("hide_viewport", "hide_render"):
                        setattr(obj, field, v)
                        if not obj.keyframe_insert(
                            data_path=field, frame=float(1 + frame * spacing)
                        ):
                            raise ValueError("Visibility key failed")
                    continue
                if prop == "view":
                    obj.location = xyz(v[:3], unit)
                    direction = Vector(xyz(v[3:], unit)) - obj.location
                    if not direction.length:
                        raise ValueError("Coincident TOD camera and reference")
                    if not obj.keyframe_insert(
                        data_path="location", frame=float(1 + frame * spacing)
                    ):
                        raise ValueError("Camera key failed")
                    obj.rotation_mode = "QUATERNION"
                    prop = "rotation_quaternion"
                    value = direction.to_track_quat("-Z", "Y")
                elif prop == "direction":
                    direction = Vector(xyz(v))
                    if not direction.length:
                        raise ValueError("Zero light direction")
                    obj.rotation_mode = "QUATERNION"
                    prop = "rotation_quaternion"
                    value = direction.to_track_quat("-Z", "Y")
                elif prop == "tint":
                    prop = "color"
                    value = (*(c / 255 for c in v), 1)
                elif prop == "parent_id":
                    obj.parent = mapping[v]
                    obj.matrix_parent_inverse = Matrix.Identity(4)
                    continue
                elif prop == "location":
                    value = xyz(v, unit)
                elif prop == "scale":
                    value = (v[0] / 4096, v[2] / 4096, v[1] / 4096)
                else:
                    rot = Euler(tuple(radians(x / 4096) for x in v), "XYZ").to_matrix()
                    obj.rotation_mode = "XYZ"
                    value = (basis @ rot @ basis.transposed()).to_euler(
                        "XYZ", obj.rotation_euler
                    )
                setattr(obj, prop, value)
                if not obj.keyframe_insert(
                    data_path=prop, frame=float(1 + frame * spacing)
                ):
                    raise ValueError("Could not insert TOD key")
        for ident in ids:
            anim = mapping[ident].animation_data
            anim.action["psx_source_id"] = source_id
            anim.action["psx_track_id"] = ident if isinstance(ident, int) else ident[1]
            anim.action["psx_ticks"] = ticks
            for layer in anim.action.layers:
                for strip in layer.strips:
                    for curve in strip.channelbag(anim.action_slot).fcurves:
                        for key in curve.keyframe_points:
                            key.interpolation = "CONSTANT"
        if cameras:
            scene.camera = cameras[0]
        if lights:
            scene.psx_tod_light = lights[0]
        scene.frame_start = 1
        scene.frame_end = end
        scene.frame_set(1)
    except BaseException:
        scene.camera, scene.psx_tod_light = old_camera, old_light
        for obj, mode, matrix, inverse, display in previous:
            obj.hide_viewport, obj.hide_render, obj.color = display
            obj.parent = None
            obj.matrix_parent_inverse = inverse
            anim = obj.animation_data
            action = anim.action if anim else None
            obj.animation_data_clear()
            if action and not action.users and action.as_pointer() not in existing:
                bpy.data.actions.remove(action)
            obj.rotation_mode = mode
            obj.matrix_basis = matrix
        scene.frame_start, scene.frame_end, frame, subframe = timeline
        scene.frame_set(frame, subframe=subframe)
        raise
    return skipped


class PSX_OT_import(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.psx_obj"
    bl_label = "Import PlayStation data"
    bl_options = {"UNDO"}
    filter_glob: StringProperty(
        default="*.tmd;*.pmd;*.rsd;*.tod;*.hmd", options={"HIDDEN"}
    )
    rig: BoolProperty(name="Import experimental HMD rest rig")
    unit: FloatProperty(name="Binary units per Blender unit", default=100, min=0.01)

    def execute(self, context):
        path = Path(self.filepath)
        ext = path.suffix.lower()
        try:
            if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
                raise ValueError("Select a regular file up to 32 MiB")
            if ext == ".rsd":
                files = document.members(path, ext)
                create_models(
                    context,
                    path,
                    _native.rsd(files) if _native else formats.rsd(path),
                    1,
                    document.binding(path, ext, 1, files),
                )
            else:
                data = path.read_bytes()
                ext = _native.inspect(data) if _native else formats.binary_type(data)
                if ext == ".hmd":
                    if self.rig:
                        if not _native:
                            raise ValueError("HMD rigs require the native library")
                        missing = hierarchy.create(
                            context, path, data, self.unit, _native
                        )
                        self.report(
                            {"WARNING"} if missing else {"INFO"},
                            f"HMD rest pose. {missing} unresolved sections",
                        )
                        return {"FINISHED"}
                    header, blocks = formats.hmd(data)
                    self.report(
                        {"INFO"},
                        f"HMD inspection only, {len(blocks) - 2} coordinates, primitive header byte {header}",
                    )
                    return {"FINISHED"}
                if ext == ".tod":
                    skipped = animate(
                        context,
                        _native.tod(data) if _native else formats.tod(data),
                        self.unit,
                        sha256(data).hexdigest(),
                    )
                    if skipped:
                        self.report(
                            {"WARNING"}, f"Ignored TOD packet types {sorted(skipped)}"
                        )
                    return {"FINISHED"}
                parse = (
                    _native.mesh
                    if _native
                    else {".tmd": formats.tmd, ".pmd": formats.pmd}[ext]
                )
                create_models(
                    context,
                    path,
                    parse(data),
                    self.unit,
                    document.binding(path, ext, self.unit, {path.name: data}),
                )
            self.report(
                {"INFO"},
                "Source linked. Use Export source document to preserve packet layout.",
            )
        except (
            ValueError,
            OSError,
            IndexError,
            KeyError,
            OverflowError,
            RuntimeError,
            MemoryError,
        ) as exc:
            self.report({"ERROR"}, f"Cannot load {path.name} ({exc})")
            return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_document(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.psx_document"
    bl_label = "Export source document"
    filename_ext = ""
    check_extension = False

    def execute(self, context):
        try:
            if context.object.get("psx_rig"):
                hierarchy.export(context, self.filepath, _native)
            else:
                document.export(context, self.filepath)
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            RuntimeError,
            OverflowError,
            AttributeError,
            IndexError,
        ) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_export(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.psx_obj"
    bl_label = "Export flat TMD"
    filename_ext = ".tmd"
    bundle: BoolProperty(name="Also compile PMD and RSD in a new folder")
    unit: FloatProperty(
        name="Units per Blender unit", default=100, min=0.01, max=100000
    )

    @classmethod
    def poll(cls, context):
        return (
            context.object
            and context.object.type == "MESH"
            and context.mode == "OBJECT"
        )

    def execute(self, context):
        obj = context.object.evaluated_get(context.evaluated_depsgraph_get())
        mesh = obj.data

        def vector(v, scale):
            return tuple(round(x * scale) for x in (v.x, -v.z, v.y))

        model = formats.Model([vector(v.co, self.unit) for v in mesh.vertices])
        normals = []
        try:
            mesh.calc_loop_triangles()
            for tri in mesh.loop_triangles:
                if len({model.vertices[i] for i in tri.vertices}) != 3:
                    raise ValueError("Triangle collapses at this scale")
                model.faces.append(tuple(tri.vertices))
                model.colors.append(
                    tuple(
                        round(min(1, max(0, x)) * 255)
                        for x in color(obj, tri.material_index)
                    )
                )
                normals.append(vector(tri.normal, 4096))
            raw = formats.encode_tmd(model, normals)
            dest = Path(self.filepath)
            if self.bundle:
                if not _native:
                    raise ValueError(
                        "Compiling companion files requires the native library"
                    )
                files = _native.standalone(raw)

                def check(folder):
                    for suffix in (".tmd", ".pmd", ".rsd"):
                        (reopened,) = document.read(folder / ("model" + suffix), suffix)

                        def triangles(m):
                            return [
                                [tuple(m.vertices[i]) for i in face] for face in m.faces
                            ]

                        if (
                            triangles(model) != triangles(reopened)
                            or model.colors != reopened.colors
                        ):
                            raise ValueError(f"Geometry or colors differ in {suffix}")

                document.stage(files, dest.with_suffix(".models"), check)
            else:
                dest.write_bytes(raw)
        except (OSError, ValueError, OverflowError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def bake_motion(context, unit):
    scene = context.scene
    original = scene.frame_current, scene.frame_subframe
    targets = tuple(context.selected_objects)
    active = context.view_layer.objects.active
    ids = [obj.get("psx_id", i) for i, obj in enumerate(targets)]
    if (
        not targets
        or any(type(i) is not int or not 0 <= i <= 65535 for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("Select targets with unique 16-bit IDs")
    count = scene.frame_end - scene.frame_start + 1
    if not 1 <= count * len(ids) <= 100000 or len(ids) > 4096:
        raise ValueError("Use up to 4096 objects and 100000 total samples")
    interval = 60 * scene.render.fps_base / scene.render.fps
    ticks = round(interval)
    drift = (ticks - interval) * (count - 1)
    errors = []
    if abs(interval - ticks) > 1e-5 or not 1 <= ticks <= 65535:
        errors.append("Use a frame rate dividing 60 Hz")
    lines = [
        f"Ticks per frame {interval:.9g} -> {ticks}, end drift {drift:.9g} ticks",
        "Largest absolute error per object and channel in source units",
    ]
    worst = {}
    frames = []
    basis = Matrix.Rotation(radians(90), 3, "X")
    try:
        for frame in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(frame)
            samples = {}
            for ident, obj in zip(ids, targets, strict=True):
                loc, rot, scale = obj.matrix_world.decompose()
                angles = (basis @ rot.to_matrix() @ basis.transposed()).to_euler("XYZ")
                groups = []
                for name, channels, factor, bits in (
                    ("rotation", tuple(map(degrees, angles)), 4096, 32),
                    ("scale", (scale.x, scale.z, scale.y), 4096, 16),
                    ("translation", (loc.x, -loc.z, loc.y), unit, 32),
                ):
                    encoded = []
                    for axis, value in zip("XYZ", channels, strict=True):
                        raw = round(value * factor)
                        encoded.append(raw)
                        limit = 1 << (bits - 1)
                        key = f"{ident} {name}.{axis}"
                        error = abs(value - raw / factor)
                        row = f"{key} frame {frame} {value:.9g} -> {raw / factor:.9g} (word {raw}, error {error:.9g})"
                        if not -limit <= raw < limit and len(errors) < 32:
                            errors.append(f"Overflow {row}")
                        if key not in worst or worst[key][0] < error:
                            worst[key] = (error, row)
                    groups.append(tuple(encoded))
                samples[ident] = tuple(groups)
            frames.append(samples)
    finally:
        scene.frame_set(original[0], subframe=original[1])
        for obj in context.selected_objects:
            if obj not in targets:
                obj.select_set(False)
        for obj in targets:
            if not obj.select_get():
                obj.select_set(True)
        context.view_layer.objects.active = active
    lines.extend(row for _, row in worst.values())
    lines.extend(errors)
    return (
        None if errors else formats.encode_tod(frames, ticks),
        "\n".join(lines),
        errors,
    )


class PSX_OT_motion_preview(bpy.types.Operator):
    bl_idname = "psx.preview_motion"
    bl_label = "Check TOD bake precision"
    unit: FloatProperty(
        name="Units per Blender unit", default=100, min=0.01, max=100000
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            _, summary, errors = bake_motion(context, self.unit)
            text = bpy.data.texts.new("TOD bake preview")
            text.write(summary)
            self.report(
                {"WARNING" if errors else "INFO"},
                f"See {text.name} in Text Editor. "
                + (errors[0] if errors else "All values fit"),
            )
            return {"FINISHED"}
        except (ValueError, OverflowError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PSX_OT_motion(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.psx_tod"
    bl_label = "Bake selected motion to TOD"
    filename_ext = ".tod"
    unit: FloatProperty(
        name="Units per Blender unit", default=100, min=0.01, max=100000
    )

    def execute(self, context):
        try:
            data, _, errors = bake_motion(context, self.unit)
            if errors:
                raise ValueError(errors[0])
            Path(self.filepath).write_bytes(data)
        except (OSError, ValueError, OverflowError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_scale(bpy.types.Operator):
    bl_idname = "view3d.psx_scale"
    bl_label = "Scale preview in this view"
    factor: FloatProperty(min=0.25, max=1, default=1)

    def execute(self, context):
        if not preview.active(context):
            return {"CANCELLED"}
        preview.areas[context.area.as_pointer()]["scale"] = self.factor
        context.area.tag_redraw()
        return {"FINISHED"}


class PSX_OT_preview(bpy.types.Operator):
    bl_idname = "view3d.psx_preview"
    bl_label = "Toggle PSX preview"

    def execute(self, context):
        preview.toggle(context)
        return {"FINISHED"}


class PSX_PG_archive(bpy.types.PropertyGroup):
    path: StringProperty()
    details: StringProperty()
    digest: StringProperty()


_scan = None


def stop_catalog(*args):
    global _scan
    if bpy.app.timers.is_registered(scan_step):
        bpy.app.timers.unregister(scan_step)
    _scan = None


def scan_step():
    from time import monotonic
    from . import objects

    global _scan
    wm = bpy.context.window_manager
    try:
        if _scan is None:
            config = bpy.utils.user_resource("CONFIG", path="psx_obj", create=True)
            cache = Path(config) / "area-v1.json" if config else None
            _scan = objects.catalog(objects.disc_root(), cache)
            wm.psx_archives.clear()
            wm.psx_archive_index = 0
            wm.psx_status = "Scanning…"
        deadline = monotonic() + 0.02
        while monotonic() < deadline:
            i, total, path, digest, meshes = next(_scan)
            if meshes:
                row = wm.psx_archives.add()
                row.name = f"{path.parent.name} / {path.name}"
                row.path = str(path)
                row.digest = digest
                row.details = json.dumps(meshes)
            wm.psx_status = f"Scanning {i} / {total}"
    except StopIteration:
        wm.psx_status = "Ready" if wm.psx_archives else "No supported EMI meshes found"
        _scan = None
    except (ValueError, RuntimeError, OSError, MemoryError) as exc:
        wm.psx_status = str(exc)
        _scan = None
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
    return 0.01 if _scan is not None else None


def start_catalog():
    if not bpy.app.timers.is_registered(scan_step):
        bpy.app.timers.register(scan_step, first_interval=0.01)


class PSX_OT_catalog(bpy.types.Operator):
    bl_idname = "psx.catalog"
    bl_label = "Refresh EMI list"
    bl_description = "Check local AREA archives and list only those with usable meshes"

    def execute(self, context):
        start_catalog()
        return {"FINISHED"}


def catalog_panel(layout, wm):
    if not wm.psx_status:
        start_catalog()
    header = layout.row(align=True)
    header.label(text=f"BOF3 · {len(wm.psx_archives)} EMI files")
    header.operator("psx.catalog", text="", icon="FILE_REFRESH")
    if wm.psx_status and wm.psx_status != "Ready":
        layout.label(text=wm.psx_status)
    if not wm.psx_archives:
        return
    layout.template_list(
        "UI_UL_list", "psx", wm, "psx_archives", wm, "psx_archive_index", rows=6
    )
    if wm.psx_archive_index >= len(wm.psx_archives):
        return
    row = wm.psx_archives[wm.psx_archive_index]
    column = layout.column(align=True)
    column.operator_context = "EXEC_DEFAULT"
    meshes = json.loads(row.details)
    for mesh in meshes:
        selector = mesh["selector"]
        label = f"Mesh {selector}"
        if sum(m["selector"] == selector for m in meshes) > 1:
            label += f" · entry {mesh['entry']}"
        places = mesh["placements"]
        for place in places or [None]:
            text = label
            if len(places) > 1:
                x, y = place["xy"]
                text += f" · {x:g}, {y:g} · dir {place['direction']}"
            if not place:
                text += " · local"
            if mesh["missing"]:
                text += " · missing texture"
            op = column.operator("import_scene.psx_area", text=text, icon="IMPORT")
            op.filepath = row.path
            op.digest = row.digest
            op.entry = mesh["entry"]
            op.selector = selector
            op.placement = place["id"] if place else ""


def show_area_texture(context):
    if not context.screen:
        return
    area = context.area
    if not area or area.type != "VIEW_3D":
        area = max(
            (a for a in context.screen.areas if a.type == "VIEW_3D"),
            key=lambda a: a.width * a.height,
            default=None,
        )
    if area and area.spaces.active.shading.type == "SOLID":
        area.spaces.active.shading.color_type = "TEXTURE"
    preview.invalidate()


class PSX_OT_area(bpy.types.Operator):
    bl_idname = "import_scene.psx_area"
    bl_label = "Import BOF3 AREA mesh"
    bl_options = {"UNDO"}
    filepath: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    digest: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    placement: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    selector: IntProperty(name="Mesh selector", min=0, max=255)
    entry: IntProperty(name="Entry (-1 for automatic)", default=-1, min=-1)

    def execute(self, context):
        try:
            from . import objects

            obj = objects.create(
                context,
                self.filepath,
                self.selector,
                self.entry,
                self.digest,
                self.placement,
            )
            if obj["bof3_unresolved_faces"]:
                self.report(
                    {"WARNING"}, "Missing AREA uploads. Unresolved faces are magenta"
                )
            show_area_texture(context)
            for other in context.selected_objects:
                if other != obj:
                    other.select_set(False)
            context.view_layer.update()
            if context.area and context.area.type == "VIEW_3D":
                region = next(r for r in context.area.regions if r.type == "WINDOW")
                with context.temp_override(region=region):
                    if bpy.ops.view3d.view_selected.poll():
                        bpy.ops.view3d.view_selected(use_all_regions=False)
            return {"FINISHED"}
        except (OSError, ValueError, KeyError, RuntimeError, MemoryError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PSX_OT_area_materials(bpy.types.Operator):
    bl_idname = "psx.area_materials"
    bl_label = "Refresh AREA materials"
    bl_description = "Replace the mesh material slots using the source texture and current psx_palette face values"
    bl_options = {"UNDO"}

    def execute(self, context):
        from . import objects

        try:
            objects.refresh(context.object)
            show_area_texture(context)
        except (ValueError, RuntimeError, OSError, KeyError, MemoryError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_area_palette(bpy.types.Operator):
    bl_idname = "psx.area_palette"
    bl_label = "Set AREA palette on selected faces"
    bl_options = {"UNDO"}
    bank: IntProperty(name="CLUT bank", min=0, max=15)

    @classmethod
    def poll(cls, context):
        return (
            context.object
            and context.object.mode == "OBJECT"
            and "bof3_source" in context.object
        )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        from . import objects

        try:
            objects.refresh(context.object, self.bank)
            show_area_texture(context)
        except (ValueError, RuntimeError, OSError, KeyError, MemoryError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PSX_OT_relink(bpy.types.Operator, ImportHelper):
    bl_idname = "psx.relink_area"
    bl_label = "Relink original EMI"
    bl_options = {"UNDO"}
    filter_glob: StringProperty(default="*.emi;*.EMI", options={"HIDDEN"})

    def execute(self, context):
        try:
            from . import objects

            objects.relink(context.object, self.filepath)
            return {"FINISHED"}
        except (OSError, ValueError, KeyError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PSX_OT_replace(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.psx_area"
    bl_label = "Export verified AREA folder"
    filename_ext = ""

    def execute(self, context):
        try:
            from . import objects

            objects.replace(context.object, self.filepath)
            self.report({"INFO"}, "Verified AREA archive and report saved")
            return {"FINISHED"}
        except (
            OSError,
            ValueError,
            KeyError,
            RuntimeError,
            MemoryError,
            OverflowError,
        ) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PSX_OT_frames(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.psx_frames"
    bl_label = "Export PSX camera frames"
    filename_ext = ".rgb555"
    animation: BoolProperty(name="Export timeline range", default=False)
    fields: BoolProperty(name="Sample at display field rate", default=False)

    def execute(self, context):
        scene = context.scene
        original = scene.frame_current, scene.frame_subframe
        dest = Path(self.filepath)
        written = []
        try:
            frames = (
                range(scene.frame_start, scene.frame_end + 1, scene.frame_step)
                if self.animation
                else [original[0]]
            )
            if not frames:
                raise ValueError("Empty frame range")
            if self.animation and self.fields:
                step = preview.timeline_rate(scene) / preview.cadence(scene)
                frames = range(ceil((scene.frame_end + 1 - scene.frame_start) / step))
            for frame in frames:
                if self.animation:
                    position = (
                        scene.frame_start + step * frame
                        if self.fields
                        else Fraction(frame)
                    )
                    whole = position // 1
                    scene.frame_set(whole, subframe=float(position - whole))
                words = preview.camera_frame(context)
                path = (
                    dest.with_name(f"{dest.stem}.{frame:06d}.rgb555")
                    if self.animation
                    else dest
                )
                with path.open("xb") as out:
                    written.append(path)
                    payload = words.astype("<u2", copy=False).tobytes()
                    out.write(payload)
                meta = preview.display(scene)
                if self.animation and self.fields:
                    meta["seconds"] = str(frame / preview.cadence(scene))
                    if scene.psx_interlace:
                        meta["field"] = frame % 2
                meta["sha256"] = sha256(payload).hexdigest()
                sidecar = path.with_suffix(path.suffix + ".json")
                with sidecar.open("x") as out:
                    written.append(sidecar)
                    json.dump(meta, out, sort_keys=True)
        except (ValueError, OSError, RuntimeError, OverflowError) as exc:
            for path in written:
                path.unlink(missing_ok=True)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            if self.animation:
                scene.frame_set(original[0], subframe=original[1])
        return {"FINISHED"}


class PSX_PT_panel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PSX"
    bl_label = "PlayStation"

    def draw(self, context):
        layout = self.layout
        adapter, message = object_adapter()
        if adapter:
            catalog_panel(layout, context.window_manager)
        else:
            layout.label(text=message, icon="INFO")
        layout.operator("view3d.psx_preview", depress=preview.active(context))
        if preview.active(context):
            row = layout.row(align=True)
            scale = preview.areas[context.area.as_pointer()]["scale"]
            for value in (0.5, 0.75, 1.0):
                row.operator(
                    "view3d.psx_scale", text=f"{value:.0%}", depress=scale == value
                ).factor = value
            error = preview.areas[context.area.as_pointer()].get("error")
            if error:
                layout.label(text=error, icon="ERROR")
        if adapter and context.object and "bof3_source" in context.object:
            missing = context.object.get("bof3_unresolved_faces")
            if missing:
                layout.label(text=f"{missing} faces missing uploads", icon="ERROR")
            header, body = layout.panel("psx_area_edit", default_closed=True)
            header.label(text="Edit and export AREA")
            if body:
                body.operator("psx.area_palette")
                body.operator("psx.area_materials")
                body.operator("psx.relink_area")
                body.operator("export_scene.psx_area")
        header, body = layout.panel("psx_models", default_closed=True)
        header.label(text="Models and animation")
        if body:
            body.operator("import_scene.psx_obj", text="Model / TOD / Inspect HMD")
            body.operator("export_scene.psx_obj")
            if context.object and context.object.get("psx_rig"):
                body.operator(
                    "export_scene.psx_document", text="Export HMD rest geometry"
                )
            if context.object and context.object.get("psx_document"):
                document.inspect_face(body, context.scene, context.object)
                body.operator("export_scene.psx_document")
            hierarchy.panel(body, context)
            body.operator("psx.preview_motion")
            body.operator("export_scene.psx_tod")
            body.operator("screen.animation_play", text="Play / Pause")
            state = preview.playbacks.get(context.scene.as_pointer())
            if state:
                for label, count in state["counts"].items():
                    body.label(text=f"{label} × {count}")
            body.prop(context.scene, "psx_primitive_limit")
        header, body = layout.panel("psx_display", default_closed=True)
        header.label(text="Display and lighting")
        if body:
            body.label(text="Approximate lighting and depth order")
            for prop in settings:
                if prop != "psx_primitive_limit":
                    body.prop(context.scene, prop)
            if _native:
                body.prop(context.scene, "psx_camera_preview")
                body.operator("export_scene.psx_frames")
        if _native:
            header, body = layout.panel("psx_vram", default_closed=True)
            header.label(text="Textures and VRAM")
            if body:
                vram.panel(body, context.scene)


settings = {
    "psx_tod_light": PointerProperty(type=bpy.types.Object, name="TOD light"),
    "psx_region": EnumProperty(
        name="Display",
        items=(("NTSC", "NTSC · 59.94 Hz", ""), ("PAL", "PAL · 50 Hz", "")),
    ),
    "psx_crt": BoolProperty(name="CRT scanlines"),
    "psx_interlace": BoolProperty(name="Interlace preview"),
    "psx_primitive_limit": IntProperty(
        name="Document packet limit", min=1, default=1000000
    ),
    "psx_ambient": FloatProperty(name="Ambient", default=0.3, min=0, max=1),
    "psx_light": FloatVectorProperty(
        name="Sun direction", subtype="DIRECTION", default=(0.4, -0.6, 0.7)
    ),
    "psx_sky": FloatVectorProperty(
        name="Environment", subtype="COLOR", min=0, max=1, default=(0.08, 0.12, 0.2)
    ),
    "psx_fog": FloatProperty(name="Fog distance", default=50, min=0.1, max=10000),
}
classes = (
    hierarchy.PSX_OT_sequence,
    hierarchy.PSX_OT_retarget,
    hierarchy.PSX_OT_reset_mime,
    vram.PSX_PG_upload,
    vram.PSX_OT_tim,
    vram.PSX_OT_transfer,
    vram.PSX_OT_save_tim,
    PSX_OT_import,
    PSX_OT_document,
    PSX_OT_export,
    PSX_OT_motion_preview,
    PSX_OT_motion,
    PSX_OT_preview,
    PSX_OT_scale,
    PSX_OT_frames,
    PSX_PG_archive,
    PSX_OT_catalog,
    PSX_OT_area,
    PSX_OT_area_materials,
    PSX_OT_area_palette,
    PSX_OT_relink,
    PSX_OT_replace,
    PSX_PT_panel,
)


def menu_import(self, context):
    self.layout.operator(
        "import_scene.psx_obj",
        text="PlayStation (.rsd, .tmd, .pmd, .tod, inspect .hmd)",
    )


def menu_export(self, context):
    self.layout.operator("export_scene.psx_tod", text="PlayStation motion (.tod)")
    self.layout.operator(
        "export_scene.psx_obj", text="PlayStation flat triangles (.tmd)"
    )


handlers = (
    (
        bpy.app.handlers.animation_playback_pre,
        bpy.app.handlers.persistent(preview.begin_playback),
    ),
    (
        bpy.app.handlers.animation_playback_post,
        bpy.app.handlers.persistent(preview.end_playback),
    ),
    (
        bpy.app.handlers.frame_change_post,
        bpy.app.handlers.persistent(preview.observe_playback),
    ),
    (bpy.app.handlers.load_pre, bpy.app.handlers.persistent(preview.stop)),
    (bpy.app.handlers.load_pre, bpy.app.handlers.persistent(stop_catalog)),
    *(
        (events, bpy.app.handlers.persistent(preview.invalidate))
        for events in (
            bpy.app.handlers.undo_post,
            bpy.app.handlers.redo_post,
            bpy.app.handlers.depsgraph_update_post,
        )
    ),
)


def register():
    bpy.types.Object.psx_sequence = IntProperty(name="Sequence", min=0)
    bpy.types.Object.psx_rate = IntProperty(
        name="Source Hz", default=30, min=1, max=240
    )
    bpy.types.Bone.psx_target = StringProperty(name="Target joint")
    bpy.types.Object.psx_inspect_face = IntProperty(name="Source face", min=0)
    bpy.types.Scene.psx_camera_preview = BoolProperty(
        name="Native camera (RGB555)", default=False
    )
    for events, callback in handlers:
        events.append(callback)
    for cls in classes:
        bpy.utils.register_class(cls)
    for name, prop in settings.items():
        setattr(bpy.types.Scene, name, prop)
    bpy.types.Scene.psx_reserve = BoolProperty(
        name="Reserve framebuffer (0,0) 320×240", default=True
    )
    bpy.types.Scene.psx_uploads = CollectionProperty(type=vram.PSX_PG_upload)
    bpy.types.WindowManager.psx_status = StringProperty(options={"SKIP_SAVE"})
    bpy.types.WindowManager.psx_archives = CollectionProperty(
        type=PSX_PG_archive, options={"SKIP_SAVE"}
    )
    bpy.types.WindowManager.psx_archive_index = IntProperty(
        min=0, options={"SKIP_SAVE"}
    )
    bpy.types.TOPBAR_MT_file_import.append(menu_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)


def unregister():
    stop_catalog()
    del bpy.types.Scene.psx_uploads
    del bpy.types.Scene.psx_reserve
    del bpy.types.Object.psx_sequence
    del bpy.types.Object.psx_rate
    del bpy.types.Bone.psx_target
    del bpy.types.Object.psx_inspect_face
    preview.stop()
    for events, callback in handlers:
        if callback in events:
            events.remove(callback)
    del bpy.types.WindowManager.psx_archive_index
    del bpy.types.WindowManager.psx_archives
    del bpy.types.WindowManager.psx_status
    del bpy.types.Scene.psx_camera_preview
    bpy.types.TOPBAR_MT_file_import.remove(menu_import)
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    for name in settings:
        delattr(bpy.types.Scene, name)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
