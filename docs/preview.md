# Preview and export frames

In the 3D Viewport sidebar, open **PSX** and choose **Toggle PSX preview**. Each viewport has its own switch. Expand **Display and lighting** to set the ambient light, sun direction, environment color and fog distance. The preview uses these settings independently of world nodes.

The preview uses integer screen coordinates, a 320×240 buffer displayed at 4:3, depth sorting by triangle center, flat directional lighting, linear fog, ordered dithering and five bits per RGB channel. Interactive mode draws on the GPU in sorted order. It samples the first Image Texture node on each material with nearest filtering and affine UV interpolation. Use the PSX UV layer or the active UV map. Assign a white viewport color for neutral tint. Alpha below 0.5 discards a sample. Near-plane intersections can disappear and intersecting triangles can sort incorrectly. The interactive path approximates lighting and transparency and skips game-specific ordering tables.

Choose NTSC (60000/1001 Hz) or PAL (50 Hz). The active buffer stays at 320 × 240. Interlace preview dims alternating line sets according to field parity. CRT scanlines and per-view scaling affect presentation only. **Sample at display field rate** evaluates the timeline at fractional frames for a sequence. Each raw frame has a JSON sidecar with field cadence, region, time, dimensions and digest. These are nominal display profiles. The preview does not reconstruct a full-resolution interlaced signal.

## TIM transfers

Open **Textures and VRAM**. Use **Load TIM transfer** for each upload in order. The PSX panel lists image and palette rectangles in 16-bit words. Keep the palette X origin divisible by 16. The default framebuffer reservation covers X 0–319 and Y 0–239. Move conflicting uploads or enable sharing on both copies of an identical transfer. **Export TIM directory** writes one numbered file per upload.

Select the palette bank and word index and click **Update TIM preview** to read the source word. Enable **Replace this word** for one replacement per transfer and refresh again. The Image Editor lists the generated image under its PSX name. Use it in an Image Texture node. The preview window uses mask and offset values in eight-texel units. These settings and the bank selector affect the derived image. Set the matching page and CLUT on the TMD packet separately. Painting the derived image does not update indices. For a separate RGBA image of the same dimensions, choose **Replacement** and explicitly enable **Quantize to existing format**. Indexed conversion searches the existing bank by squared RGB555 distance and preserves the original index on ties. Alpha below 0.5 requires a zero palette word. Direct conversion preserves existing high bits on nonblack pixels and uses 0x8000 for opaque black.

## Native camera output

Set the scene camera. Under **Display and lighting**, enable **Native camera (RGB555)** and toggle the preview in the desired view. Choose **Export PSX camera frames** for a still or enable **Export timeline range** to write numbered frames. Use a fresh filename. The exporter restores the original frame and subframe. Output contains 320 × 240 little-endian RGB555 words, top row first.

The native camera uses Blender projection, estimated draw order and approximate lighting. It sends projected triangles and their UVs to the Rust affine rasterizer. AREA materials retain the original four-bit indices and 16 palette words. Other RGBA images are sampled onto a 256 × 256 direct-color page. Keep UVs in the range 0 through 1. Each distinct indexed image uses 64 VRAM words per row and each direct image uses 256. Their combined width must fit 1024 words. The raw surface preserves bit 15. The display shows the lower 15 bits. Hardware equivalence remains unverified. See the [GPU command and pixel arithmetic reference](https://psx-spx.consoledev.net/graphicsprocessingunitgpu/).

## Trace a native polygon pixel

See [emulator checks](emulator.md) for the BOF3 replay results, GTE observations and reproduction commands.

Choose `Sequence::recorded` for a captured command stream or `Sequence::table` for explicit buckets in traversal order. Supply each bucket in execution order. Use `Sequence::synthesized` only for estimated depth ordering. These profiles operate on projected integer positions with inclusive draw bounds in 1024 × 512 word VRAM. They use affine interpolation and a top-left edge rule. The Blender camera uses estimated triangle order and does not capture a game command stream.

In Rust, call `sequence.start(&initial_vram).trace([x, y])` at the framebuffer word coordinates of the mismatch. The trace lists the command index, previous and resulting words, texture and palette addresses and whether the fragment was written, transparent or masked. Transfers affect replay but do not produce polygon trace rows. Run `cargo test --manifest-path native/Cargo.toml -p psx-rasterizer trace_one_bit_mismatch` for an example. Raw surface files alone cannot recover packet history.

## Compare a local capture

Keep game files and captures outside the repository. For each frame, save the original raw words from an independent emulator VRAM dump before display filtering. Record the emulator build, draw sequence, camera state, initial VRAM digest, region and field. For hardware, record the acquisition device, conversion to RGB555 and a justified maximum absolute per-channel error in five-bit units. Leave unavailable evidence out.

The camera sidecar lacks the source and draw identifiers required by `scripts/compare.py`. Keep it intact. Create a separate JSON file beside each raw frame using the following layout. Use actual identifiers and SHA-256 values from the run. Set `origin` to `reference`, `emulator`, `hardware` or `synthetic`. Use `progressive`, `even` or `odd` for the field. Hardware also requires a `conversion` string and an integer `tolerance` from 0 to 31.

```json
{
  "origin": "reference", "producer": "PSX-OBJ 0.1.0", "file": "still.rgb555",
  "source": "<original archive SHA-256>", "sha256": "<raw frame SHA-256>",
  "frame": 1, "tick": 1, "field": "progressive", "region": "NTSC",
  "camera": "<camera state ID>", "draw": "<draw state ID>",
  "vram": "<initial VRAM SHA-256>", "width": 320, "height": 240
}
```

Run `python3 scripts/compare.py reference.json fresh-folder --archive original.EMI --emulator emulator.json --hardware hardware.json` once per aligned frame. Use `--synthetic fixture.json` for generated test data. The report checks the original digest separately from each visual result. It does not establish archive reconstruction or capture provenance. Emulator comparisons require exact words. A mask-bit mismatch always fails. The first differing pixel uses zero-based coordinates from the upper left. The PPM highlights absolute channel differences at 32 levels per step and shows mask differences in white. Packet attribution remains unknown. Missing or incompatible inputs leave the affected comparison unverified.
