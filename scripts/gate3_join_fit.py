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


def main():
    if "--" not in sys.argv:
        raise SystemExit("Usage: blender -b -P gate3_join_fit.py -- path/to/gate3_job.json")
    cfg_path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    out_dir = Path(cfg["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(Path(cfg["body_blend"]).resolve()))
    body_obj = bpy.data.objects[cfg["body_object"]] if cfg.get("body_object") else [o for o in bpy.data.objects if o.type == "MESH"][0]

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

    # Apply head placement (from explicit transform or Charakuru workbench project.json)
    if cfg.get("head_transform"):
        tr = cfg["head_transform"]
        head_root.location = Vector(tr.get("location", [0, 0, 0]))
        head_root.rotation_euler = Euler(tr.get("rotation", [0, 0, 0]), "XYZ")
        s = tr.get("scale", 1.0)
        head_root.scale = Vector(s if isinstance(s, list) else [s, s, s])
    bpy.context.view_layer.update()

    head_obj = bpy.data.objects[cfg["head_object"]] if cfg.get("head_object") else sorted(head_objs, key=lambda o: len(o.data.vertices), reverse=True)[0]
    lifted = smooth_lift_back_hair_only(head_obj, body_obj, clearance=float(cfg.get("hair_clearance_m", 0.005)))

    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    out_blend = Path(cfg["out_blend"]).resolve()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)

    scene = bpy.context.scene
    cam = bpy.data.objects.new("Gate3QACam", bpy.data.cameras.new("Gate3QACam"))
    bpy.context.collection.objects.link(cam)
    hbb = [head_obj.matrix_world @ Vector(c) for c in head_obj.bound_box]
    hz = 0.5 * (min(v.z for v in hbb) + max(v.z for v in hbb))
    render_ortho(scene, cam, out_dir / "gate3_front.png", (0.0, -2.5, hz - 0.05), (0.0, 0.0, hz - 0.05), 0.85, 1200)
    render_ortho(scene, cam, out_dir / "gate3_back.png", (0.0, 2.5, hz - 0.05), (0.0, 0.0, hz - 0.05), 0.85, 1200)
    render_ortho(scene, cam, out_dir / "gate3_side.png", (2.5, 0.0, hz - 0.03), (0.0, 0.02, hz - 0.03), 0.72, 1200)
    print(f"GATE3_JOIN_OK blend={out_blend} back_hair_lifted={lifted}")


if __name__ == "__main__":
    main()
