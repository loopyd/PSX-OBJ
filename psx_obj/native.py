"""Generic native operations. Importing this module loads no binary."""

from struct import Struct
from ctypes import (
    POINTER,
    CDLL,
    c_char_p,
    c_void_p,
    create_string_buffer,
    c_size_t,
    c_int64,
    c_uint16,
    c_uint32,
    c_int32,
)
from pathlib import Path


class Native:
    def __init__(self, library: Path):
        lib = CDLL(str(library.resolve(strict=True)))
        lib.psx_obj_abi_version.argtypes = []
        lib.psx_obj_abi_version.restype = c_uint32
        version = lib.psx_obj_abi_version()
        if version != 1:
            raise RuntimeError(f"PSX-OBJ needs native ABI 1, received {version}")
        lib.psx_obj_v1_signature.argtypes = [c_uint32]
        lib.psx_obj_v1_signature.restype = c_uint32
        lib.psx_obj_v1_blend.argtypes = [c_uint32, c_uint16, c_uint16]
        lib.psx_obj_v1_blend.restype = c_int32
        lib.psx_obj_v1_inspect.argtypes = [c_char_p, c_size_t]
        lib.psx_obj_v1_inspect.restype = c_int64
        lib.psx_obj_v1_camera.argtypes = [
            c_char_p,
            c_size_t,
            c_uint16,
            POINTER(c_uint16),
            c_size_t,
        ]
        lib.psx_obj_v1_camera.restype = c_int32
        self._lib = lib

    def hierarchy(self, data):
        return self._records(self._lib.psx_obj_v1_hierarchy, data, "HMD")

    def standalone(self, data):
        raw = self._records(self._lib.psx_obj_v1_standalone, data, "flat TMD")
        files = {"model.tmd": data}
        pos = 0
        for name in ("model.pmd", "model.rsd", "model.ply", "model.mat"):
            (size,) = Struct("<I").unpack_from(raw, pos)
            pos += 4
            files[name] = raw[pos : pos + size]
            pos += size
        if pos != len(raw):
            raise ValueError("Invalid companion payload")
        return files

    def rsd(self, files):
        from .formats import Model, read

        payload = bytearray()
        for name, data in files.items():
            encoded = name.encode()
            payload.extend(Struct("<II").pack(len(encoded), len(data)))
            payload.extend(encoded)
            payload.extend(data)
        raw = self._records(self._lib.psx_obj_v1_rsd, bytes(payload), "RSD")
        vertices, faces = read(raw, 0, "II")
        model = Model()
        pos = 8
        for _ in range(vertices):
            model.vertices.append(read(raw, pos, "3d"))
            pos += 24
        for _ in range(faces):
            size = raw[pos]
            indices = read(raw, pos + 1, f"{size}I")
            pos += 1 + 4 * size
            model.polygon(indices, raw[pos : pos + 3])
            pos += 3
        if pos != len(raw):
            raise ValueError("Invalid RSD payload")
        return [model]

    def tod(self, data):
        from .formats import motion, read

        raw = self._records(self._lib.psx_obj_v1_tod, data, "TOD")

        def frames():
            pos = 2
            while pos < len(raw):
                tick, count, size = read(raw, pos, "III")
                pos += 12
                if pos + size > len(raw):
                    raise ValueError("Invalid TOD payload")
                yield tick, count, raw[pos : pos + size]
                pos += size

        return motion(read(raw, 0, "H")[0], frames())

    def mesh(self, data):
        from .formats import Model, Packet, read

        result = self._records(self._lib.psx_obj_v1_mesh, data, "mesh")
        pos = 0

        def take(fmt):
            nonlocal pos
            layout = Struct("<" + fmt)
            value = layout.unpack_from(result, pos)
            pos += layout.size
            return value

        models = []
        while pos < len(result):
            points, faces, scale = take("IIi")
            model = Model(exponent=scale)
            model.offsets = list(take(f"{points}I"))
            model.vertices = [read(data, at, "3h") for at in model.offsets]
            for _ in range(faces):
                at, size, flags, mode, nv, nn, nc, nt = take("II6B")
                face = take(f"{nv}I")
                normals = [take("H3h") for _ in range(nn)]
                colors = tuple(take("4B")[:3] for _ in range(nc))
                texture = tuple(take("BBH") for _ in range(nt))
                model.polygon(face, colors[0] if colors else (128, 128, 128))
                model.packets.append(
                    Packet(
                        at,
                        flags,
                        mode,
                        texture,
                        colors if data[0] == 65 else (),
                        tuple(n[0] for n in normals),
                        tuple(n[1:] for n in normals),
                        size,
                    )
                )
            models.append(model)
        return models

    @staticmethod
    def _records(fn, data, kind):
        fn.argtypes = [c_char_p, c_size_t, c_void_p, c_size_t]
        fn.restype = c_int64
        size = fn(data, len(data), None, 0)
        if not 0 < size <= 32 << 20:
            raise ValueError(f"Invalid or unsupported {kind} streams")
        out = create_string_buffer(size)
        if fn(data, len(data), out, size) != size:
            raise ValueError(f"Inconsistent {kind} result")
        return out.raw

    def tim(self, data):
        fn = self._lib.psx_obj_v1_tim
        fn.argtypes = [c_char_p, c_size_t, POINTER(c_uint16)]
        fn.restype = c_int32
        info = (c_uint16 * 9)()
        if fn(data, len(data), info):
            raise ValueError("Invalid TIM or unsupported depth")
        return tuple(info)

    def frame(self, rows, sky, page):
        import numpy as np
        from math import floor

        def channel(c):
            return max(0, min(255, round(255 * c)))

        def texel(value):
            if not 0 <= value <= 1:
                raise ValueError("Keep camera UVs within one texture page")
            return min(255, floor(256 * value))

        background = sum((channel(c) >> 3) << (5 * i) for i, c in enumerate(sky))
        if len(rows) > 100000:
            raise ValueError("Camera preview supports up to 100000 triangles")
        packet = Struct("<6h10B")
        data = bytearray()
        pages = {}
        uploads = bytearray()
        width = 0
        for _, points, color, name, uv in rows:
            coords = [c for x, y in points for c in (x, 240 - y)]
            if any(c < -32768 or c > 32767 for c in coords):
                raise ValueError("Projected coordinates exceed the screen packet range")
            if name:
                if name not in pages:
                    raw = page(name)
                    width += 64 if raw[0] == 4 else 256
                    if width > 1024:
                        raise ValueError(
                            "Camera texture budget exceeded (1024 VRAM words per row)"
                        )
                    pages[name] = len(pages)
                    uploads.extend(raw)
                slot = pages[name]
                rgb = [max(0, min(255, round(128 * c))) for c in color]
                texels = [v for x, y in uv for v in (texel(x), 255 - texel(y))]
            else:
                slot = 255
                rgb = list(map(channel, color))
                texels = [0] * 6
            data.extend(packet.pack(*coords, *rgb, slot, *texels))
        payload = bytes([len(pages)]) + uploads + data
        words = np.empty((240, 320), dtype=np.uint16)
        if self._lib.psx_obj_v1_camera(
            payload,
            len(payload),
            background,
            words.ctypes.data_as(POINTER(c_uint16)),
            words.size,
        ):
            raise ValueError("Invalid camera packets or texture uploads")
        return words

    def inspect(self, data: bytes) -> str:
        if not isinstance(data, bytes):
            raise TypeError("Expected immutable bytes")
        code = self._lib.psx_obj_v1_inspect(data, len(data))
        if code in (-(1 << 63), -(1 << 63) + 1):
            raise ValueError(
                "HMD coordinate cycle" if code == -(1 << 63) else "HMD primitive cycle"
            )
        if code < 0:
            raise ValueError(
                f"Invalid or ambiguous binary structure at byte {-1 - code}"
            )
        return {65: ".tmd", 66: ".pmd", 80: ".hmd", 81: ".tod"}[code]

    def signature(self, data: bytes) -> str:
        """Return a header hint only. HMD and TOD share a signature."""
        if len(data) < 4:
            raise ValueError("Expected a four-byte header")
        code = self._lib.psx_obj_v1_signature(int.from_bytes(data[:4], "little"))
        if not code:
            raise ValueError("Unknown binary signature")
        return {65: "TMD", 66: "PMD", 80: "HMD/TOD"}[code]

    def blend(self, mode: int, background: int, foreground: int) -> int:
        if not 0 <= mode <= 0xFFFFFFFF or any(
            not 0 <= word <= 65535 for word in (background, foreground)
        ):
            raise ValueError("Argument outside native range")
        result = self._lib.psx_obj_v1_blend(mode, background, foreground)
        if result < 0:
            raise ValueError("Expected blend mode 0 through 3")
        return result


def object_adapter():
    """Return the optional adapter and a panel-ready compatibility message."""
    from importlib import import_module

    try:
        module = import_module("._bof3", __package__)
        version = module.abi_version()
        if version != 1:
            return None, f"BOF3 needs ABI 1, found {version}"
        if not callable(getattr(module, "request", None)):
            return None, "BOF3 module lacks the request interface"
        return module, "BOF3 objects"
    except ModuleNotFoundError:
        return None, "BOF3 adapter unavailable"
    except (ImportError, AttributeError, OSError, RuntimeError) as exc:
        return None, f"BOF3 incompatible module ({exc})"
