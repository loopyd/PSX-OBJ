# BOF3 AREA meshes

Use your local US archives. Keep the resulting blend files private because they contain packed images. Neither ZIP includes game data. See [installation](../README.md#install-the-extension) for the BOF3 package and disc path.

## Edit and export a mesh

[Open a mesh](../README.md#open-a-bof3-mesh) and expand **Edit and export AREA**. Blender applies the [initial placement](#area-coordinates) as an object transform. A conditional placement can be inactive in the game.

Keep topology and corner order intact. The exporter reads local mesh data. Object transforms, modifiers and painted preview images stay in Blender.

| Edit | How to preserve the game values |
| --- | --- |
| Vertex position | Move vertices in steps of 0.01 Blender units. |
| Texture coordinates | Keep UVs at texel centers. Move them in steps of 1/256. |
| Palette | Select faces in Edit Mode. Return to Object Mode, choose **Set AREA palette on selected faces** and pick bank 0 through 15. |

The palette operator updates the `psx_palette` face attribute and rebuilds the preview. If you edit the attribute directly, choose **Refresh AREA materials**. This replaces custom material slots. To inspect the packed 256 × 256 images in Solid shading, set **Color** to **Texture**.

1. If the EMI moved, select the mesh and choose **Relink original EMI**. The original digest must match.
2. In Object Mode, choose **Export verified AREA folder** and enter a new directory name.
3. Check `verification.json` in the output folder. The exporter verifies the staged archive before publishing it. Edits to shared records affect every mesh that uses them.

## Inspect the source texture

The corner attributes `psx_source_index`, `psx_source_color_word`, `psx_source_texture_byte` and `psx_source_palette_byte` describe the original upload before palette changes. A missing sample uses −1. These attributes are for inspection. Editing them has no effect on export.

The preview uses the initial four-bit page at VRAM word (704, 256) and CLUT row 483. The library resolves both uploads from the selected quad. It keeps different indices for matching colors, and the image treats only word zero as transparent. Blending from bit 15, runtime palette changes, page bypass, motion and game draw order remain unverified. The reference camera reads the packed indices and palette words saved with the image.

## Run the AREA checks

Run these commands from PSX-OBJ after [building the adapter](../native/README.md#build-the-bof3-package). The cross-client test also needs a working `bin/harness objects` command in the companion checkout. Run the following checks with the same release library used to package the extension.

```sh
MODULE="$PWD/dist/adapter"
GAME=../rebof3-simple
WORLD="$GAME/out/extracted/BIN/WORLD00"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P tests/adapter_smoke.py -- "$MODULE" "$WORLD/AREA001.EMI" "$WORLD/AREA024.EMI"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P tests/cross_client.py -- "$MODULE" "$GAME"
python3 scripts/package.py --adapter "$MODULE"
scratch=$(mktemp -d)
TMPDIR="$scratch" BLENDER_USER_CONFIG="$scratch/config" blender --factory-startup \
  --disable-autoexec --python-exit-code 1 -P tests/area_viewport.py -- \
  dist/psx_obj-0.1.0-linux-x64-bof3.zip "$WORLD/AREA001.EMI"
```

The last command opens an isolated Blender window and closes it after the test.

## What the checks establish

- The image test computes tile offsets directly in the original archives. It compares RGB555 and transparency for every pixel of two banks on AREA001 mesh 0 and one on AREA024 mesh 0. It checks face assignments, nearest sampling, a selected-face bank edit, missing links, texel centers and packed image persistence after reopening.
- The GPU test records the 60 triangles submitted by the packaged extension for AREA001 mesh 0. It projects one triangle per bank onto a test surface and compares 484 interior samples across 19 colors to the original texture bytes. It skips exact texel boundaries. This isolates the image binding and affine sampler from camera placement, lighting and occlusion.
- The camera test verifies all 76,800 raw words against the viewport buffer before presentation, then checks every displayed RGB555 channel against the export. The initial AREA001 view produced 72 distinct words.
- The cross-client test compares full reconstructed files and individual opaque ranges. It exercises a shared quad, a local vertex edit, UV edits and a palette change.

These checks cover the initial uploads. They cannot establish which runtime palette, draw order or transformation a given game frame used. See [emulator comparisons](emulator.md) for the separate command replay evidence.

## AREA coordinates

The US game's object renderer uses the first two model components for the map plane. Positive height is negative game Z. The Blender basis is (X, −Y, −Z). It preserves handedness and the existing quad winding. The Blender scale is 1/100. AREA001 mesh 0 spans 240 × 432 × 192 game units. Mesh 2 spans 224 × 464 × 368. Both have a local base at zero.

The script anchor is optional. For horizontal Q16 coordinates, the game shifts right nine bits and subtracts 16384. A cell is 128 model units. The initial terrain routine reads signed corner heights. It takes the higher adjoining edge at a half step or the highest of four corners at a double half step. The implementation uses the initial grid with the dynamic height adjustment disabled. The two observed RAM states have zero in that adjustment byte. A missing grid or unresolved edge is an error. The renderer negates and halves the sampled elevation.

The eight facing codes select 1536, 2048, 2560, 3072, 3584, 0, 512 and 1024 in 4096 units per turn. Reverse the yaw sign around Blender Z. Blender uses the nominal angle. The game's fixed-point sine table rounds diagonal components differently. This placement preview does not reproduce subsequent movement, slot arbitration, event guards or terrain changes.

The Blender checks cover AREA001 selector 0 at (−117.12, 140.80, 3.52), selector 3 at (−129.92, 136.32, 3.20) and AREA024 selector 0 at (−36.48, 147.20, 3.84). The first vertex of placed AREA001 mesh 0 lands at (−116.88, 141.76, 4.96). The test also checks the face normal, a signed edit on each axis, automatic framing and byte-identical export after placement.

### Evidence locations

Rizin 1.0.0 inspected the US SLUS_004.22 and GAME overlay code in the local emulator dump `out/textures/object01/ram.bin` (SHA-256 `ae350cdad72c703944ccebf5aea5f5a65012897546fefeef8c21a8e9163afc1f`). RAM offsets below use the mapping at 0x80000000. These are code and table observations from a prepared state. Active entity slots can retain data from earlier maps.

| Runtime address | RAM offset | Observation |
| --- | --- | --- |
| 0x801A6C98 | 0x1A6C98 | GAME placement handler writes the two Q16 fields and samples ground height |
| 0x8015477C | 0x15477C | Terrain sampling from the grid at 0x80104000 with adjustment at 0x80149340 |
| 0x8015AC8C | 0x15AC8C | Object initialization selects yaw from 0x801C8424 |
| 0x8015AF10 | 0x15AF10 | Quad vertex triples copied in component order |
| 0x8015B410 | 0x15B410 | Translation and rotation inputs |
| 0x80179738 | 0x179738 | Rotation matrix and sine/cosine lookup at 0x80186908 |
