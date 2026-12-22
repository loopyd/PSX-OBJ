# psx-model-interchange

## Purpose

Let artists edit Sony PlayStation models in Blender and reconstruct source files without losing packet identities or unrelated data.

## ADDED Requirements

### Requirement: Recognize and reconstruct Sony assets

The extension SHALL import and export RSD companion sets, TMD, PMD, HMD and TOD using structural checks, source-specific units and reversible axis, winding and scale conversions. It SHALL validate record lengths, indices, pointer bases and required dependencies before changing the scene.

#### Scenario: RSD set

- **WHEN** a local RSD references PLY, MAT, GRP, COD and TIM resources
- **THEN** the model retains polygon, material, group, coordinate and texture assignments
- **AND** export and reopen preserve each companion association

#### Scenario: Shared vertices

- **WHEN** a PMD with shared and independent vertex groups and a multi-object TMD with separate normals are imported
- **THEN** each object retains its source vertex sharing, primitive order, normal indices and winding
- **AND** re-export preserves each format's distinct layout

#### Scenario: Ambiguous signature

- **WHEN** a TOD and HMD share the initial byte 0x50
- **THEN** the importer resolves each by its record structure or reports ambiguity without inserting objects

#### Scenario: Bad reference

- **WHEN** a required companion is absent or a pointer lies beyond the source
- **THEN** the error identifies the dependency or record and the current selection, scene and timeline stay unchanged

### Requirement: Decode HMD records with explicit coverage

The importer SHALL resolve block and coordinate tables, parent references, pre-process and post-process primitives, shared and private vertex and normal arrays, primitive drivers, texture references, animation sequences and MIMe records. It SHALL report each record as decoded, opaque or invalid with its source range and driver identity where present.

#### Scenario: Hierarchical asset

- **WHEN** a valid HMD uses two coordinates, shared geometry, an animation sequence and a deformation stream
- **THEN** the imported scene exposes both transforms, shared references, motion and deformable geometry
- **AND** the inspector accounts for every block including processing blocks

#### Scenario: Unknown driver

- **WHEN** a bounded driver record cannot be interpreted
- **THEN** the inspector identifies the unresolved driver and preserves its bytes
- **AND** the asset cannot receive a complete decoding verdict

#### Scenario: Cyclic hierarchy

- **WHEN** a coordinate is its own ancestor
- **THEN** import reports the cycle and creates no partial rig

### Requirement: Preserve originals and constrain edits

The extension SHALL retain stable source and record IDs through renaming, save, reopen, undo and reimport. Unchanged supported exports SHALL be byte-identical across all files. Edited exports SHALL preserve unrelated bytes and report dependent changes. An unsupported or ambiguous edit SHALL leave all destinations untouched.

#### Scenario: Unchanged after reload

- **WHEN** a model is renamed, saved, reopened and exported with its original sources available
- **THEN** every exported file compares equal to the corresponding original including padding and unknown fields

#### Scenario: Edit and undo

- **WHEN** an artist changes one shared vertex, checks the affected primitives and undoes the edit
- **THEN** the original record links and source values return and export reproduces the original bytes

#### Scenario: Unsafe relocation

- **WHEN** a topology edit would move an opaque record with unresolved references
- **THEN** export identifies the blocking record and writes no replacement
