# psx-blender-validation

## Purpose

Reproduce failures in model conversion, animation playback and rendering with separate evidence for each claim and no bundled game content.

## ADDED Requirements

### Requirement: Exercise complete editor round trips

Headless validation SHALL report fixture identity, format coverage, Blender and adapter versions, settings and individual results for load, save, reopen, export, byte comparison, edited reconstruction and rejection of invalid inputs. Synthetic fixtures SHALL cover every supported format and remain runnable without user media.

#### Scenario: Unchanged and edited cases

- **WHEN** a synthetic suite runs a no-edit round trip and a single-field edit
- **THEN** the first case compares all source bytes and the second checks the expected decoded field and all unaffected ranges
- **AND** the failure report names the first divergent file, record and offset

#### Scenario: Invalid input

- **WHEN** a fixture contains an out-of-bounds primitive
- **THEN** the test checks that the importer reports the record and preserves the scene and existing files

### Requirement: Qualify local BOF3 evidence independently

Validation SHALL accept local selections from rebof3-simple and compare adapter and harness identities, exported records, edits and reconstruction. It SHALL report actual format coverage separately from synthetic coverage. Game data, extracted assets and reference images SHALL stay outside distributable fixtures and packages.

#### Scenario: Missing local assets

- **WHEN** a runner has synthetic fixtures but no qualified game sources
- **THEN** generic checks run and the BOF3 category is unverified with a reason

#### Scenario: Different selection

- **WHEN** the supplied archive digest differs from the reference selection
- **THEN** the comparison stops for that asset and reports the mismatch before assigning a verdict

### Requirement: Compare motion at source ticks

Validation SHALL compare each tick's local and world transforms, MIMe weights, deformed positions and normals, camera, lighting and event state against independent samples. It SHALL declare units and tolerances before comparison and identify the first failing tick, object and channel.

#### Scenario: Transient mismatch

- **WHEN** a child translation diverges for one tick between matching endpoints
- **THEN** the report identifies that tick, the child ID, expected and observed values and applicable tolerance
- **AND** matching endpoints do not pass the sequence

### Requirement: Distinguish visual accuracy from structural success

The comparison SHALL record capture origin, frame or field, camera, draw state, VRAM identity, region and resolution. It SHALL compare every aligned raw reference frame exactly against independent emulator captures and separately evaluate available hardware captures. It SHALL state any hardware capture conversion and tolerance. Missing or incompatible evidence SHALL remain unverified.

#### Scenario: One divergent pixel

- **WHEN** a raw reference frame differs from the matching emulator capture by one channel bit
- **THEN** the report fails that frame, gives the pixel coordinates and both words, and links contributing packets when tracing is available
- **AND** the report distinguishes unknown attribution from a confirmed primitive mismatch

#### Scenario: Independent verdicts

- **WHEN** a model passes byte reconstruction and emulator comparison but no hardware capture exists
- **THEN** the hardware verdict remains unverified and the report retains the two successful results

#### Scenario: Different display state

- **WHEN** two captures differ in field parity or initial VRAM state
- **THEN** the report identifies the incompatible state and withholds a pixel accuracy verdict
