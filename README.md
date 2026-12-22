# PSX-OBJ for Blender 5.0

Version 0.1.0 is an experimental import, animation and viewport toolkit. The original standalone exporter and example project are preserved below.

## Installation

With trusted sibling checkouts named `dotfiles` and `PSX-OBJ`, run `../dotfiles/scripts/blender.sh update` from this repository. The Blender lifecycle installs the local Linux BOF3 ZIP when present, then falls back to the standalone ZIP or the Python source files. The installer checks the ZIP manifest and rejects stale Python modules. For an existing managed installation, use `../dotfiles/scripts/blender.sh update --psx-only` and `../dotfiles/scripts/blender.sh check --psx-only` to update just this package. Restart Blender after updating. Changes in this working tree are included at update time. Run `../dotfiles/scripts/blender.sh check` to check the installation.

For an independent installation, build the ZIP below and use Blender's Install from Disk. Choose just one installation method to avoid registering duplicate operators.

## First preview

Open the **PSX** tab in the 3D View sidebar. Import a model, leave its objects selected, then import the corresponding TOD. Play or scrub the timeline. Toggle PSX preview in that same view to return to normal shading. The preview draws visible meshes with their viewport material colors, independently of scene lights and world nodes. Adjust ambient intensity, sun direction, environment color and fog distance in the panel.

The preview uses integer screen coordinates, a 320×240 buffer displayed at 4:3, depth sorting by triangle center, flat directional lighting, linear fog, ordered dithering and five bits per RGB channel. Interactive mode draws on the GPU in sorted order. It samples the first Image Texture node on each material with nearest filtering and affine UV interpolation. Use the PSX UV layer or the active UV map. Assign a white viewport color for neutral tint. Alpha below 0.5 discards a sample. Near-plane intersections can disappear and intersecting triangles can sort incorrectly. The interactive path approximates lighting and transparency and skips game-specific ordering tables.

Choose NTSC (60000/1001 Hz) or PAL (50 Hz). The active buffer stays at 320 × 240. Interlace preview dims alternating line sets according to field parity. CRT scanlines and per-view scaling affect presentation only. **Sample at display field rate** evaluates the timeline at fractional frames for a sequence. Each raw frame has a JSON sidecar with field cadence, region, time, dimensions and digest. These are nominal display profiles. The preview does not reconstruct a full-resolution interlaced signal.

### TIM transfers

With the native library loaded, use **Load TIM transfer** for each upload in order. The PSX panel lists image and palette rectangles in 16-bit words. Keep the palette X origin divisible by 16. The default framebuffer reservation covers X 0–319 and Y 0–239. Move conflicting uploads or enable sharing on both copies of an identical transfer. **Export TIM directory** writes one numbered file per upload.

Select the palette bank and word index and click **Update TIM preview** to read the source word. Enable **Replace this word** for one replacement per transfer and refresh again. The Image Editor lists the generated image under its PSX name. Use it in an Image Texture node. The preview window uses mask and offset values in eight-texel units. These settings and the bank selector affect the derived image. Set the matching page and CLUT on the TMD packet separately. Painting the derived image does not update indices. For a separate RGBA image of the same dimensions, choose **Replacement** and explicitly enable **Quantize to existing format**. Indexed conversion searches the existing bank by squared RGB555 distance and preserves the original index on ties. Alpha below 0.5 requires a zero palette word. Direct conversion preserves existing high bits on nonblack pixels and uses 0x8000 for opaque black.

### Native camera output

In a native build, set the scene camera, enable **Native camera (RGB555)** and toggle the preview in the desired view. Each view has its own preview switch. Choose **Export PSX camera frames** for a still or enable **Export timeline range** to write numbered frames. Use a fresh filename. The exporter restores the original frame and subframe. Output contains 320 × 240 little-endian RGB555 words, top row first.

The native camera uses Blender projection, estimated draw order and approximate lighting. It sends projected triangles and their UVs to the Rust affine rasterizer. AREA materials retain the original four-bit indices and 16 palette words. Other RGBA images are sampled onto a 256 × 256 direct-color page. Keep UVs in the range 0 through 1. Each distinct indexed image uses 64 VRAM words per row and each direct image uses 256. Their combined width must fit 1024 words. The raw surface preserves bit 15. The display shows the lower 15 bits. Hardware equivalence remains unverified. See the [GPU command and pixel arithmetic reference](https://psx-spx.consoledev.net/graphicsprocessingunitgpu/).

### Trace a native polygon pixel

See [emulator checks](docs/emulator.md) for the BOF3 replay results, GTE observations and reproduction commands.

Choose `Sequence::recorded` for a captured command stream or `Sequence::table` for explicit buckets in traversal order. Supply each bucket in execution order. Use `Sequence::synthesized` only for estimated depth ordering. These profiles operate on projected integer positions with inclusive draw bounds in 1024 × 512 word VRAM. They use affine interpolation and a top-left edge rule. The Blender camera uses estimated triangle order and does not capture a game command stream.

In Rust, call `sequence.start(&initial_vram).trace([x, y])` at the framebuffer word coordinates of the mismatch. The trace lists the command index, previous and resulting words, texture and palette addresses and whether the fragment was written, transparent or masked. Transfers affect replay but do not produce polygon trace rows. Run `cargo test --manifest-path native/Cargo.toml -p psx-rasterizer trace_one_bit_mismatch` for an example. Raw surface files alone cannot recover packet history.

### Compare a local capture

Keep game files and captures outside the repository. For each frame, save the original raw words from an independent emulator VRAM dump before display filtering. Record the emulator build, draw sequence, camera state, initial VRAM digest, region and field. For hardware, record the acquisition device, conversion to RGB555 and a justified maximum absolute per-channel error in five-bit units. Leave unavailable evidence out.

Create a JSON file beside each raw frame using the following layout. Use actual identifiers and SHA-256 values from the run. Set `origin` to `reference`, `emulator`, `hardware` or `synthetic`. Use `progressive`, `even` or `odd` for the field. Hardware also requires a `conversion` string and an integer `tolerance` from 0 to 31.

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

## Format coverage

| File | Current behavior | Limits |
| --- | --- | --- |
| RSD | Import local PLY geometry and MAT C/G colors | First color per polygon. Unchanged export preserves local companions including validated GRP and COD files. |
| TMD | Import unmapped polygon packets with source normals, UVs, colors and page bindings. Export edits in place within a new copy | Flat preview uses the first face color. Scale exponents from −31 to 31 are applied. The Blender reader rejects lines and sprites. |
| PMD | Import untextured polygon groups with independent or shared vertices | Native builds reject ambiguous group pointer bases. The Python fallback assumes file-relative groups. Needs validation against original SDK files. |
| [HMD](docs/hmd.md) | Inspect headers, import experimental rigs, lit polygons, coordinate sequences and MIMe weights | See the synthetic coverage table. No independent original model verdict. |
| TOD | Import absolute RST, initial parent links and translation deltas as held keys. Bake selected world transforms to absolute RST samples | Translation deltas require a previous local translation. Changing parents and differential rotation or scale are rejected. Absolute look-at cameras and directional lights are supported. Unsupported packet types produce a warning. |

Both ZIPs use Rust to read TMD, PMD, RSD sets and TOD frames. The Python readers remain available for source installations without the native library. Native RSD import requires valid group and coordinate tables. Keep the whole set under 32 MiB including filenames and length fields. If an import fails, restore the original companions alongside the RSD and retry in a new collection. If export fails verification, keep the blend file and restore the exact source bytes before retrying with a new destination.

### HMD rigs and retargeting

The import dialog defaults to HMD inspection. Enable **Import experimental HMD rest rig** for unmapped coordinates and supported private lit triangles and quads. The armature stores each coordinate ID, source offset, pivot and local rest matrix. Meshes follow rigid bone transforms. Unknown sections are listed in the rig’s `psx_unknown` property. Select the rig and choose **Export HMD rest geometry** for a new directory. This path writes grid-aligned vertex edits and retains original rig, material and animation bytes. Unknown sections block vertex edits.

For a supported coordinate sequence select the rig, set the source frequency and sequence number, then choose **Load HMD sequence**. The default 30 Hz is a user-adjustable assumption. Blender samples linear keys into held Action keys. Use a fresh rig for another take. Use **MIMe weights** to edit a shared shape and its normal deltas. **Key MIMe reset** inserts zero weights at the current frame. Animated normal deltas affect the PSX preview. See [HMD source fields](docs/hmd.md) for explicit output edits.

For retargeting, select a source armature and make a second local armature active. Each blank joint field defaults to the source name. Map renamed joints explicitly. Resolve missing joints, duplicate targets and mismatched parents before using **Bake to active armature**. The target must have no existing animation. Bake constraints first. The operator samples local pose channels over the timeline, corrects rest orientation, rejects shear and creates a target Action. It leaves the original frame and source Action intact.

### Preserve a source document

Import a model and keep its originals available at the same paths. The blend file stores a document UUID, object and element IDs, unit scale and SHA-256 digests. The verified files supply the baseline. Use **Export source document** in the PSX sidebar with one linked object active in Object Mode. Pick a new directory under an existing parent. Blender stages the whole set, reopens it, checks its bytes and publishes it together. A changed companion, duplicate object ID or changed topology blocks export. Restore the original or import a fresh collection and reconcile edits there.

Edit TMD or PMD positions on the source grid. Keep object transforms at identity. For TMD use **PSX UV** and **PSX RGB** in the mesh. Flat colors share a single record, so change all its corners together. Select a **Source face** by its zero-based index to see its byte range, shading and lighting. Toggle double-sided drawing, semitransparency or texture modulation there. Page and CLUT fields are packed words. Check the displayed word origins against the intended upload before changing either. The inspector does not check overlap with other uploads. The document packet limit counts a quad once. Restore the intended profile limit if misconfigured or reduce geometry in the original authoring project before importing again.

**Export flat TMD** also offers **Also compile PMD and RSD in a new folder** in native builds. Selecting `card.tmd` with that option creates `card.models/` with model.tmd, model.pmd and model.rsd plus PLY and MAT. All three use the same integer file coordinates. RSD opens at unscaled size. Choose a new folder name for each run.

Only the listed fields are exported. Changes to Blender materials and custom normals stay in Blender. **Export flat TMD** creates a new triangulated model from the evaluated mesh and recalculates normals. Run the synthetic packet, seam, budget and companion tests with `blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/document_smoke.py`.

Standalone Sony binary coordinates default to 100 file units per Blender unit. Blender XYZ becomes X, −Z, Y. RSD uses unscaled floats. For multi-object TOD clips, set unique integer `psx_id` custom properties to match the packet IDs. Imported models use zero-based indices. Baking falls back to selection enumeration when IDs are missing. A single target accepts a single track regardless of ID.

Select unparented local targets without existing animation. For scene tracks, also select one camera and one light with the matching `psx_id`. Their ID namespaces are separate and default to zero. The camera becomes the scene camera. The PSX preview uses the light object’s orientation and display color. Restore the old camera or clear **TOD light** to switch back. For a one-shot cue add a timeline marker such as `PSX:flash`. The sidebar counts crossings while playing forward and clears the counts on stop. These cues do not run scripts.

TOD import resolves packets in file order and stores absolute local keys at each channel change. Blender uses the preceding held key as the checkpoint for each channel. Editing a parent key updates its descendants through the dependency graph. A local edit lasts until the next key on that channel, including keys originally encoded as deltas. Reimport the source to reconstruct the original deltas.

Import keeps the scene frame rate, converts 60 Hz ticks to fractional held keys, replaces the frame range and moves to frame 1. A zero resolution uses one tick. Rotation assumes XYZ Euler order. Bake at a frame rate dividing 60 Hz, with up to 100,000 object samples. Choose **Check TOD bake precision** and read the new **TOD bake preview** in the Text Editor. It lists timing drift and the largest rounding error per object and channel. Use the same units for the check and export. Overflow blocks export.

## BOF3 AREA editing

The optional module supports qualified US AREA archives. See [native builds](native/README.md) for the matching C library and Blender Python headers.

Open the **PSX** sidebar in the 3D Viewport. The dotfiles install uses the sibling `rebof3-simple/out/extracted` directory. For another extraction, set `BOF3_DISC_ROOT` to the directory containing `BIN` before starting Blender.

The list fills as Blender scans WORLD archives. Only EMI files with supported meshes appear. Blender caches the list by source name and digest. Use the refresh icon after changing the extraction.

1. Select **WORLD00 / AREA001.EMI** and click **Mesh 0**. Blender imports the textured mesh, applies its initial position and facing, and frames it. Separate buttons identify distinct locations. **Local** means there is no linked placement, so the mesh loads at the origin. A conditional placement can be inactive in game. AREA axes map to Blender as (X, −Y, −Z) at 100 game units per Blender unit. See [AREA coordinates](docs/area-materials.md#area-coordinates).
2. Check the material in Solid shading with **Color → Texture** or toggle **PSX preview**. The importer sets texture display in the active solid viewport. Each bank uses a packed 256 × 256 image with nearest sampling. Magenta faces indicate missing uploads. In **Edit and export AREA**, use **Refresh AREA materials** to rebuild material slots. This replaces custom slot assignments.
3. Edit local vertex positions in 0.01 Blender unit steps. UVs sit at texel centers. Move them in steps of 1/256. To change a palette, select faces in Edit Mode, return to Object Mode and choose **Set AREA palette on selected faces**. Pick a bank from 0 through 15. The operator updates the `psx_palette` face attribute and rebuilds the preview. If you edit the attribute directly, use **Refresh AREA materials**. Keep topology and corner order intact. Object transforms, painted preview images and modifiers are outside the supported edits.
4. Return to Object Mode. Choose **Export verified AREA folder** and enter a fresh directory name. The exporter checks the original digest, submits field edits and verifies the staged archive before publishing the folder with `verification.json`. A shared record edit reaches all its consumers.
5. If the original moved, select the imported mesh and choose **Relink original EMI**. The original digest must match.

The corner attributes `psx_source_index`, `psx_source_color_word`, `psx_source_texture_byte` and `psx_source_palette_byte` describe the original upload before palette changes. A missing sample uses −1. These attributes are for inspection. Editing them has no effect on export. Reimport older scenes if the stored manifest predates the sample fields.

The preview uses the initial four-bit page at VRAM word (704, 256) and CLUT row 483. The library resolves both uploads from the selected quad. It keeps different indices for matching colors, and the image treats only word zero as transparent. Blending from bit 15, runtime palette changes, page bypass, motion and game draw order remain unverified. The reference camera reads the packed indices and palette words saved with the image. See [AREA validation](docs/area-materials.md) for the viewport checks.

## Development

```sh
python3 -m unittest discover -s tests
cargo build --release --locked --manifest-path native/Cargo.toml
for name in native blender document hierarchy scene hmd tim; do
  blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "tests/${name}_smoke.py" || exit
done
python3 scripts/package.py
# After building the optional Cython module
python3 scripts/package.py --adapter dist/adapter
```

The commands above use synthetic records and Blender’s factory cube. See [emulator validation](docs/emulator.md) for the separate local capture checks. Hardware compatibility and original SDK round trips remain unverified. See [Sony File Formats, chapter 2](https://psx.arthus.net/sdk/Psy-Q/DOCS/Devrefs/Filefrmt.pdf) and the [PSX-SPX file format notes](https://psx-spx.consoledev.net/cdromfileformats/).

---

## Legacy standalone add-on

# PlayStation RSD exporter for Blender 3.2.1+!
![Example Project](https://user-images.githubusercontent.com/11562971/179373557-aca8542b-cd5b-4830-81e7-608cf237dae6.png)
![Blender_and_a_PlayStation_emulator_side_by_side](https://user-images.githubusercontent.com/11562971/179373665-e7b504aa-291d-453b-8cf8-d5ff008eb734.PNG)


This plugin will export your model in the RSD model format for use with the PSX PsyQ SDK. It supports exporting lit and unlit polygons, smooth and flat shaded polygons, Textured polygons, and vertex colors.

This works with Blender 3.2.1 and should work with future versions.

# Installation
Go to "Edit --> Preferences --> Add-ons" and click the "Install" button. Browse for the "Playstation RSD Exporter.py" file and make sure the checkbox for this add-on is checked.

# How To Use
Select the object (in "Object Mode") you want to export. Then Go to "File --> Export --> RSD (PlayStation) Export" and save your RSD model file wherever you like.

For textured models you should only use one texture per material. Since the playstation doesn't support complex shader properties all you need is a shader with an image attached to the base color, then just UV map your model like you normally would. Polygons with an "Emission" shader will be exported as unlit.

For Smooth and Flat shaded polygons, at the moment auto-smoothing is not supported. In edit mode, select the faces you would like to shade and go to "Face --> Shade Smooth" or "Face --> Shade Flat"

# Latest Updates
v1.1: 
This update is a big one! After a lot of stress testing a few bugs were fixed and some new features were added
- All different types and variations of a polygon "Shading (smooth and flat), Lit and unlit, vertex color (smooth and flat), and Textured/not textured" have now been tested working and interacting with each other. 
- You can now have lighting on vertex colored faces. however, vertex colored faces with a texture will always be unlit.
- You can now export all of the above types of polygons in one mesh.
- It now forces polygons to be unlit if it sees an emission shader in that face's material
- You now have the option in the export window to force the entire mesh to be unlit.
