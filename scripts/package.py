"""Build a locally validated Blender payload from an explicit file list."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = (
    "__init__.py",
    "formats.py",
    "hierarchy.py",
    "document.py",
    "native.py",
    "objects.py",
    "preview.py",
    "vram.py",
    "ui.py",
)
ADAPTER = "_bof3.cpython-311-x86_64-linux-gnu.so"
BRIDGE = "libpsx_bridge.so"


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def licenses(repo):
    workspace = repo / "tools/rust/bof3-objects"
    cargo = [
        "cargo",
        "+1.98.1",
        "metadata",
        "--manifest-path",
        str(workspace / "Cargo.toml"),
        "--locked",
        "--offline",
        "--format-version",
        "1",
        "--filter-platform",
        "x86_64-unknown-linux-gnu",
    ]
    data = json.loads(subprocess.check_output(cargo, cwd=repo))
    deps = {
        n["id"]: [
            d["pkg"]
            for d in n["deps"]
            if any(k["kind"] != "dev" for k in d["dep_kinds"])
        ]
        for n in data["resolve"]["nodes"]
    }
    packages = {p["id"]: p for p in data["packages"]}
    queue = [p["id"] for p in packages.values() if p["name"] == "bof3-objects-capi"]
    used = set()
    while queue:
        key = queue.pop()
        if key in used:
            continue
        used.add(key)
        queue.extend(deps[key])
    for key in sorted(used):
        p = packages[key]
        path = Path(p["manifest_path"]).parent
        licenses = sorted(f for f in path.glob("LICENSE*") if f.is_file())
        if not p["source"]:
            licenses = [
                workspace / "LICENSE"
                if p["name"].startswith("bof3-objects")
                else workspace.parent / "bof3-textures/LICENSE"
            ]
        if not licenses:
            raise ValueError(f"No license for {key}")
        yield f"{p['name']} {p['version']} ({p['license']})\n" + "\n".join(
            f.read_text() for f in licenses
        )


def build(adapter, repo):
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    variant = "bof3" if adapter else "standalone"
    filename = f"psx_obj-0.1.0-linux-x64-{variant}.zip"
    run(
        "cargo",
        "build",
        "--manifest-path",
        "native/Cargo.toml",
        "--locked",
        "--release",
        "--workspace",
    )
    with TemporaryDirectory(dir=dist) as tmp:
        folder = Path(tmp) / "psx_obj"
        folder.mkdir()
        for file in RUNTIME:
            shutil.copyfile(ROOT / "psx_obj" / file, folder / file)
        manifest = (
            (ROOT / "psx_obj/blender_manifest.toml")
            .read_text()
            .replace("[permissions]", 'platforms = ["linux-x64"]\n[permissions]')
        )
        (folder / "blender_manifest.toml").write_text(manifest)
        shutil.copyfile(ROOT / "native/target/release" / BRIDGE, folder / BRIDGE)
        notices = Path("/usr/share/common-licenses/GPL-3").read_text()
        if adapter:
            shutil.copyfile(adapter / ADAPTER, folder / ADAPTER)
            notices += "\n\n" + "\n\n".join(licenses(repo))
        (folder / "LICENSE.txt").write_text(notices)
        hashes = {
            p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())
        }
        (folder / "payload.json").write_text(json.dumps(hashes, indent=2) + "\n")
        archive = Path(tmp) / filename
        run(
            "blender",
            "-b",
            "--factory-startup",
            "--command",
            "extension",
            "build",
            "--source-dir",
            folder,
            "--output-filepath",
            archive,
        )
        run(
            "blender",
            "-b",
            "--factory-startup",
            "--command",
            "extension",
            "validate",
            archive,
        )
        with zipfile.ZipFile(archive) as z:
            if sorted(z.namelist()) != sorted([*hashes, "payload.json"]):
                raise ValueError("Unexpected package files")
            for name, digest in hashes.items():
                if sha256(z.read(name)).hexdigest() != digest:
                    raise ValueError(f"Modified package member {name}")
        archive.replace(dist / filename)
        print(dist / filename)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--repo", type=Path, default=ROOT.parent / "rebof3-simple")
    args = parser.parse_args()
    build(args.adapter, args.repo.resolve())
