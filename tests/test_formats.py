from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from psx_obj import formats as f

points = [(0, 0, 0), (100, 0, 0), (0, -100, 0)]
red = (255, 0, 0)


class FormatTests(unittest.TestCase):
    def test_tmd(self):
        model = f.Model(points, [(0, 1, 2)], [red])
        data = f.encode_tmd(model, [(0, 0, -4096)])
        self.assertEqual(
            data[72:], bytes.fromhex("04 03 00 20 ff 00 00 20 0000 0000 0200 0100")
        )
        self.assertEqual(f.tmd(data), [model])
        for i in range(len(data)):
            with self.assertRaises(ValueError):
                f.tmd(data[:i])

    def test_pmd(self):
        packet = pack("<I4B12x", 0, *red, 32)
        verts = b"".join(pack("<3h2x", *p) for p in points)
        for shared in [False, True]:
            header = pack(
                "<6IHH", 66, 24, 80 if shared else 0, 1, 1, 24, 1, 12 if shared else 4
            )
            refs = pack("<3I", 0, 8, 16) if shared else b""
            data = header + packet * 2 + refs + verts
            self.assertEqual(f.pmd(data), [f.Model(points, [(0, 2, 1)], [red])])
            with self.assertRaises(ValueError):
                f.pmd(data[:-1])

    def test_hmd_and_tod_collision(self):
        data = pack("<8I", 80, 1, 7, 3, 0, 0, 0, 0)
        self.assertEqual(f.hmd(data), (28, (0, 0, 0)))
        with self.assertRaises(ValueError):
            f.tod(data)

    def test_tod(self):
        data = pack("<BBHIHHIHBB3i", 80, 0, 2, 1, 6, 1, 0, 5, 0x81, 4, -5, 10, 1)
        self.assertEqual(
            f.tod(data), (2, 0, [(0, 5, {"location": (-5, 10, 1)})], set())
        )
        for invalid in (
            data[:-1],
            data[:18] + b"\x91" + data[19:],
            data[:19] + b"\0" + data[20:],
        ):
            with self.assertRaises(ValueError):
                f.tod(invalid)

    def test_rsd(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "tri.rsd"
            path.write_text("@RSD940102\nPLY=a.ply\nMAT=a.mat\nNTEX=0")
            (path.parent / "a.ply").write_text(
                "@PLY940102\n3 1 1\n0 0 0\n100 0 0\n0 -100 0\n0 0 -1\n0 0 2 1 0 0 0 0 0"
            )
            (path.parent / "a.mat").write_text("@MAT940801\n1\n0 0 F C 255 0 0")
            self.assertEqual(f.rsd(path), [f.Model(points, [(0, 1, 2)], [red])])
            path.write_text("@RSD940102\nPLY=../outside.ply")
            with self.assertRaises(ValueError):
                f.rsd(path)
