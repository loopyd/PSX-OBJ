# Native development

Run these commands from the PSX-OBJ repository root on Linux x86-64 with Rust 1.98 or newer and Blender 5.0.

```sh
cargo build --manifest-path native/Cargo.toml --workspace --locked --release
cargo fmt --manifest-path native/Cargo.toml --all --check
cargo clippy --manifest-path native/Cargo.toml --workspace --all-targets --locked -- -D warnings
cargo test --manifest-path native/Cargo.toml --workspace --locked
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/native_smoke.py
```

The smoke test loads the release shared library through Python's standard ctypes interface. It checks ABI 1, rejects invalid blend modes, then issues valid requests in the same process. The library exposes header hints, binary table inspection and RGB555 blend arithmetic. A header alone cannot distinguish HMD from TOD.

The importer uses native table inspection when libpsx_bridge.so sits beside ui.py. Otherwise it uses the Python readers. The Blender smoke test exercises both paths after a release build. This local build does not install a Blender extension or require a BOF3 checkout. The BOF3 Cython module has a separate interface.

## Optional BOF3 module

Build the position-independent archive with the companion repository's `bof3-objects-capi` instructions. The module needs Cython 3, a C compiler and the headers for Blender's Python version. Set `PYTHON` to the matching interpreter, `BOF3` to the rebof3-simple root and `LIB` to the directory containing the release archive.

```sh
header="$BOF3/tools/rust/bof3-objects/crates/bof3-objects-capi/include"
sh native/adapter/build.sh "$header" "$LIB/libbof3objects.a" "$PYTHON" dist/adapter
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/adapter_smoke.py -- "$PWD/dist/adapter" "$BOF3/out/extracted/BIN/WORLD00/AREA001.EMI" "$BOF3/out/extracted/BIN/WORLD00/AREA024.EMI"
```

The adapter accepts immutable input bytes and keeps them alive for sizing and execution. It retries once after a capacity error, starting from a fresh count query. The default limit is 256 MiB of output payloads. Only the Python initializer is exported. Copy the resulting extension module beside `ui.py` to enable the optional interface.

## Camera inputs

`psx_obj_v1_camera` accepts one page count byte, followed by that many page records and then triangles. Each page begins with a depth byte. Depth 4 carries 32,768 packed bytes, low nibble first, and 16 little-endian palette words. Depth 16 carries 65,536 direct little-endian words. The camera places pages side by side at VRAM row 256 and CLUTs at row 240. The combined page width may use up to 1024 words. Page coordinates use the top-left origin.

Each 22-byte triangle stores three signed little-endian XY pairs, three color bytes, a page index and three unsigned UV pairs. Page 255 selects flat shading. Textured triangles use 128 as neutral modulation per channel. The frame contains 320 × 240 top-down words with bit 15 retained. Invalid lengths, references and budgets fail before writing output. The original flat triangle entry point remains available.
