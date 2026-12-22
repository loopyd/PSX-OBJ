"""Use Blender's embedded Python to exercise the standalone native library."""

from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from psx_obj.native import Native

root = Path(__file__).resolve().parents[1]

assert bpy.app.background and bpy.app.factory_startup
native = Native(root / "native/target/release/libpsx_bridge.so")
for invalid in (4, -1, 2**32):
    try:
        native.blend(invalid, 12, 8)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid mode accepted")
    assert native.blend(0, 12, 8) == 10
assert native.signature(bytes([80, 0, 0, 0])) == "HMD/TOD"
assert native.signature(bytes([65, 0, 0, 0])) == "TMD"
print("Native ABI 1 passed", bpy.app.version_string, sys.version.split()[0])
