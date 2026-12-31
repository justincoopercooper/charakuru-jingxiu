# Masked Lab calibration and VRM Base Color

`python -B scripts/region_lab_transfer.py --config JOB.json` compares CIELAB D65
L20/L85 and chroma within explicit, non-overlapping semantic masks. Use a
neutral design swatch or independently calibrated reference; exclude inks,
eyes, trim, background and effects. Keep the source atlas and mesh UVs intact.
For flat reference patches the tool uses one anchor rather than flattening the
source contrast. See `region_lab_transfer.py` for the color job fields.

Run `python -B scripts/install_vrm_base_color.py --config INSTALL.json` to
attach the generated PNG in a new VRM 1.0. Example install job, with paths
relative to the job file:

```json
{
  "input_vrm": "exported.vrm",
  "output_vrm": "exported-lab.vrm",
  "report": "base-color-install.json",
  "materials": [{
    "material": "ExactExportedMaterialName",
    "expected_texcoord": 1,
    "source_image": "exact-source-atlas.png",
    "replacement_png": "source-atlas-lab.png"
  }]
}
```

The source can be an extracted image or another encoding of exactly the same
decoded pixels. Use the actual exported material, not a name guessed from an
upstream BLEND, and the effective UV set (including texture transform overrides).
`expected_embedded_sha256` is an optional guard for the selected embedded PNG or
JPEG alone. The installer compares decoded pixels whether or not it is supplied
and reports the fingerprints of the selected images, not of the whole VRM.
Lossy recompression or resizing changes the source: remeasure the exported atlas
instead of forcing a mismatch. Nonmatching dimensions, alpha, UV or image
identity are errors. The tool appends a PNG and redirects only the listed Base
Color slots; it keeps the original BIN prefix and the original texture entries
for other materials or shader inputs still using them. It does not modify
`baseColorFactor`, MToon shade textures/factors, or any geometry.

Install after lossy texture optimization and NPR processing, or disable those
rewrites for the calibrated textures. Use `--no-mouth-refine` with the NPR
upgrader when keeping the preexisting facial atlas. Regenerate skin-matched
face cards after face calibration so they sample the new texture and shader
parameters. A localized atlas edit is not permission to change a whole-material
shade factor: that independent optional step requires a full-material sample
and compensation for any active `shadeMultiplyTexture`.
