# Legacy / Superseded Scripts

These scripts are kept purely for historical reference and are **no longer part of the primary `charakuru-jingxiu` pipeline** (they overlap or conflict with the unified single-source-of-truth scripts):

- `patch_vrm_physics_and_mtoon.py` — superseded by `apply_pro_anime_mtoon.py` + `bake_anime_npr_vrm.py`
- `patch_vrm_reference_and_constraints.py` — superseded by `apply_pro_anime_mtoon.py` + smooth 8-column skirt drivers
- `install_vrm_base_color.py` — superseded by `bake_toon_emit_4k.py --uv-masks`
- `region_lab_transfer.py` — superseded by `bake_toon_emit_4k.py --uv-masks` (multi-pass color layering caused washed/neon shifts)
