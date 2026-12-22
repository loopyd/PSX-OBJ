## Why

The current Blender extension reads HMD headers and previews flat polygons. Artists need to edit animated, textured PlayStation objects, trace changes back to their source packets and check the result against captured frames before exporting replacements.

## What Changes

- Support import, editing and export for RSD and its companions, TMD, PMD, HMD and TOD. Decode HMD blocks, shared geometry, coordinate hierarchies, primitive drivers, animation streams and MIMe deformation. Track coverage by record type. Preserve opaque records and block edits that would invalidate them.
- Add an optional BOF3 adapter backed by the versioned C interface from the companion `rebof3-simple` change `add-bof3-objects`. Link Cython to `libbof3objects` and pass caller-owned buffers. List local EMI files with supported meshes, resolve dependencies, and return edits to fresh outputs through the library. Keep generic Sony format editing available without BOF3 media or the adapter.
- Map coordinates to armatures, deformation to shape keys and clips to Actions, NLA tracks and editable curves. Support retargeting, root motion, events, cameras, lights and synchronized effects. Show quantization and timing changes before baking. Preserve source IDs through save, reopen, undo and reimport.
- Add material, primitive and VRAM inspectors. Expose packet offsets, per-corner colors and UVs, shading flags, texture pages, 4/8-bit indexed and 16-bit direct TIM data, palette selection and allocation conflicts. Flag unsupported edits and geometry, memory and primitive budget overruns at the affected object.
- Offer interactive GPU preview and a deterministic Rust reference renderer for viewport playback, camera renders and animation. Cover fixed-point projection and lighting, vertex snapping, affine sampling, ordering tables, clipping, fog, masking, four semitransparency modes, dithering, RGB555 and framebuffer operations. Separate NTSC/PAL timing and optional CRT effects from raw framebuffer comparison.
- Verify headless Blender round trips, playback and edited exports with synthetic fixtures and local BOF3 selections. Compare each reference frame with independently captured emulator output and available hardware captures under matching camera, VRAM and display state. Report mismatches by frame, pixel and contributing primitive. Mark missing evidence as unverified.

## Capabilities

### New Capabilities

- `psx-model-interchange` — Sony format decoding, editable records, lossless unchanged export and diagnostics for unsupported edits.
- `bof3-blender-adapter` — Cython binding, EMI mesh selection, source identity, dependency resolution and verified replacement export.
- `psx-animation-authoring` — Skeletal and MIMe editing, playback, retargeting and deterministic baking.
- `psx-materials-vram` — Textured primitives, palettes, VRAM layout and resource diagnostics.
- `psx-viewport-rendering` — Interactive and reference rendering, lighting, environment, display modes and render output.
- `psx-blender-validation` — Reproducible import, edit, export and frame comparisons with independent evidence.

### Modified Capabilities

## Impact

The extension changes its format readers, scene data, operators, preview and packaging. The ZIP and dotfiles installation need compatible native binaries for Blender's Python runtime and a clear diagnostic when the optional adapter cannot load. The BOF3 workspace owns archive interpretation and repacking. Both sides must agree on versioned record identities, coordinate units, timing, palette indices and error reporting.

An unchanged supported asset must survive a Blender save and reload with byte-identical reconstruction. An edited asset must reopen with the intended changes and preserve unrelated bytes. Neither result establishes hardware accuracy. Keep game files, derived assets and reference captures local and distribute only synthetic fixtures.
