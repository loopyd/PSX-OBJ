import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.compare import run


class Captures(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "fixture"
        self.archive.write_bytes(b"fixture")
        self.ref = self.capture("reference")

    def capture(self, origin, data=bytes(8), **kwargs):
        raw = self.root / (origin + ".rgb555")
        raw.write_bytes(data)
        meta = dict(
            origin=origin,
            file=raw.name,
            frame=1,
            tick=1,
            region="NTSC",
            field="even",
            camera="a",
            draw="b",
            vram="c",
            width=2,
            height=2,
            producer="test",
            source=sha256(self.archive.read_bytes()).hexdigest(),
            sha256=sha256(data).hexdigest(),
        )
        path = raw.with_suffix(".json")
        path.write_text(json.dumps(meta | kwargs))
        return path

    def test_one_bit(self):
        out = self.root / "diff"
        r = run(
            self.ref,
            out,
            {"emulator": self.capture("emulator", bytes(6) + b"\x20\0")},
            self.archive,
        )
        self.assertEqual(
            r["emulator"]["first"],
            dict(x=1, y=1, reference=0, observed=32, attribution="unknown"),
        )
        self.assertEqual(r["emulator"]["status"], "fail")
        self.assertTrue((out / "emulator.ppm").read_bytes().endswith(b"\0\x20\0"))

    def test_independent(self):
        r = run(
            self.ref,
            self.root / "independent",
            {"emulator": self.capture("emulator")},
            self.archive,
        )
        self.assertEqual(
            [r[k]["status"] for k in ("original", "emulator", "hardware")],
            ["pass", "pass", "unverified"],
        )
        r = run(
            self.ref, self.root / "synthetic", {"synthetic": self.capture("synthetic")}
        )
        self.assertEqual(r["synthetic"]["status"], "pass")
        self.assertEqual(r["emulator"]["status"], "unverified")

    def test_state_and_tolerance(self):
        for k, value in (("field", "odd"), ("vram", "d")):
            r = run(
                self.ref,
                self.root / k,
                {"emulator": self.capture("emulator", **{k: value})},
                self.archive,
            )
            self.assertEqual(r["emulator"]["status"], "unverified")
            self.assertIn(k, r["emulator"]["reason"])
        hw = self.capture(
            "hardware", bytes(7) + b"\x04", conversion="RGB5 fixture", tolerance=1
        )
        r = run(self.ref, self.root / "converted", {"hardware": hw}, self.archive)
        self.assertEqual(r["hardware"]["status"], "pass")
        self.archive.write_bytes(b"changed")
        r = run(self.ref, self.root / "stale", {"hardware": hw}, self.archive)
        self.assertEqual(r["original"]["status"], "fail")
        self.assertEqual(r["hardware"]["status"], "unverified")
