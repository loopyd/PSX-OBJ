"""Build rigid HMD rest bindings from validated native coordinate and polygon records."""

import json
from pathlib import Path
from struct import Struct, pack_into

import bpy
from mathutils import Matrix
from . import document, formats


def decode(data, native, unit):
    buffer = native.hierarchy(data)
    cursor = 0

    def take(fmt):
        nonlocal cursor
        layout = Struct("<" + fmt)
        result = layout.unpack_from(buffer, cursor)
        cursor += layout.size
        return result

    (count,) = take("I")
    if not count:
        raise ValueError("No HMD coordinates")
    nodes = []
    basis = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))
    for _ in range(count):
        offset, parent, *v = take("Ii9h3i")
        rotation = Matrix([tuple(x / 4096 for x in v[i : i + 3]) for i in (0, 3, 6)])
        local = (basis @ rotation @ basis.transposed()).to_4x4()
        x, y, z = v[9:]
        local.translation = (x / unit, z / unit, -y / unit)
        nodes.append((offset, parent, local))
    worlds = {}
    for i in range(count):
        path = []
        while i >= 0 and i not in worlds:
            path.append(i)
            i = nodes[i][1]
        for j in reversed(path):
            _, parent, local = nodes[j]
            worlds[j] = worlds[parent] @ local if parent >= 0 else local
    models = {}
    ids = {}
    unknown = []
    morphs = []
    tracks = []
    images = []
    while cursor < len(buffer):
        block, at, code, n = take("4I")
        if n == 0xFFFFFFFD:
            images.extend((block, at, *take("2I4H")) for _ in range(take("I")[0]))
            continue
        if n == 0xFFFFFFFE:
            for _ in range(take("I")[0]):
                ident, registers, sequence, speed, loop, count = take("6I")
                keys = [take("4I3i6h") for _ in range(count)]
                tracks.append((ident, registers, sequence, speed, loop, keys))
            continue
        if n == 0xFFFFFFFF:
            ident, nr, nl, nd = take("4I")
            resets = [take("4I") for _ in range(nr)]
            links = [take("I")[0] for _ in range(nl)]
            changes = [take("4IiI") for _ in range(nd)]
            morphs.append((at, ident, code & 1, resets, links, changes))
            continue
        if not n:
            unknown.append((block, at, code))
            continue
        model = models.setdefault(block - 1, formats.Model())
        for _ in range(n):
            offset, size, nv, nn, nc, nt = take("2I4B")
            face = []
            for _ in range(nv):
                address, index, *xyz = take("IH3h")
                key = (block, address)
                if key not in ids:
                    ids[key] = len(model.vertices)
                    model.vertices.append(tuple(xyz))
                    model.offsets.append(address)
                face.append(ids[key])
            normals = [take("IH3h") for _ in range(nn)]
            colors = tuple(take("4B")[:3] for _ in range(nc))
            texture = tuple(take("BBH") for _ in range(nt))
            model.polygon(face, colors[0] if colors else (128, 128, 128))
            model.packets.append(
                formats.Packet(
                    offset,
                    code >> 16 & 255,
                    code & 65535,
                    texture,
                    colors,
                    tuple(v[1] for v in normals),
                    tuple(v[2:] for v in normals),
                    size,
                    tuple(v[0] for v in normals),
                )
            )
    return nodes, worlds, models, unknown, morphs, tracks, images


def create(context, path, data, unit, native):
    if context.mode != "OBJECT":
        raise ValueError("Switch to Object Mode")
    nodes, worlds, models, unknown, morphs, tracks, images = decode(data, native, unit)
    selected = tuple(context.selected_objects)
    active = context.view_layer.objects.active
    arm = bpy.data.armatures.new(path.stem)
    rig = bpy.data.objects.new(path.stem, arm)
    meshes = []
    parts = []
    try:
        context.collection.objects.link(rig)
        rig["psx_rig"] = document.binding(path, ".hmd", unit, {path.name: data})
        rig["psx_hmd_edits"] = "[]"
        rig["psx_unknown"] = json.dumps(unknown)
        rig["psx_images"] = json.dumps(images)
        if tracks:
            rig["psx_sequences"] = json.dumps(sorted({row[2] for row in tracks}))
        for obj in selected:
            obj.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        bones = []
        for i, (offset, parent, _) in enumerate(nodes):
            bone = arm.edit_bones.new(f"Coord_{i}")
            bone.head = worlds[i].translation
            bone.tail = bone.head.copy()
            bone.tail.y += 1
            if abs(worlds[i].determinant()) > 1e-8:
                bone.matrix = worlds[i].to_quaternion().to_matrix().to_4x4()
                bone.translate(worlds[i].translation - bone.head)
            bone["psx_local_rest"] = [value for row in nodes[i][2] for value in row]
            bone["psx_pivot"] = tuple(worlds[i].translation)
            bone["psx_id"] = i
            bone["psx_offset"] = offset
            bones.append(bone)
        for i, (_, parent, _) in enumerate(nodes):
            if parent >= 0:
                bones[i].parent = bones[parent]
        bpy.ops.object.mode_set(mode="OBJECT")
        for i, model in models.items():
            mesh = bpy.data.meshes.new(f"{path.stem}_{i}")
            meshes.append(mesh)
            mesh.from_pydata(
                [(x / unit, z / unit, -y / unit) for x, y, z in model.vertices],
                [],
                model.faces,
            )
            mesh.update()
            document.attributes(mesh, model)
            part = bpy.data.objects.new(mesh.name, mesh)
            parts.append(part)
            context.collection.objects.link(part)
            part["psx_id"] = i
            part.parent = rig
            part.parent_type = "BONE"
            part.parent_bone = f"Coord_{i}"
            bone = arm.bones[part.parent_bone]
            rest = bone.matrix_local @ Matrix.Translation((0, bone.length, 0))
            part.matrix_parent_inverse = rest.inverted() @ worlds[i]
        if morphs:
            bind_morphs(rig, parts, models, morphs, data, unit)
        context.view_layer.update()
    except BaseException:
        if rig.mode == "EDIT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in parts + [rig]:
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in meshes:
            bpy.data.meshes.remove(mesh)
        bpy.data.armatures.remove(arm)
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
        raise
    return len(unknown)


def export(context, destination, native):
    rig = context.object
    meta = json.loads(rig["psx_rig"])
    path = Path(meta["path"])
    files = document.members(path, ".hmd")
    if meta["schema"] != document.SCHEMA or document.digests(files) != meta["digests"]:
        raise ValueError("HMD source changed")
    unit = meta["unit"]
    original = files[path.name]
    nodes, worlds, models, unknown, morphs, tracks, images = decode(
        original, native, unit
    )
    parts = {obj.get("psx_id"): obj for obj in rig.children}
    if (
        set(parts) != set(models)
        or len(parts) != len(rig.children)
        or len(nodes) != len(rig.data.bones)
    ):
        raise ValueError("Missing or duplicate HMD bindings")
    data = bytearray(original)
    writes = {}
    for i, model in models.items():
        obj = parts[i]
        bone = rig.data.bones.get(obj.parent_bone)
        if (
            not bone
            or bone.get("psx_id") != i
            or obj.modifiers
            or not obj.matrix_basis.is_identity
        ):
            raise ValueError("Changed HMD rigid binding")
        mesh = obj.data
        if model.faces != [tuple(p.vertices) for p in mesh.polygons] or len(
            model.vertices
        ) != len(mesh.vertices):
            detail = (
                f"blocked by unresolved section at byte {unknown[0][1]}"
                if unknown
                else "fixed packet layout"
            )
            raise ValueError(f"Unsafe relocation at HMD coordinate {i}, {detail}")
        problem = lost_point(obj, len(model.vertices))
        if problem:
            raise ValueError(problem)
        for point, offset in zip(mesh.vertices, model.offsets, strict=True):
            x, y, z = point.co
            xyz = tuple(document.exact(v * unit, -32768, 32767) for v in (x, -z, y))
            if writes.setdefault(offset, xyz) != xyz:
                raise ValueError(f"Conflicting HMD vertex consumers at byte {offset}")
            if model.vertices[point.index] != xyz:
                if unknown:
                    raise ValueError(f"Unresolved HMD section at byte {unknown[0][1]}")
                pack_into("<3h", data, offset, *xyz)

    checked = edit_records(
        data,
        rig.get("psx_hmd_edits", "[]"),
        (nodes, models, morphs, tracks, images),
        unknown,
        writes,
    )

    def check(folder):
        new = (folder / path.name).read_bytes()
        opened, _, reopened, opaque, changes, sequences, uploads = decode(
            new, native, unit
        )
        if (
            opaque != unknown
            or images != uploads
            or [(o, p) for o, p, _ in nodes] != [(o, p) for o, p, _ in opened]
        ):
            raise ValueError("Changed HMD references")
        if checked:
            actual = {
                name: (offset, Struct("<" + fmt), stride)
                for name, offset, fmt, _, stride in fields(
                    opened, reopened, changes, sequences, uploads
                )
            }
            for (name, index), (pos, values) in checked.items():
                offset, layout, stride = actual[name]
                if (
                    offset + index * stride != pos
                    or layout.unpack_from(new, pos) != values
                ):
                    raise ValueError(f"{name} failed read-back at byte {pos}")
        for i, model in reopened.items():
            if model.faces != models[i].faces or any(
                writes[offset] != v
                for offset, v in zip(model.offsets, model.vertices, strict=True)
            ):
                raise ValueError(f"Changed HMD record in coordinate {i}")
        for offset, _, _ in nodes:
            if original[offset + 36 : offset + 80] != new[offset + 36 : offset + 80]:
                raise ValueError(f"Changed coordinate at byte {offset}")

    document.stage({path.name: bytes(data)}, destination, check)


def joint_map(source, target):
    pairs = {}
    for bone in source.data.bones:
        name = bone.psx_target or bone.name
        other = target.data.bones.get(name)
        if other is None:
            raise ValueError(f"Missing target for {bone.name} → {name}")
        if name in pairs.values():
            raise ValueError(f"Duplicate target {name}")
        pairs[bone.name] = name
    for a, b in pairs.items():
        parent = source.data.bones[a].parent
        other = target.data.bones[b].parent
        if (pairs[parent.name] if parent else None) != (other.name if other else None):
            raise ValueError(f"Incompatible parent for {a} → {b}")
    return pairs


def retarget(context, source, target):
    for part in source.children:
        if "psx_bound_count" in part and (
            issue := lost_point(part, part["psx_bound_count"])
        ):
            raise ValueError(issue)
    pairs = joint_map(source, target)
    scene = context.scene
    if not pairs or len(pairs) * (scene.frame_end - scene.frame_start + 1) > 100000:
        raise ValueError("Use 1–100000 joint samples")
    if (
        target.animation_data
        or target.library
        or any(target.pose.bones[name].constraints for name in pairs.values())
    ):
        raise ValueError("Choose an unconstrained local target without animation")
    if any(source.pose.bones[name].constraints for name in pairs):
        raise ValueError("Bake source constraints to local keys first")
    corrections = {
        a: target.data.bones[b].matrix_local.to_quaternion().inverted()
        @ source.data.bones[a].matrix_local.to_quaternion()
        for a, b in pairs.items()
    }
    original = scene.frame_current, scene.frame_subframe
    previous = [
        (bone, bone.rotation_mode, bone.matrix_basis.copy())
        for bone in target.pose.bones
    ]
    last = {}
    try:
        for frame in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(frame)
            for a, b in pairs.items():
                src = source.pose.bones[a]
                dst = target.pose.bones[b]
                correction = corrections[a].to_matrix().to_4x4()
                transform = correction @ src.matrix_basis @ correction.transposed()
                pos, rotation, scale = transform.decompose()
                restored = Matrix.LocRotScale(pos, rotation, scale)
                if any(
                    abs(x - y) > 1e-5
                    for row, other in zip(transform, restored)
                    for x, y in zip(row, other)
                ):
                    raise ValueError(f"Shear at {a}, frame {frame}")
                if b in last:
                    rotation.make_compatible(last[b])
                last[b] = rotation
                dst.rotation_mode = "QUATERNION"
                dst.location = pos
                dst.rotation_quaternion = rotation
                dst.scale = scale
                for prop in ("location", "rotation_quaternion", "scale"):
                    if not dst.keyframe_insert(data_path=prop, frame=frame, group=b):
                        raise ValueError(f"Cannot bake {a} → {b}")
        action = target.animation_data.action
        action["psx_joint_map"] = json.dumps(pairs, sort_keys=True)
        action.name = f"{source.name} to {target.name}"
    except BaseException:
        anim = target.animation_data
        if anim:
            action = anim.action
            target.animation_data_clear()
            if action and not action.users:
                bpy.data.actions.remove(action)
        for bone, mode, matrix in previous:
            bone.rotation_mode = mode
            bone.matrix_basis = matrix
        raise
    finally:
        scene.frame_set(original[0], subframe=original[1])


class PSX_OT_retarget(bpy.types.Operator):
    bl_idname = "psx.retarget"
    bl_label = "Bake to active armature"
    bl_options = {"UNDO"}

    def execute(self, context):
        rigs = selected_rigs(context)
        if not rigs:
            return {"CANCELLED"}
        try:
            retarget(context, *rigs)
        except (RuntimeError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def selected_rigs(context):
    target = context.object
    if context.mode != "OBJECT" or not target or target.type != "ARMATURE":
        return None
    others = [
        o for o in context.selected_objects if o.type == "ARMATURE" and o != target
    ]
    return (others[0], target) if len(others) == 1 else None


def panel(layout, context):
    rig = context.object
    if rig and "psx_sequences" in rig:
        box = layout.box()
        box.label(text="Sequences " + rig["psx_sequences"])
        box.prop(rig, "psx_sequence")
        box.prop(rig, "psx_rate")
        box.operator("psx.sequence")
    if rig and "psx_mime_records" in rig:
        box = layout.box()
        box.label(text="MIMe weights")
        for name in sorted(k for k in rig.keys() if k.startswith("MIMe_")):
            box.prop(rig, f'["{name}"]', text=name)
        problem = next(
            (
                issue
                for part in rig.children
                if (issue := lost_point(part, part.get("psx_bound_count", 0)))
            ),
            None,
        )
        if problem:
            box.label(text=problem, icon="ERROR")
        box.operator("psx.reset_mime")
    rigs = selected_rigs(context)
    if not rigs:
        return
    source, target = rigs
    box = layout.box()
    box.label(text=f"{source.name} → {target.name}")
    for bone in source.data.bones:
        box.prop_search(bone, "psx_target", target.data, "bones", text=bone.name)
    try:
        joint_map(source, target)
    except ValueError as exc:
        box.label(text=str(exc), icon="ERROR")
        return
    box.operator("psx.retarget")


def bind_morphs(rig, parts, models, morphs, data, unit):
    from collections import defaultdict
    from mathutils import Vector

    consumers = defaultdict(list)
    for part in parts:
        model = models[part["psx_id"]]
        for index, address in enumerate(model.offsets):
            consumers[0, address].append((part, index))
        for loop, (packet, i) in enumerate(document.packet_corners(model)):
            offsets = packet.normal_offsets
            consumers[1, offsets[i % len(offsets)]].append((part, loop))
    rig.update_tag()
    markers = {
        changed: (start, end)
        for _, _, _, resets, _, _ in morphs
        for start, end, _, changed in resets
    }
    rig["psx_mime_records"] = json.dumps(morphs)
    keys = {}
    weights = {}
    normals = defaultdict(dict)
    budget = 2000000
    for at, ident, normal, _, links, changes in morphs:
        if any(link not in markers for link in links):
            raise ValueError(f"Unresolved MIMe reset at byte {at}")
        for start, end, diff, slot, weight, embedded in changes:
            name = f"MIMe_{ident}_{slot}"
            if embedded and weights.setdefault(name, weight) != weight:
                raise ValueError(f"Inconsistent {name} weights")
            if name not in rig:
                rig[name] = weight / 4096
            elif embedded:
                rig[name] = weight / 4096
            for offset in range(start, end, 8):
                targets = consumers.get((normal, offset))
                if not targets:
                    raise ValueError(f"Missing MIMe base consumer at byte {offset}")
                x, y, z = Struct("<3h").unpack_from(data, diff + offset - start)
                delta = Vector((x, z, -y))
                for part, index in targets:
                    budget -= 1
                    if budget < 0:
                        raise ValueError("MIMe consumer limit")
                    if normal:
                        field = normals[part].setdefault(name, {})
                        field[index] = field.get(index, Vector()) + delta
                        continue
                    if (part, name) not in keys:
                        budget -= len(part.data.vertices)
                        if budget < 0:
                            raise ValueError("MIMe shape limit")
                        if not part.data.shape_keys:
                            part.shape_key_add(name="Basis", from_mix=False)
                        key = part.shape_key_add(name=name, from_mix=False)
                        key.slider_min = -10
                        key.slider_max = 10
                        driver = key.driver_add("value").driver
                        var = driver.variables.new()
                        var.type = "SINGLE_PROP"
                        var.targets[0].id = rig
                        var.targets[0].data_path = f'["{name}"]'
                        driver.type = "AVERAGE"
                        key.id_data.update_tag()
                        rig.update_tag()
                        keys[part, name] = key
                    keys[part, name].data[index].co += delta / unit
    for part, fields in normals.items():
        mesh = part.data
        model = models[part["psx_id"]]
        attr = mesh.attributes.new("psx_rest_normal", "FLOAT_VECTOR", "CORNER")
        for loop, (packet, index) in enumerate(document.packet_corners(model)):
            x, y, z = packet.vectors[index % len(packet.vectors)]
            attr.data[loop].vector = (x, z, -y)
        for name, values in fields.items():
            budget -= len(mesh.loops)
            if budget < 0:
                raise ValueError("MIMe normal limit")
            attr = mesh.attributes.new(name, "FLOAT_VECTOR", "CORNER")
            for loop, value in values.items():
                attr.data[loop].vector = value
        part["psx_normal_keys"] = list(fields)
    for part in parts:
        part["psx_bound_count"] = len(part.data.vertices)
    rig.update_tag()


def morph_normals(obj):
    if "psx_normal_keys" not in obj:
        return None
    mesh = obj.data
    base = mesh.attributes.get("psx_rest_normal")
    if not base or not obj.parent:
        raise ValueError("Missing MIMe normal basis")
    result = [entry.vector.copy() for entry in base.data]
    for name in obj["psx_normal_keys"]:
        attr = mesh.attributes.get(name)
        if not attr:
            raise ValueError(f"Missing {name} deltas")
        weight = obj.parent[name]
        for vector, delta in zip(result, attr.data, strict=True):
            vector += weight * delta.vector
    return [v.normalized() for v in result]


def lost_point(obj, count):
    if obj.type != "MESH":
        return f"Lost HMD vertex correspondence on {obj.name}"
    attr = obj.data.attributes.get("psx_point")
    if not attr or attr.domain != "POINT" or attr.data_type != "INT":
        return f"Lost HMD vertex correspondence on {obj.name}, source IDs missing"
    for i, entry in enumerate(attr.data):
        if i >= count or i != entry.value:
            return f"Lost HMD vertex correspondence on {obj.name} at {i}, found {entry.value}"
    if len(attr.data) < count:
        return f"Lost HMD vertex correspondence on {obj.name} from {len(attr.data)}"
    return None


class PSX_OT_reset_mime(bpy.types.Operator):
    bl_idname = "psx.reset_mime"
    bl_label = "Key MIMe reset"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = context.object
        if not rig or not rig.get("psx_mime_records"):
            return {"CANCELLED"}
        for name in rig.keys():
            if name.startswith("MIMe_"):
                rig[name] = 0.0
                rig.keyframe_insert(
                    data_path=f'["{name}"]', frame=context.scene.frame_current_final
                )
        rig.update_tag()
        return {"FINISHED"}


def samples(keys, rest, unit):
    from math import tau
    from mathutils import Vector, Euler

    basis = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))
    pos, rotation, scale = rest.decompose()
    if any(
        abs(x - y) > 1e-5
        for row, other in zip(rest, Matrix.LocRotScale(pos, rotation, scale))
        for x, y in zip(row, other)
    ):
        raise ValueError("Cannot animate a sheared rest matrix")
    previous = 0
    for _, _, tick, algorithm, *values in keys:
        order = ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")[(algorithm >> 12) & 15]
        old = pos, rotation, scale
        if algorithm & 15:
            pos = basis @ Vector(values[:3]) / unit
        if algorithm & 240:
            rotate = Euler([v * tau / 4096 for v in values[3:6]], order).to_matrix()
            rotation = (basis @ rotate @ basis.transposed()).to_quaternion()
        if algorithm & 3840:
            scale = Vector((values[6], values[8], values[7])) / 4096
        for step in range(previous + 1, tick):
            t = (step - previous) / (tick - previous)
            yield (
                step,
                Matrix.LocRotScale(
                    old[0].lerp(pos, t),
                    old[1].slerp(rotation, t),
                    old[2].lerp(scale, t),
                ),
            )
        yield tick, Matrix.LocRotScale(pos, rotation, scale)
        previous = tick


def sequence(context, rig, native):
    from fractions import Fraction
    from math import ceil
    from .preview import timeline_rate

    if rig.animation_data:
        raise ValueError("Use a rig without existing animation")
    meta = json.loads(rig["psx_rig"])
    path = Path(meta["path"])
    files = document.members(path, ".hmd")
    if document.digests(files) != meta["digests"]:
        raise ValueError("Changed HMD source")
    nodes, _, _, unknown, _, tracks, _ = decode(files[path.name], native, meta["unit"])
    if any(code >> 24 == 3 for _, _, code in unknown):
        raise ValueError("Unsupported HMD animation control or interpolation")
    tracks = [row for row in tracks if row[2] == rig.psx_sequence]
    if not tracks or len({row[0] for row in tracks}) != len(tracks):
        raise ValueError("Missing or ambiguous coordinate sequence")
    if sum(row[-1][-1][2] + len(row[-1]) for row in tracks) > 100000:
        raise ValueError("Sequence exceeds 100000 samples")
    scene = context.scene
    rate = timeline_rate(scene) / rig.psx_rate
    poses = {bone.bone.get("psx_id"): bone for bone in rig.pose.bones}
    if len(poses) != len(nodes) or set(poses) != set(range(len(nodes))):
        raise ValueError("Missing or duplicate rig joints")
    end = max(
        (keys[-1][2] + 1) * rate * Fraction(16, speed)
        for _, _, _, speed, _, keys in tracks
    )
    if end > 1048574:
        raise ValueError("Sequence exceeds timeline")
    previous = [(p, p.rotation_mode, p.matrix_basis.copy()) for p in poses.values()]
    timeline = (
        scene.frame_start,
        scene.frame_end,
        scene.frame_current,
        scene.frame_subframe,
    )
    try:
        for ident, _, _, speed, _, keys in tracks:
            bone = poses[ident]
            rest = bone.bone.matrix_local
            if bone.parent:
                rest = bone.parent.bone.matrix_local.inverted() @ rest
            inverse = rest.inverted()
            bone.rotation_mode = "QUATERNION"
            last = None
            for tick, local in samples(keys, nodes[ident][2], meta["unit"]):
                pose = inverse @ local
                pos, rot, scale = pose.decompose()
                if last is not None:
                    rot.make_compatible(last)
                last = rot
                bone.location = pos
                bone.rotation_quaternion = rot
                bone.scale = scale
                for name in ("location", "rotation_quaternion", "scale"):
                    if not bone.keyframe_insert(
                        data_path=name,
                        frame=float(1 + tick * rate * Fraction(16, speed)),
                        group=bone.name,
                    ):
                        raise ValueError(f"Missing key at tick {tick}")
        anim = rig.animation_data
        action = anim.action
        action["psx_sequence"] = rig.psx_sequence
        action["psx_rate"] = rig.psx_rate
        action["psx_source_id"] = meta["digests"][path.name]
        action["psx_registers"] = json.dumps([row[:5] for row in tracks])
        for curve in action.layers[0].strips[0].channelbag(anim.action_slot).fcurves:
            for key in curve.keyframe_points:
                key.interpolation = "CONSTANT"
        scene.frame_start = 1
        scene.frame_end = ceil(end)
        scene.frame_set(1)
    except BaseException:
        if rig.animation_data:
            action = rig.animation_data.action
            rig.animation_data_clear()
            if action and not action.users:
                bpy.data.actions.remove(action)
        for bone, mode, matrix in previous:
            bone.rotation_mode = mode
            bone.matrix_basis = matrix
        scene.frame_start, scene.frame_end, frame, subframe = timeline
        scene.frame_set(frame, subframe=subframe)
        raise


class PSX_OT_sequence(bpy.types.Operator):
    bl_idname = "psx.sequence"
    bl_label = "Load HMD sequence"
    bl_options = {"UNDO"}

    def execute(self, context):
        from .ui import _native

        try:
            sequence(context, context.object, _native)
        except (ValueError, RuntimeError, KeyError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def fields(nodes, models, morphs, tracks, images):
    for i, (offset, _, _) in enumerate(nodes):
        yield f"joint/{i}/translation", offset + 24, "3i", 1, 12
        yield f"joint/{i}/rotation", offset + 4, "9h", 1, 18
    for i, model in models.items():
        for j, p in enumerate(model.packets):
            if p.texture:
                yield (
                    f"packet/{i}/{j}/uv",
                    p.offset + 4 * len(p.colors),
                    "2B",
                    len(p.texture),
                    4,
                )
            if p.colors:
                yield f"packet/{i}/{j}/rgb", p.offset, "3B", len(p.colors), 4
            for k, offset in enumerate(p.normal_offsets):
                yield f"packet/{i}/{j}/normal/{k}", offset, "3h", 1, 8
    for i, (_, _, _, _, _, keys) in enumerate(tracks):
        for j, (_, offset, _, algorithm, *_) in enumerate(keys):
            for label, mask, fmt in (
                ("translation", 15, "3h" if algorithm & 15 == 9 else "3i"),
                ("rotation", 240, "3h"),
                ("scale", 3840, "3h"),
            ):
                if algorithm & mask:
                    size = Struct("<" + fmt).size
                    yield f"track/{i}/{j}/{label}", offset, fmt, 1, size
                    offset += size
    for i, (_, _, _, _, _, changes) in enumerate(morphs):
        for j, (start, end, offset, *_) in enumerate(changes):
            yield f"difference/{i}/{j}", offset, "3h", (end - start) // 8, 8
    for i, (_, _, offset, _, _, _, width, height) in enumerate(images):
        yield f"upload/{i}", offset, "H", width * height, 2


def edit_records(data, raw, records, opaque, writes):
    import struct

    requests = json.loads(raw)
    if not isinstance(requests, list) or len(requests) > 10000:
        raise ValueError("Expected a list of at most 10000 HMD field edits")
    if not requests:
        return {}
    if opaque:
        raise ValueError(f"Unresolved HMD section at byte {opaque[0][1]}")
    available = {
        name: (offset, Struct("<" + fmt), count, stride)
        for name, offset, fmt, count, stride in fields(*records)
    }
    occupied = {i for base in writes for i in range(base, base + 8)}
    checked = {}
    for request in requests:
        if not isinstance(request, list) or len(request) != 3:
            raise ValueError("Use [field, index, values] for each HMD edit")
        name, index, values = request
        if (
            not isinstance(name, str)
            or name not in available
            or type(index) is not int
            or not isinstance(values, list)
            or any(type(x) is not int for x in values)
        ):
            raise ValueError(f"Invalid HMD edit {name}")
        offset, layout, count, stride = available[name]
        if not 0 <= index < count:
            raise ValueError(f"{name} index {index} outside {count} records")
        pos = offset + index * stride
        span = range(pos, pos + layout.size)
        if occupied.intersection(span):
            raise ValueError(f"Shared edit conflict at byte {pos}")
        occupied.update(span)
        try:
            layout.pack_into(data, pos, *values)
        except struct.error as exc:
            raise ValueError(f"{name} at byte {pos} requires {layout.format}") from exc
        checked[name, index] = (pos, tuple(values))
    return checked
