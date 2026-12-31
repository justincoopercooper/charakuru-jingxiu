#!/usr/bin/env python3
"""
gate1_init_head.py — Canonical Gate 1 Head Initializer for charakuru-jingxiu (100% character-agnostic).

Eliminates ad-hoc per-character prep scripts by guaranteeing EVERY new Hunyuan 3D V3.6 head GLB starts
with the exact same canonical contract before Pass 1 / Pass 2 / Pass 3 / Pass 4:
  1. Real-world physical head scale normalization (target IPD ~ 88 mm or target head Z-height ~ 0.34 m),
     preventing the 2.5-3.3x giant-head scale mismatch on short-hair Hunyuan GLBs.
  2. Automatic 8192x8192 Lanczos texture upscale + gentle reference skin-tone alignment & anti-glare clamp
     (soft ceiling <= ref cream + 4 so highlights never clip to pure 255 white).
  3. Canonical 2-slot material layout:
       Slot 0: Head_Toon (Standard-CM Emission pass-through with packed 8K texture)
       Slot 1: ToonInk   (backface-culled dark warm ink)
     plus SOLIDIFY modifier (`LidaCelInk_Outline`, `thickness_vertex_group = 0.0`, `material_offset = 1`)
     with `ToonInkWidth = 0.0` on the inner face & neck-front (ZERO eye Z-fighting, ZERO 90-deg chin kinks).
  4. Canonical `Portrait` orthographic camera centered on the normalized head.

Usage:
    blender -b --factory-startup --python-exit-code 1 -P scripts/gate1_init_head.py -- --config init_head.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="JSON config for Gate 1 head initialization")
    return ap.parse_args(argv)


def upscale_and_calibrate_texture(
    src_png: Path,
    dst_png: Path,
    ref_front_png: Path | None,
    target_px: int = 8192,
    calibrate_skin: bool = True,
    deglare: bool = True,
) -> dict:
    """Use system Python (Pillow + NumPy) for fast Lanczos 8K upscale & safe reference skin calibration."""
    helper = f"""
import json, numpy as np
from PIL import Image

src = Image.open(r"{src_png}").convert("RGB")
w0, h0 = src.size
if max(w0, h0) < {target_px}:
    src = src.resize(({target_px}, {target_px}), Image.Resampling.LANCZOS)
arr = np.asarray(src, dtype=np.float32)

stats = {{"orig_size": [w0, h0], "new_size": [src.size[0], src.size[1]]}}
ref_path = r"{ref_front_png or ''}"
if {bool(calibrate_skin)} and ref_path:
    ref = np.asarray(Image.open(ref_path).convert("RGB"), dtype=np.float32)
    rh, rw = ref.shape[:2]
    # Sample cheek skin from ref (robust to bangs & eyes)
    cheek_r = ref[int(rh*0.54):int(rh*0.64), int(rw*0.32):int(rw*0.44)].reshape(-1, 3)
    # Exclude dark ink or background
    m_r = (cheek_r[:, 0] > 180) & (cheek_r[:, 0] > cheek_r[:, 1]) & (cheek_r[:, 1] > cheek_r[:, 2]) & ((cheek_r[:, 0] - cheek_r[:, 2]) < 75)
    ref_skin = np.median(cheek_r[m_r], axis=0) if m_r.sum() > 50 else np.array([245.0, 222.0, 205.0], np.float32)

    # Estimate current mesh peach skin median (R > G > B, R > 185, B > 145, R-B < 72)
    is_peach = (arr[..., 0] > 185.0) & (arr[..., 0] > arr[..., 1]) & (arr[..., 1] > arr[..., 2]) & (arr[..., 2] > 145.0) & ((arr[..., 0] - arr[..., 2]) < 72.0)
    if int(is_peach.sum()) > 5000:
        cur_skin = np.median(arr[is_peach], axis=0)
        d_sk = np.linalg.norm(arr - cur_skin[None, None, :], axis=2)
        w_sk = np.clip((58.0 - d_sk) / 30.0, 0.0, 1.0) * is_peach.astype(np.float32)
        arr = arr + w_sk[..., None] * (ref_skin - cur_skin)[None, None, :]
        stats["cur_skin_rgb"] = [round(float(x), 1) for x in cur_skin]
        stats["ref_skin_rgb"] = [round(float(x), 1) for x in ref_skin]
        stats["lifted_texels"] = int((w_sk > 0.2).sum())

    if {bool(deglare)}:
        # Soft ceiling: clamp neutral-bright glare above ref_skin + 5 cleanly down to ref_skin (never touches blonde/white hair!)
        ceil_b = float(ref_skin[2]) + 4.0
        is_glare = (arr[..., 0] > 234.0) & (arr[..., 1] > 218.0) & (arr[..., 2] > ceil_b) & ((arr[..., 0] - arr[..., 2]) < 52.0)
        w_g = np.clip((arr[..., 2] - (ceil_b - 3.0)) / 10.0, 0.0, 1.0) * is_glare.astype(np.float32)
        arr = arr * (1.0 - w_g[..., None]) + ref_skin[None, None, :] * w_g[..., None]
        stats["deglared_texels"] = int(is_glare.sum())

Image.fromarray(np.clip(arr + 0.5, 0, 255).astype(np.uint8)).save(r"{dst_png}")
print("TEX_PREP_OK:" + json.dumps(stats))
"""
    res = subprocess.run(["python", "-c", helper], capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Texture upscale/calibration failed:\n{res.stdout}\n{res.stderr}")
    for line in res.stdout.splitlines():
        if line.startswith("TEX_PREP_OK:"):
            return json.loads(line.split("TEX_PREP_OK:", 1)[1])
    return {}


def main():
    args = parse_args()
    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    base_dir = cfg_path.parent

    def rpath(p: str | None) -> Path | None:
        if not p:
            return None
        pp = Path(p)
        return pp if pp.is_absolute() else (base_dir / pp).resolve()

    raw_glb = rpath(cfg["raw_glb"])
    out_blend = rpath(cfg["out_blend"])
    ref_front = rpath(cfg.get("reference_front"))
    head_name = str(cfg.get("head_name", "Mesh_0"))
    target_tex_px = int(cfg.get("target_texture_px", 8192))
    target_height_m = float(cfg.get("target_height_m", 0.38))
    explicit_scale = cfg.get("scale_factor")  # optional exact scale factor (e.g. target_ipd / raw_ipd)
    ink_thickness_m = float(cfg.get("ink_thickness_m", 0.00095))
    ink_rgb = cfg.get("ink_rgb", [0.10, 0.06, 0.05])

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0

    bpy.ops.import_scene.gltf(filepath=str(raw_glb))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    assert meshes, f"No meshes found in {raw_glb}"

    # Pick largest mesh as primary head
    head = max(meshes, key=lambda o: len(o.data.vertices))
    head.name = head_name

    # Apply raw GLB transforms cleanly
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = head
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Measure raw bounds & normalize to canonical real-world head scale!
    nv = len(head.data.vertices)
    co = np.empty((nv, 3), dtype=np.float64)
    head.data.vertices.foreach_get("co", co.ravel())
    bmin = co.min(axis=0)
    bmax = co.max(axis=0)
    span = bmax - bmin

    if explicit_scale is not None:
        sf = float(explicit_scale)
    else:
        sf = target_height_m / max(1e-6, float(span[2]))

    # Center X/Y on pivot, put Z bottom at 0.0, scale uniformly by sf
    cx = 0.5 * (bmin[0] + bmax[0])
    cy = 0.5 * (bmin[1] + bmax[1])
    z0 = bmin[2]
    for o in meshes:
        oc = np.empty((len(o.data.vertices), 3), dtype=np.float64)
        o.data.vertices.foreach_get("co", oc.ravel())
        oc[:, 0] = (oc[:, 0] - cx) * sf
        oc[:, 1] = (oc[:, 1] - cy) * sf
        oc[:, 2] = (oc[:, 2] - z0) * sf
        o.data.vertices.foreach_set("co", oc.astype(np.float32).ravel())
        o.data.update()

    # Re-read normalized bounds
    head.data.vertices.foreach_get("co", co.ravel())
    nmin, nmax = co.min(axis=0), co.max(axis=0)
    nspan = nmax - nmin
    ncenter = 0.5 * (nmin + nmax)

    # Find Base Color image, export, upscale to 8K & calibrate skin tone
    base_img = None
    if head.data.materials and head.data.materials[0] and head.data.materials[0].use_nodes:
        for lk in head.data.materials[0].node_tree.links:
            if lk.to_socket.name == "Base Color" and lk.from_node.type == "TEX_IMAGE":
                base_img = lk.from_node.image
                break
    if base_img is None and len(bpy.data.images) > 0:
        base_img = max(bpy.data.images, key=lambda im: im.size[0] * im.size[1])
    assert base_img is not None, "No base color image found in raw GLB!"

    out_blend.parent.mkdir(parents=True, exist_ok=True)
    tmp_raw_png = out_blend.parent / "_init_raw_base.png"
    out_8k_png = out_blend.parent / "Image_0_8K.png"
    base_img.filepath_raw = str(tmp_raw_png)
    base_img.file_format = "PNG"
    base_img.save()

    tex_stats = upscale_and_calibrate_texture(
        tmp_raw_png,
        out_8k_png,
        ref_front,
        target_px=target_tex_px,
        calibrate_skin=bool(cfg.get("calibrate_skin", True)),
        deglare=bool(cfg.get("deglare", True)),
    )
    if tmp_raw_png.exists():
        tmp_raw_png.unlink()

    # Load packed 8K image cleanly
    img_8k = bpy.data.images.load(str(out_8k_png), check_existing=False)
    img_8k.name = "Image_0_8K"
    img_8k.colorspace_settings.name = "sRGB"
    img_8k.pack()

    # Build canonical 2-slot material contract: Slot 0 = Head_Toon, Slot 1 = ToonInk
    # CRITICAL: use_backface_culling = True on Head_Toon so Pass 3's FrontHair (Slot 3) inherits backface culling
    # and Solidify (material_offset=+1) over InnerFace (Slot 2 -> Slot 3) NEVER renders a reversed hair shell over the face!
    head.data.materials.clear()
    mat0 = bpy.data.materials.new("Head_Toon")
    mat0.use_nodes = True
    mat0.use_backface_culling = True
    nt0 = mat0.node_tree
    nt0.nodes.clear()
    tex_n = nt0.nodes.new("ShaderNodeTexImage")
    tex_n.image = img_8k
    tex_n.extension = "EXTEND"
    em_n = nt0.nodes.new("ShaderNodeEmission")
    em_n.inputs["Strength"].default_value = 1.0
    out_n = nt0.nodes.new("ShaderNodeOutputMaterial")
    nt0.links.new(tex_n.outputs["Color"], em_n.inputs["Color"])
    nt0.links.new(em_n.outputs["Emission"], out_n.inputs["Surface"])
    head.data.materials.append(mat0)

    mat_ink = bpy.data.materials.new("ToonInk")
    mat_ink.use_nodes = True
    mat_ink.use_backface_culling = True
    nti = mat_ink.node_tree
    nti.nodes.clear()
    emi = nti.nodes.new("ShaderNodeEmission")
    emi.inputs["Color"].default_value = (float(ink_rgb[0]), float(ink_rgb[1]), float(ink_rgb[2]), 1.0)
    emi.inputs["Strength"].default_value = 1.0
    outi = nti.nodes.new("ShaderNodeOutputMaterial")
    nti.links.new(emi.outputs["Emission"], outi.inputs["Surface"])
    head.data.materials.append(mat_ink)

    # Canonical ToonInkWidth vertex group:
    # - 1.0 on outer hair/back
    # - 0.0 on central front face plane (eyes/brows/nose/mouth -> ZERO eye Z-fighting!)
    # - 0.58 on grazing lower-face jawline/chin silhouette rim (|nx| > 0.46 or nz < -0.38 -> crisp anime jaw contour!)
    vg = head.vertex_groups.get("ToonInkWidth") or head.vertex_groups.new(name="ToonInkWidth")
    v_norms = np.empty((nv, 3), dtype=np.float32)
    head.data.vertices.foreach_get("normal", v_norms.ravel())
    in_front_face = (
        (co[:, 1] < ncenter[1] - 0.12 * nspan[1])
        & (np.abs(co[:, 0] - ncenter[0]) < 0.34 * nspan[0])
        & (co[:, 2] < nmin[2] + 0.72 * nspan[2])
    )
    in_jaw_rim = (
        in_front_face
        & (co[:, 2] < nmin[2] + 0.48 * nspan[2])
        & ((np.abs(v_norms[:, 0]) > 0.46) | (v_norms[:, 2] < -0.38))
    )
    outer_ids = np.flatnonzero(~in_front_face).tolist()
    jaw_ids = np.flatnonzero(in_jaw_rim).tolist()
    inner_ids = np.flatnonzero(in_front_face & (~in_jaw_rim)).tolist()
    if outer_ids:
        vg.add(outer_ids, 1.0, "REPLACE")
    if jaw_ids:
        vg.add(jaw_ids, 0.58, "REPLACE")
    if inner_ids:
        vg.add(inner_ids, 0.0, "REPLACE")

    # Canonical SOLIDIFY modifier (thickness_vertex_group = 0.0, use_rim = False -> ZERO eye/mouth Z-fighting!)
    mod = head.modifiers.new("LidaCelInk_Outline", "SOLIDIFY")
    mod.thickness = ink_thickness_m
    mod.offset = 1.0
    mod.use_flip_normals = True
    mod.use_rim = False
    mod.material_offset = 1
    mod.vertex_group = "ToonInkWidth"
    mod.thickness_vertex_group = 0.0

    # Canonical Portrait orthographic camera
    ortho_scale = float(max(nspan[0], nspan[2]) * 1.18)
    cam_data = bpy.data.cameras.new("Portrait")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = ortho_scale
    cam_data.clip_start = 0.01
    cam_data.clip_end = 50.0
    cam_obj = bpy.data.objects.new("Portrait", cam_data)
    scene.collection.objects.link(cam_obj)
    cam_obj.location = Vector((float(ncenter[0]), float(ncenter[1]) - 3.0, float(ncenter[2])))
    cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    scene.camera = cam_obj

    # Purge unused raw 4K images before saving
    for _ in range(3):
        bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)

    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)

    report = {
        "raw_glb": str(raw_glb),
        "out_blend": str(out_blend),
        "head_name": head.name,
        "verts": nv,
        "faces": len(head.data.polygons),
        "raw_span_m": [round(float(x), 4) for x in span],
        "scale_factor": round(sf, 5),
        "normalized_span_m": [round(float(x), 4) for x in nspan],
        "portrait_ortho_scale": round(ortho_scale, 5),
        "pitch_mm_per_px_4k": round(ortho_scale / 4096.0 * 1000.0, 5),
        "materials": [m.name for m in head.data.materials],
        "texture": tex_stats,
    }
    rep_path = out_blend.parent / "gate1_init_report.json"
    rep_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("GATE1_INIT_OK:" + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
