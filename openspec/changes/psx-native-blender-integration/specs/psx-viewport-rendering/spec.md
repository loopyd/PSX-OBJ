# psx-viewport-rendering

## Purpose

Preview and render PlayStation scenes under explicit display, lighting and draw-state settings with a reproducible reference output.

## ADDED Requirements

### Requirement: Separate editing and reference modes

The extension SHALL offer interactive viewport playback and deterministic reference output for the viewport, camera stills and animation sequences. Both modes SHALL use the same selected frame, camera, environment and source bindings. The UI SHALL identify approximations and restore the prior view when disabled.

#### Scenario: Matching state

- **WHEN** an artist pauses playback and switches modes at the same camera and resolution
- **THEN** the frame, scene settings and object selection remain unchanged
- **AND** the reference viewport and exported raw camera frame have identical pixel words

#### Scenario: Independent areas

- **WHEN** one of two Blender views enables PSX preview and adjusts its display scale
- **THEN** the other view retains its original shading and disabling preview restores the first view

### Requirement: Reproduce transformation and lighting state

Reference output SHALL follow the selected profile's fixed-point transforms, integer projection, rounding, saturation, clipping and culling rules. It SHALL expose directional lights, ambient color, background, normal and color operations and depth cueing. Unlit primitives SHALL bypass light calculations.

#### Scenario: Projection boundary

- **WHEN** a vertex crosses a fixed-point screen boundary during a subpixel camera pan
- **THEN** the projected integer coordinates and clipping decision match the recorded reference for each tick

#### Scenario: Lighting isolation

- **WHEN** the same normal is drawn on lit and unlit faces while the light direction changes
- **THEN** only the lit face responds to the light and both follow their recorded depth-cue flags

### Requirement: Rasterize in submission order

Reference drawing SHALL honor ordering-table traversal, packet order within a bucket, draw offsets, drawing area, shared-edge coverage and screen-space affine UV and color interpolation. It SHALL use integer texture addressing, texture windows, page and palette state without filtering.

#### Scenario: Affine midpoint

- **WHEN** an edge spans texture coordinates 0 and 64 at unequal depths
- **THEN** the mathematical midpoint in screen space interpolates to 32 before sampling regardless of the depth ratio

#### Scenario: Order conflict

- **WHEN** two opaque overlapping polygons share a bucket and their submission order reverses
- **THEN** the last permitted write determines the overlap color in both runs even where depth order differs

#### Scenario: Shared edge

- **WHEN** adjacent semitransparent triangles cover a rectangle
- **THEN** the shared edge has neither gaps nor pixels blended twice

### Requirement: Reproduce framebuffer operations

Reference rendering SHALL apply texture transparency, modulation, per-primitive dithering rules, five-bit RGB quantization, mask tests and writes, and all four saturated semitransparency modes. It SHALL preserve VRAM contents across ordered uploads, copies and draws for the selected frame sequence.

#### Scenario: Blend arithmetic

- **WHEN** an eligible pixel has background channel 12 and foreground channel 8 in five-bit units
- **THEN** average, addition, subtraction and quarter-foreground addition produce 10, 20, 4 and 14 respectively

#### Scenario: Transparent black

- **WHEN** a textured draw samples 0x0000 and 0x8000 over a nonblack background with blending disabled
- **THEN** the first sample leaves the destination intact and the second draws black

#### Scenario: Masked destination

- **WHEN** a draw tests the mask bit over a protected word
- **THEN** the original word survives and a subsequent VRAM copy reads that unchanged value

#### Scenario: Dither phase

- **WHEN** a shaded gradient spans two adjacent four-pixel tiles with dithering enabled
- **THEN** the ordered pattern follows framebuffer coordinates and toggling dithering leaves primitive placement unchanged

### Requirement: Keep display effects separate

The renderer SHALL expose NTSC and PAL timing, active resolution, interlace state, aspect-preserving scaling and optional CRT presentation. The raw framebuffer and comparison clock SHALL remain independent of presentation scaling and CRT effects.

#### Scenario: Display-only change

- **WHEN** an artist resizes the viewport and toggles CRT simulation
- **THEN** the presentation changes while the raw pixel digest and source tick remain fixed

#### Scenario: Region switch

- **WHEN** the user changes from an NTSC to a PAL profile
- **THEN** the capture identifies the selected field cadence and active region and evaluates animation using its declared time base
