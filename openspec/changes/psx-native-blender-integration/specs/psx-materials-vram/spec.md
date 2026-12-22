# psx-materials-vram

## Purpose

Edit PlayStation material flags, texture pages and palette bindings while keeping the physical VRAM layout visible to artists.

## ADDED Requirements

### Requirement: Retain primitive attributes

The material editor SHALL expose triangle and quad packet identity, corner UVs and colors, flat or Gouraud shading, lighting, texture modulation, sidedness and semitransparency flags. The primitive inspector SHALL link each face to its source range and draw order.

#### Scenario: Shared position with a seam

- **WHEN** two faces share a position but use distinct corner UVs and colors
- **THEN** editing one corner preserves the other corner, shared vertex identity and packet order

#### Scenario: Quad preview

- **WHEN** a textured quad is triangulated for display
- **THEN** selecting either triangle identifies the original packet and export retains the quad

### Requirement: Preserve TIM and palette semantics

The extension SHALL edit 4-bit and 8-bit indexed textures and 16-bit direct color, preserving texture page, texture window, CLUT coordinates, index values and the high bit of each color word. Palette changes SHALL update dependent previews without rewriting texel indices.

#### Scenario: Palette swap

- **WHEN** two palette entries have identical RGB values but different indices or high bits
- **THEN** a swap changes the selected binding while preserving both source words and packed indices
- **AND** reopening the export reproduces the new binding

#### Scenario: Direct color

- **WHEN** a direct-color texture has no CLUT
- **THEN** the inspector exposes its original color words and requires no palette

### Requirement: Inspect placement and resource budgets

The VRAM editor SHALL show page, palette and framebuffer rectangles in word coordinates. Diagnostics SHALL distinguish intentional sharing from conflicts and identify impacted consumers, geometry counts, primitive counts and usage against the selected budget. Invalid placements SHALL block export.

#### Scenario: Packed width

- **WHEN** three 16-texel rows use 4-bit, 8-bit and 16-bit storage
- **THEN** the VRAM view shows respective widths of 4, 8 and 16 words

#### Scenario: Collision

- **WHEN** a moved palette overlaps a reserved framebuffer region
- **THEN** the report names both allocations and the overlapping range
- **AND** undo clears the conflict and restores prior bindings

#### Scenario: Budget excess

- **WHEN** a scene exceeds the configured primitive limit by one
- **THEN** the panel reports the actual count, limit and contributing objects before export
