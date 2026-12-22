# psx-animation-authoring

## Purpose

Make skeletal animation, MIMe deformation and synchronized scene tracks editable without losing source timing or precision.

## ADDED Requirements

### Requirement: Represent hierarchy and motion

The extension SHALL map HMD coordinates and object links to editable armatures and object transforms with stable source bindings, rest poses and pivots. It SHALL evaluate HMD sequences and TOD absolute, differential, parent and matrix updates in source order and expose clips as Actions usable in the Dope Sheet, Graph Editor and NLA.

#### Scenario: Parent and delta

- **WHEN** a parent rotates while a child receives a differential translation
- **THEN** the child's local and world transforms at each source tick agree with the decoded sequence
- **AND** directly seeking to the last tick gives the same transform as playing from the start

#### Scenario: Clip editing

- **WHEN** an artist places two Actions in the NLA and changes a key in the Graph Editor
- **THEN** scrubbing the strip and baking the selected range reflect the edit without changing either source ID

### Requirement: Edit MIMe deformation

The extension SHALL expose vertex differences as shape keys and retain normal differences, coordinate targets, weights, reset records and shared indices. It SHALL evaluate combined skeletal and deformation tracks in source order and preserve their separate bindings on export.

#### Scenario: Two active keys

- **WHEN** two MIMe weights affect a shared vertex during a joint rotation
- **THEN** all consumers see the expected deformed position and normal at each sampled tick
- **AND** a reset returns to the undeformed base and seeking backward does not accumulate differences

#### Scenario: Broken correspondence

- **WHEN** topology changes invalidate a MIMe target
- **THEN** the inspector names the lost indices and blocks ambiguous baking

### Requirement: Keep scene events synchronized

Playback and export SHALL preserve source tick rate, loop boundaries, root motion, visibility, camera and light tracks, animation events and linked effects. Scrubbing SHALL reconstruct state without duplicating one-shot events.

#### Scenario: Loop and seek

- **WHEN** a clip triggers an effect at tick 3 and changes camera and light state at tick 4
- **THEN** a forward loop fires the event once per crossing and a seek restores the expected state
- **AND** the last sample lasts its full source duration

### Requirement: Retarget and bake deterministically

Retargeting SHALL expose source-to-target mappings and unresolved joints. Bake preview SHALL report timing changes, numeric range failures and quantization error per channel before export. Repeated bakes of the same range and settings SHALL produce identical bytes without altering the current frame or source Actions.

#### Scenario: Missing target

- **WHEN** a required child has no compatible target joint
- **THEN** the artist can inspect the missing mapping and cannot publish a partial clip

#### Scenario: Precision limit

- **WHEN** a selected channel falls between representable values and another exceeds the source range
- **THEN** preview shows the original and quantized values and blocks overflow
- **AND** after correction the reopened clip matches the preview at every source tick
