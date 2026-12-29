#!/usr/bin/env python3
"""
Universal Zero-Streak 16-bit Anime Face SDF Baker for VRM 1.0 (Blender CLI)
===========================================================================
Wraps the open-source `Timeless0720/Anime-Face-SDF-Baker` core engine with
automatic VRM face-material discovery and UV-seam stretched-triangle filtering
(`u_span <= 0.12 && v_span <= 0.12`) so AI-refined / high-poly anime heads bake
100% streak-free 16-bit Dual-Channel (R=right-light, G=left-light, B=coverage)
and Grayscale Face SDF maps.

Usage:
  blender -b --python bake_face_sdf_blender.py -- ^
    --vrm path/to/Final.vrm ^
    --out-dir path/to/sdf_out ^
    --baker-repo path/to/Anime-Face-SDF-Baker ^
    [--face-mat Face8K] [--res 1024] [--max-uv-span 0.12]
"""

import argparse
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
    ap = argparse.ArgumentParser(description="Bake streak-free 16-bit Anime Face SDF from any VRM 1.0")
    ap.add_argument("--vrm", required=True, help="Input VRM 1.0 (.vrm / .glb) path")
    ap.add_argument("--out-dir", required=True, help="Output directory for 16-bit SDF PNG & JSON")
    ap.add_argument("--baker-repo", required=True, help="Local clone of Timeless0720/Anime-Face-SDF-Baker")
    ap.add_argument("--face-mat", default="", help="Optional substring to match face material (auto-detects 'face' if empty)")
    ap.add_argument("--res", type=int, default=1024, help="Bake resolution (default 1024)")
    ap.add_argument("--max-uv-span", type=float, default=0.12, help="Drop UV seam triangles wider than this (default 0.12)")
    ap.add_argument("--prefix", default="face_sdf", help="Output filename prefix (default face_sdf)")
    return ap.parse_args(argv)


def find_face_mesh_and_slot(hint=""):
    hint_low = (hint or "").lower()
    candidates = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        for idx, slot in enumerate(o.material_slots):
            if not slot.material:
                continue
            nm = slot.material.name.lower()
            if "ea_card" in nm or "lash" in nm or "globe" in nm or "iris" in nm or "eye" in nm:
                continue
            if hint_low and hint_low in nm:
                return o, idx, slot.material.name
            if "face" in nm:
                poly_cnt = sum(1 for p in o.data.polygons if p.material_index == idx)
                candidates.append((poly_cnt, o, idx, slot.material.name))
    if not candidates:
        raise RuntimeError(f"Could not find a Face material matching hint='{hint}'")
    candidates.sort(key=lambda x: x[0], reverse=True)
    _, obj, idx, name = candidates[0]
    return obj, idx, name


def main():
    args = parse_args()
    baker_root = os.path.abspath(args.baker_repo)
    if baker_root not in sys.path:
        sys.path.insert(0, baker_root)

    from anime_face_sdf_baker import face_detect, bake_ops

    os.makedirs(args.out_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.abspath(args.vrm))
    bpy.context.view_layer.update()

    head_obj, face_slot_idx, mat_name = find_face_mesh_and_slot(args.face_mat)
    print(f"[FaceSDF] Target mesh='{head_obj.name}', material='{mat_name}' (slot {face_slot_idx})")

    if head_obj.data.uv_layers:
        head_obj.data.uv_layers.active = head_obj.data.uv_layers[0]
    sel_polys = [p.index for p in head_obj.data.polygons if p.material_index == face_slot_idx]
    print(f"[FaceSDF] Face polygons: {len(sel_polys)}")

    face, uvs, uv_name_used, _ = face_detect.extract_face_data_safe(
        head_obj, sel_polys, output_mode="DUAL", read_only=True, lock_custom_uv=True
    )
    print(f"[FaceSDF] Extracted {len(uvs)} triangles using UV '{uv_name_used}'")

    # Universal UV-seam streak safeguard: drop degenerate seam-spanning triangles
    u_sp = uvs[:, :, 0].max(axis=1) - uvs[:, :, 0].min(axis=1)
    v_sp = uvs[:, :, 1].max(axis=1) - uvs[:, :, 1].min(axis=1)
    keep = (u_sp <= args.max_uv_span) & (v_sp <= args.max_uv_span)
    dropped = int((~keep).sum())
    print(f"[FaceSDF] Filtered UV-stretched seam triangles: {dropped} / {len(keep)} dropped (span > {args.max_uv_span})")

    out_base = os.path.join(args.out_dir, args.prefix)
    res = face_detect.build_sdf_project_auto(
        face, out_base, resolution=args.res, obj=head_obj, tweaks=None, skip_precheck=False
    )
    proj = res[0] if isinstance(res, tuple) else res

    out_dual_png = os.path.join(args.out_dir, f"{args.prefix}_dual_16bit.png")
    out_dual_json = os.path.join(args.out_dir, f"{args.prefix}_dual.json")
    bake_ops._run_bake_core(proj, face.projected[keep], uvs[keep], out_dual_png, out_dual_json, output_mode="DUAL")
    print(f"[FaceSDF] Wrote DUAL 16-bit SDF: {out_dual_png} ({os.path.getsize(out_dual_png)} bytes)")

    out_gray_png = os.path.join(args.out_dir, f"{args.prefix}_gray_16bit.png")
    out_gray_json = os.path.join(args.out_dir, f"{args.prefix}_gray.json")
    bake_ops._run_bake_core(proj, face.projected[keep], uvs[keep], out_gray_png, out_gray_json, output_mode="GRAYSCALE")
    print(f"[FaceSDF] Wrote GRAY 16-bit SDF: {out_gray_png} ({os.path.getsize(out_gray_png)} bytes)")


if __name__ == "__main__":
    main()
