# HMD coverage

Run `cargo run --manifest-path native/Cargo.toml --bin hmd-inspect -- path/to/model.hmd` on a local unmapped file up to 32 MiB. The report uses decimal byte offsets and half-open ranges. Each block lists the offsets of its primitive chain. Look up those offsets in the primitive list. Shared records appear once. The reader checks coordinate parents, bounds and cycles. The inspector also reads private lit triangles and quads with driver bits limited to fog, two-sided drawing and forced semitransparency. It reports polygon ranges, invalid packets and unresolved types separately. After a 100,000-record inspection budget, additional large sections remain opaque. The writer preserves the original layout and refuses topology changes.

## Driver inventory

The high nibble selects the developer, followed by the category nibble, the driver byte and a 16-bit type. Values below use hexadecimal except for category numbers. The table groups combinations by bit fields. A documented bit pattern alone does not establish an installed driver. Sony refers readers to a separate library installation spreadsheet for that list.

[Sony File Formats, chapter 2](https://psx.arthus.net/sdk/Psy-Q/DOCS/Devrefs/Filefrmt.pdf#page=47) describes the file structures. [PSXPrev's HMD reader](https://github.com/rickomax/psxprev/blob/master/Common/Parsers/HMDParser.cs) supplies implementation observations. Where a type is uncertain, the inspector retains its numeric value. Neither reference substitutes for a source file paired with a trusted decode.

| Category | Driver and type interpretation | Reference | Independent sample |
| --- | --- | --- | --- |
| 0 private polygon | Driver and polygon masks below. Sony gives 00100008 for a two-sided triangle. | Sony figures 108–110 and HMD Library Primitive Types | Missing |
| 1 shared polygon | Type 0000 prepares shared indices. Other polygon types reference shared streams. Driver 80 also occurs in preprocessing according to the reader. | Sony shared polygons and PSXPrev | Missing |
| 2 image | Type 0001 includes a CLUT in the reader. Other payloads require transfer evidence. | Sony image data and PSXPrev | Missing |
| 3 animation | Driver 80 initializes, 70 selects a category, 0F selects a target. Coordinate sequences resolve the register and parameter streams for supported interpolation codes. | Sony animation data and PSXPrev | Missing |
| 4 MIMe | Reader uses type mask 0030 for joint (10) or vertex and normal (20), 0008 for reset and 0003 for subtype. The reader flags a discrepancy in the major codes. | Sony MIMe data and PSXPrev | Missing |
| 5 ground | Type 0001 selects a textured path in the reader. | Sony ground data and PSXPrev | Missing |
| 6 environment | Reader checks 0100 for sharing and 7000 for the shared preparation path. Treat as provisional. | Sony library list notes and PSXPrev | Missing |
| 7 device | Camera 0100 and light 0200 are distinct device types. | Sony device data and PSXPrev | Missing |
| 8–15 or private developer | All driver and type values remain opaque. | Sony common category fields | Missing. Synthetic category 15 checks preservation only. |
| Scanned records | A clear scan flag in the descriptor means the type word may hold a runtime address. Never dispatch it as a file type. | Sony SCAN and figure 110 | Missing |

For category 0, driver masks select fixed subdivision (01), fog (02), disabled lighting (04), adaptive subdivision (08), two-sided drawing (10), forced semitransparency (20) and initialization (80). Preserve 40 as unknown. Type masks control texturing (0001), multiple colors (0002), smooth shading (0004), shape (0038), absent normals (0040), mipmapping (0080), preset data (0100) and tiling (0200). Shape codes after shifting right three bits are 1 for triangles, 2 for quads and 3 for strips. Reserved combinations remain unresolved.

## Evidence

A synthetic 00000009 triangle checks signed vertices, a normal, texture fields and a cross-stream index. The structural Rust fixture checks a shared chain across pre-processing, a coordinate and post-processing, an empty block, signed translation, cyclic references, truncated records and unchanged opaque bytes. The Blender smoke test rejects a cyclic parent before creating any scene data. No driver has an independent geometry decode, playback or inverse-edit verdict. BOF3 AREA fixtures exercise a different layout and cannot qualify HMD.

## Blender rest fixture

Run `blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/hmd_smoke.py` after building the release bridge. The generated fixture places coordinates at bytes 36 and 116, with the second parent pointer set to word 9. Block 2 holds one private textured triangle at bytes 236–255. Its first vertex uses index 2 at byte 272. The test checks rest placement under a 90-degree parent rotation, preservation of a nonzero unused byte, unchanged export and a one-coordinate vertex edit. It also checks a missing retarget joint and a target with different roll. This fixture is synthetic and supplies no independent HMD driver verdict.

## Synthetic driver coverage

The [Blender test](../tests/hmd_smoke.py) builds each case locally. The table describes observed results on those generated bytes. No original HMD with an independently annotated decode was available.

| Family | Checked input | Limits |
| --- | --- | --- |
| Private and shared lit polygons | Source pool starts at 256. Indices 2, 1 and 0 resolve to 272, 264 and 256. Normal 0 starts at 280. The packet spans 236–255. | The Blender bridge leaves polygons with owners in other coordinate blocks unresolved. |
| Uploads | Image and CLUT spans for 2 and 16 words, with origins (640, 0) and (704, 0) | The rig stores references in `psx_images`. There is no automatic material assignment. |
| Coordinate sequence | Register at 332, controls at 368, parameters at 380. Two keys move the child through 200, 300 and 400. The emulator checks the resulting world coordinates. | Positive speed, standard linear translation, scale and shortest-arc quaternion rotation preview. Reverse streams, splines and work controls stay unresolved. Loop destinations are recorded. The Action covers the first traversal. |
| Vertex and normal MIMe | Two meshes share a base pool and two keys with weights 2048 and 1024. Both reset links resolve. A missing pool, lost point ID or unbound target fails. | Signed weights use an experimental 4096 divisor. Missing external weights start at zero. Source reset records identify regions. Interactive reset keys clear all weights. Joint MIMe remains unresolved. |
| Mixed model | Two coordinates, private and shared draws, two uploads, motion and deformation. Reimported after six separate masked edit cases. | Original address layout only. No creation of a new HMD container or relocation of unknown drivers. |

The category 4 decoder accepts vertex and normal types with major codes 1 or 2 only when the seven-word difference header or five-word reset header fits. This is experimental because the documented codes and reader observations differ. See [Sony’s MIMe definitions](https://psx.arthus.net/sdk/Psy-Q/DOCS/Devrefs/Filefrmt.pdf#page=164).

## Explicit source edits

Select the imported armature. The `psx_hmd_edits` custom property holds a JSON array of requests. Each request contains a field name, zero-based element number and integer values in source units. For example, `[["joint/0/translation",0,[125,0,0]],["packet/1/0/uv",0,[4,6]]]` changes the first joint translation and the first corner of packet 0 on coordinate 1. Empty the array to discard the requests.

| Field | Element |
| --- | --- |
| `joint/i/translation`, `joint/i/rotation` | Element 0. Three signed translation components or nine fixed-point rotation entries. |
| `packet/i/j/uv`, `packet/i/j/rgb` | Encoded corner or color slot of primitive j on coordinate i. |
| `packet/i/j/normal/k` | Element 0. Three signed components for normal slot k. |
| `track/i/j/translation`, `rotation` or `scale` | Element 0. Three components for key j on decoded track i. |
| `difference/i/j` | Vector within difference j on MIMe record i. |
| `upload/i` | A 16-bit word in image or palette transfer i. |

The exporter resolves fields against the verified original. It rejects overlapping requests and reopens the output before publication. Blender pose, shape-key and material edits do not automatically become packet edits. Reimport an exported copy to see explicit requests in the scene.

## Locating independent samples

After building the native release library, run `python3 scripts/scan_motion.py ../rebof3-simple/out/extracted` from PSX-OBJ. The scanner checks embedded signatures at any byte offset. It bounds HMD block references and walks multi-frame TOD packet extents before attempting a native read. Each match is a candidate. Confirm the record's actual length and consumer before using it as evidence. A valid header alone cannot establish animation timing or driver behavior.

The local extraction contained 8,114 files totaling 691,262,504 bytes. This scan found zero matching unmapped HMD tables or supported multi-frame TOD clips. Both Blender smoke fixtures were detected inside unrelated prefix and suffix bytes. The scan excludes mapped pointers, compression, single-frame TOD and proprietary layouts. An empty result leaves BOF3 motion and deformation unverified.
