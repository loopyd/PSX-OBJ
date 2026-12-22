# Tasks

## 1. Baseline and native boundaries

- [x] 1.1 Capture baseline results with `python3 -m unittest discover -s tests` and `blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_smoke.py`. Verify the factory cube round trip and held motion samples before replacing any reader.
- [x] 1.2 Create the Rust Sony codec, evaluator, rasterizer and native boundary workspace. Verify locked workspace builds, formatting, Clippy and tests without a Blender process or BOF3 checkout.
- [x] 1.3 Define typed document IDs, bounded spans, precision metadata, immutable source buffers and structured errors. Test overflow, exhaustion, malformed links and opaque field preservation.
- [x] 1.4 Expose the generic native module for Blender's Python ABI and document developer builds. Verify the documented build loads in factory-startup Blender and an invalid request leaves the process usable.

## 2. Sony containers and writers

- [x] 2.1 Implement structural dispatch and checked record tables with explicit base addresses, bounds and coverage. Exercise invalid pointers and companion paths before scene creation. Verify “Ambiguous signature” and “Bad reference”.
- [x] 2.2 Read and patch RSD ASCII tokens and resolve PLY, MAT, GRP, COD and texture references. Check companion associations, comments, whitespace and precise token differences. Verify “RSD set”.
- [x] 2.3 Decode TMD object pools, scale, normals and primitive flags. Verify mixed lit, unlit, textured, line and sprite packets against independent annotated bytes and reject unresolved mapped pointers.
- [x] 2.4 Decode PMD primitive groups, both packet copies and inline or shared vectors. Compare indexed relationships with TMD fixtures and reject ambiguous pointer bases. Verify “Shared vertices”.
- [x] 2.5 Implement TOD packet validation and deterministic encoding for absolute, differential, matrix, parent, object, visibility, light and camera records. Test truncated frames, mixed packets and unchanged bytes.
- [x] 2.6 Implement standalone allocation, reversible axis and winding conversion and masked edits. Verify fresh file offsets and byte-identical no-edit exports for RSD, TMD, PMD and TOD. Verify “Unsafe relocation”.
- [x] 2.7 Implement staged companion publication and independent read-back. Confirm a failed companion or occupied destination leaves existing files intact. Document supported layouts with runnable fixture examples.

## 3. HMD coverage and reconstruction

- [x] 3.1 Inventory documented HMD category, driver, type and flag combinations in a coverage table. Check each row names a reference and independent sample or explicitly records missing evidence.
- [x] 3.2 Resolve mapping state, block tables, coordinate parents and primitive chains including pre/post blocks. Test address units, repeated references and unbounded chains. Verify “Cyclic hierarchy”.
- [x] 3.3 Decode private and shared positions, normals, polygon streams and image references. Compare each decoded index and packet span with an annotated sample and preserve draw ordinals.
- [x] 3.4 Decode animation sequences, register references, interpolation and coordinate bindings. Check independent transform samples at sequence boundaries and report unsupported controls.
- [x] 3.5 Decode vertex and normal MIMe targets, key differences, weights and resets. Verify target counts and shared indices and reject a missing base array.
- [x] 3.6 Implement bounded opaque handling and coverage reports. Verify every block has a status and unresolved driver records forbid unsafe relocation. Verify “Unknown driver”.
- [x] 3.7 Write HMD tables and inverse record edits. Check unchanged bytes, one change per supported record family, dependent pointers and an independently reopened mixed asset. Verify “Hierarchical asset”.
- [ ] 3.8 Reconcile the coverage table with fixture results and document remaining gaps. Verify every claimed driver has independent decoding, playback where applicable and inverse-edit evidence before claiming full coverage.

## 4. Blender scene identity and editing

- [x] 4.1 Stage validated imports in temporary collections and roll back owned data on failure. Test malformed input and interrupted construction against the previous scene, selection and timeline. Verify “Invalid input”.
- [x] 4.2 Map object, point, face and corner IDs to editable meshes with source normals and reversible quad triangulation. Exercise a UV seam and inspect original packet ordinals. Verify “Shared position with a seam” and “Quad preview”.
- [x] 4.3 Persist document UUIDs, versioned manifests, baseline values and source digests across save and reopen. Test object renames and compare unchanged bytes across all companions. Verify “Unchanged after reload”.
- [x] 4.4 Track dependency changes and invalidate cached mappings on undo, redo and reload. Verify shared consumers, duplicate IDs, conflict-aware reimport and blocked ambiguous writes. Verify “Edit and undo”.
- [x] 4.5 Compile scene differences to typed edits and compare changed fields and preserved ranges after reopening. Run paired synthetic cases with first-difference diagnostics. Verify “Unchanged and edited cases”.
- [x] 4.6 Replace superseded Python codec paths after their fixtures pass. Document standalone import, export and recovery. Run the documented workflow in a clean profile with no game library installed.

## 5. Animation and deformation

- [x] 5.1 Build armatures and rigid bindings from rest bases, pivots and coordinate parents. Verify local and world matrices at rest and preserve unsupported matrix components through re-export.
- [x] 5.2 Evaluate rational source ticks, held intervals, encoded interpolation and ordered parent updates with checkpoint invalidation. Compare sequential playback and reverse seeking at the same ticks. Verify “Parent and delta”.
- [x] 5.3 Expose Actions, slots, Dope Sheet, Graph Editor and NLA time remapping without changing scene FPS. Exercise editing and a two-strip bake. Verify “Clip editing”.
- [x] 5.4 Bind MIMe shape keys, normal deltas and source-stage resets. Compare shared consumers at two active weights and after random seeking. Reject lost vertex correspondence. Verify “Two active keys” and “Broken correspondence”.
- [x] 5.5 Bind root motion, visibility, camera, lighting and effects to the timeline. Count event crossings during loops and seeks and verify the final sample duration. Verify “Loop and seek”.
- [x] 5.6 Implement joint-map retargeting and rest-pose corrections. Check a compatible target and an incomplete mapping before bake. Verify “Missing target”.
- [x] 5.7 Preview timing drift and quantization, reject overflow and restore frame, subframe, Actions and selection after baking. Compare two exports and reopened samples. Verify “Precision limit”.
- [x] 5.8 Document the animation workflow and add per-tick comparisons of poses, deformations, camera, lighting and event state. Detect an injected single-tick error with the expected channel and tolerance. Verify “Transient mismatch”.

## 6. Materials and VRAM

- [x] 6.1 Decode and reconstruct indexed 4-bit, indexed 8-bit and direct 16-bit TIM data. Verify packed row widths, padding, high bits and direct-color samples. Verify “Direct color” and “Packed width”.
- [x] 6.2 Expose page, window, CLUT and palette controls with derived image previews. Test equal-color indices and require explicit quantization for true-color replacements. Verify “Palette swap”.
- [x] 6.3 Bind material flags, modulation, sidedness, shading, semitransparency, UVs and corner colors to primitive IDs. Check changing a single material flag affects only its expected bits.
- [x] 6.4 Track VRAM allocations, aliases, transfer order, framebuffer reservations and alignment in word coordinates. Test conflicting moves, intentional sharing and undo. Verify “Collision”.
- [x] 6.5 Show packet offsets, VRAM reads, geometry counts and profile limits in inspectors. Document placement and budget correction and verify an exact one-primitive overrun. Verify “Budget excess”.

## 7. Reference evaluation and rasterization

- [x] 7.1 Define immutable frame snapshots, profile fields and independent trace fixtures. Verify camera and light changes invalidate affected state and no worker accesses live Blender objects.
- [x] 7.2 Implement fixed-point projection, register precision, saturation, clipping and culling. Compare projected integer positions and flags around boundaries to independent traces. Verify “Projection boundary”.
- [x] 7.3 Implement normal and color operations, directional and ambient lighting and depth cueing. Check lit and unlit results against captured values. Verify “Lighting isolation”.
- [x] 7.4 Compile ordered transfers and draw packets from recorded order or explicit ordering tables. Mark synthesized state and compare reversed equal-bucket overlaps. Verify “Order conflict”.
- [x] 7.5 Rasterize triangles and split quads with draw offsets, clipping and shared-edge rules. Check adjacent semitransparent triangles for double writes or gaps. Verify “Shared edge”.
- [x] 7.6 Implement affine UV and color stepping, integer page and window addressing, palette sampling and raw or modulated texture paths. Compare unequal-depth samples and transparent words. Verify “Affine midpoint” and “Transparent black”.
- [x] 7.7 Implement eligible dithering, RGB555 quantization and four saturated blend modes. Verify the specified channel results and dither phase under draw offsets. Verify “Blend arithmetic” and “Dither phase”.
- [x] 7.8 Implement VRAM uploads, copies, masks and sequential feedback checkpoints. Compare replay after a seek with uninterrupted draws. Verify “Masked destination”.
- [x] 7.9 Document reference profiles and pixel tracing. Verify the trace for an intentional mismatch identifies contributing or rejected draws, texture addresses and before/after words.

## 8. Viewport and camera output

- [x] 8.1 Implement per-area draw handlers and revision-aware GPU caches. Test two simultaneous areas, undo, file reload and unregister for state restoration. Verify “Independent areas”.
- [x] 8.2 Implement ordered interactive GPU drawing with snapped positions, affine sampling and explicit approximation indicators. Check a perspective test card and overlapping primitives in a live GPU session.
- [x] 8.3 Connect the reference surface to viewport, camera stills and animation rendering. Compare identical raw frames across paths and verify mode switches retain camera and timeline state. Verify “Matching state”.
- [x] 8.4 Implement PAL and NTSC cadence, interlace, aspect scaling and optional CRT presentation. Verify raw word digests and source ticks stay independent of presentation changes. Verify “Display-only change” and “Region switch”.
- [x] 8.5 Document comparison settings and implement frame alignment, first pixel and difference image reports. Inject a one-bit channel error and reject mismatched field or VRAM state. Verify “One divergent pixel” and “Different display state”.

## 9. Optional BOF3 adapter after rebof3-simple add-bof3-objects group 5

- [x] 9.1 Check the companion deliverables from task 5.5 against ABI 1 and `bof3.objects/v1`. Build the optional Cython module with the matching header and position-independent archive. Test missing and incompatible modules without affecting standalone editing. Verify “Optional module unavailable”.
- [x] 9.2 Implement pinned input ownership, count and descriptor queries, bounded allocation and execution. Check sentinels, capacity retry and failure recovery with the companion library. Verify “Capacity retry”.
- [ ] 9.3 Verify “Duplicate selection” with different confirmed motion sets for the same object number in separate archives.
- [x] 9.4 Persist source links and validate relinking by digest before submitting edits. Exercise moved files and incorrect selections. Verify “Reopen a project” and “Different selection”.
- [x] 9.5 Translate versioned records into the shared scene model and emit typed field edits. Compare unchanged and edited records with the companion library, including shared data and opaque references.
- [x] 9.6 Stage complete returned archives and verify before publication. Test cancellation, stale scene revisions, occupied destinations and incomplete evidence. Verify “Missing verification”.
- [x] 9.7 After companion group 7, run the documented editor and harness workflow with the same inputs. Compare per-source bytes and category results for unchanged and edited assets. Verify “Cross-client edit”.
- [x] 9.8 Resolve qualified BOF3 texture and palette links into complete indexed pages and assigned Blender materials. Check interior texels, palette changes, unresolved links, save and reopen, and textured viewport output against original AREA bytes.
- [x] 9.9 Convert AREA local axes and resolve qualified placement heading and ground height. Check signed edits, winding, world positions and byte-identical export.
- [x] 9.10 List only EMI archives containing supported meshes. Import, place and frame each selection together. Check duplicate selectors, missing links, malformed files and local index refresh.

## 10. Distribution and evidence reporting

- [x] 10.1 Package generic and optional binaries by Python ABI and platform with licenses and a reviewed module manifest. Validate the ZIP with Blender and smoke-test both adapter configurations.
- [x] 10.2 Update the dotfiles Blender lifecycle to install the same reviewed payload. Test install, check, update, rollback and uninstall in an isolated home, preserving unmanaged files and avoiding duplicate registration.
- [x] 10.3 Document the local capture procedure, evidence origins and tolerances. Test separate emulator, hardware and synthetic verdicts and verify the runner reports missing local data explicitly. Verify “Missing local assets” and “Independent verdicts”.
- [x] 10.4 Check package contents for original media, extracted files and captures. Run the synthetic suite from the packaged installation without game sources and verify reported fixture provenance.

## 11. Integrated acceptance

- [x] 11.1 Run all codec and renderer workspace checks plus the headless Blender suite from a clean profile. Verify format coverage, animation, failed import cleanup and byte preservation as independent results.
- [x] 11.2 After companion group 8, compare qualified local BOF3 selections through Blender, native and harness paths. Verify original digests and track any missing evidence separately from passed synthetic cases.
- [x] 11.3 Compare aligned animation samples and raw frames with independent emulator captures and available hardware captures. Verify the report identifies the first divergence or records absent evidence without claiming hardware equivalence.
