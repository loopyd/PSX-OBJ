# PSX-OBJ native Blender integration design

## Context

The current Python readers in `psx_obj/formats.py` collapse polygons to positions, indices and one color. HMD inspection stops at the block table. The UI creates meshes and held keys directly, and the preview sorts triangles by average depth. Those conversions discard information needed to reconstruct a packet or reproduce a captured frame. The dotfiles installer currently copies four Python modules.

See [proposal](proposal.md) and the six specifications under `specs/`. The companion change is `add-bof3-objects` in rebof3-simple. That repository owns BOF3 interpretation and verification. This repository owns generic Sony formats, authoring, the optional Cython consumer and both rendering paths.

## Goals / Non-Goals

Use one editable scene representation across sources and keep original encodings recoverable. Make raw frame output independent of viewport scale, UI overlays and monitor transforms. Give each failed comparison an identifiable source record where evidence permits.

The renderer consumes explicit scene or captured draw state. It does not run a game CPU or infer missing game-specific draw routines. Native Blender materials, arbitrary modifiers and simulations require an explicit representable bake before replacement export. Hardware equivalence is a measured result for a particular profile and capture.

## Decisions

### Separate format ownership from scene editing

Build a PSX-OBJ Rust workspace with a safe Sony codec library, a deterministic scene evaluator and rasterizer, and a narrow native boundary for Blender. Keep the evaluator independent of Python and GPU contexts so the headless and interactive paths can consume the same frame. Use the repository's Rust Master conventions for new code, typed IDs, checked spans and structured errors. Keep unsafe operations at documented native boundaries.

Use two independently loadable Python extension modules. The generic binding exposes Sony decoding, encoding, evaluation and raw rendering. The optional Cython binding links the position-independent Linux x86-64 `libbof3objects.a` against its matching header. Hide private native symbols. Import the BOF3 binding lazily and check its ABI before any record request. A single binary would make a missing game library disable standalone editing.

| Boundary | Data passed | Owner |
| --- | --- | --- |
| File to document | Source buffers, qualified selection, decoded records, coverage | Sony codec or BOF3 library according to selected source |
| Document to scene | Stable IDs, geometry, tracks, palette links and precision metadata | Blender adapter |
| Scene to edit set | Changed fields and explicit bake decisions | Blender adapter |
| Edit set to output | Original buffers and validated edits | Original format owner |
| Scene to display | Evaluated snapshot, ordered draw commands, VRAM and display state | Renderer |

No archive parsing in Python and no CLI invocation from the adapter. The BOF3 library owns game-specific byte layouts. Standalone Sony import has its own document decoder. Translate both documents into the same semantic scene without serializing BOF3 records through TMD.

### Object interchange v1

The BOF3 workspace owns the wire contract. ABI version 1 and record schema `bof3.objects/v1` are checked independently. Export means originals to editable records. Import means originals plus edits to complete replacement sources. Both operations use the same bytes in memory and on disk.

| Part | Representation |
| --- | --- |
| Manifest | UTF-8 `objects.json` with schema, profile, classifier identity, sources, records, links and blobs. IDs are strings. Sort sources and records by qualified ID and retain explicit draw and event ordinals. |
| Source | Logical archive name, entry index where applicable, full byte length and lowercase SHA-256 of the complete original. Include the qualified EMI address when evidenced. Never use absolute paths as IDs. |
| Record | Source ID, entry, object ID, kind, ordinal, physical half-open byte spans and optional decoded subrange. Geometry, hierarchy, primitive, track, MIMe and palette references use qualified IDs. Include coverage and evidence. |
| Values | Exact signedness, bit width, fractional bits, rational units per axis, signed axis permutation, rotation order, pivot and rational seconds per tick. Store original integers. Preserve raw floating-point encodings separately where relevant. |
| Blobs | Bounded little-endian arrays addressed by blob ID, byte offset, count, stride and element type. The file form uses generated numeric names under `blobs/`. Unknown records refer to immutable original spans. |
| Edits | `edits.json` names the schema and original manifest digest. Each edit identifies a record, field, optional element index and proposed encoded value or replacement blob. Clients cannot request arbitrary byte writes. |

For example, changing vertex 9's X coordinate submits its qualified vertex record, field X, element 9 and a representable integer. The library rederives the permitted physical ranges from the originals. It reports every affected consumer before publication. A rename without a data change yields an empty edit set. Unsupported versions and missing original buffers fail before reconstruction.

Use a manifest and typed blobs because a flat mesh export loses shared references and raw values, while JSON arrays of individual texels impose unnecessary allocation and conversion costs.

The Cython client pins immutable inputs and their owners across count, descriptor and execution calls. Check sizes against configured budgets before allocating independent writable buffers. Retry a capacity response only after a new sizing query and discard partial results. Release the GIL only during calls with stable buffer ownership and no Blender access. Surface native status, source, record and offset in the operator report. Reopen and verify the full staged result before publishing the new directory. Export cancellation discards owned temporary files.

### Decode before touching Blender

Each Sony decoder first validates its container and builds a bounded table of physical spans. Then resolve references and decode typed records. Check cumulative allocation, offset arithmetic, dependency depth and visited blocks before expansion. Resolve a file type only when structural checks agree. Require the caller to resolve genuine ambiguities. Keep byte order, original table ordinals and raw values alongside interpretations.

| Source | Interpretation and write policy |
| --- | --- |
| RSD | Parse ASCII records while retaining token spans, whitespace and comments. Resolve PLY, MAT, GRP, COD and texture links within the selected source root. Reject path escapes and conflicting companion names. Replace only edited tokens. |
| TMD | Retain pointer base, object scale, vertex and normal pools, packet lengths, flags, texture words, per-corner attributes and draw order. Require known relocation information for mapped addresses. |
| PMD | Preserve group membership, both packet copies, inline or shared vector ownership and validated offset convention. Reject ambiguous bases. Never weld equal positions automatically. |
| HMD | Build block, coordinate and primitive-header maps before decoding drivers. Keep pre/post blocks, shared and nonshared arrays, register and sequence references, image data, motion and MIMe links. Follow the declared address units and mapping state. Reject parent cycles and unbounded primitive chains. |
| TOD | Validate frame and packet word counts. Decode object lifetime, bindings, parent updates, matrices, absolute and differential transforms, attributes, camera and light state in packet order. Retain unknown commands with their original spans. |

Dispatch HMD records by documented category, driver, type and flags. Each handler specifies size rules, references, decode, playback effects and supported inverse edits. Report decoded, opaque and invalid spans per block. Unknown bounded payloads remain immutable. A missing length or invalid pointer prevents scene creation. Enumerate supported combinations against the [Sony File Formats manual](https://psx.arthus.net/sdk/Psy-Q/DOCS/Devrefs/Filefrmt.pdf) and independent samples before claiming full coverage. Guessing from packet size could silently turn a driver extension into geometry.

For new standalone assets, compile a fresh layout in two passes that assign aligned spans before writing references. For imported assets prefer masked edits to preserved originals. Require a complete reference map before relocation. Reparse and check the resulting files as a set. Stage complete companion sets in a fresh destination and publish only after verification.

### Persist editable identities and undo state

Keep one document UUID on the root collection. Store a versioned local manifest in a Blender text data-block, with source locations, digests, record links, baseline values and conversion settings. Large immutable payloads stay in the user-selected original files. On reopen, check digests and allow explicit relinking to matching bytes. Missing originals permit viewing saved geometry but block source-dependent export.

Store record keys on objects, bones, Actions and materials. Use integer lookup indices on mesh point, face and corner domains for source vertices, packets and UVs. Keep shared references independent of Blender's positional deduplication. Preview triangulation maps both halves of a quad to one source packet. Duplicated IDs or destroyed correspondence require explicit rebinding or fresh export.

Validate the graph before constructing a temporary collection. Link it and update selection only after all data-blocks and tracks succeed. Roll back only created data on failure. Use undoable operators and invalidate caches on undo, redo, file load and dependency changes. Rebuild the edit set by comparing evaluated source-domain values with the imported Blender baseline. A dirty flag alone cannot tell an edit from an undo. Reimport matches qualified IDs, previews conflicts and leaves unresolved local edits intact.

### Evaluate animation on a rational clock

Keep signed axis conversion, units, rotation order, rest matrix and pivot on each binding. Convert positions by the basis and scale and local transforms by basis conjugation. Apply the inverse for writes. Use armature bones for coordinate hierarchies and rigid bindings for rigid parts. Keep matrix tracks that cannot be decomposed without loss in source form and show bake limits.

Map clips to Actions with explicit slots, NLA strips and source-tick markers. Preserve the scene frame rate. Map elapsed scene time to ticks using integer rational arithmetic, sample held tracks at the preceding tick and respect encoded interpolation for interpolated tracks. The last sample owns its full interval. Remap NLA time before evaluation. Keep parent, camera, lighting, event and object state in the same ordered timeline.

Restore the nearest valid checkpoint on backward seek, then replay differential updates and resets through the requested tick. Invalidate checkpoints from the first edited tick. Emit one-shot effects only on forward interval crossings, splitting intervals at loop wrap. Scrubbing reconstructs state without firing events. Retarget through an explicit joint map and rest-pose correction. Show unmapped required joints before bake.

Map MIMe vertex differences to relative shape keys with separate source-indexed normal deltas and reset state. Resolve shared indices once per applicable coordinate. Evaluate deformation at its recorded pre/post stage, then apply the remaining coordinate operations. Preserve raw normal differences even when Blender recomputes display normals. Native evaluation supplies reference normals. A single baked mesh per tick would lose editable weights and reset semantics.

Bake selected ranges into a temporary sample set. Preview original values, rounded codes, timing drift, overflow and affected consumers before applying. Reject nonrepresentable edits. Restore frame, subframe, action assignments and selection even on cancellation. Compare reopened samples at source ticks.

### Preserve texture memory and material state

Keep VRAM as a 1024 by 512 array of 16-bit words for the standard profile. Track allocation rectangles, owners, lifetimes, aliases and transfer order. Compute row width in words by rounding texel count up after division by four, two or one for 4-, 8- or 16-bit storage. Preserve padding and original high bits. Track both display and drawing regions.

The material editor exposes packet flags, texture page, texture window, CLUT, UVs, raw or modulated shading, flat or Gouraud colors, lighting, sidedness and blending. Expanded Blender images are derived previews. Preserve indices even for duplicate colors. A palette edit invalidates its dependent previews without rewriting indices. Require explicit quantization and palette assignment for imported true-color edits.

Use the primitive inspector to trace face, packet, source offset, draw ordinal and VRAM reads. Show budget usage per selected profile. Block conflicting live allocations, invalid page alignment and missing dependencies. Distinguish intentional sharing from accidental overlap with the dependency graph.

### Share draw state across two renderers

Capture evaluated Blender data on the main thread into immutable frame snapshots. Cache geometry and textures by revision. Execute fixed-point transforms, lighting and depth cueing using explicit register widths, intermediate rounding, saturation, flags and integer projection. Record world, view, projection, ambient, directional light and color matrices, background, fog, clipping and culling policy. Preserve unlit paths. Use [GTE operation descriptions](https://psx-spx.consoledev.net/geometrytransformationenginegte/) and independent register traces for comparison.

Compile snapshots into ordered transfers, state changes and draw packets with source IDs. Use captured submission order when available. For authored scenes use an explicit ordering-table profile with bucket computation, insertion and traversal order. Camera depth sorting alone cannot reproduce equal-bucket overlaps. Label synthesized state and withhold capture-equivalence claims where required inputs are missing.

- Interactive mode batches adjacent compatible packets without reordering. Use integer texture fetches, screen-space affine interpolation, snapped coordinates and no depth-buffer visibility override. Flag unsupported feedback or blend behavior and route exact inspection to reference mode. Draw handlers are scoped to an area and release resources on disable or unregister.
- Reference mode executes packets serially against VRAM, including uploads, copies, draw area, offsets, masks, profile-specific quad splitting, edge ownership and affine attribute stepping. Resolve texture windows, page and CLUT lookups before transparency and modulation. Discard zero texture words and preserve the distinction from black with bit 15 set. Apply eligible dithering, RGB555 conversion, saturated blend operations and mask writes according to command semantics. Test against the [GPU command reference](https://psx-spx.consoledev.net/graphicsprocessingunitgpu/) and independent captures.
- Save checkpoints of VRAM and draw state for sequential feedback. Restore and replay from a compatible checkpoint for random frame access. Optional pixel tracing records contributing and rejected draws with texture addresses, masks and before/after words. Enable tracing on demand for a failing region to bound memory.

Register a Blender render engine for camera stills and sequences. The viewport and camera use the same raw reference surface for identical state. Convert once for display or Blender render output. Keep raw words available before color management, aspect scaling, overlays and optional CRT effects. NTSC/PAL cadence, field parity and scanout region belong to the profile. Changing presentation scale never advances the source clock.

## Risks / Trade-offs

- [Incompatible native binaries] → Build against the actual Blender Python ABI and platform. Package matching binaries, licenses and a version manifest. Reject mismatches before loading the optional adapter.
- [Long jobs blocking the editor] → Background jobs receive immutable buffers only. Apply results on the main thread only if the document revision still matches. Discard stale jobs on undo or close.
- [Blender precision and topology changes] → Retain original codes and attribute mappings. Show lossy conversions before baking and refuse ambiguous writes.
- [False accuracy from self-comparison] → Use independent captures and compare stages separately. A renderer agreeing with its own replay demonstrates determinism only.

## Migration Plan

1. Keep the current synthetic and factory-startup checks as baseline evidence. Add codec cases for each supported driver and malformed extent. Exercise fresh export, unchanged save/reopen and a targeted edit with untouched-range comparison. Replace each Python codec once its replacement passes those cases.
2. Package the generic module and separately test the Cython consumer against the companion header and archive. Exercise absent, incompatible and working adapters. Compare the same BOF3 selection and edits through the CLI, harness and extension. Keep media and captures local.
3. Run headless Blender cases for undo, identity, animations, MIMe resets, random seeking and failed import cleanup. Check viewport isolation and shader behavior in a real GPU session. Verify camera still and sequence output from identical snapshots.
4. For each reference run record fixture origin, source digests, software versions, camera, tick, field, VRAM identity and display profile. Compare ordered transforms, deformation and events first, then draw packets and raw pixels. Report the first differing ID or pixel and a difference image. Use exact aligned emulator words. Record hardware conversion and tolerance before testing and report unavailable or incompatible evidence separately.
5. Build ZIP and dotfiles payloads from one reviewed module list. Replace the current four-file copy list in the dotfiles integration through its managed lifecycle. Test installation, update and removal in an isolated home. Activate one registration method per Blender profile. Roll back to the previous verified package after closing Blender, preserve originals and open pre-migration project copies if a newer document schema is unsupported.
