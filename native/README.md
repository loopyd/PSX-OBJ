# Build and test PSX-OBJ

Run these commands from the PSX-OBJ root on Linux x86-64. Use Blender 5.0, Python 3, Rust 1.98 or newer and a system with `/usr/share/common-licenses/GPL-3`. Keep Cargo's default output directory for the native workspace. Blender tests load `native/target/release/libpsx_bridge.so`.

## Build the standalone package

Run `python3 scripts/package.py`. It builds the Rust workspace, assembles the extension, runs Blender's package validation and checks the archived files against their hashes. Install `dist/psx_obj-0.1.0-linux-x64-standalone.zip` using the [installation instructions](../README.md#install-the-extension).

## Build the BOF3 package

Use a checkout of [bof3-decompilation](https://github.com/loopyd/bof3-decompilation) named `rebof3-simple` beside PSX-OBJ. The adapter needs the companion library and header from the same revision.

- Install the Rust 1.98.1 toolchain through rustup. The packager runs `cargo +1.98.1 metadata` offline to collect dependency licenses after the build.
- Provide a C compiler, `nm` and Cython 3. The build script runs `python3 -m cython`.
- Set `PYTHON` to a CPython 3.11 interpreter with development headers. The packager expects `_bof3.cpython-311-x86_64-linux-gnu.so`. Blender's bundled interpreter may lack `Python.h`.

```sh
BOF3="$PWD/../rebof3-simple"
WORKSPACE="$BOF3/tools/rust/bof3-objects"
PYTHON=python3.11
TARGET="$PWD/dist/bof3-target"
RUSTFLAGS="-C relocation-model=pic" cargo +1.98.1 build --release --locked \
  --manifest-path "$WORKSPACE/Cargo.toml" --target-dir "$TARGET" -p bof3-objects-capi
sh native/adapter/build.sh "$WORKSPACE/crates/bof3-objects-capi/include" \
  "$TARGET/release/libbof3objects.a" "$PYTHON" dist/adapter
python3 scripts/package.py --adapter dist/adapter --repo "$BOF3"
```

Install `dist/psx_obj-0.1.0-linux-x64-bof3.zip`. The game extraction is only needed to load meshes or [run the AREA checks](../docs/area-materials.md#run-the-area-checks).

The adapter keeps immutable input bytes alive for sizing and execution. It retries once after a capacity error, starting with a fresh count query. The default output limit is 256 MiB.

## Update a managed installation

The optional dotfiles installer expects sibling `dotfiles` and `PSX-OBJ` checkouts. For a first installation, run `./bootstrap.sh install --only blender` from the dotfiles root. This installs the full managed Blender setup, including shared skills and agent integration.

For an existing managed setup, rebuild the desired ZIP and run these commands from PSX-OBJ. Restart Blender afterward.

```sh
../dotfiles/scripts/blender.sh update --psx-only
../dotfiles/scripts/blender.sh check --psx-only
```

The installer prefers the BOF3 ZIP, then the standalone ZIP. It rejects a ZIP whose Python modules differ from the checkout. If neither ZIP exists, it copies Python sources only. This fallback lacks native features such as HMD rigs, TIM transfers, camera export and BOF3 support.

## Run the checks

```sh
python3 -m unittest discover -s tests
cargo build --manifest-path native/Cargo.toml --workspace --locked --release
cargo fmt --manifest-path native/Cargo.toml --all --check
cargo clippy --manifest-path native/Cargo.toml --workspace --all-targets --locked -- -D warnings
cargo test --manifest-path native/Cargo.toml --workspace --locked
for name in native blender document hierarchy scene hmd tim; do
  blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P "tests/${name}_smoke.py" || exit 1
done
```

The tests use generated data. The Blender smoke test checks both the Python readers and native ABI 1. For independent comparisons, see [emulator checks](../docs/emulator.md).

## Camera inputs

`psx_obj_v1_camera` accepts one page count byte, followed by that many page records and then triangles. Each page begins with a depth byte. Depth 4 carries 32,768 packed bytes, low nibble first, and 16 little-endian palette words. Depth 16 carries 65,536 direct little-endian words. The camera places pages side by side at VRAM row 256 and CLUTs at row 240. The combined page width may use up to 1024 words. Page coordinates use the top-left origin.

Each 22-byte triangle stores three signed little-endian XY pairs, three color bytes, a page index and three unsigned UV pairs. Page 255 selects flat shading. Textured triangles use 128 as neutral modulation per channel. The frame contains 320 × 240 top-down words with bit 15 retained. Invalid lengths, references and budgets fail before writing output. The original flat triangle entry point remains available.
