"""Check a local PCSX-Redux GPU mission before comparing its packet replay."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
from struct import pack
import subprocess
from tempfile import TemporaryDirectory


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verified(root):
    receipt = json.loads((root / "receipt.json").read_bytes())
    require(
        receipt["schema"] == "psx.runtime-session/v2" and receipt["status"] == "passed",
        "unsuccessful session",
    )
    require(
        receipt["mission"]["name"] == "gpu"
        and receipt["arguments"]["ACTION"] == "capture",
        "expected GPU capture",
    )
    require(
        receipt["origin"]["state_sha256"] == receipt["inputs"]["file:STATE"]["sha256"],
        "origin mismatch",
    )
    for entry in receipt["inputs"].values():
        with Path(entry["path"]).open("rb") as stream:
            require(
                file_digest(stream, "sha256").hexdigest() == entry["sha256"],
                "changed mission input",
            )
    digests = {}
    for item in receipt["completion"]["captures"]:
        name = item["path"]
        require(Path(name).name == name and name not in digests, "invalid member")
        path = root / name
        require(
            not path.is_symlink() and path.stat().st_size == item["bytes"] <= 64 << 20,
            "invalid capture extent",
        )
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        require(digest == item["sha256"], f"capture mismatch {name}")
        digests[name] = digest
    required = {
        "commands.bin",
        "initial-vram.bin",
        "final-vram.bin",
        "final-screen.bin",
        "final-screen.json",
        "ingress.json",
        "video.json",
    }
    require(required <= digests.keys(), "incomplete evidence")
    video = json.loads((root / "video.json").read_bytes())
    require(
        all(video[k] for k in ("success", "native_complete", "decoded_complete")),
        "incomplete GPU capture",
    )
    ingress = json.loads((root / "ingress.json").read_bytes())
    require(
        ingress["complete"] and ingress["packet_count"] == len(ingress["packets"]),
        "incomplete packets",
    )
    packets = ingress["packets"]
    commands = b"".join(
        pack("<I", w) for p in packets if p["port"] == "gp0" for w in p["raw"]
    )
    require(
        commands and sha256(commands).hexdigest() == digests["commands.bin"],
        "empty or inconsistent GP0 stream",
    )
    display = None
    mode = None
    for packet in packets:
        if packet["port"] == "gp0":
            continue
        require(
            packet["port"] == "gp1"
            and packet["kind"] in ("display-start", "display-mode", "dma"),
            "unsupported GPU state transition",
        )
        if packet["kind"] == "display-start":
            display = packet["position"]
        if packet["kind"] == "display-mode":
            mode = packet["raw"][0]
    screen = json.loads((root / "final-screen.json").read_bytes())
    require(
        display
        and mode == 0x08000001
        and screen["format"] == "psx-bgr555-le"
        and (screen["width"], screen["height"]) == (320, 240),
        "expected NTSC 320x240 progressive",
    )
    require(
        0 <= display["x"] <= 704 and 0 <= display["y"] <= 272, "invalid display origin"
    )
    return {
        "session": video["identity"],
        "vsyncs": video["frames"],
        "packets": len(packets),
        "emulator_revision": receipt["emulator"]["revision"],
        "binary": receipt["emulator"]["binary_sha256"],
        "elapsed_seconds": receipt["elapsed_seconds"],
        "display": display,
        "inputs": {k: v["sha256"] for k, v in receipt["inputs"].items()},
        "captures": digests,
        "profile": "NTSC 320x240 progressive",
        "hardware": "unverified",
        "scope": "Captured GP0 commands and initial VRAM only. Prior state edits may be present.",
    }


def replay(root, binary):
    result = verified(root)
    with TemporaryDirectory() as work:
        path = Path(work) / "surface.bin"
        run = subprocess.run([binary, root, path], capture_output=True, text=True)
        result["trace"] = run.stdout.splitlines()
        if not path.exists():
            return result | {"status": "unverified", "reason": run.stderr.strip()}
        surface = path.read_bytes()
    expected = (root / "final-vram.bin").read_bytes()
    require(len(surface) == len(expected) == 1048576, "invalid VRAM")
    x, y = result["display"]["x"], result["display"]["y"]
    screen = b"".join(
        surface[i * 2048 + x * 2 : i * 2048 + x * 2 + 640] for i in range(y, y + 240)
    )
    result["vram_equal"] = surface == expected
    result["display_equal"] = screen == (root / "final-screen.bin").read_bytes()
    result["status"] = (
        "pass"
        if run.returncode == 0 and result["vram_equal"] and result["display_equal"]
        else "fail"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("captures", nargs="+", type=Path)
    args = parser.parse_args()
    binary = Path(__file__).resolve().parents[1] / "native/target/release/gp0-replay"
    reports = []
    for folder in args.captures:
        try:
            report = replay(folder, binary)
        except (KeyError, ValueError, OSError, TypeError, IndexError) as exc:
            report = {
                "session": folder.name,
                "status": "unverified",
                "reason": str(exc),
            }
        reports.append(report)
        print(report["session"], report["status"], report.get("reason", ""))
    with args.output.open("x") as stream:
        json.dump(reports, stream, sort_keys=True, indent=2)
        stream.write("\n")
    return int(any(r["status"] != "pass" for r in reports))


if __name__ == "__main__":
    raise SystemExit(main())
