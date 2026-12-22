"""Run local extension ZIPs in a disposable Blender process."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import bpy

assert bpy.app.background and bpy.app.factory_startup
archive = Path(sys.argv[sys.argv.index("--") + 1])
with TemporaryDirectory() as tmp:
    package = Path(tmp) / "psx_obj"
    with ZipFile(archive) as z:
        for name in z.namelist():
            assert Path(name).name == name and name not in (".", "..")
        z.extractall(package)
    for name, digest in json.loads((package / "payload.json").read_bytes()).items():
        assert sha256((package / name).read_bytes()).hexdigest() == digest
    sys.path.insert(0, tmp)
    import psx_obj
    from psx_obj import ui

    assert Path(psx_obj.__file__).parent == package
    assert ui._native
    module, message = ui.object_adapter()
    assert (module is not None) == ("bof3" in archive.name), message
    psx_obj.register()
    out = str(Path(tmp) / "test.tmd")
    assert bpy.ops.export_scene.psx_obj(filepath=out) == {"FINISHED"}
    assert bpy.ops.export_scene.psx_obj(filepath=out, bundle=True) == {"FINISHED"}
    folder = Path(tmp) / "test.models"
    assert (folder / "model.tmd").read_bytes() == Path(out).read_bytes()
    pmd = (folder / "model.pmd").read_bytes()
    assert int.from_bytes(pmd[8:12], "little") == 28 + 52 * 12
    assert (folder / "model.rsd").exists()
    for model in (out, folder / "model.pmd", folder / "model.rsd"):
        assert bpy.ops.import_scene.psx_obj(filepath=str(model)) == {"FINISHED"}
        assert len(bpy.context.object.data.polygons) == 12
    psx_obj.unregister()
    print("Synthetic cube passed", archive.name)
