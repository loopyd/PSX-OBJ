"""Compare local little-endian RGB555 surfaces using explicit capture metadata."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import iter_unpack

STATE = (
    "frame",
    "field",
    "camera",
    "draw",
    "vram",
    "region",
    "width",
    "height",
    "tick",
)
ORIGINS = ("synthetic", "emulator", "hardware")


def load(path, origin):
    meta = json.loads(path.read_text())
    if not isinstance(meta, dict) or meta.get("origin") != origin:
        raise ValueError(f"Expected {origin} capture")
    for field in ("camera", "draw", "vram", "source", "file", "producer"):
        if not isinstance(meta.get(field), str) or not meta[field].strip():
            raise ValueError(f"Missing {field}")
    for field in ("frame", "tick", "width", "height"):
        if type(meta.get(field)) is not int or meta[field] < 0:
            raise ValueError(f"Invalid {field}")
    if meta.get("field") not in ("even", "odd", "progressive") or meta.get(
        "region"
    ) not in ("NTSC", "PAL"):
        raise ValueError("Unknown field or region")
    if not 1 <= meta["width"] <= 1024 or not 1 <= meta["height"] <= 512:
        raise ValueError("Invalid dimensions")
    size = meta["width"] * meta["height"] * 2
    with (path.parent / meta["file"]).open("rb") as stream:
        data = stream.read(size + 1)
    if len(data) != size:
        raise ValueError("Unexpected surface length")
    digest = sha256(data).hexdigest()
    if meta.get("sha256") != digest:
        raise ValueError("Capture digest mismatch")
    return meta, data


def unverified(reason):
    return {"status": "unverified", "reason": reason}


def compare(reference, path, origin, output):
    if path is None:
        return unverified(f"No local {origin} capture")
    expected, a = reference
    try:
        actual, b = load(path, origin)
    except (OSError, ValueError) as exc:
        return unverified(str(exc))
    result = {"capture": actual}
    mismatch = [k for k in (*STATE, "source") if expected[k] != actual[k]]
    if mismatch:
        return result | unverified("Incompatible " + ", ".join(mismatch))
    tolerance = 0
    if origin == "hardware":
        tolerance = actual.get("tolerance")
        conversion = actual.get("conversion")
        if (
            type(tolerance) is not int
            or not 0 <= tolerance <= 31
            or not isinstance(conversion, str)
            or not conversion.strip()
        ):
            return result | unverified("Declare hardware conversion and RGB5 tolerance")
    diff = bytearray()
    count = 0
    for i, ((left,), (right,)) in enumerate(
        zip(iter_unpack("<H", a), iter_unpack("<H", b), strict=True)
    ):
        delta = [
            abs(((left >> shift) & 31) - ((right >> shift) & 31))
            for shift in (0, 5, 10)
        ]
        mask = (left ^ right) & 0x8000
        if max(delta) > tolerance or mask:
            if not count:
                result["first"] = {
                    "x": i % actual["width"],
                    "y": i // actual["width"],
                    "reference": left,
                    "observed": right,
                    "attribution": "unknown",
                }
            count += 1
        diff.extend([255] * 3 if mask else [min(255, d * 32) for d in delta])
    if count:
        image = output / (origin + ".ppm")
        with image.open("xb") as f:
            f.write(f"P6\n{actual['width']} {actual['height']}\n255\n".encode())
            f.write(diff)
        result["difference"] = image.name
    return result | {
        "status": "fail" if count else "pass",
        "pixels_outside_tolerance": count,
    }


def run(reference, output, captures, archive=None):
    output.mkdir()
    ref = load(reference, "reference")
    report = {"reference": ref[0], "original": unverified("No local original archive")}
    qualified = False
    if archive:
        try:
            with archive.open("rb") as stream:
                from hashlib import file_digest

                digest = file_digest(stream, "sha256").hexdigest()
            qualified = digest == ref[0]["source"]
            report["original"] = {
                "sha256": digest,
                "status": "pass" if qualified else "fail",
            }
        except OSError as exc:
            report["original"] = unverified(str(exc))
    for origin in ORIGINS:
        report[origin] = (
            compare(ref, captures.get(origin), origin, output)
            if qualified or origin == "synthetic"
            else unverified("Missing or mismatched local original")
        )
    (output / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    for name in (*ORIGINS, "archive"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    report = run(args.reference, args.output, vars(args), args.archive)
    print(json.dumps(report, indent=2))
    return int(any(report[k]["status"] == "fail" for k in (*ORIGINS, "original")))


if __name__ == "__main__":
    raise SystemExit(main())
