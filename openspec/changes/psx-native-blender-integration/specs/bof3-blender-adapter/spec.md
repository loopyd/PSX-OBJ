# bof3-blender-adapter

## Purpose

List supported local BOF3 meshes in Blender and exchange verified object edits with the same native contract used by the BOF3 harness.

## ADDED Requirements

### Requirement: Isolate the optional binding

The extension SHALL check the versioned libbof3objects ABI and record version before use. Both ZIP and dotfiles installations SHALL expose adapter availability and actionable compatibility diagnostics for the Blender Python runtime. Generic Sony file workflows SHALL work without BOF3 software or media.

#### Scenario: Optional module unavailable

- **WHEN** the Cython module is missing or its ABI is incompatible
- **THEN** the PSX panel identifies the unavailable feature and compatibility issue
- **AND** a standalone TMD can still be imported and exported

### Requirement: List and import qualified meshes

The sidebar SHALL list only local EMI archives with supported meshes and SHALL populate the list from the configured extraction without a file picker. It SHALL use the library's catalog, dependency links, source digests, entry IDs and byte ranges. It SHALL require an explicit choice for ambiguous matches and expose missing dependencies before editing.

#### Scenario: Import and place

- **WHEN** the artist clicks a mesh in the selected EMI
- **THEN** Blender imports it, applies its linked initial position and facing, and frames it in the viewport
- **AND** distinct locations have separate actions, identical locations share one action and meshes without a location are labeled local
- **AND** exported vertex edits stay in local coordinates

#### Scenario: Duplicate selection

- **WHEN** two archives have the same object number and different motion sets
- **THEN** the EMI list distinguishes both sources and their linked selections
- **AND** selecting one loads only the corresponding hierarchy, motion and materials

#### Scenario: Textured AREA mesh

- **WHEN** the selected quads resolve to a complete four-bit page and a palette upload
- **THEN** Blender assigns nearest-sampled materials using the original indices and each face's palette
- **AND** the packed images and indexed camera inputs survive saving and reopening
- **AND** a bank edit updates the selected faces while preserving packed texel indices

#### Scenario: Unresolved AREA material

- **WHEN** a quad has no usable texture or palette upload
- **THEN** the importer identifies the unresolved faces and displays a missing-material marker

#### Scenario: Reopen a project

- **WHEN** a source file moved after the project was saved
- **THEN** the selected mesh permits relinking to a matching digest and retains the saved object IDs
- **AND** a different digest blocks replacement export until the artist resolves the mismatch

### Requirement: Exchange records through the native library

The adapter SHALL use caller-owned input and output buffers for versioned queries, export, import and verification without requiring a CLI process. Loading into Blender SHALL consume BOF3 export records. Writing a replacement SHALL submit BOF3 import edits. Failures SHALL identify the affected records and preserve scene edits and existing files.

#### Scenario: Cross-client edit

- **WHEN** the adapter and harness submit the same representable edit for the same source selection
- **THEN** both produce byte-identical reconstructed sources and equivalent verification categories
- **AND** Blender publishes only complete verified results to a fresh destination

#### Scenario: Capacity retry

- **WHEN** a native result needs multiple buffers and one is too short
- **THEN** no partial payload reaches the scene or filesystem and the adapter retries with the reported capacities

#### Scenario: Missing verification

- **WHEN** the library cannot verify a required dependency
- **THEN** the export report identifies the missing evidence and no replacement is published
