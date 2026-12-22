"""Compare Blender AREA edits with a separate managed BOF3 harness process."""

from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psx_obj
from psx_obj import objects

assert bpy.app.background and bpy.app.factory_startup
module, repo = sys.argv[sys.argv.index("--") + 1 :]
repo = Path(repo).resolve()
psx_obj.__path__.append(module)
archive = repo / "out/extracted/BIN/WORLD00/AREA001.EMI"
source = objects.original(archive)


def run(operation, *args):
    result = subprocess.run(
        [repo / "bin/harness", "objects", operation, archive, *args, "--json"],
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        cwd=repo,
        check=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


with TemporaryDirectory() as work:
    root = Path(work)
    package = root / "package"
    run("export", "--output", package)
    native, records = objects.load(source)
    for name, raw in native.items():
        assert (package / name).read_bytes() == raw
    manifest = json.loads(native["objects.json"])
    consumers = manifest["links"]["consumers"]
    mesh = next(
        o
        for o in records.values()
        if o["geometry"]["kind"] == "mesh"
        and any(
            len(consumers[d["target"]]) > 1
            for d in o["record"]["dependencies"]
            if d["kind"] == "mesh-quad"
        )
    )
    record = mesh["record"]
    rows = objects.quads(records, record["id"])
    shared = next(
        i for i, o in enumerate(rows) if len(consumers[o["record"]["id"]]) > 1
    )
    places = objects.locations(records, record["id"])
    obj = objects.create(
        bpy.context,
        archive,
        record["binding"]["selector"],
        record["entry"],
        placement=places[0]["id"] if places else "",
    )
    entry = manifest["sources"][0]["entries"][rows[shared]["record"]["entry"]]
    assert entry["unresolved"]
    offset = entry["offset"] + rows[shared]["record"]["offset"]
    expected = bytearray(source[2])
    for case in ("unchanged", "edited", "textured"):
        if case == "edited":
            obj.data.vertices[4 * shared].co.x += 0.01
            x = int.from_bytes(expected[offset + 2 : offset + 4], "little", signed=True)
            expected[offset + 2 : offset + 4] = (x + 1).to_bytes(
                2, "little", signed=True
            )
        elif case == "textured":
            obj.data.attributes["psx_palette"].data[shared].value ^= 1
            uv = obj.data.uv_layers["PSX UV"].data[4 * shared].uv
            uv.x = ((expected[offset + 32] ^ 1) + 0.5) / 256
            uv.y = 1 - ((expected[offset + 33] ^ 1) + 0.5) / 256
            objects.refresh(obj)
            for delta in (0, 32, 33):
                expected[offset + delta] ^= 1
        dest = root / case
        report = objects.replace(obj, dest)
        edits = objects.changes(obj.data, rows)
        fields = {
            "unchanged": [],
            "edited": ["vertex-x"],
            "textured": ["palette", "vertex-x", "u", "v"],
        }
        assert [edit["field"] for edit in edits] == fields[case]
        path = package / "edits.json"
        document = json.loads(path.read_bytes())
        document["edits"] = edits
        path.write_text(json.dumps(document))
        candidate = root / ("harness-" + case)
        assert run("import", "--package", package, "--output", candidate) == report
        assert run("verify", "--package", package, "--candidate", candidate) == report
        output = (dest / archive.name).read_bytes()
        assert output == (candidate / source[1]).read_bytes()
        assert output == expected
        for gap in entry["unresolved"]:
            span = slice(entry["offset"] + gap["start"], entry["offset"] + gap["end"])
            assert output[span] == source[2][span]
        print("Qualified AREA cross-client comparison passed", case)
