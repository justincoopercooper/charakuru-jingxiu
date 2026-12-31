#!/usr/bin/env python3
"""Universal Gate 3 Head-Body Lossless Join & Static Back-Hair Lift (character-agnostic, JSON-driven).

Usage:
  blender -b --python-exit-code 1 -P scripts/gate3_join_fit.py -- path/to/gate3_job.json

Features:
  - Preserves Gate 1 head (all 13 shape keys & native shader nodes) and Gate 2 body materials 100%
  - Applies head placement from Charakuru workbench project.json or explicit transform
  - Universal torso-back-only collision shell (|X| <= 0.155 * height, Y > head_center_y) that
    automatically excludes T-pose sleeves so side hair strands keep their natural volume
  - Low-frequency smooth +Y displacement envelope (zero spikes, Basis updated, shape keys intact)
  - Saves compressed .blend (compress=True) and renders front/back/side QA
"""
import json
import math
import os
import sys
from pathlib import Path
import bpy
import bmesh
import numpy as np
from mathutils import Vector, Euler
from mathutils.bvhtree import BVHTree


def build_torso_back_bvh(body_obj, head_center_y, body_height):
    bm = bmesh.new()
    deps = bpy.context.evaluated_depsgraph_get()
    eo = body_obj.evaluated_get(deps)
    me = eo.to_mesh()
    me.transform(body_obj.matrix_world)
    bm.from_mesh(me)
    eo.to_mesh_clear()

    torso_half_x = 0.155 * body_height
    del_faces = [f for f in bm.faces if abs(f.calc_center_median().x) > torso_half_x or f.calc_center_median().y < head_center_y - 0.01]
    if del_faces:
        bmesh.ops.delete(bm, geom=del_faces, context="FACES")
    bvh = BVHTree.FromBMesh(bm)
    bm.free()
    return bvh, torso_half_x


def smooth_lift_back_hair_only(head_obj, body_obj, clearance=0.005):
    body_bb = [body_obj.matrix_world @ Vector(c) for c in body_obj.bound_box]
    body_h = max(v.z for v in body_bb) - min(v.z for v in body_bb)
    body_top_z = max(v.z for v in body_bb)
    head_bb = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
    head_z_max = max(v.z for v in head_bb)

    mw = head_obj.matrix_world
    mwi = mw.inverted()
    me = head_obj.data
    n = len(me.vertices)
    basis = me.shape_keys.key_blocks["Basis"] if (me.shape_keys and "Basis" in me.shape_keys.key_blocks) else None
    co_local = np.empty((n, 3), dtype=np.float64)
    (basis.data if basis else me.vertices).foreach_get("co", co_local.ravel())

    R = np.array(mw.to_3x3(), dtype=np.float64)
    T = np.array(mw.translation, dtype=np.float64)
    co_w = co_local @ R.T + T

    crown_mask = co_w[:, 2] > (head_z_max - 0.10)
    head_center_y = float(np.median(co_w[crown_mask, 1]))
    shoulder_z_cap = body_top_z + 0.025
    bvh, torso_half_x = build_torso_back_bvh(body_obj, head_center_y, body_h)

    cand_idx = np.where(
        (co_w[:, 1] > head_center_y + 0.015)
        & (co_w[:, 2] < shoulder_z_cap)
        & (np.abs(co_w[:, 0]) < torso_half_x + 0.06)
    )[0]

    anchors, needs = [], []
    for i in cand_idx[::3]:
        wp = Vector(co_w[i])
        loc, norm, _, dist = bvh.find_nearest(wp)
        if loc is not None and dist < 0.08 and norm.y > 0.15:
            signed = (wp - loc).dot(norm)
            if signed < clearance:
                anchors.append(co_w[i])
                needs.append(min(clearance - signed, 0.045))

    if not anchors:
        return 0

    anchors = np.array(anchors, dtype=np.float64)
    needs = np.array(needs, dtype=np.float64)
    gx = np.linspace(anchors[:, 0].min() - 0.06, anchors[:, 0].max() + 0.06, 18)
    gz = np.linspace(anchors[:, 2].min() - 0.06, min(anchors[:, 2].max() + 0.05, shoulder_z_cap), 18)
    GX, GZ = np.meshgrid(gx, gz, indexing="ij")
    grid_pts = np.stack([GX.ravel(), GZ.ravel()], axis=1)

    sigma = 0.045
    dx = grid_pts[:, 0:1] - anchors[None, :, 0]
    dz = grid_pts[:, 1:2] - anchors[None, :, 2]
    grid_push = np.max(np.exp(-0.5 * (dx * dx + dz * dz) / (sigma * sigma)) * needs[None, :], axis=1)

    eval_idx = np.where((co_w[:, 1] > head_center_y + 0.005) & (co_w[:, 2] < shoulder_z_cap + 0.06))[0]
    ev_pts = co_w[eval_idx]
    sigma_g = 0.032
    dxg = ev_pts[:, 0:1] - grid_pts[None, :, 0]
    dzg = ev_pts[:, 2:3] - grid_pts[None, :, 1]
    wg = np.exp(-0.5 * (dxg * dxg + dzg * dzg) / (sigma_g * sigma_g))
    push_y = np.sum(wg * grid_push[None, :], axis=1) / (np.sum(wg, axis=1) + 1e-12)

    y_fade = np.clip((ev_pts[:, 1] - (head_center_y + 0.005)) / 0.045, 0.0, 1.0)
    y_fade = y_fade * y_fade * (3.0 - 2.0 * y_fade)
    z_fade = np.clip(((shoulder_z_cap + 0.05) - ev_pts[:, 2]) / 0.08, 0.0, 1.0)
    z_fade = z_fade * z_fade * (3.0 - 2.0 * z_fade)

    final_dy = push_y * y_fade * z_fade
    delta_w = np.zeros_like(ev_pts)
    delta_w[:, 1] = final_dy
    delta_w[:, 0] = np.sign(ev_pts[:, 0]) * 0.15 * final_dy * np.clip(np.abs(ev_pts[:, 0]) / 0.12, 0.0, 1.0)

    R_inv = np.array(mwi.to_3x3(), dtype=np.float64)
    co_local[eval_idx] += delta_w @ R_inv.T
    if basis:
        basis.data.foreach_set("co", co_local.ravel())
    me.vertices.foreach_set("co", co_local.ravel())
    me.update()
    return int(np.sum(final_dy > 0.0005))


def render_ortho(scene, cam, filepath, loc, target, ortho_scale, res=1200):
    scene.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in [e.identifier for e in scene.render.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.image_settings.file_format = "PNG"
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = ortho_scale
    cam.location = Vector(loc)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    scene.render.filepath = str(filepath)
    bpy.ops.render.render(write_still=True)


def measure_and_cut_old_body_head(body_obj, neck_cut_offset_ratio=0.008):
    """Automatically detect if Gate 2 body has an intact Hunyuan head, measure its exact 1:1
    bounding box & neck center (strictly inside head-neck X band, never touching T-pose arms),
    and cleanly remove the old head while preserving the collar and neck stump.
    Returns dict with old-head metrics, or None if body is already headless.
    """
    mw = body_obj.matrix_world
    mwi = mw.inverted()
    me = body_obj.data
    nv = len(me.vertices)
    co_l = np.empty((nv, 3), dtype=np.float64)
    me.vertices.foreach_get("co", co_l.ravel())
    R = np.array(mw.to_3x3(), dtype=np.float64)
    T = np.array(mw.translation, dtype=np.float64)
    co_w = co_l @ R.T + T

    z_min, z_max = float(co_w[:, 2].min()), float(co_w[:, 2].max())
    body_h = z_max - z_min
    cx_all = 0.5 * (float(co_w[:, 0].min()) + float(co_w[:, 0].max()))

    # Restrict strictly to central head-neck column (|x - cx| < 0.22 * body_h) so T-pose arms are 100% safe!
    in_col = np.abs(co_w[:, 0] - cx_all) < (0.22 * body_h)
    col_pts = co_w[in_col]

    # Scan horizontal slices from 0.75*h to 0.86*h to find the narrowest neck Z
    zs_scan = np.linspace(z_min + 0.75 * body_h, z_min + 0.86 * body_h, 45)
    dz_win = 0.006 * body_h
    best_neck_z = z_min + 0.81 * body_h
    best_width = 1e9
    neck_cx, neck_cy = cx_all, 0.0
    for zq in zs_scan:
        sl = col_pts[np.abs(col_pts[:, 2] - zq) < dz_win]
        if len(sl) < 20:
            continue
        xw = float(np.percentile(sl[:, 0], 95) - np.percentile(sl[:, 0], 5))
        if xw < best_width:
            best_width = xw
            best_neck_z = float(zq)
            neck_cx = float(np.median(sl[:, 0]))
            neck_cy = float(np.median(sl[:, 1]))

    # Check if an intact head exists above best_neck_z (head height >= 0.11 * body_h)
    head_pts = col_pts[col_pts[:, 2] > best_neck_z]
    if len(head_pts) < 500 or (z_max - best_neck_z) < 0.11 * body_h:
        return None  # Already headless body!

    # Measure old head geometry (crown Z, head height, head center XY, upper-head width)
    upper_head = head_pts[head_pts[:, 2] > best_neck_z + 0.35 * (z_max - best_neck_z)]
    old_head_cx = float(np.median(upper_head[:, 0])) if len(upper_head) > 50 else neck_cx
    old_head_cy = float(np.median(upper_head[:, 1])) if len(upper_head) > 50 else neck_cy
    old_head_w = float(np.percentile(head_pts[:, 0], 98) - np.percentile(head_pts[:, 0], 2))
    old_head_h = float(z_max - best_neck_z)

    # Cleanly delete old head faces above neck_cut_z strictly inside head-neck X band (|x - cx| < 0.25 * body_h)
    # PLUS any connected old-hair faces hanging below neck_cut_z (color + mesh connectivity BFS) so ZERO double-hair remains!
    cut_z = best_neck_z + neck_cut_offset_ratio * body_h
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    uv_lay = bm.loops.layers.uv.active

    # Sample active base texture for color-guided old-hair flood-fill (100% character-agnostic)
    px_arr, tw, th = None, 0, 0
    if me.materials and me.materials[0] and me.materials[0].use_nodes:
        for n in me.materials[0].node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image:
                tw, th = int(n.image.size[0]), int(n.image.size[1])
                if tw > 0 and th > 0:
                    px_arr = np.array(n.image.pixels[:], dtype=np.float32).reshape(th, tw, 4)[:, :, :3] * 255.0
                break

    def face_rgb(f):
        if px_arr is None or uv_lay is None:
            return None
        us = [lp[uv_lay].uv.x for lp in f.loops]
        vs = [lp[uv_lay].uv.y for lp in f.loops]
        ux = int(np.clip((sum(us) / len(us)) * tw, 0, tw - 1))
        uy = int(np.clip((sum(vs) / len(vs)) * th, 0, th - 1))
        return px_arr[uy, ux]

    del_set = set()
    hair_samples = []
    for f in bm.faces:
        fc_w = mw @ f.calc_center_median()
        if fc_w.z > cut_z and abs(fc_w.x - cx_all) < (0.25 * body_h):
            del_set.add(f.index)
            if fc_w.y > neck_cy + 0.015 * body_h:
                rgb = face_rgb(f)
                if rgb is not None:
                    hair_samples.append(rgb)

    # Delete ONLY faces strictly above cut_z inside head-neck X band (NEVER cuts arms, shoulders, or chest!).
    # For any connected old-hair tips hanging below cut_z (z in [0.73*h, cut_z]), TUCK their vertices cleanly
    # inward (-16mm toward torso center) instead of deleting faces -> 100% watertight body, ZERO holes, ZERO double-hair!
    del_faces = [bm.faces[i] for i in del_set]
    tuck_verts = set()
    if hair_samples and px_arr is not None:
        h_med = np.median(np.array(hair_samples, dtype=np.float32), axis=0)
        from collections import deque
        q = deque(del_set)
        seen_tuck = set(del_set)
        z_floor = z_min + 0.72 * body_h
        while q:
            fi = q.popleft()
            f_cur = bm.faces[fi]
            for e in f_cur.edges:
                for nb in e.link_faces:
                    ni = nb.index
                    if ni in seen_tuck:
                        continue
                    nc_w = mw @ nb.calc_center_median()
                    if nc_w.z < z_floor or abs(nc_w.x - cx_all) > (0.21 * body_h):
                        continue
                    rgb = face_rgb(nb)
                    if rgb is None:
                        continue
                    sat = float(rgb.max() - rgb.min())
                    lum = float(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2])
                    # Never touch white jacket/collar or front neck bow
                    if lum > 188.0 and sat < 28.0:
                        continue
                    if nc_w.y < (neck_cy - 0.025 * body_h) and abs(nc_w.x - cx_all) < (0.08 * body_h):
                        continue
                    if float(np.linalg.norm(rgb - h_med)) < 68.0:
                        seen_tuck.add(ni)
                        for v in nb.verts:
                            tuck_verts.add(v)
                        q.append(ni)

    # Tuck connected old-hair vertices below cut_z cleanly inward toward torso centerline (cx_all, neck_cy)
    if tuck_verts:
        for v in tuck_verts:
            vw = mw @ v.co
            # Pull inward toward (cx_all, neck_cy) by 18mm and slightly down into jacket interior
            dir_in = Vector((cx_all - vw.x, neck_cy - vw.y, -0.008))
            if dir_in.length > 1e-5:
                vw_new = vw + dir_in.normalized() * min(0.022, dir_in.length * 0.55)
                v.co = mwi @ vw_new
    old_hair_below = len(tuck_verts)

    if del_faces:
        bmesh.ops.delete(bm, geom=del_faces, context="FACES")
        bm.to_mesh(me)
        me.update()
    bm.free()

    return {
        "body_h": body_h,
        "z_min": z_min,
        "old_head_top_z": z_max,
        "neck_z": best_neck_z,
        "cut_z": cut_z,
        "neck_cx": neck_cx,
        "neck_cy": neck_cy,
        "old_head_cx": old_head_cx,
        "old_head_cy": old_head_cy,
        "old_head_h": old_head_h,
        "old_head_w": old_head_w,
        "deleted_faces": len(del_faces),
        "deleted_old_hair_below": old_hair_below,
    }


def main():
    if "--" not in sys.argv:
        raise SystemExit("Usage: blender -b -P gate3_join_fit.py -- path/to/gate3_job.json")
    cfg_path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    out_dir = Path(cfg["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(Path(cfg["body_blend"]).resolve()))
    body_obj = bpy.data.objects[cfg["body_object"]] if cfg.get("body_object") else [o for o in bpy.data.objects if o.type == "MESH"][0]

    # Auto-detect, measure & remove old body head if present (100% compatible with both headed & headless bodies!)
    old_head_info = None
    if bool(cfg.get("auto_replace_body_head", True)):
        old_head_info = measure_and_cut_old_body_head(
            body_obj,
            neck_cut_offset_ratio=float(cfg.get("neck_cut_offset_ratio", 0.008)),
        )
        if old_head_info:
            print(f"[Gate3] Auto-removed old body head: {old_head_info['deleted_faces']} faces above z={old_head_info['cut_z']:.4f}m | old_head_h={old_head_info['old_head_h']:.4f}m")

    # Append Gate 1 head objects
    head_blend = str(Path(cfg["head_blend"]).resolve())
    head_root = bpy.data.objects.new("Head_Root", None)
    bpy.context.collection.objects.link(head_root)
    with bpy.data.libraries.load(head_blend, link=False) as (df, dt):
        dt.objects = [n for n in df.objects if n not in bpy.data.objects]
    head_objs = []
    for o in dt.objects:
        if o is not None and o.type == "MESH":
            bpy.context.collection.objects.link(o)
            o.parent = head_root
            head_objs.append(o)
    bpy.context.view_layer.update()

    head_obj = bpy.data.objects[cfg["head_object"]] if cfg.get("head_object") else sorted(head_objs, key=lambda o: len(o.data.vertices), reverse=True)[0]

    # Apply head placement: explicit head_transform, old-head replacement, OR clean headless-body neck plug!
    headless_neck_info = None
    if cfg.get("head_transform"):
        tr = cfg["head_transform"]
        head_root.location = Vector(tr.get("location", [0, 0, 0]))
        head_root.rotation_euler = Euler(tr.get("rotation", [0, 0, 0]), "XYZ")
        s = tr.get("scale", 1.0)
        head_root.scale = Vector(s if isinstance(s, list) else [s, s, s])
    elif old_head_info is not None:
        hbb0 = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
        g1_zmin = min(v.z for v in hbb0)
        g1_zmax = max(v.z for v in hbb0)
        g1_xmin, g1_xmax = min(v.x for v in hbb0), max(v.x for v in hbb0)
        g1_h = g1_zmax - g1_zmin
        g1_w = g1_xmax - g1_xmin
        s_w = old_head_info["old_head_w"] / max(1e-5, g1_w)
        s_fit = s_w * float(cfg.get("head_scale_mult", 0.96))
        head_root.scale = Vector((s_fit, s_fit, s_fit))
        bpy.context.view_layer.update()
        hbb1 = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
        g1_top1 = max(v.z for v in hbb1)
        hv = np.empty((len(head_obj.data.vertices), 3), dtype=np.float64)
        head_obj.data.vertices.foreach_get("co", hv.ravel())
        R1 = np.array(head_obj.matrix_world.to_3x3(), dtype=np.float64)
        T1 = np.array(head_obj.matrix_world.translation, dtype=np.float64)
        hv_w = hv @ R1.T + T1
        top_m = hv_w[:, 2] > (g1_top1 - 0.38 * (g1_top1 - min(v.z for v in hbb1)))
        g1_cx1 = float(np.median(hv_w[top_m, 0]))
        g1_cy1 = float(np.median(hv_w[top_m, 1]))
        dx = old_head_info["old_head_cx"] - g1_cx1 + float(cfg.get("head_dx_offset", 0.0))
        dy = old_head_info["old_head_cy"] - g1_cy1 + float(cfg.get("head_dy_offset", 0.0))
        dz = old_head_info["old_head_top_z"] - g1_top1 + float(cfg.get("head_dz_offset", 0.0))
        head_root.location += Vector((dx, dy, dz))
        print(f"[Gate3] Auto-fitted Gate 1 head: scale={s_fit:.4f}, loc=({head_root.location.x:.4f}, {head_root.location.y:.4f}, {head_root.location.z:.4f})")
    else:
        # Clean HEADLESS BODY path (Charakuru part-contract.md: body includes neck cylinder, zero head/hair)
        target_h = float(cfg.get("target_full_height_m", 1.645))
        neck_top_ratio = float(cfg.get("neck_top_height_ratio", 0.862))
        bv = np.empty((len(body_obj.data.vertices), 3), dtype=np.float64)
        body_obj.data.vertices.foreach_get("co", bv.ravel())
        Rb = np.array(body_obj.matrix_world.to_3x3(), dtype=np.float64)
        Tb = np.array(body_obj.matrix_world.translation, dtype=np.float64)
        bv_w = bv @ Rb.T + Tb
        bz_min, bz_max = float(bv_w[:, 2].min()), float(bv_w[:, 2].max())
        bh = bz_max - bz_min
        # Normalize headless body so feet = 0.0 and neck top = target_h * neck_top_ratio
        sf_b = (target_h * neck_top_ratio) / max(1e-5, bh)
        body_obj.scale *= sf_b
        body_obj.location = Vector((body_obj.location.x * sf_b, body_obj.location.y * sf_b, (body_obj.location.z - bz_min) * sf_b))
        bpy.context.view_layer.update()
        # Re-measure neck top cylinder center XY in normalized meters
        Rb2 = np.array(body_obj.matrix_world.to_3x3(), dtype=np.float64)
        Tb2 = np.array(body_obj.matrix_world.translation, dtype=np.float64)
        bv_w2 = bv @ Rb2.T + Tb2
        nz_max = float(bv_w2[:, 2].max())
        neck_mask = bv_w2[:, 2] > (nz_max - 0.045)
        neck_cx = float(np.median(bv_w2[neck_mask, 0]))
        neck_cy = float(np.median(bv_w2[neck_mask, 1]))
        # Scale Gate 1 head (already normalized to real-world metric scale IPD~88mm by gate1_init_head.py!)
        s_h = float(cfg.get("head_scale_mult", 1.0))
        head_root.scale = Vector((s_h, s_h, s_h))
        bpy.context.view_layer.update()
        hbb1 = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
        g1_top1 = max(v.z for v in hbb1)
        g1_bot1 = min(v.z for v in hbb1)
        hv = np.empty((len(head_obj.data.vertices), 3), dtype=np.float64)
        head_obj.data.vertices.foreach_get("co", hv.ravel())
        R1 = np.array(head_obj.matrix_world.to_3x3(), dtype=np.float64)
        T1 = np.array(head_obj.matrix_world.translation, dtype=np.float64)
        hv_w = hv @ R1.T + T1
        top_m = hv_w[:, 2] > (g1_top1 - 0.38 * (g1_top1 - g1_bot1))
        g1_cx1 = float(np.median(hv_w[top_m, 0]))
        g1_cy1 = float(np.median(hv_w[top_m, 1]))
        dx = neck_cx - g1_cx1 + float(cfg.get("head_dx_offset", 0.0))
        dy = neck_cy - g1_cy1 + float(cfg.get("head_dy_offset", 0.0))
        dz = target_h - g1_top1 + float(cfg.get("head_dz_offset", 0.0))
        head_root.location += Vector((dx, dy, dz))
        headless_neck_info = {"neck_cx": neck_cx, "neck_cy": neck_cy, "neck_top_z": nz_max}
        print(f"[Gate3] Headless-body join: body_sf={sf_b:.4f}, neck_top=({neck_cx:.4f}, {neck_cy:.4f}, {nz_max:.4f}), head_scale={s_h:.4f}, head_top={target_h:.4f}m")
    bpy.context.view_layer.update()

    # Optional full-body real-world height normalization (for headed-body replacement path)
    target_h = cfg.get("target_full_height_m")
    if target_h and headless_neck_info is None:
        bbb = [body_obj.matrix_world @ Vector(c) for c in body_obj.bound_box]
        hbb = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
        cur_zmin = min(v.z for v in bbb)
        cur_zmax = max(v.z for v in hbb)
        cur_h = cur_zmax - cur_zmin
        sf = float(target_h) / max(1e-5, cur_h)
        body_obj.scale *= sf
        body_obj.location = Vector((body_obj.location.x * sf, body_obj.location.y * sf, (body_obj.location.z - cur_zmin) * sf))
        head_root.scale *= sf
        head_root.location = Vector((head_root.location.x * sf, head_root.location.y * sf, (head_root.location.z - cur_zmin) * sf))
        bpy.context.view_layer.update()
        print(f"[Gate3] Height normalized: {cur_h:.4f}m -> {float(target_h):.4f}m (sf={sf:.4f})")

    # Optional universal Gate 1 redundant collar/shoulder trim (color-aware!):
    # Works for BOTH headed-body replacement AND headless-body join (harmless 0-op if Gate 1 head has no collar).
    if bool(cfg.get("trim_head_collar", True)) and (old_head_info is not None or headless_neck_info is not None):
        if headless_neck_info is not None:
            cut_z_w = headless_neck_info["neck_top_z"] + float(cfg.get("head_collar_trim_dz", -0.018))
            cx_w = headless_neck_info["neck_cx"]
            cy_w = headless_neck_info["neck_cy"]
        else:
            cut_z_w = old_head_info["cut_z"] + float(cfg.get("head_collar_trim_dz", 0.015))
            if target_h:
                cut_z_w = (cut_z_w - cur_zmin) * sf
            cx_w = old_head_info["neck_cx"] * (sf if target_h else 1.0)
            cy_w = old_head_info["neck_cy"] * (sf if target_h else 1.0)
        rad_cyl = float(cfg.get("head_collar_trim_radius", 0.115))
        # Load Head_Toon base texture to distinguish white/gold/dark collar from skin & hair!
        h_px, htw, hth = None, 0, 0
        if head_obj.data.materials and head_obj.data.materials[0] and head_obj.data.materials[0].use_nodes:
            for n in head_obj.data.materials[0].node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image:
                    htw, hth = int(n.image.size[0]), int(n.image.size[1])
                    if htw > 0 and hth > 0:
                        h_px = np.array(n.image.pixels[:], dtype=np.float32).reshape(hth, htw, 4)[:, :, :3] * 255.0
                    break
        bm_h = bmesh.new()
        bm_h.from_mesh(head_obj.data)
        bm_h.faces.ensure_lookup_table()
        uv_h = bm_h.loops.layers.uv.get("UVMap") or bm_h.loops.layers.uv.active
        hmw = head_obj.matrix_world
        del_hf = []
        for f in bm_h.faces:
            fc = hmw @ f.calc_center_median()
            if fc.z >= cut_z_w:
                continue
            r_xy = math.hypot(fc.x - cx_w, fc.y - cy_w)
            # Only delete inside tight neck-base cylinder (r < 0.056m) OR explicit white collar fabric (r < 0.095m, front)
            # -> 100% of Gate 1's blonde/shaded bob hair curls stay COMPLETELY UNTOUCHED!
            if r_xy < 0.056 and fc.z < (cut_z_w - 0.022):
                del_hf.append(f)
                continue
            if r_xy < 0.095 and fc.y < (cy_w + 0.032) and h_px is not None and uv_h is not None:
                us = [lp[uv_h].uv.x for lp in f.loops]
                vs = [lp[uv_h].uv.y for lp in f.loops]
                ux = int(np.clip((sum(us) / len(us)) * htw, 0, htw - 1))
                uy = int(np.clip((sum(vs) / len(vs)) * hth, 0, hth - 1))
                rgb = h_px[uy, ux]
                sat = float(rgb.max() - rgb.min())
                lum = float(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2])
                is_white_collar = (lum > 195.0 and sat < 28.0)
                if is_white_collar:
                    del_hf.append(f)
        if del_hf:
            bmesh.ops.delete(bm_h, geom=del_hf, context="FACES")
            bm_h.to_mesh(head_obj.data)
            head_obj.data.update()
            print(f"[Gate3] Color-trimmed {len(del_hf)} redundant Gate 1 collar/shoulder faces below z={cut_z_w:.4f}m")
        bm_h.free()

        # Zero ToonInkWidth & softly tuck the cut neck rim inward into the body neck cylinder
        # so SOLIDIFY never draws a horizontal dark seam line across the front collar V-notch!
        vg_ink = head_obj.vertex_groups.get("ToonInkWidth")
        hmwi = hmw.inverted()
        tuck_z0 = cut_z_w - 0.022
        tuck_z1 = tuck_z0 + 0.018
        for v in head_obj.data.vertices:
            vw = hmw @ v.co
            r_xy = math.hypot(vw.x - cx_w, vw.y - cy_w)
            if r_xy < 0.060 and vw.z < (cut_z_w + 0.035):
                if vg_ink is not None:
                    vg_ink.add([v.index], 0.0, "REPLACE")
                if vw.z < tuck_z1 and r_xy > 1e-4:
                    t = max(0.0, min(1.0, (tuck_z1 - vw.z) / max(1e-5, tuck_z1 - tuck_z0)))
                    pull = 0.0035 * (t * t)
                    vw.x -= (vw.x - cx_w) / r_xy * pull
                    vw.y -= (vw.y - cy_w) / r_xy * pull
                    v.co = hmwi @ vw
        head_obj.data.update()

    lifted = smooth_lift_back_hair_only(head_obj, body_obj, clearance=float(cfg.get("hair_clearance_m", 0.006)))

    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    out_blend = Path(cfg["out_blend"]).resolve()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)

    # Bright studio background & light for crisp Gate 3 seam & full-body QA
    scene = bpy.context.scene
    if not scene.world:
        scene.world = bpy.data.worlds.new("Gate3World")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.94, 0.95, 0.97, 1.0)
        bg.inputs[1].default_value = 1.0
    if not any(o.type == "LIGHT" for o in bpy.data.objects):
        ld = bpy.data.lights.new("Gate3KeySun", type="SUN")
        ld.energy = 2.8
        lo = bpy.data.objects.new("Gate3KeySun", ld)
        bpy.context.collection.objects.link(lo)
        lo.rotation_euler = (math.radians(38.0), math.radians(-18.0), math.radians(18.0))

    cam = bpy.data.objects.new("Gate3QACam", bpy.data.cameras.new("Gate3QACam"))
    bpy.context.collection.objects.link(cam)
    hbb = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
    bbb = [body_obj.matrix_world @ Vector(c) for c in body_obj.bound_box]
    hz = 0.5 * (min(v.z for v in hbb) + max(v.z for v in hbb))
    full_h = max(v.z for v in hbb) - min(v.z for v in bbb)
    mid_z = 0.5 * (max(v.z for v in hbb) + min(v.z for v in bbb))
    render_ortho(scene, cam, out_dir / "gate3_full_front.png", (0.0, -3.5, mid_z), (0.0, 0.0, mid_z), full_h * 1.10, 1200)
    render_ortho(scene, cam, out_dir / "gate3_full_left.png", (3.5, 0.0, mid_z), (0.0, 0.0, mid_z), full_h * 1.10, 1200)
    render_ortho(scene, cam, out_dir / "gate3_full_back.png", (0.0, 3.5, mid_z), (0.0, 0.0, mid_z), full_h * 1.10, 1200)
    render_ortho(scene, cam, out_dir / "gate3_full_right.png", (-3.5, 0.0, mid_z), (0.0, 0.0, mid_z), full_h * 1.10, 1200)
    render_ortho(scene, cam, out_dir / "gate3_front.png", (0.0, -2.5, hz - 0.06), (0.0, 0.0, hz - 0.06), 0.72, 1200)
    render_ortho(scene, cam, out_dir / "gate3_back.png", (0.0, 2.5, hz - 0.06), (0.0, 0.0, hz - 0.06), 0.72, 1200)
    render_ortho(scene, cam, out_dir / "gate3_side.png", (2.5, 0.0, hz - 0.05), (0.0, 0.02, hz - 0.05), 0.65, 1200)
    print(f"GATE3_JOIN_OK blend={out_blend} back_hair_lifted={lifted} full_h={full_h:.4f}m")


if __name__ == "__main__":
    main()
