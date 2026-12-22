# PSX-OBJ for Blender

PSX-OBJ imports PlayStation models into Blender 5.0, plays TOD animations and previews scenes at 320 × 240. The optional Breath of Fire III (BOF3) adapter loads textured meshes from AREA archives and verifies edits against the original files.

## Install the extension

The package builder targets Linux x86-64. Run commands from the PSX-OBJ checkout with Blender 5.0, Python 3 and Rust 1.98 or newer on your path. The builder reads the GPL text from `/usr/share/common-licenses/GPL-3`.

- For RSD, TMD, PMD, HMD, TOD and TIM files, run `python3 scripts/package.py`. This creates the standalone ZIP.
- For BOF3, [build the BOF3 package](native/README.md#build-the-bof3-package). It includes the same tools plus the EMI list. Supply your own extracted US game files.

In Blender Preferences, use **Install from Disk** to install one ZIP from `dist/`. Enable **PSX-OBJ**. In the 3D Viewport, press **N** and open the **PSX** tab.

If you use the [managed dotfiles installation](native/README.md#update-a-managed-installation), update it there instead. Loading both copies can register the same operators twice.

## Open a BOF3 mesh

Before starting Blender, set `BOF3_DISC_ROOT` to the extracted directory that contains `BIN`. The managed BOF3 installation defaults to the sibling checkout at `../rebof3-simple/out/extracted`.

```sh
BOF3_DISC_ROOT="$PWD/../rebof3-simple/out/extracted" blender
```

1. Open **PSX**. The list fills as the extension finds EMI files with supported meshes. Use the refresh icon after changing the extraction.
2. Select **WORLD00 / AREA001.EMI** and click **Mesh 0**. Blender imports the texture, applies the initial position and facing, and frames the mesh.
3. Choose **Toggle PSX preview** to inspect the result. Click it again to return to Blender shading.

Meshes with several locations have a button for each distinct placement. **Local** means the mesh has no linked placement and opens at the origin. Magenta faces indicate missing texture or palette data.

To save edits, expand **Edit and export AREA** and choose **Export verified AREA folder**. Use a new directory. Read the [AREA editing guide](docs/area-materials.md) before changing vertices, UVs or palettes. Keep the original EMI available for verification.

## Open a model and play motion

1. Under **Models and animation**, choose **Model / TOD / Inspect HMD**. Select a TMD, PMD or RSD model. Keep RSD companion files together.
2. Leave the imported objects selected. Use the same command to open a matching TOD file. Blender replaces the timeline range and moves to frame 1.
3. Choose **Play / Pause** or scrub the timeline. Under **Display and lighting**, adjust the light, fog and background for the PSX preview.

HMD opens in inspection mode by default. To try supported geometry and animation, enable **Import experimental HMD rest rig** in the import dialog. [HMD coverage](docs/hmd.md) lists the tested packet types and remaining gaps.

## Choose an export

| Goal | Command | What to expect |
| --- | --- | --- |
| Preserve a linked model | **Export source document** | Writes a checked copy of the original file set. RSD geometry must remain unchanged. |
| Create a new model | **Export flat TMD** | Triangulates the evaluated mesh. Enable **Also compile PMD and RSD in a new folder** for companion outputs. |
| Save object motion | **Bake selected motion to TOD** | Bakes absolute transforms. Run **Check TOD bake precision** first to inspect rounding. |
| Capture the scene camera | **Export PSX camera frames** | Writes RGB555 frames and JSON metadata. |

See [model editing and animation](docs/models.md) for supported edits, coordinate conventions and rig controls.

## Preview accuracy and development

The preview uses affine texture mapping and five bits per color channel. It estimates lighting and draw order. Intersecting triangles can sort incorrectly. [Emulator comparisons](docs/emulator.md) cover specific recorded commands. Hardware accuracy remains unverified.

- [Preview, TIM textures and camera output](docs/preview.md)
- [Native builds, packaging and tests](native/README.md)
