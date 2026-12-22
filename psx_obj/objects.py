"""BOF3 AREA mesh exchange through the optional native module."""

import ctypes
from hashlib import sha256
import json
from math import tau
import os
from pathlib import Path
import shutil
import tempfile

from .native import object_adapter

SCHEMA = "bof3.objects/v1"
ORDER = (0, 2, 3, 1)
UNIT = 100


def request(operation, items, query=b""):
    adapter, reason = object_adapter()
    if adapter is None:
        raise ValueError(reason)
    return adapter.request(operation, items, query)


def original(path, binding=None):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 << 20:
        raise ValueError("Select a local EMI archive up to 64 MiB")
    data = path.read_bytes()
    if binding:
        if sha256(data).hexdigest() != binding["digest"]:
            raise ValueError(f"Original digest differs for {binding['name']}")
        return 0, binding["name"], data
    return 0, f"BIN/{path.parent.name}/{path.name}".upper(), data


def load(item):
    package = request("export", [item])
    raw = package["objects.json"]
    doc = json.loads(raw)
    if doc["schema"] != SCHEMA or len(doc["sources"]) != 1:
        raise ValueError("Incompatible BOF3 record schema or source count")
    source = doc["sources"][0]
    if source["name"] != item[1] or source["sha256"] != sha256(item[2]).hexdigest():
        raise ValueError("Unexpected archive identity")
    records = {
        o["record"]["id"]: o for entry in source["entries"] for o in entry["objects"]
    }
    return package, records


def quads(records, mesh_id):
    mesh = records.get(mesh_id)
    if not mesh or mesh["geometry"]["kind"] != "mesh":
        raise ValueError(f"Unknown mesh {mesh_id}")
    ids = [
        edge["target"]
        for edge in mesh["record"]["dependencies"]
        if edge["kind"] == "mesh-quad"
    ]
    if len(ids) != mesh["geometry"]["count"] or any(i not in records for i in ids):
        raise ValueError(f"Missing geometry for {mesh_id}")
    return [records[i] for i in ids]


def point(x, y, z):
    return x / UNIT, -y / UNIT, -z / UNIT


def placements(records, mesh_id):
    return [
        obj
        for obj in records.values()
        if obj["geometry"]["kind"] == "placement"
        and any(
            d["kind"] == "mesh" and d["target"] == mesh_id
            for d in obj["record"]["dependencies"]
        )
    ]


def locations(records, mesh_id):
    result = {}
    for obj in placements(records, mesh_id):
        g = obj["geometry"]
        xy = [v / 65536 for v in g["position_q16"]]
        result.setdefault(
            (*xy, g["direction"]),
            dict(id=obj["record"]["id"], direction=g["direction"], xy=xy),
        )
    return list(result.values())


def placement_transform(item, records, mesh_id, placement):
    if not any(o["record"]["id"] == placement for o in placements(records, mesh_id)):
        raise ValueError("Placement does not reference this mesh")
    query = json.dumps({"source": item[1], "anchor": placement}).encode()
    response = json.loads(request("query", [item], query)["anchor.json"])
    if (
        response["schema"] != SCHEMA
        or response["record"] != placement
        or response["source_sha256"] != sha256(item[2]).hexdigest()
    ):
        raise ValueError("Unexpected placement source")
    anchor = response["anchor"]
    return point(*anchor["translation"]), -tau * anchor["yaw_4096"] / 4096


def face(i):
    return tuple(4 * i + j for j in ORDER)


def page_key(row):
    deps = row["record"]["dependencies"]
    return tuple(
        next((d["target"] for d in deps if d["kind"] == kind), None)
        for kind in ("texture", "palette")
    )


def page(item, row):
    import numpy as np

    adapter, reason = object_adapter()
    if not adapter:
        raise ValueError(reason)
    query = json.dumps({"source": item[1], "material": row["record"]["id"]}).encode()
    try:
        out = adapter.request("query", [item], query)
    except ValueError as exc:
        if exc.args and exc.args[0] == 3:
            return None
        raise ValueError(
            f"AREA material query failed. Check the BOF3 adapter version. {exc}"
        ) from exc
    indices = np.frombuffer(out["area/indices.u8"], dtype=np.uint8).reshape(256, 256)
    palettes = np.frombuffer(out["area/palettes.le16"], dtype="<u2").reshape(16, 16)
    if indices.max() > 15:
        raise ValueError("Expected four-bit AREA indices")
    return indices, palettes


def make_material(label, data, bank, created):
    import bpy
    import numpy as np

    mat = bpy.data.materials.new(label)
    created.append(mat)
    if data is None:
        mat.diffuse_color = (1, 0, 1, 1)
        mat["bof3_missing"] = True
        return mat
    indices, palettes = data
    words = palettes[bank][indices[::-1]]
    rgba = np.empty((256, 256, 4), dtype=np.float32)
    for channel in range(3):
        rgba[:, :, channel] = ((words >> (5 * channel)) & 31) / 31
    rgba[:, :, 3] = words != 0
    image = bpy.data.images.new(label, 256, 256, alpha=True, float_buffer=True)
    created.append(image)
    packed = indices[:, ::2] | (indices[:, 1::2] << 4)
    image["bof3_page"] = (packed.tobytes() + palettes[bank].tobytes()).hex()
    image.pixels.foreach_set(rgba.ravel())
    image.update()
    image.pack()
    mat["bof3_palette"] = bank
    mat.diffuse_color = (1, 1, 1, 1)
    mat.use_nodes = True
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.interpolation = "Closest"
    texture.location = (-400, 300)
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "PSX UV"
    uv.location = (-660, 300)
    tree.links.new(uv.outputs[0], texture.inputs["Vector"])
    tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    tree.links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])
    tree.nodes.active = texture
    return mat


def bind_materials(mesh, item, rows):
    import bpy

    banks = mesh.attributes.get("psx_palette")
    if (
        not banks
        or banks.domain != "FACE"
        or banks.data_type != "INT"
        or len(rows) != len(mesh.polygons)
    ):
        raise ValueError("Restore the source faces and palette attribute")
    pages = {}
    slots = {}
    assignments = []
    missing = 0
    created = []
    old = list(mesh.materials)
    previous = [p.material_index for p in mesh.polygons]
    try:
        for row, attr in zip(rows, banks.data, strict=True):
            bank = attr.value
            if not 0 <= bank < 16:
                raise ValueError("AREA palette must be 0 through 15")
            key = page_key(row)
            if key not in pages:
                pages[key] = page(item, row) if all(key) else None
            data = pages[key]
            if data is None:
                missing += 1
            slot = (key, bank)
            if slot not in slots:
                label = (
                    f"{Path(item[1]).stem} CLUT {bank}"
                    if data is not None
                    else "Missing AREA upload"
                )
                slots[slot] = (len(slots), make_material(label, data, bank, created))
            assignments.append(slots[slot][0])
        mesh.materials.clear()
        for _, mat in slots.values():
            mesh.materials.append(mat)
        for poly, index in zip(mesh.polygons, assignments, strict=True):
            poly.material_index = index
        mesh.update()
    except Exception:
        if list(mesh.materials) != old:
            mesh.materials.clear()
            for material in old:
                mesh.materials.append(material)
            for poly, index in zip(mesh.polygons, previous, strict=True):
                poly.material_index = index
        for block in created:
            if block.users == 0:
                if isinstance(block, bpy.types.Material):
                    bpy.data.materials.remove(block)
                else:
                    bpy.data.images.remove(block)
        raise
    return missing


def refresh(obj, bank=None):
    if obj.mode != "OBJECT":
        raise ValueError("Return to Object Mode to refresh AREA materials")
    binding = json.loads(obj["bof3_source"])
    item = original(binding["path"], binding)
    package, records = load(item)
    if sha256(package["objects.json"]).hexdigest() != binding["manifest"]:
        raise ValueError("Source interpretation changed. Reimport before refreshing")
    rows = quads(records, binding["mesh"])
    changes(obj.data, rows)
    mesh = obj.data
    banks = mesh.attributes["psx_palette"]
    selected = {}
    if bank is not None:
        selected = {
            face.index: banks.data[face.index].value
            for face in mesh.polygons
            if face.select
        }
        if not selected:
            raise ValueError("Select AREA faces in Edit Mode first")
        for i in selected:
            banks.data[i].value = bank
    try:
        obj["bof3_unresolved_faces"] = bind_materials(mesh, item, rows)
    except Exception:
        for i, old in selected.items():
            banks.data[i].value = old
        raise


def create(context, path, selector, entry, digest="", placement=""):
    import bpy

    item = original(path)
    if digest and sha256(item[2]).hexdigest() != digest:
        raise ValueError("Archive changed since inspection")
    package, records = load(item)
    hits = [
        id
        for id, o in records.items()
        if o["geometry"]["kind"] == "mesh"
        and o["record"]["binding"]["selector"] == selector
        and (entry < 0 or entry == o["record"]["entry"])
    ]
    if len(hits) != 1:
        raise ValueError(f"Mesh {selector} needs one entry. Matches {hits}")
    mesh_id = hits[0]
    choices = locations(records, mesh_id)
    if not placement and choices:
        if len(choices) != 1:
            raise ValueError("Choose one of the listed mesh locations")
        placement = choices[0]["id"]
    transform = (
        placement_transform(item, records, mesh_id, placement) if placement else None
    )
    rows = quads(records, mesh_id)
    geometry = [o["geometry"] for o in rows]
    name = f"{Path(path).stem} mesh {selector}"
    mesh = bpy.data.meshes.new(name)
    obj = None
    try:
        mesh.from_pydata(
            [point(*v) for q in geometry for v in q["vertices"]],
            [],
            [face(i) for i in range(len(rows))],
        )
        mesh.update()
        uv = mesh.uv_layers.new(name="PSX UV")
        palette = mesh.attributes.new("psx_palette", "INT", "FACE")
        for i, q in enumerate(geometry):
            palette.data[i].value = q["palette"]
            for j, index in enumerate(ORDER):
                u, v = q["uv"][index]
                uv.data[4 * i + j].uv = ((u + 0.5) / 256, 1 - (v + 0.5) / 256)
        for field in ("index", "color_word", "texture_byte", "palette_byte"):
            attr = mesh.attributes.new("psx_source_" + field, "INT", "CORNER")
            for i, row in enumerate(rows):
                samples = row.get("conditional_samples")
                for j, index in enumerate(ORDER):
                    attr.data[i * 4 + j].value = (
                        samples[index][field] if samples else -1
                    )
        obj = bpy.data.objects.new(name, mesh)
        if transform:
            obj.location, obj.rotation_euler.z = transform
            obj["bof3_placement"] = placement
        obj["bof3_source"] = json.dumps(
            {
                "path": str(Path(path).absolute()),
                "name": item[1],
                "digest": sha256(item[2]).hexdigest(),
                "mesh": mesh_id,
                "manifest": sha256(package["objects.json"]).hexdigest(),
            }
        )
        obj["bof3_unresolved_faces"] = bind_materials(mesh, item, rows)
        context.collection.objects.link(obj)
        context.view_layer.objects.active = obj
        obj.select_set(True)
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        raise


def relink(obj, path):
    binding = json.loads(obj["bof3_source"])
    original(path, binding)
    binding["path"] = str(Path(path).absolute())
    obj["bof3_source"] = json.dumps(binding)


def integer(value):
    n = round(value)
    if abs(n - value) > 0.001:
        raise ValueError("Snap edits to whole source units or texture pixels")
    return n


def changes(mesh, rows):
    if len(mesh.polygons) != len(rows) or len(mesh.vertices) != 4 * len(rows):
        raise ValueError("Topology changed. Restore the source quads")
    palette = mesh.attributes.get("psx_palette")
    uv = mesh.uv_layers.get("PSX UV")
    if not palette or not uv or palette.domain != "FACE" or palette.data_type != "INT":
        raise ValueError("Restore the PSX UV layer and palette attribute")
    edits = []
    for i, row in enumerate(rows):
        if tuple(mesh.polygons[i].vertices) != face(i):
            raise ValueError(f"Corner order changed at quad {i}")
        q = row["geometry"]

        def change(field, element, value, old):
            if value != old:
                edits.append(
                    {
                        "record": row["record"]["id"],
                        "field": field,
                        "element": element,
                        "value": value,
                    }
                )

        change("palette", None, palette.data[i].value, q["palette"])
        for j, index in enumerate(ORDER):
            x, y, z = mesh.vertices[4 * i + index].co
            for axis, value, old in zip(
                "xyz",
                (x, -y, -z),
                q["vertices"][index],
                strict=True,
            ):
                change("vertex-" + axis, index, integer(value * UNIT), old)
            u, v = uv.data[4 * i + j].uv
            for axis, value, old in zip("uv", (u, 1 - v), q["uv"][index], strict=True):
                change(axis, index, integer(value * 256 - 0.5), old)
    return edits


def publish(stage, dest):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int

    if rename(-100, os.fsencode(stage), -100, os.fsencode(dest), 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(dest))


def replace(obj, destination, cancelled=lambda: False, required=()):
    dest = Path(destination)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Choose a new output directory")
    if obj.mode != "OBJECT" or obj.modifiers:
        raise ValueError("Use Object Mode without modifiers")
    revision = obj["bof3_source"]
    binding = json.loads(revision)
    item = original(binding["path"], binding)
    package, records = load(item)
    if sha256(package["objects.json"]).hexdigest() != binding["manifest"]:
        raise ValueError("Source interpretation changed. Reimport before exporting")
    rows = quads(records, binding["mesh"])
    edits = changes(obj.data, rows)
    package["edits.json"] = json.dumps(
        {"schema": SCHEMA, "manifest_sha256": binding["manifest"], "edits": edits}
    ).encode()
    args = [item] + [(1, k, v) for k, v in package.items()]
    if cancelled():
        raise ValueError("Export cancelled")
    outputs = request("import", args)
    if set(outputs) != {item[1]}:
        raise ValueError("Unexpected replacement set")
    stage = Path(tempfile.mkdtemp(dir=dest.parent, prefix=".psx-"))
    try:
        path = stage / Path(item[1]).name
        path.write_bytes(outputs[item[1]])
        report = json.loads(
            request(
                "verify",
                args
                + [(2, item[1], path.read_bytes())]
                + [(3, name, b"") for name in required],
            )["verification.json"]
        )
        if not report["accepted"] or report["schema"] != SCHEMA:
            details = report["sources"][item[1]]
            raise ValueError(
                f"BOF3 verification failed for {item[1]} ({details['missing'] or details['mismatch']})"
            )
        (stage / "verification.json").write_text(
            json.dumps(report, indent=2), encoding="utf8"
        )
        if (
            cancelled()
            or revision != obj["bof3_source"]
            or changes(obj.data, rows) != edits
        ):
            raise ValueError("Export cancelled or mesh changed")
        original(binding["path"], binding)
        if (
            sha256(path.read_bytes()).hexdigest()
            != report["sources"][item[1]]["result_sha256"]
        ):
            raise ValueError("Staged archive changed after verification")
        publish(stage, dest)
        return report
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def disc_root():
    override = os.getenv("BOF3_DISC_ROOT")
    if override:
        return Path(override).expanduser()
    config = Path(__file__).with_name("bof3-root.txt")
    if config.is_file():
        return Path(config.read_text().strip())
    return Path(__file__).resolve().parents[2] / "rebof3-simple/out/extracted"


def archives(root):
    root = Path(root)
    folder = root if root.name.upper() == "BIN" else root / "BIN"
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Set BOF3_DISC_ROOT to the extracted disc directory")
    return sorted(
        path
        for directory in folder.iterdir()
        if directory.name.upper().startswith("WORLD")
        and not directory.is_symlink()
        and directory.is_dir()
        for path in directory.iterdir()
        if path.name.upper().startswith("AREA")
        and path.suffix.lower() == ".emi"
        and not path.is_symlink()
        and path.is_file()
    )


def mesh_list(item):
    (source,) = json.loads(request("index", [item])["catalog.json"])["archives"]
    if source["name"] != item[1] or source["sha256"] != sha256(item[2]).hexdigest():
        raise ValueError("Unexpected archive identity")
    records = {o["record"]["id"]: o for e in source["entries"] for o in e["objects"]}
    meshes = []
    for identifier, obj in records.items():
        if obj["geometry"]["kind"] != "mesh":
            continue
        try:
            rows = quads(records, identifier)
        except ValueError:
            continue
        if not rows or any(r["geometry"]["kind"] != "quad" for r in rows):
            continue
        record = obj["record"]
        meshes.append(
            dict(
                selector=record["binding"]["selector"],
                entry=record["entry"],
                quads=len(rows),
                missing=any(not all(page_key(row)) for row in rows),
                placements=locations(records, identifier),
            )
        )
    return sorted(meshes, key=lambda m: (m["selector"], m["entry"]))


def catalog(root, cache_path):
    try:
        cached = json.loads(cache_path.read_text()) if cache_path else {}
        if not isinstance(cached, dict):
            cached = {}
    except (OSError, ValueError):
        cached = {}
    current = {}
    paths = archives(root)
    for i, path in enumerate(paths, 1):
        try:
            item = original(path)
            digest = sha256(item[2]).hexdigest()
            key = item[1] + ":" + digest
            meshes = cached.get(key)
            if not isinstance(meshes, list):
                meshes = mesh_list(item)
            current[key] = meshes
            yield i, len(paths), path, digest, meshes
        except (OSError, ValueError, KeyError):
            yield i, len(paths), path, None, []
    if not cache_path:
        return
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=cache_path.parent, delete=False
        ) as temp:
            json.dump(current, temp)
        os.replace(temp.name, cache_path)
    except OSError:
        pass
