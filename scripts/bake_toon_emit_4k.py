r"""Universal Blender Cycles EMIT 4K Anime Toon + AO Baker (Character-Agnostic).

Eliminates flat/plastic raw AI albedo textures before VRM 1.0 export by baking
crisp cel-shaded anime fold/strand depth (geometry Ambient Occlusion + subtle
studio directional Toon shading + color-temperature-aware chromatic shadows) into
4096x4096 PNG textures via Cycles `EMIT` baking.

Key guarantees:
  - 100% character-agnostic (auto-discovers Body and Hair meshes/materials,
    auto-detects warm vs cool palette from textures, zero hardcoded coordinates).
  - Never touches Face8K / eye / mouth materials (preserves 8K facial fidelity).
  - Uses UV-safe margin=8px and Standard color management (never AgX washout).

Usage:
  blender --background --python bake_toon_emit_4k.py -- \
    --in <in.blend> --out-dir <dir> [--size 4096] [--samples 24] [--palette auto|warm|cool]
"""
import argparse
import json
import os
import sys
import bpy
import numpy as np


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="in_blend", required=True)
    ap.add_argument("--out-dir", dest="out_dir", required=True)
    ap.add_argument("--size", type=int, default=4096)
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--palette", choices=["auto", "warm", "cool"], default="auto")
    ap.add_argument("--ao-dist", type=float, default=0.14)
    ap.add_argument("--uv-masks", dest="uv_masks", default="", help="Optional JSON from clean_head_body_seam.py for 1:1 UV-masked Face8K skin match")
    ap.add_argument("--no-hide-others", action="store_true", help="Do not isolate target object during Cycles AO bake")
    return ap.parse_args(argv)


def _rasterize_tris_np(tri_list, W, H, pad_px=3):
    mask = np.zeros((H, W), dtype=bool)
    for tri in tri_list:
        (u0, v0), (u1, v1), (u2, v2) = tri
        xs = [u0 * W, u1 * W, u2 * W]
        ys = [v0 * H, v1 * H, v2 * H]
        x0 = max(0, int(np.floor(min(xs))) - pad_px)
        x1 = min(W - 1, int(np.ceil(max(xs))) + pad_px)
        y0 = max(0, int(np.floor(min(ys))) - pad_px)
        y1 = min(H - 1, int(np.ceil(max(ys))) + pad_px)
        if x1 >= x0 and y1 >= y0:
            mask[y0:y1 + 1, x0:x1 + 1] = True
    return mask


def _sample_face8k_skin_rgb():
    """Sample lit Face8K skin median RGB (0..1) directly from the blend file."""
    for mat in bpy.data.materials:
        if not mat or "face" not in mat.name.lower() or "ea_card" in mat.name.lower():
            continue
        img = find_base_image(mat)
        if not img or img.size[0] == 0:
            continue
        w, h = img.size[0], img.size[1]
        arr = np.asarray(img.pixels[:], dtype=np.float32).reshape((h, w, 4))[..., :3]
        sub = arr[::max(1, h // 128), ::max(1, w // 128), :].reshape(-1, 3)
        m = (sub[:, 0] > 0.72) & (sub[:, 1] > 0.58) & (sub[:, 2] > 0.50) & ((sub[:, 0] - sub[:, 2]) < 0.28)
        if m.sum() > 30:
            return np.percentile(sub[m], 75, axis=0).astype(np.float32)
    return None


def _postprocess_baked_image(bake_img, src_img, role, masks_data=None, face_skin_rgb=None):
    """Recover unbaked pure-black texels (e.g. shared Face_Morph material islands)
    and optionally unify exact UV-masked skin zones 1:1 to Face8K."""
    w, h = bake_img.size[0], bake_img.size[1]
    baked = np.asarray(bake_img.pixels[:], dtype=np.float32).reshape((h, w, 4))
    rgb = baked[..., :3]

    src_tmp = None
    src_rgb = None
    if src_img and src_img.size[0] > 0 and src_img.size[1] > 0:
        if src_img.size[0] != w or src_img.size[1] != h:
            src_tmp = src_img.copy()
            src_tmp.scale(w, h)
            src_rgb = np.asarray(src_tmp.pixels[:], dtype=np.float32).reshape((h, w, 4))[..., :3]
        else:
            src_rgb = np.asarray(src_img.pixels[:], dtype=np.float32).reshape((h, w, 4))[..., :3]

    # 1. Recover ALL unbaked pure-black pixels (fixes shared Face_Morph chin/forehead black bars!)
    if src_rgb is not None:
        valid_both = (rgb.mean(axis=2) > 0.22) & (src_rgb.mean(axis=2) > 0.22)
        if valid_both.sum() > 100:
            ratio = np.clip(np.median(rgb[valid_both] / np.maximum(src_rgb[valid_both], 0.04), axis=0), 0.72, 1.15)
        else:
            ratio = np.array([1.0, 1.0, 1.0], dtype=np.float32)
        unbaked = (rgb.max(axis=2) < 0.11) & (src_rgb.max(axis=2) > 0.16)
        n_rec = int(unbaked.sum())
        if n_rec > 0:
            rgb[unbaked] = np.clip(src_rgb[unbaked] * ratio[None, :], 0.0, 1.0)
            print(f"  [{role}] Recovered {n_rec} unbaked black pixels from source texture (ratio={ratio.round(3).tolist()})")

    # 2. Exact UV-masked 1:1 Face8K skin unification (zero fragile R-B thresholds!)
    if masks_data and face_skin_rgb is not None:
        if role == "body":
            for key, ao_min in (("neck_tris", 0.90), ("hand_tris", 0.90)):
                tris = masks_data.get(key) or []
                if not tris:
                    continue
                m = _rasterize_tris_np(tris, w, h, pad_px=4)
                valid = m & (rgb.mean(axis=2) > 0.16)
                if valid.sum() > 30:
                    px = rgb[valid]
                    lum = 0.299 * px[:, 0] + 0.587 * px[:, 1] + 0.114 * px[:, 2]
                    lp = max(float(np.percentile(lum, 75)), 0.08)
                    ao = np.clip(lum / lp, ao_min, 1.02)
                    rgb[valid] = np.clip(face_skin_rgb[None, :] * ao[:, None], 0.0, 1.0)
                    print(f"  [body] Unified {key} ({int(valid.sum())} px) 1:1 to Face8K {(face_skin_rgb*255).round(1).tolist()}")
                rgb[m & (rgb.mean(axis=2) <= 0.16)] = face_skin_rgb
        elif role == "hair" and src_rgb is not None:
            chin_tris = (masks_data.get("fm_hh_tris") or []) + (masks_data.get("kept_chin_tris") or [])
            if chin_tris:
                m = _rasterize_tris_np(chin_tris, w, h, pad_px=6)
                skin_px = m & (src_rgb[..., 0] > 0.70) & (src_rgb[..., 1] > 0.55) & (src_rgb[..., 2] > 0.47)
                if skin_px.sum() > 30:
                    px = src_rgb[skin_px]
                    lum = 0.299 * px[:, 0] + 0.587 * px[:, 1] + 0.114 * px[:, 2]
                    lp = max(float(np.percentile(lum, 75)), 0.08)
                    ao = np.clip(lum / lp, 0.94, 1.01)
                    rgb[skin_px] = np.clip(face_skin_rgb[None, :] * ao[:, None], 0.0, 1.0)
                    print(f"  [hair] Unified under-chin/shared Face_Morph skin ({int(skin_px.sum())} px) 1:1 to Face8K")

    baked[..., :3] = np.clip(rgb, 0.0, 1.0)
    bake_img.pixels.foreach_set(baked.ravel())
    if src_tmp is not None:
        bpy.data.images.remove(src_tmp)


def find_base_image(mat):
    if not mat or not mat.node_tree:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image and n.image.size[0] > 0:
            return n.image
    return None


def detect_palette_from_img(img):
    if img is None:
        return "warm"
    # Downsample check via stride on pixel array
    px = img.pixels[:]
    step = max(4, (len(px) // 4 // 4096) * 4)
    rs, bs, cnt = 0.0, 0.0, 0
    for i in range(0, len(px) - 3, step):
        r, g, b = px[i], px[i + 1], px[i + 2]
        mx = max(r, g, b)
        mn = min(r, g, b)
        if mx > 0.12 and mn < 0.95:
            rs += r
            bs += b
            cnt += 1
    if cnt < 10:
        return "warm"
    return "warm" if (rs - bs) / cnt >= 0.04 else "cool"


def build_anime_toon_ao_emit_tree(mat, src_img, role, palette, ao_dist):
    """Build a clean, vivid anime Toon + Geometry AO + Studio Shading Emission graph.

    Combines:
      1. Crisp base color (slight anime vibrance lift)
      2. True 3D geometry Ambient Occlusion (cloth folds, collar, skirt pleats, hair clumps)
      3. Gentle directional studio shading (upper-front-right key light so folds pop naturally)
      4. Chromatic shadow tint (warm rose-lavender / golden-amber for warm palette,
         cool periwinkle-violet for cool palette — NEVER muddy grey/black!).
    """
    nt = mat.node_tree
    nt.nodes.clear()

    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    emit_n = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(emit_n.outputs["Emission"], out_n.inputs["Surface"])

    tex_n = nt.nodes.new("ShaderNodeTexImage")
    tex_n.image = src_img
    tex_n.interpolation = "Cubic"

    # Subtle anime saturation/contrast polish without blowing out highlights
    hsv_n = nt.nodes.new("ShaderNodeHueSaturation")
    hsv_n.inputs["Saturation"].default_value = 1.06 if role == "body" else 1.08
    hsv_n.inputs["Value"].default_value = 1.00
    nt.links.new(tex_n.outputs["Color"], hsv_n.inputs["Color"])

    # 1. Geometry Ambient Occlusion (crease & fold depth)
    ao_n = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao_n.samples = 16
    ao_n.inside = False
    ao_n.only_local = False
    ao_n.inputs["Distance"].default_value = ao_dist if role == "body" else ao_dist * 0.75

    ao_ramp = nt.nodes.new("ShaderNodeValToRGB")
    ao_ramp.color_ramp.interpolation = "EASE"
    if role == "body":
        ao_ramp.color_ramp.elements[0].position = 0.24
        ao_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ao_ramp.color_ramp.elements[1].position = 0.86
        ao_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    else:
        # Hair clumps: crisp deep shadow inside overlapping strands
        ao_ramp.color_ramp.elements[0].position = 0.18
        ao_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ao_ramp.color_ramp.elements[1].position = 0.84
        ao_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(ao_n.outputs["AO"], ao_ramp.inputs["Fac"])

    # 2. Gentle studio key-light directional shading (N dot L) for subtle 3D form
    geom_n = nt.nodes.new("ShaderNodeNewGeometry")
    dot_n = nt.nodes.new("ShaderNodeVectorMath")
    dot_n.operation = "DOT_PRODUCT"
    # Upper front-right studio key light in Blender Z-up coordinates (-Y is front)
    dot_n.inputs[1].default_value = (0.28, -0.78, 0.56)
    nt.links.new(geom_n.outputs["Normal"], dot_n.inputs[0])

    ndotl_ramp = nt.nodes.new("ShaderNodeValToRGB")
    ndotl_ramp.color_ramp.interpolation = "EASE"
    ndotl_ramp.color_ramp.elements[0].position = -0.35
    ndotl_ramp.color_ramp.elements[0].color = (0.35, 0.35, 0.35, 1.0)
    ndotl_ramp.color_ramp.elements[1].position = 0.55
    ndotl_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(dot_n.outputs["Value"], ndotl_ramp.inputs["Fac"])

    # Combine AO (72% weight) + directional form (28% weight)
    comb_n = nt.nodes.new("ShaderNodeMath")
    comb_n.operation = "MULTIPLY"
    nt.links.new(ao_ramp.outputs["Color"], comb_n.inputs[0])
    nt.links.new(ndotl_ramp.outputs["Color"], comb_n.inputs[1])

    # Chromatic anime shadow color (multiplied onto base color for recessed folds/strands)
    if role == "skin":
        shad_tint = (0.88, 0.76, 0.74, 1.0)
    elif palette == "cool":
        shad_tint = (0.66, 0.70, 0.86, 1.0) if role == "body" else (0.58, 0.64, 0.84, 1.0)
    else:
        # Warm palette: clean rose-lavender cloth shadow (white cloth stays crisp, never yellow-dirty!),
        # warm golden-caramel shadow for hair
        shad_tint = (0.68, 0.63, 0.74, 1.0) if role == "body" else (0.66, 0.49, 0.38, 1.0)

    shad_mul = nt.nodes.new("ShaderNodeMix")
    shad_mul.data_type = "RGBA"
    shad_mul.blend_type = "MULTIPLY"
    shad_mul.inputs["Factor"].default_value = 1.0
    nt.links.new(hsv_n.outputs["Color"], shad_mul.inputs["A"])
    shad_mul.inputs["B"].default_value = shad_tint

    # Blend between shaded color (when AO/NdotL is dark) and bright base color
    mix_final = nt.nodes.new("ShaderNodeMix")
    mix_final.data_type = "RGBA"
    mix_final.blend_type = "MIX"
    nt.links.new(comb_n.outputs["Value"], mix_final.inputs["Factor"])
    nt.links.new(shad_mul.outputs["Result"], mix_final.inputs["A"])
    nt.links.new(hsv_n.outputs["Color"], mix_final.inputs["B"])

    nt.links.new(mix_final.outputs["Result"], emit_n.inputs["Color"])
    return nt


def configure_cycles(samples):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False
    scene.cycles.bake_type = "EMIT"
    scene.render.bake.use_pass_direct = False
    scene.render.bake.use_pass_indirect = False
    scene.render.bake.use_pass_color = True
    scene.render.bake.margin = 8
    scene.render.bake.margin_type = "EXTEND"

    # Try GPU (CUDA/OPTIX) if available, else fast CPU
    prefs = bpy.context.preferences.addons.get("cycles")
    if prefs:
        cp = prefs.preferences
        for dev_type in ("OPTIX", "CUDA", "HIP"):
            try:
                cp.compute_device_type = dev_type
                cp.get_devices()
                gpus = [d for d in cp.devices if d.type == dev_type]
                if gpus:
                    for d in cp.devices:
                        d.use = (d.type == dev_type)
                    scene.cycles.device = "GPU"
                    print(f"Cycles bake using GPU ({dev_type})")
                    return
            except Exception:
                pass
    scene.cycles.device = "CPU"
    print("Cycles bake using CPU")


def bake_target(obj, mat, src_img, role, palette, size, ao_dist, out_png, hide_others=True, masks_data=None, face_skin_rgb=None):
    bake_img = bpy.data.images.new(name=f"Baked_{role}_{size}", width=size, height=size, alpha=False)
    bake_img.colorspace_settings.name = "sRGB"

    # Isolate target object during Cycles AO bake so overlapping meshes never bake dark neck/hair stains
    saved_hide_render = {}
    if hide_others:
        for o in bpy.data.objects:
            if o.type == "MESH" and o != obj:
                saved_hide_render[o] = o.hide_render
                o.hide_render = True

    # Build Toon+AO emit tree and attach active bake target on every material slot
    # of `obj` that shares `src_img` (so skin/lining slots on the same atlas never bake black!).
    # Non-matching slots (e.g. Face8K on Head) are left untouched and unselected.
    target_mats = []
    for ms in obj.material_slots:
        m = ms.material
        if not m:
            continue
        if m == mat or (role == "body" and find_base_image(m) == src_img):
            low = m.name.lower()
            sub_role = "skin" if "skin" in low else role
            nt = build_anime_toon_ao_emit_tree(m, src_img, sub_role, palette, ao_dist)
            bake_node = nt.nodes.new("ShaderNodeTexImage")
            bake_node.image = bake_img
            for n in nt.nodes:
                n.select = False
            bake_node.select = True
            nt.nodes.active = bake_node
            target_mats.append(m.name)
        elif m.node_tree:
            # Give non-target slots a tiny dummy active image so Cycles bake never raises
            # "No active image found in material slot" while keeping bake_img untouched.
            dummy = bpy.data.images.get("_BakeDummy64") or bpy.data.images.new("_BakeDummy64", 64, 64)
            dn = m.node_tree.nodes.new("ShaderNodeTexImage")
            dn.image = dummy
            for n in m.node_tree.nodes:
                n.select = False
            dn.select = True
            m.node_tree.nodes.active = dn

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    print(f"Baking {role} ({obj.name} / slots={target_mats}, isolate={hide_others}) -> {out_png} ({size}x{size}) ...")
    bpy.ops.object.bake(type="EMIT")

    for o, prev in saved_hide_render.items():
        o.hide_render = prev

    _postprocess_baked_image(bake_img, src_img, role, masks_data=masks_data, face_skin_rgb=face_skin_rgb)

    bake_img.filepath_raw = out_png
    bake_img.file_format = "PNG"
    bake_img.save()
    print(f"Saved: {out_png}")


def main():
    args = parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=args.in_blend)
    configure_cycles(args.samples)

    masks_data = None
    if args.uv_masks and os.path.exists(args.uv_masks):
        with open(args.uv_masks, "r", encoding="utf-8") as f:
            masks_data = json.load(f)
        print(f"Loaded UV masks from {args.uv_masks}")
    face_skin_rgb = _sample_face8k_skin_rgb()
    if face_skin_rgb is not None:
        print(f"Sampled Face8K lit skin target RGB: {(face_skin_rgb*255).round(1).tolist()}")

    # Discover Body and Hair mesh + primary material by MAX polygon count using that material
    # (prevents picking a secondary mesh like Face_Morph that only has a few hair/neck polys)
    body_pair = None
    body_polys = -1
    hair_pair = None
    hair_polys = -1
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.hide_viewport:
            continue
        slot_counts = {}
        for p in obj.data.polygons:
            slot_counts[p.material_index] = slot_counts.get(p.material_index, 0) + 1
        for si, ms in enumerate(obj.material_slots):
            m = ms.material
            if not m:
                continue
            low = m.name.lower()
            if "face" in low or "eye" in low or "lip" in low or "oral" in low or "lining" in low or "ea_card" in low:
                continue
            img = find_base_image(m)
            if not img:
                continue
            cnt = slot_counts.get(si, 0)
            if "hair" in low and cnt > hair_polys:
                hair_polys = cnt
                hair_pair = (obj, m, img)
            elif ("body" in low or "cloth" in low) and "skin" not in low and cnt > body_polys:
                body_polys = cnt
                body_pair = (obj, m, img)

    palette = args.palette
    if palette == "auto":
        palette = detect_palette_from_img(hair_pair[2] if hair_pair else (body_pair[2] if body_pair else None))
        print(f"Auto-detected palette='{palette}'")

    hide_others = not args.no_hide_others
    if body_pair:
        obj, mat, img = body_pair
        bake_target(obj, mat, img, "body", palette, args.size, args.ao_dist, os.path.join(args.out_dir, "Body_ToonBaked4K.png"), hide_others=hide_others, masks_data=masks_data, face_skin_rgb=face_skin_rgb)
    else:
        print("[WARNING] No Body mesh/material discovered for baking.")

    if hair_pair:
        obj, mat, img = hair_pair
        bake_target(obj, mat, img, "hair", palette, args.size, args.ao_dist, os.path.join(args.out_dir, "Hair_ToonBaked4K.png"), hide_others=hide_others, masks_data=masks_data, face_skin_rgb=face_skin_rgb)
    else:
        print("[WARNING] No Hair mesh/material discovered for baking.")


if __name__ == "__main__":
    main()
