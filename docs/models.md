# PlayStation models and animation

Open **PSX** in the 3D Viewport sidebar. Expand **Models and animation** and choose **Model / TOD / Inspect HMD**. The importer accepts files up to 32 MiB.

## Format coverage

| File | Current behavior | Limits |
| --- | --- | --- |
| RSD | Import local PLY geometry and MAT C/G colors | First color per polygon. Unchanged export preserves local companions including validated GRP and COD files. |
| TMD | Import unmapped polygon packets with source normals, UVs, colors and page bindings. Write supported edits to a new copy | Flat preview uses the first face color. Scale exponents from −31 to 31 are applied. The Blender reader rejects lines and sprites. |
| PMD | Import untextured polygon groups with independent or shared vertices | Native builds reject ambiguous group pointer bases. The Python fallback assumes file-relative groups. Original SDK compatibility remains unverified. |
| [HMD](hmd.md) | Inspect headers, import experimental rigs, lit polygons, coordinate sequences and MIMe weights | See the synthetic coverage table. No independent original model verdict. |
| TOD | Import absolute RST, initial parent links and translation deltas as held keys. Bake selected world transforms to absolute RST samples | Translation deltas require a previous local translation. Changing parents and differential rotation or scale are rejected. Absolute look-at cameras and directional lights are supported. Unsupported packet types produce a warning. |

Binary models default to 100 file units per Blender unit. File coordinates (X, Y, Z) map to Blender (X, Z, −Y). RSD uses unscaled coordinates. [BOF3 AREA meshes](area-materials.md#area-coordinates) use a different mapping.

Both ZIPs use Rust to read TMD, PMD, RSD sets and TOD frames. The Python readers remain available for source installations without the native library. Native RSD import requires valid group and coordinate tables. Keep the whole set under 32 MiB including filenames and length fields. If an import fails, restore the original companions alongside the RSD and retry in a new collection. If export fails verification, keep the blend file and restore the exact source bytes before retrying with a new destination.

## HMD rigs and retargeting

Opening an HMD reports its header and coordinate count without adding scene objects. Enable **Import experimental HMD rest rig** for unmapped coordinates and supported private lit triangles and quads. The armature stores each coordinate ID, source offset, pivot and local rest matrix. Meshes follow rigid bone transforms. Unknown sections are listed in the rig's `psx_unknown` property. Select the rig and choose **Export HMD rest geometry** for a new directory. This path writes grid-aligned vertex edits and retains original rig, material and animation bytes. Unknown sections block vertex edits.

For a supported coordinate sequence select the rig, set the source frequency and sequence number, then choose **Load HMD sequence**. The default 30 Hz is a user-adjustable assumption. Blender samples linear keys into held Action keys. Use a fresh rig for another take. Use **MIMe weights** to edit a shared shape and its normal deltas. **Key MIMe reset** inserts zero weights at the current frame. Animated normal deltas affect the PSX preview. See [HMD source fields](hmd.md) for explicit output edits.

For retargeting, select a source armature and make a second local armature active. Each blank joint field defaults to the source name. Map renamed joints explicitly. Resolve missing joints, duplicate targets and mismatched parents before using **Bake to active armature**. The target must have no existing animation. Bake constraints first. The operator samples local pose channels over the timeline, corrects rest orientation, rejects shear and creates a target Action. It leaves the original frame and source Action intact.

## Preserve a source document

Import a model and keep its originals available at the same paths. The blend file stores a document UUID, object and element IDs, unit scale and SHA-256 digests. The verified files supply the baseline. Use **Export source document** in the PSX sidebar with one linked object active in Object Mode. Pick a new directory under an existing parent. Blender stages the whole set, reopens it, checks its bytes and publishes it together. A changed companion, duplicate object ID or changed topology blocks export. Restore the original or import a fresh collection and reconcile edits there.

Edit TMD or PMD positions on the source grid. Keep object transforms at identity. For TMD use **PSX UV** and **PSX RGB** in the mesh. Flat colors share a single record, so change all its corners together. Select a **Source face** by its zero-based index to see its byte range, shading and lighting. Toggle double-sided drawing, semitransparency or texture modulation there. Page and CLUT fields are packed words. Check the displayed word origins against the intended upload before changing either. The inspector does not check overlap with other uploads. The document packet limit counts a quad once. Restore the intended profile limit if misconfigured or reduce geometry in the original authoring project before importing again.

**Export flat TMD** also offers **Also compile PMD and RSD in a new folder** in native builds. Selecting `card.tmd` with that option creates `card.models/` with model.tmd, model.pmd and model.rsd plus PLY and MAT. All three use the same integer file coordinates. RSD opens at unscaled size. Choose a new folder name for each run.

Only the listed fields are exported. Changes to Blender materials and custom normals stay in Blender. **Export flat TMD** creates a new triangulated model from the evaluated mesh and recalculates normals. See the [development checks](../native/README.md#run-the-checks).

## Play and bake TOD motion

For multi-object TOD clips, set unique integer `psx_id` custom properties to match the packet IDs. Imported models use zero-based indices. Baking falls back to selection enumeration when IDs are missing. A single target accepts a single track regardless of ID.

Select unparented local targets without existing animation. For scene tracks, also select one camera and one light with the matching `psx_id`. Their ID namespaces are separate and default to zero. The camera becomes the scene camera. The PSX preview uses the light object's orientation and display color. Restore the old camera or clear **TOD light** to switch back. For a one-shot cue add a timeline marker such as `PSX:flash`. The sidebar counts crossings while playing forward and clears the counts on stop. These cues do not run scripts.

TOD import resolves packets in file order and stores absolute local keys at each channel change. Blender uses the preceding held key as the checkpoint for each channel. Editing a parent key updates its descendants through the dependency graph. A local edit lasts until the next key on that channel, including keys originally encoded as deltas. Reimport the source to reconstruct the original deltas.

Import keeps the scene frame rate, converts 60 Hz ticks to fractional held keys, replaces the frame range and moves to frame 1. A zero resolution uses one tick. Rotation assumes XYZ Euler order. Bake at a frame rate dividing 60 Hz, with up to 100,000 object samples. Choose **Check TOD bake precision** and read the new **TOD bake preview** in the Text Editor. It lists timing drift and the largest rounding error per object and channel. Use the same units for the check and export. Overflow blocks export.
