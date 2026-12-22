# Emulator checks

## Scope and results

The [local replay results](emulator-results.json) identify the emulator, state, GP0 stream, initial and final VRAM and displayed output by digest. PCSX-Redux revision `4379077702fd32a4f33d3a559879ac1acb4e0224` ran with the harness software GPU. The two source routes contain earlier host RAM edits. This comparison starts at each saved state. It checks the renderer after the game has already supplied screen coordinates, lighting and draw order.

| Local state | Stop after Vsyncs | Ingress packets | Draws and transfers | Emulator time | VRAM and 320 × 240 display |
| --- | ---: | ---: | ---: | ---: | --- |
| object01 | 1 | 611 | 479 | 6.71 s | Exact |
| object01 | 2 | 611 | 479 | 6.94 s | Exact, same output as first stop |
| object01 | 3 | 1,220 | 956 | 6.94 s | Exact, display starts at row 240 |
| object67 | 1 | 284 | 142 | 6.89 s | Exact |

The initial three-Vsync run exceeded the mission's 1,024-difference limit. A fresh run used 65,536. A separate two-Vsync boot check recorded no GP0 commands and supplies no drawing evidence. The first object01 implementation differed at 44,026 words. Nearest sampling and the emulator's quad order reduced this to 484. Fixed-point scanline interpolation resolved the remaining differences. Use these captures as regression cases. They informed implementation and are not a blind accuracy test. The executable rejects unsupported commands and incomplete draw state.

No physical hardware capture, decoded HMD clip or independently aligned skeletal or MIMe samples accompany these runs. Screen words alone cannot establish any of those properties.

## Repeat the comparison

Keep all inputs and raw captures local. Set `PSX` to the absolute extension checkout and `WORK` to a fresh, existing private directory. Run the following from rebof3-simple with the original inputs and matching state receipts. Adjust the state and frame count for each case, and choose a new output directory each time.

```sh
bin/harness runtime status
bin/harness runtime missions
state=out/textures/object01
bin/harness runtime run --bios inputs/external/bios/scph5501.bin \
  --disc 'inputs/external/Breath of Fire III (USA).cue' \
  --mission gpu --argument action=capture --argument identity=area-three \
  --argument frames=3 --argument limit=65536 --argument words=1048576 \
  --argument packets=65536 --argument events=65536 --argument bytes=8388608 \
  --origin "$state/receipt.json" --input state="$state/state.pbuf" \
  --output "$WORK/area-three"
cargo build --locked --release --manifest-path "$PSX/native/Cargo.toml" --bin gp0-replay
python3 "$PSX/scripts/replay_capture.py" "$WORK/results.json" "$WORK/area-three"
```

The checker requires the original receipt input paths to remain available. It verifies the captured file and input digests, reconciles GP0 bytes with ingress, replays the stream, then compares every VRAM word and the final display rectangle. On a mismatch it reports the first word and the drawing commands that reached it. The timing column uses the harness receipt's elapsed seconds.

## Geometry and lighting

The [guest fixture](../scripts/gte_fixture.py) builds a PS-X executable using only generated inputs. It enables COP2, sets control registers, submits RTPS, NCDS and DPCS instructions and stores results in RAM. The [Rust tests](../native/evaluator/tests/guest.rs) contain the collected values. The target mission reached PC 0x80011000 after 104 Vsyncs in 7.40 seconds. The executable SHA-256 was `b45935379376e7267fb411afee2340e8ea95e783df3b07f94a768eff928bc4f7`.

```sh
python3 "$PSX/scripts/gte_fixture.py" "$WORK/geometry.exe"
bin/harness runtime run --bios inputs/external/bios/scph5501.bin \
  --mission target --executable "$WORK/geometry.exe" \
  --argument target=0x80011000 --argument frames=600 --output "$WORK/geometry"
cargo test --locked --manifest-path "$PSX/native/Cargo.toml" -p psx-evaluator --test guest
```

Check the passed receipt and PC first. Ten records start at physical RAM offset 0x12000. Each contains signed 16-bit X and Y, a 32-bit depth word and the 32-bit flag register, all little-endian. Four lit and unlit RGB word pairs follow at 0x12080. The fixture covers selected inputs with the projection shift enabled. It does not measure instruction timing.

The [GTE register reference](https://psx-spx.consoledev.net/geometrytransformationenginegte/) describes projection, reciprocal approximation and flags. The local emulator source under `third_party/pcsx-redux-agentic/src/gpu/soft/` documents the software GPU's quad order and edge stepping in `gpu.cc` and `polys.cc`.

## Hierarchy samples

The synthetic TOD test rotates a parent and applies child translation deltas. A separate guest uses four explicit fixed-point rotation matrices and local positions with the GTE MVMVA instruction. Its executable digest is `5c7bc209716893c84c5a46fe1b665a54469400fe02706dca14fdebb4d5d5b3f4`. The target stopped at 0x80011000 after 104 Vsyncs in 7.69 seconds. The four world positions at RAM offset 0x120A0 were (100, 0, 0), (100, 0, 0), (0, 150, 0) and (−125, 0, 0). Blender matched all axes at each tick within 0.0001 source units. The guest supplies the matrices directly. This tests composition independently of the TOD packet reader. It gives no BOF3 motion or physical hardware verdict.

```sh
python3 "$PSX/scripts/gte_fixture.py" "$WORK/pose.exe" --hierarchy
bin/harness runtime run --bios inputs/external/bios/scph5501.bin \
  --mission target --executable "$WORK/pose.exe" --argument target=0x80011000 \
  --argument frames=600 --output "$WORK/pose-track"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P "$PSX/tests/hierarchy_smoke.py" -- "$WORK/pose-track"
```

For other traces run `python3 scripts/compare_ticks.py expected.json observed.json tolerances.json` in PSX-OBJ. Supply one flat numeric object per tick in each JSON array. Start at tick zero and record every held sample. Name the object and channel, for example `joint.1.translation.x`. Provide the same names with absolute tolerances in a separate JSON object. Use zero tolerance for event counts. The first divergent channel reports the tick, expected and observed values and limit. The synthetic test injects one bad sample each for a child translation, deformation, camera zoom, light and event count.

## HMD sequence comparison

For the HMD fixture repeat the target command above with a fresh executable produced by `scripts/gte_fixture.py "$WORK/sequence.exe" --sequence` using Python 3. Pass the fresh output directory to `tests/hmd_smoke.py` after Blender’s `--` argument. Executable `c89b80f64d872e1892b3e3ac5f5d9db6619e266fea98d714f7d19f729f5269f5` ran in 7.59 seconds. Three MVMVA results at RAM offset 0x12100 gave (100, 200, 0), (100, 300, 0) and (100, 400, 0). Blender matched each position within 0.0001 source units. The guest takes explicit local samples. This checks the composed world positions at both boundaries and the midpoint. It does not run a Sony HMD library.
