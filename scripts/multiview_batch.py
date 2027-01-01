"""Single-launch 4-view (+ oblique) extraction, alignment & diff board for BOTH Head and Body.

Works in Blender 4.5+ and 5.x with ZERO external Python dependencies (only Blender + NumPy).
Usage:
    blender -b --factory-startup --python-exit-code 1 -P scripts/multiview_batch.py -- path/to/job.json
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

VIEWS_DEFAULT = [
    ("front", 0.0),
    ("left", 90.0),
    ("right", -90.0),
    ("back", 180.0),
]
OBLIQUES = [("left38", 38.0), ("right38", -38.0)]


def select_views(job):
    if "preview_views" not in job:
        return VIEWS_DEFAULT + (OBLIQUES if job.get("include_oblique", True) else [])
    angles = dict(VIEWS_DEFAULT + OBLIQUES, low=0.0, left135=135.0, right135=-135.0)
    names = job["preview_views"]
    if (not isinstance(names, list) or not names or
            any(not isinstance(v, str) or v not in angles for v in names) or len(set(names)) != len(names)):
        raise ValueError("Expected distinct preview_views from " + ", ".join(angles))
    if job.get("out_blend"):
        raise ValueError("Local previews do not save a new master")
    return [(v, angles[v]) for v in names]


def resolve_path(base_dir: Path, p: str) -> Path:
    path = Path(p)
    return path.resolve() if path.is_absolute() else (base_dir / path).resolve()


def eevee_engine_name() -> str:
    enum_ids = {item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    if "BLENDER_EEVEE_NEXT" in enum_ids:
        return "BLENDER_EEVEE_NEXT"
    return "BLENDER_EEVEE"


def configure_scene(size: int, samples: int, bg_rgb=(0.94, 0.95, 0.97)):
    scene = bpy.context.scene
    scene.render.engine = eevee_engine_name()
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.resolution_x = size
    scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.use_border = False
    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = samples
    if scene.world is None:
        scene.world = bpy.data.worlds.new("MultiviewWorld")
    if scene.world.use_nodes and scene.world.node_tree:
        bg = scene.world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs[0].default_value = (*bg_rgb, 1.0)
            bg.inputs[1].default_value = 1.0


def load_image_rgba_topdown(path: Path) -> np.ndarray:
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        w, h = int(img.size[0]), int(img.size[1])
        arr = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(arr)
        return arr.reshape(h, w, 4)[::-1].copy()
    finally:
        bpy.data.images.remove(img)


def save_rgba_topdown(arr: np.ndarray, path: Path):
    arr = np.clip(arr, 0.0, 1.0).astype(np.float32)
    h, w, c = arr.shape
    if c == 3:
        rgba = np.ones((h, w, 4), dtype=np.float32)
        rgba[:, :, :3] = arr
    else:
        rgba = arr
    img = bpy.data.images.new(name=path.stem, width=w, height=h, alpha=True)
    try:
        img.pixels.foreach_set(rgba[::-1].reshape(-1))
        img.filepath_raw = str(path)
        img.file_format = "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)


def resize_bilinear(img: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
    h, w, c = img.shape
    if h == out_h and w == out_w:
        return img.copy()
    ys = np.linspace(0.0, h - 1.0, out_h, dtype=np.float32)
    xs = np.linspace(0.0, w - 1.0, out_w, dtype=np.float32)
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    wx = (xs - x0)[None, :, None]
    wy = (ys - y0)[:, None, None]
    top = img[y0][:, x0] * (1.0 - wx) + img[y0][:, x1] * wx
    bot = img[y1][:, x0] * (1.0 - wx) + img[y1][:, x1] * wx
    return top * (1.0 - wy) + bot * wy


def foreground_mask(rgba: np.ndarray, bg_thresh: float = 0.04) -> np.ndarray:
    if rgba.shape[2] == 4 and float(rgba[:, :, 3].min()) < 0.98:
        return rgba[:, :, 3] > 0.15
    rgb = rgba[:, :, :3]
    corners = np.stack([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]], axis=0)
    bg = np.median(corners, axis=0)
    dist = np.linalg.norm(rgb - bg[None, None, :], axis=2)
    return dist > bg_thresh


def fit_on_canvas(rgba: np.ndarray, mask: np.ndarray, tile: int, pad: float = 0.08,
                  bg=(0.94, 0.95, 0.97)):
    """Crop foreground bbox and fit cleanly into a square tile preserving aspect ratio."""
    ys, xs = np.nonzero(mask)
    canvas = np.empty((tile, tile, 3), dtype=np.float32)
    canvas[:, :] = bg
    out_mask = np.zeros((tile, tile), dtype=bool)
    if len(xs) == 0:
        return canvas, out_mask, {"empty": True}
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop_rgba = rgba[y0:y1, x0:x1]
    crop_mask = mask[y0:y1, x0:x1]
    ch, cw = crop_rgba.shape[:2]
    usable = int(round(tile * (1.0 - 2.0 * pad)))
    scale = min(usable / max(cw, 1), usable / max(ch, 1))
    nw = max(1, int(round(cw * scale)))
    nh = max(1, int(round(ch * scale)))
    resized = resize_bilinear(crop_rgba, nh, nw)
    rmask = resize_bilinear(crop_mask.astype(np.float32)[:, :, None], nh, nw)[:, :, 0] > 0.5
    ox = (tile - nw) // 2
    oy = (tile - nh) // 2
    alpha = resized[:, :, 3:4] if resized.shape[2] == 4 else rmask.astype(np.float32)[:, :, None]
    if float(rgba[:, :, 3].min()) >= 0.98:
        alpha = rmask.astype(np.float32)[:, :, None]
    canvas[oy:oy + nh, ox:ox + nw] = (
        canvas[oy:oy + nh, ox:ox + nw] * (1.0 - alpha) + resized[:, :, :3] * alpha
    )
    out_mask[oy:oy + nh, ox:ox + nw] = rmask
    return canvas, out_mask, {"bbox": [x0, y0, x1, y1], "aspect_w_over_h": round(cw / max(ch, 1), 4)}


def compute_bounds(target_names):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mins = np.array([1e9, 1e9, 1e9], dtype=np.float64)
    maxs = np.array([-1e9, -1e9, -1e9], dtype=np.float64)
    found = 0
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or obj.hide_render:
            continue
        if target_names and obj.name not in target_names:
            continue
        eval_obj = obj.evaluated_get(depsgraph)
        me = eval_obj.to_mesh()
        try:
            if len(me.vertices) == 0:
                continue
            co = np.empty(len(me.vertices) * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            pts = co.reshape(-1, 3)
            mat = np.array(eval_obj.matrix_world, dtype=np.float64)
            world = pts @ mat[:3, :3].T + mat[:3, 3]
            mins = np.minimum(mins, world.min(axis=0))
            maxs = np.maximum(maxs, world.max(axis=0))
            found += 1
        finally:
            eval_obj.to_mesh_clear()
    if found == 0:
        raise ValueError("No visible target mesh found to frame")
    center = (mins + maxs) * 0.5
    span = maxs - mins
    ortho_width = float(max(span[0], span[1], span[2]) * 1.18)
    return center.tolist(), ortho_width, {"min": mins.tolist(), "max": maxs.tolist(), "span": span.tolist()}


def apply_optional_deltas_and_consolidate(job: dict, base_dir: Path):
    """Optionally apply mesh deltas and/or consolidate >2 legacy identity keys into 1 clean Face_Shape key."""
    report = {}
    head_name = job.get("head")
    if not head_name:
        return report
    obj = bpy.data.objects.get(head_name)
    if not obj or obj.type != "MESH":
        raise ValueError(f"Head mesh not found: {head_name}")

    # Apply explicit deltas if supplied
    deltas = job.get("shape_deltas", [])
    if deltas:
        if not obj.data.shape_keys:
            obj.shape_key_add(name="Basis", from_mix=False)
        basis_co = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
        obj.data.shape_keys.key_blocks["Basis"].data.foreach_get("co", basis_co)
        basis_co = basis_co.reshape(-1, 3)
        applied = []
        for spec in deltas:
            kname = spec["name"]
            if kname not in ("Face_Shape", "Feature_Fit"):
                raise ValueError(f"Identity key must be Face_Shape or Feature_Fit, got: {kname}")
            d = np.load(resolve_path(base_dir, spec["delta_npy"]), allow_pickle=False).astype(np.float32)
            if d.shape != basis_co.shape or not np.isfinite(d).all():
                raise ValueError(f"Invalid delta shape/values in {spec['delta_npy']}")
            kb = obj.data.shape_keys.key_blocks.get(kname) or obj.shape_key_add(name=kname, from_mix=False)
            kb.data.foreach_set("co", (basis_co + d).ravel())
            kb.value = float(spec.get("value", 1.0))
            applied.append(kname)
        report["applied_deltas"] = applied

    # Consolidate legacy stacked shape keys into a single clean Face_Shape relative to Basis
    if job.get("consolidate_keys") and obj.data.shape_keys:
        keys = obj.data.shape_keys.key_blocks
        if len(keys) > 3:  # Basis + >2 keys
            n = len(obj.data.vertices)
            basis_co = np.empty(n * 3, dtype=np.float64)
            keys[0].data.foreach_get("co", basis_co)
            basis_co = basis_co.reshape(-1, 3)
            # Compute evaluated relative mix identically to Blender
            mixed = basis_co.copy()
            old_names = []
            for kb in list(keys)[1:]:
                old_names.append((kb.name, float(kb.value)))
                if not kb.mute and abs(kb.value) > 1e-8:
                    kco = np.empty(n * 3, dtype=np.float64)
                    kb.data.foreach_get("co", kco)
                    mixed += (kco.reshape(-1, 3) - basis_co) * float(kb.value)
            for kb in list(keys)[1:]:
                obj.shape_key_remove(kb)
            new_kb = obj.shape_key_add(name="Face_Shape", from_mix=False)
            new_kb.data.foreach_set("co", mixed.astype(np.float32).ravel())
            new_kb.value = 1.0
            obj.data.update()
            report["consolidated_keys"] = {"from_count": len(old_names), "to": ["Basis", "Face_Shape"]}

    if job.get("purge_unused_images"):
        active_imgs = set()
        for mat in bpy.data.materials:
            if mat.users > 0 and mat.use_nodes and mat.node_tree:
                for node in mat.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image:
                        active_imgs.add(node.image.name)
        removed = []
        for img in list(bpy.data.images):
            if img.name not in active_imgs and img.name != "Render Result":
                img.use_fake_user = False
                if img.users == 0:
                    removed.append(img.name)
                    bpy.data.images.remove(img)
        report["purged_unused_images"] = removed

    return report


def render_views(pivot, width, views, out_dir: Path, clay_front: bool = True, existing_cam=None):
    scene = bpy.context.scene
    if existing_cam:
        cam = existing_cam
        cam_data = cam.data
        created = False
    else:
        cam_data = bpy.data.cameras.new("MultiviewOrthoCam")
        cam = bpy.data.objects.new("MultiviewOrthoCam", cam_data)
        scene.collection.objects.link(cam)
        cam_data.type = "ORTHO"
        cam_data.ortho_scale = float(width)
        cam_data.clip_start = 0.01
        cam_data.clip_end = max(50.0, float(width) * 30.0)
        created = True
    scene.camera = cam
    pivot_v = Vector(pivot)
    dist = float(cam_data.ortho_scale) * 5.5
    rendered = {}
    try:
        for label, yaw_deg in views:
            ang = math.radians(yaw_deg)
            # Front is -Y, +X right (screen right), +Z up
            tilt = math.radians(-22) if label == "low" else 0.0
            direction = Vector((math.sin(ang) * math.cos(tilt), -math.cos(ang) * math.cos(tilt),
                                math.sin(tilt)))
            cam.location = pivot_v + direction * dist
            cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
            out_path = out_dir / f"model_{label}.png"
            scene.render.filepath = str(out_path)
            bpy.ops.render.render(write_still=True)
            if not out_path.is_file():
                raise RuntimeError(f"Failed to render {out_path}")
            rendered[label] = out_path

        if clay_front:
            old_engine = scene.render.engine
            scene.render.engine = "BLENDER_WORKBENCH"
            shade = scene.display.shading
            shade.light = "STUDIO"
            shade.color_type = "SINGLE"
            shade.studiolight_rotate_z = 0.6
            direction = Vector((0.0, -1.0, 0.0))
            cam.location = pivot_v + direction * dist
            cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
            out_path = out_dir / "model_front_clay.png"
            scene.render.filepath = str(out_path)
            bpy.ops.render.render(write_still=True)
            scene.render.engine = old_engine
            rendered["front_clay"] = out_path
    finally:
        if created:
            bpy.data.objects.remove(cam, do_unlink=True)
            bpy.data.cameras.remove(cam_data)
    return rendered


def make_view_diff_heatmap(ref_rgb: np.ndarray, mod_rgb: np.ndarray, fg_mask: np.ndarray,
                           low: float = 0.08, high: float = 0.30):
    """Return RGB heatmap highlighting per-view discrepancies in bright red over a dim grayscale base."""
    err = np.mean(np.abs(mod_rgb - ref_rgb), axis=2)
    luma = 0.299 * mod_rgb[:, :, 0] + 0.587 * mod_rgb[:, :, 1] + 0.114 * mod_rgb[:, :, 2]
    base = np.stack([luma, luma, luma], axis=2) * 0.45
    t = np.clip((err - low) / max(high - low, 1e-6), 0.0, 1.0)
    t = np.where(fg_mask, t, 0.0)
    heat = base.copy()
    heat[:, :, 0] = np.clip(base[:, :, 0] * (1.0 - t) + 1.0 * t, 0.0, 1.0)
    heat[:, :, 1] = np.clip(base[:, :, 1] * (1.0 - t) + 0.12 * t, 0.0, 1.0)
    heat[:, :, 2] = np.clip(base[:, :, 2] * (1.0 - t) + 0.08 * t, 0.0, 1.0)
    return heat, err


def profile_slice(rgba, mask, box=None):
    if box is not None:
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("Profile bounds must be normalized [x0,y0,x1,y1]")
        h, w = mask.shape
        region = np.s_[round(y0*h):round(y1*h), round(x0*w):round(x1*w)]
        if not mask[region].any():
            raise ValueError("Profile box misses the foreground")
        return rgba[region], mask[region]
    ys = np.where(mask.any(axis=1))[0]
    if len(ys) == 0:
        return rgba, mask
    y0, y1 = int(ys[0]), int(ys[-1])
    cut = min(rgba.shape[0], y0 + max(16, int(round((y1 - y0) * 0.42))))
    return rgba[:cut], mask[:cut]


def build_multiview_board(references: dict, rendered: dict, base_dir: Path, out_dir: Path, tile: int = 768,
                          profile_boxes=None):
    """Build 3-row x N-col board + per-view Ref|Model|RedHeatmap diff board & auto_flags for ALL provided views."""
    order = [
        v for v in ("front", "left", "right", "back", "left38", "right38")
        if v in rendered and (v in ("front", "left", "right", "back") or bool(references.get(v)))
    ]
    if not order:
        return {}
    cols = len(order)
    has_any_ref = any(v in references and references[v] for v in order)
    rows = 3 if has_any_ref else 1
    gap = 8
    board_h = rows * tile + (rows - 1) * gap
    board_w = cols * tile + (cols - 1) * gap
    board = np.full((board_h, board_w, 3), 0.88, dtype=np.float32)

    metrics = {}
    auto_flags = []
    diff_rows = []
    profiles = {}
    if profile_boxes is not None and (not isinstance(profile_boxes, dict) or
                                      set(profile_boxes).difference(dict(VIEWS_DEFAULT))):
        raise ValueError("Expected profile_boxes keyed by front, left, right or back")
    for ci, vname in enumerate(order):
        x0 = ci * (tile + gap)
        m_rgba = load_image_rgba_topdown(rendered[vname])
        m_mask = foreground_mask(m_rgba)
        m_tile, m_tmask, m_info = fit_on_canvas(m_rgba, m_mask, tile)

        if not has_any_ref:
            board[0:tile, x0:x0 + tile] = m_tile
            metrics[vname] = {"model": m_info}
            continue

        board[tile + gap:2 * tile + gap, x0:x0 + tile] = m_tile
        ref_rel = references.get(vname)
        if ref_rel:
            r_path = resolve_path(base_dir, ref_rel)
            r_rgba = load_image_rgba_topdown(r_path)
            r_mask = foreground_mask(r_rgba)
            r_tile, r_tmask, r_info = fit_on_canvas(r_rgba, r_mask, tile)
            board[0:tile, x0:x0 + tile] = r_tile
            # Keep only the fitted profile tiles, not a second set of full-resolution frames.
            if vname in ("front", "left", "right", "back"):
                boxes = (profile_boxes or {}).get(vname)
                if boxes is not None and (not isinstance(boxes, dict) or
                                          not all(isinstance(boxes.get(k), list) for k in ("reference", "model"))):
                    raise ValueError(f"Provide both reference and model profile boxes for {vname}")
                profiles[vname] = (
                    fit_on_canvas(*profile_slice(r_rgba, r_mask, boxes and boxes["reference"]), tile)[:2],
                    fit_on_canvas(*profile_slice(m_rgba, m_mask, boxes and boxes["model"]), tile)[:2],
                )
            del r_rgba, r_mask, m_rgba, m_mask

            # Row 2: 50/50 overlay + red (ref-only) / cyan (model-only) silhouette diff highlight
            overlay = 0.5 * r_tile + 0.5 * m_tile
            ref_only = r_tmask & ~m_tmask
            mod_only = m_tmask & ~r_tmask
            overlay[ref_only] = overlay[ref_only] * 0.45 + np.array([0.95, 0.20, 0.20], dtype=np.float32) * 0.55
            overlay[mod_only] = overlay[mod_only] * 0.45 + np.array([0.10, 0.75, 0.90], dtype=np.float32) * 0.55
            board[2 * (tile + gap):3 * tile + 2 * gap, x0:x0 + tile] = overlay

            inter_mask = r_tmask & m_tmask
            union_mask = r_tmask | m_tmask
            inter = int(inter_mask.sum())
            union = int(union_mask.sum())
            iou = round(inter / max(union, 1), 4)
            aspect_ratio_err = round(
                (m_info.get("aspect_w_over_h", 1.0) - r_info.get("aspect_w_over_h", 1.0)), 4
            )
            heat, err = make_view_diff_heatmap(r_tile, m_tile, union_mask)
            fg_err = err[inter_mask] if inter > 0 else err.ravel()
            fg_mae = round(float(fg_err.mean()), 4)
            fg_high_pct = round(float((fg_err > 0.14).mean() * 100.0), 2)
            flagged = (iou < 0.82) or (fg_mae > 0.10) or (fg_high_pct > 20.0)

            metrics[vname] = {
                "silhouette_iou": iou,
                "aspect_w_over_h_ref": r_info.get("aspect_w_over_h"),
                "aspect_w_over_h_model": m_info.get("aspect_w_over_h"),
                "aspect_diff": aspect_ratio_err,
                "fg_rgb_mae": fg_mae,
                "fg_high_diff_pct": fg_high_pct,
                "flagged": bool(flagged),
            }
            if flagged:
                auto_flags.append({
                    "view": vname,
                    "silhouette_iou": iou,
                    "fg_rgb_mae": fg_mae,
                    "fg_high_diff_pct": fg_high_pct,
                    "hint": f"View '{vname}' deviates from its reference (shape/depth or texture mismatch). Inspect multiview_diff_board.png and refine geometry/texture for this view.",
                })

            bar = np.zeros((tile, 12, 3), dtype=np.float32)
            bar[:, :] = [0.95, 0.18, 0.15] if flagged else [0.18, 0.78, 0.32]
            sep = np.full((tile, gap, 3), 0.16, dtype=np.float32)
            diff_rows.append(np.concatenate([bar, sep, r_tile, sep, m_tile, sep, heat], axis=1))
        else:
            metrics[vname] = {"model": m_info, "reference": None}

    board_path = out_dir / "multiview_board.png"
    save_rgba_topdown(board, board_path)

    diff_board_path = None
    if diff_rows:
        hsep = np.full((gap, diff_rows[0].shape[1], 3), 0.12, dtype=np.float32)
        stacked = []
        for i, r in enumerate(diff_rows):
            if i > 0:
                stacked.append(hsep)
            stacked.append(r)
        diff_board_path = out_dir / "multiview_diff_board.png"
        save_rgba_topdown(np.concatenate(stacked, axis=0), diff_board_path)

    # Zero-extra-render head/face close-up profile board + 1:1 cyan/magenta silhouette overlay
    head_diff_board_path = None
    face_overlay_path = None
    head_rows = []
    overlay_tiles = []
    for vname, ((rt, rtm), (mt, mtm)) in profiles.items():
        metrics[vname]["profile_boxes"] = (profile_boxes or {}).get(vname)
        union_h = rtm | mtm
        inter_h = rtm & mtm
        iou_h = round(int(inter_h.sum()) / max(int(union_h.sum()), 1), 4)
        heat_h, err_h = make_view_diff_heatmap(rt, mt, union_h)
        fg_err_h = err_h[inter_h] if inter_h.any() else err_h.ravel()
        mae_h = round(float(fg_err_h.mean()), 4)
        flagged_h = (iou_h < 0.85) or (mae_h > 0.09)
        if vname in metrics:
            metrics[vname]["head_profile_iou"] = iou_h
            metrics[vname]["head_profile_mae"] = mae_h
            metrics[vname]["head_profile_flagged"] = bool(flagged_h)
        bar = np.zeros((tile, 12, 3), dtype=np.float32)
        bar[:, :] = [0.95, 0.18, 0.15] if flagged_h else [0.18, 0.78, 0.32]
        sep = np.full((tile, gap, 3), 0.16, dtype=np.float32)
        head_rows.append(np.concatenate([bar, sep, rt, sep, mt, sep, heat_h], axis=1))

        # 1:1 anatomical silhouette overlay (cyan=reference boundary, magenta=model boundary) for front/left/right
        if vname in ("front", "left", "right"):
            def boundary_edge(mask):
                p = np.pad(mask, 1, mode="constant", constant_values=False)
                eroded = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
                return mask & (~eroded)
            ov = 0.50 * rt + 0.50 * mt
            r_edge = boundary_edge(rtm)
            m_edge = boundary_edge(mtm)
            ov[r_edge] = [0.05, 0.85, 0.95]   # cyan = reference silhouette
            ov[m_edge] = [0.95, 0.15, 0.75]   # magenta = 3D model silhouette
            ov[r_edge & m_edge] = [0.15, 0.95, 0.35]  # green = exact overlap
            overlay_tiles.append(ov)
    if head_rows:
        hsep = np.full((gap, head_rows[0].shape[1], 3), 0.12, dtype=np.float32)
        stacked_h = []
        for i, r in enumerate(head_rows):
            if i > 0:
                stacked_h.append(hsep)
            stacked_h.append(r)
        head_diff_board_path = out_dir / "head_profile_diff_board.png"
        save_rgba_topdown(np.concatenate(stacked_h, axis=0), head_diff_board_path)
    if overlay_tiles:
        vsep = np.full((tile, gap, 3), 0.14, dtype=np.float32)
        row_ov = []
        for i, t_im in enumerate(overlay_tiles):
            if i > 0:
                row_ov.append(vsep)
            row_ov.append(t_im)
        face_overlay_path = out_dir / "face_silhouette_1to1_overlay.png"
        save_rgba_topdown(np.concatenate(row_ov, axis=1), face_overlay_path)

    return {
        "board": str(board_path),
        "diff_board": str(diff_board_path) if diff_board_path else None,
        "head_profile_diff_board": str(head_diff_board_path) if head_diff_board_path else None,
        "face_silhouette_1to1_overlay": str(face_overlay_path) if face_overlay_path else None,
        "views": metrics,
        "auto_flags": auto_flags,
    }


def main():
    if "--" not in sys.argv:
        raise SystemExit("Usage: blender -b -P multiview_batch.py -- path/to/job.json")
    cfg_path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    base_dir = cfg_path.parent
    job = json.loads(cfg_path.read_text(encoding="utf-8-sig"))

    src_blend = resolve_path(base_dir, job["blend"])
    out_dir = resolve_path(base_dir, job["out_dir"])
    views = select_views(job)
    preview = "preview_views" in job
    if preview and out_dir.exists() and any(out_dir.iterdir()):
        raise ValueError("Use a new or empty directory for local previews")
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(src_blend), load_ui=False, use_scripts=False)
    size = int(job.get("render_size", 2048))
    samples = int(job.get("samples", 16))
    configure_scene(size=size, samples=samples)

    edit_report = apply_optional_deltas_and_consolidate(job, base_dir)
    bpy.context.view_layer.update()

    # Determine framing (supports both Head and Full Body!)
    target_meshes = job.get("target_meshes") or ([job["head"]] if job.get("head") else [])
    if job.get("center") is not None and job.get("ortho_width") is not None:
        pivot = job["center"]
        ortho_width = float(job["ortho_width"])
        bounds_info = {"mode": "explicit"}
    elif job.get("camera") and bpy.data.objects.get(job["camera"]):
        cam = bpy.data.objects[job["camera"]]
        # Keep camera center on target bounds or camera XZ if head/body auto
        auto_c, auto_w, bounds_info = compute_bounds(target_meshes)
        pivot = [float(cam.location.x), float(auto_c[1]), float(cam.location.z)]
        ortho_width = float(cam.data.ortho_scale)
        bounds_info["mode"] = f"camera:{job['camera']}"
    else:
        pivot, ortho_width, bounds_info = compute_bounds(target_meshes)
        bounds_info["mode"] = "auto_bounds"

    rendered = render_views(
        pivot=pivot,
        width=ortho_width,
        views=views,
        out_dir=out_dir,
        clay_front=not preview and bool(job.get("clay_front", True)),
    )

    board_report = None if preview else build_multiview_board(
        references=job.get("references", {}),
        rendered=rendered,
        base_dir=base_dir,
        out_dir=out_dir,
        tile=int(job.get("board_tile", 768)),
        profile_boxes=job.get("profile_boxes"),
    )

    out_blend_str = None
    if job.get("out_blend"):
        out_blend = resolve_path(base_dir, job["out_blend"])
        out_blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.file.pack_all()
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), check_existing=False, compress=True)
        out_blend_str = str(out_blend)

    summary = {
        "source_blend": str(src_blend),
        "out_blend": out_blend_str,
        "engine": bpy.context.scene.render.engine,
        "render_size": size,
        "pivot": pivot,
        "ortho_width": ortho_width,
        "bounds": bounds_info,
        "edits": edit_report,
        "renders": {k: str(v) for k, v in rendered.items()},
        "preview_only": preview,
        "yaw_degrees": dict(views),
        "comparison": board_report,
    }
    report_path = out_dir / ("preview_report.json" if preview else "multiview_report.json")
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("MULTIVIEW_BATCH_OK:", report_path)


if __name__ == "__main__":
    main()
