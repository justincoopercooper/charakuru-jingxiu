"""Pass 2 fixed entry point: Auto front-ray feature masking + 4K face texture reprojection + 1:1 eye board.

Completely self-contained in Blender 4.5+ and 5.x (requires ONLY Blender + NumPy, zero PIL/cv2/scipy).
Automatically computes unoccluded front-visible facial feature polygons via BVH raycasting from the
front orthographic camera (color-agnostic: works for any hair/eye/skin color), so NO manual .npy masks
are required. Optionally accepts explicit face_mask_npy override.

Usage:
    blender -b --factory-startup --python-exit-code 1 -P scripts/pass2_face_reproject.py -- path/to/job.json
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from neutral_texels import lookup


def resolve_path(base_dir: Path, p: str) -> Path:
    path = Path(p)
    return path.resolve() if path.is_absolute() else (base_dir / path).resolve()


def eevee_engine_name() -> str:
    enum_ids = {item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    if "BLENDER_EEVEE_NEXT" in enum_ids:
        return "BLENDER_EEVEE_NEXT"
    return "BLENDER_EEVEE"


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


def similarity_matrix(src_eyes, dst_eyes):
    """2x3 orientation-preserving similarity mapping src_eyes (2x2) -> dst_eyes (2x2)."""
    a = np.asarray(src_eyes, dtype=np.float64)
    b = np.asarray(dst_eyes, dtype=np.float64)
    u = a[1] - a[0]
    v = b[1] - b[0]
    uu = float(u @ u)
    if uu <= 1e-9:
        raise ValueError("Degenerate eye centers")
    c = float(u @ v) / uu
    s = float(u[0] * v[1] - u[1] * v[0]) / uu
    R = np.array([[c, -s], [s, c]], dtype=np.float64)
    t = b.mean(axis=0) - R @ a.mean(axis=0)
    return R, t


def bilinear_sample(img: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    x0 = np.floor(xs).astype(np.int64)
    y0 = np.floor(ys).astype(np.int64)
    x1 = np.clip(x0 + 1, 0, w - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    x0 = np.clip(x0, 0, w - 1)
    y0 = np.clip(y0, 0, h - 1)
    wx = (xs - x0).astype(np.float32)[:, None]
    wy = (ys - y0).astype(np.float32)[:, None]
    c00 = img[y0, x0]
    c10 = img[y0, x1]
    c01 = img[y1, x0]
    c11 = img[y1, x1]
    return (c00 * (1.0 - wx) + c10 * wx) * (1.0 - wy) + (c01 * (1.0 - wx) + c11 * wx) * wy


def pure_numpy_feather(mask2d: np.ndarray, feather: int) -> np.ndarray:
    """Exact L-inf inner distance feather in [0, 1] without scipy."""
    if feather <= 1:
        return mask2d.astype(np.float32)
    h, w = mask2d.shape
    dist = np.zeros((h, w), dtype=np.float32)
    cur = mask2d.copy()
    for step in range(1, feather + 1):
        dist[cur] = float(step)
        if step == feather:
            break
        padded = np.pad(cur, 1, mode="constant", constant_values=False)
        cur = (
            padded[1:-1, 1:-1]
            & padded[:-2, 1:-1]
            & padded[2:, 1:-1]
            & padded[1:-1, :-2]
            & padded[1:-1, 2:]
            & padded[:-2, :-2]
            & padded[:-2, 2:]
            & padded[2:, :-2]
            & padded[2:, 2:]
        )
        if not cur.any():
            break
    return np.clip(dist / float(feather), 0.0, 1.0)


def evaluated_world_mesh(obj):
    """Return world vertices (V,3), loop-triangles (T,3), normals (T,3), and corner UV array (T,3,2).

    Temporarily disables topology-changing modifiers (e.g. SOLIDIFY toon outline) while keeping
    all active shape keys evaluated, and uses loop_triangles so both triangle and quad meshes work.
    """
    topo_mods = []
    for m in obj.modifiers:
        if m.type in {"SOLIDIFY", "SUBSURF", "MIRROR", "BEVEL", "DECIMATE", "REMESH", "TRIANGULATE", "WELD"}:
            topo_mods.append((m, m.show_viewport))
            m.show_viewport = False
    try:
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        me = eval_obj.to_mesh()
        try:
            me.calc_loop_triangles()
            n_v = len(me.vertices)
            n_lt = len(me.loop_triangles)
            co = np.empty(n_v * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            pts = co.reshape(-1, 3)
            mat = np.array(eval_obj.matrix_world, dtype=np.float64)
            world = pts @ mat[:3, :3].T + mat[:3, 3]
            tris = np.empty(n_lt * 3, dtype=np.int64)
            me.loop_triangles.foreach_get("vertices", tris)
            tris = tris.reshape(-1, 3)
            loop_idx = np.empty(n_lt * 3, dtype=np.int64)
            me.loop_triangles.foreach_get("loops", loop_idx)
            uv_layer = me.uv_layers.active
            if not uv_layer:
                raise ValueError("Mesh has no active UV layer")
            uv_all = np.empty(len(me.loops) * 2, dtype=np.float64)
            uv_layer.data.foreach_get("uv", uv_all)
            uv = uv_all.reshape(-1, 2)[loop_idx].reshape(n_lt, 3, 2).copy()
            uv[:, :, 1] = 1.0 - uv[:, :, 1]
            e1 = world[tris[:, 1]] - world[tris[:, 0]]
            e2 = world[tris[:, 2]] - world[tris[:, 0]]
            nrm = np.cross(e1, e2)
            lens = np.linalg.norm(nrm, axis=1, keepdims=True)
            nrm = np.divide(nrm, np.maximum(lens, 1e-12))
            return world, tris, nrm, uv
        finally:
            eval_obj.to_mesh_clear()
    finally:
        for m, prev in topo_mods:
            m.show_viewport = prev
        if topo_mods:
            bpy.context.view_layer.update()


def default_feature_boxes(model_eyes, size: int):
    """Default IPD-relative [x0, y0, x1, y1] boxes for left_eye+brow, right_eye+brow, mouth in render pixels."""
    le, re = np.asarray(model_eyes[0], float), np.asarray(model_eyes[1], float)
    ipd = float(np.linalg.norm(re - le))
    mid = 0.5 * (le + re)
    boxes = [
        # Left eye + lashes + eyelid + brow (screen left)
        {"name": "left_eye_brow", "box": [le[0] - 0.38 * ipd, le[1] - 0.42 * ipd, le[0] + 0.32 * ipd, le[1] + 0.24 * ipd]},
        # Right eye + lashes + eyelid + brow (screen right)
        {"name": "right_eye_brow", "box": [re[0] - 0.32 * ipd, re[1] - 0.42 * ipd, re[0] + 0.38 * ipd, re[1] + 0.24 * ipd]},
        # Mouth
        {"name": "mouth", "box": [mid[0] - 0.24 * ipd, mid[1] + 0.42 * ipd, mid[0] + 0.24 * ipd, mid[1] + 0.74 * ipd]},
    ]
    for item in boxes:
        b = item["box"]
        item["box"] = [
            max(0.0, min(float(size - 1), b[0])),
            max(0.0, min(float(size - 1), b[1])),
            max(0.0, min(float(size - 1), b[2])),
            max(0.0, min(float(size - 1), b[3])),
        ]
    return boxes


def normalize_feature_boxes(raw_boxes, model_eyes, size: int, default_guard_mm: float, default_max_angle: float):
    """Accept either [[x0,y0,x1,y1], ...] or [{"name":..., "box":[...], "front_hair_guard_mm":..., "max_normal_angle_deg":...}]."""
    src = raw_boxes if raw_boxes else default_feature_boxes(model_eyes, size)
    norm = []
    for idx, entry in enumerate(src):
        if isinstance(entry, dict):
            b = entry["box"]
            guard = entry.get("front_hair_guard_mm", default_guard_mm)
            angle = float(entry.get("max_normal_angle_deg", default_max_angle))
            name = str(entry.get("name", f"box_{idx}"))
        else:
            b = entry
            guard = default_guard_mm
            angle = default_max_angle
            name = f"box_{idx}"
        clamped = [
            max(0.0, min(float(size - 1), float(b[0]))),
            max(0.0, min(float(size - 1), float(b[1]))),
            max(0.0, min(float(size - 1), float(b[2]))),
            max(0.0, min(float(size - 1), float(b[3]))),
        ]
        norm.append({
            "name": name,
            "box": clamped,
            "front_hair_guard_mm": None if guard is None else float(guard),
            "max_normal_angle_deg": angle,
        })
    return norm


def auto_raycast_feature_mask(world, tris, normals, cam, render_size: int, model_eyes,
                              feature_boxes=None, ray_step_px: int = 2,
                              max_normal_angle_deg: float = 72.0,
                              front_hair_guard_mm: float = 12.0):
    """Cast dense rays from orthographic front camera to find unoccluded front-facing feature triangles.

    Color-agnostic: uses camera ray visibility + normal orientation + per-box pupil-plane depth guard
    so floating bangs/hair strands in front of the eyes/brows are automatically excluded.
    """
    scene = bpy.context.scene
    frame = np.array(cam.data.view_frame(scene=scene), dtype=np.float64)[:, :2]
    lo, hi = frame.min(axis=0), frame.max(axis=0)
    cam_w, cam_h = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    cam_mat = np.array(cam.matrix_world.normalized(), dtype=np.float64)
    cam_pos = cam_mat[:3, 3]
    cam_right = cam_mat[:3, 0]
    cam_up = cam_mat[:3, 1]
    cam_fwd = -cam_mat[:3, 2]  # camera looks along -Z in local space

    bvh = BVHTree.FromPolygons(world.tolist(), tris.tolist())

    def cast_px(px: float, py: float):
        u = lo[0] + (px + 0.5) / render_size * cam_w
        v = hi[1] - (py + 0.5) / render_size * cam_h
        orig = cam_pos + cam_right * u + cam_up * v
        loc, _n, idx, dist = bvh.ray_cast(Vector(orig), Vector(cam_fwd))
        return idx, dist

    # Measure pupil-plane depth from camera to filter out floating bangs in front of eyes/brows
    pupil_dists = []
    for ex, ey in model_eyes:
        idx, dist = cast_px(float(ex), float(ey))
        if idx is not None:
            pupil_dists.append(float(dist))
    if not pupil_dists:
        raise ValueError("Front camera rays missed model_eyes — check camera/model_eyes coordinates")
    pupil_depth = float(np.median(pupil_dists))

    boxes = normalize_feature_boxes(feature_boxes, model_eyes, render_size, front_hair_guard_mm, max_normal_angle_deg)
    selected = np.zeros(len(tris), dtype=bool)
    view_to_cam = -cam_fwd

    for item in boxes:
        x0, y0, x1, y1 = item["box"]
        min_dot = math.cos(math.radians(item["max_normal_angle_deg"]))
        guard_mm = item["front_hair_guard_mm"]
        min_allowed_depth = -1e9 if guard_mm is None else (pupil_depth - guard_mm * 0.001)
        xs = np.arange(int(round(x0)), int(round(x1)) + 1, max(1, int(ray_step_px)))
        ys = np.arange(int(round(y0)), int(round(y1)) + 1, max(1, int(ray_step_px)))
        for py in ys:
            v = hi[1] - (py + 0.5) / render_size * cam_h
            row_base = cam_pos + cam_up * v
            for px in xs:
                u = lo[0] + (px + 0.5) / render_size * cam_w
                orig = row_base + cam_right * u
                _loc, _n, idx, dist = bvh.ray_cast(Vector(orig), Vector(cam_fwd))
                if idx is None:
                    continue
                if dist < min_allowed_depth:
                    continue
                if float(normals[idx] @ view_to_cam) < min_dot:
                    continue
                selected[idx] = True

    if not selected.any():
        raise ValueError("Auto raycast selected 0 triangles — adjust feature_boxes or front_hair_guard_mm")
    return selected, {
        "pupil_depth_m": round(pupil_depth, 5),
        "default_min_allowed_depth_m": round(pupil_depth - front_hair_guard_mm * 0.001, 5),
        "selected_triangles": int(selected.sum()),
        "boxes": boxes,
    }


def auto_raycast_front_bangs(world, tris, normals, cam, render_size: int, model_eyes,
                             pupil_depth: float, bangs_box=None, ray_step_px: int = 2,
                             bangs_min_front_mm: float = 4.0, bangs_max_normal_deg: float = 55.0):
    """Select strictly front-facing floating bangs triangles closer to camera than pupil plane."""
    scene = bpy.context.scene
    frame = np.array(cam.data.view_frame(scene=scene), dtype=np.float64)[:, :2]
    lo, hi = frame.min(axis=0), frame.max(axis=0)
    cam_w, cam_h = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    cam_mat = np.array(cam.matrix_world.normalized(), dtype=np.float64)
    cam_pos, cam_right, cam_up, cam_fwd = cam_mat[:3, 3], cam_mat[:3, 0], cam_mat[:3, 1], -cam_mat[:3, 2]
    bvh = BVHTree.FromPolygons(world.tolist(), tris.tolist())

    le, re = np.asarray(model_eyes[0], float), np.asarray(model_eyes[1], float)
    ipd = float(np.linalg.norm(re - le))
    mid = 0.5 * (le + re)
    if bangs_box:
        x0, y0, x1, y1 = [float(v) for v in bangs_box]
    else:
        x0 = max(0.0, mid[0] - 1.15 * ipd)
        y0 = max(0.0, mid[1] - 1.25 * ipd)
        x1 = min(float(render_size - 1), mid[0] + 1.15 * ipd)
        y1 = min(float(render_size - 1), mid[1] + 0.15 * ipd)

    max_allowed_depth = pupil_depth - (bangs_min_front_mm * 0.001)
    min_dot = math.cos(math.radians(bangs_max_normal_deg))
    view_to_cam = -cam_fwd
    sel = np.zeros(len(tris), dtype=bool)
    xs = np.arange(int(round(x0)), int(round(x1)) + 1, max(1, int(ray_step_px)))
    ys = np.arange(int(round(y0)), int(round(y1)) + 1, max(1, int(ray_step_px)))
    for py in ys:
        v = hi[1] - (py + 0.5) / render_size * cam_h
        row_base = cam_pos + cam_up * v
        for px in xs:
            u = lo[0] + (px + 0.5) / render_size * cam_w
            _loc, _n, idx, dist = bvh.ray_cast(Vector(row_base + cam_right * u), Vector(cam_fwd))
            if idx is None:
                continue
            if dist >= max_allowed_depth:
                continue
            if float(normals[idx] @ view_to_cam) < min_dot:
                continue
            sel[idx] = True
    return sel, {"bangs_box": [x0, y0, x1, y1], "bangs_triangles": int(sel.sum())}


def apply_thin_hair_ink_fade(obj, tris: np.ndarray, normals: np.ndarray,
                             thin_weight: float = 0.15, sharp_angle_deg: float = 85.0):
    """Attenuate Solidify outline weight on ultra-thin/razor-sharp hair tips to eliminate black jaggies."""
    solid = next((m for m in obj.modifiers if m.type == "SOLIDIFY"), None)
    if solid is None:
        return {"applied": False, "reason": "no_solidify_modifier"}
    n_v = len(obj.data.vertices)
    # Find vertices on sharp creases / thin paper-like hair tips via adjacent triangle normal dot
    e0 = np.sort(tris[:, [0, 1]], axis=1)
    e1 = np.sort(tris[:, [1, 2]], axis=1)
    e2 = np.sort(tris[:, [2, 0]], axis=1)
    edges = np.vstack([e0, e1, e2])
    tri_ids = np.tile(np.arange(len(tris), dtype=np.int64), 3)
    max_v = int(tris.max()) + 1
    keys = edges[:, 0].astype(np.int64) * max_v + edges[:, 1].astype(np.int64)
    order = np.argsort(keys)
    sk, st, se = keys[order], tri_ids[order], edges[order]
    same = sk[:-1] == sk[1:]
    ta, tb = st[:-1][same], st[1:][same]
    dots = np.einsum("ij,ij->i", normals[ta], normals[tb])
    sharp_thresh = math.cos(math.radians(sharp_angle_deg))
    sharp_edges = se[:-1][same][dots < sharp_thresh]
    sharp_verts = np.unique(sharp_edges.ravel()) if len(sharp_edges) else np.array([], dtype=np.int64)

    vg_name = solid.vertex_group or "ToonInkWidth"
    vg = obj.vertex_groups.get(vg_name)
    if vg is None:
        vg = obj.vertex_groups.new(name=vg_name)
        vg.add(list(range(n_v)), 1.0, "REPLACE")
    if len(sharp_verts):
        for vi in sharp_verts.tolist():
            try:
                cur = vg.weight(vi)
            except RuntimeError:
                cur = 1.0
            if cur > thin_weight:
                vg.add([vi], float(thin_weight), "REPLACE")
    solid.vertex_group = vg.name
    solid.invert_vertex_group = False
    return {
        "applied": True,
        "vertex_group": vg.name,
        "faded_sharp_vertices": int(len(sharp_verts)),
        "thin_weight": float(thin_weight),
    }


def fill_enclosed_triangle_holes(tris: np.ndarray, selected: np.ndarray, hops: int = 2) -> int:
    """Close tiny steep-wall / micro-groove triangle gaps enclosed inside selected feature regions.

    Prevents steep eye-socket walls or micro-creases (which miss front raycasts due to normal angle)
    from showing vertical un-reprojected streaks at +-38 deg oblique views, without expanding outward.
    """
    if hops <= 0 or not selected.any():
        return 0
    n_t = len(tris)
    # Build triangle-to-triangle edge adjacency via sorted half-edges (pure NumPy)
    e0 = np.sort(tris[:, [0, 1]], axis=1)
    e1 = np.sort(tris[:, [1, 2]], axis=1)
    e2 = np.sort(tris[:, [2, 0]], axis=1)
    edges = np.vstack([e0, e1, e2])
    tri_ids = np.tile(np.arange(n_t, dtype=np.int64), 3)
    # Encode undirected edge as single int64 key
    max_v = int(tris.max()) + 1
    keys = edges[:, 0].astype(np.int64) * max_v + edges[:, 1].astype(np.int64)
    order = np.argsort(keys)
    sk = keys[order]
    st = tri_ids[order]
    same = sk[:-1] == sk[1:]
    t_a = st[:-1][same]
    t_b = st[1:][same]

    filled_total = 0
    for _ in range(int(hops)):
        # Count how many of each unselected triangle's 3 edge-neighbors are selected
        cnt = np.zeros(n_t, dtype=np.int32)
        np.add.at(cnt, t_a, selected[t_b].astype(np.int32))
        np.add.at(cnt, t_b, selected[t_a].astype(np.int32))
        add = (~selected) & (cnt >= 2)
        n_add = int(add.sum())
        if n_add == 0:
            break
        selected |= add
        filled_total += n_add
    return filled_total


def project_world_to_ortho_px(pts3d: np.ndarray, cam, scene, render_size: int) -> np.ndarray:
    """Project 3D world points (N,3) to top-down pixel coordinates (N,2) of an ortho camera."""
    frame = np.array(cam.data.view_frame(scene=scene), dtype=np.float64)[:, :2]
    lo, hi = frame.min(axis=0), frame.max(axis=0)
    cam_w, cam_h = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    cam_inv = np.array(cam.matrix_world.normalized().inverted(), dtype=np.float64)
    pts_cam = pts3d @ cam_inv[:3, :3].T + cam_inv[:3, 3]
    px = (pts_cam[:, 0] - lo[0]) / cam_w * render_size - 0.5
    py = (hi[1] - pts_cam[:, 1]) / cam_h * render_size - 0.5
    return np.column_stack((px, py))


def inpaint_uv_seam_slivers(tex_rgb: np.ndarray, mask2d: np.ndarray, passes: int = 1) -> int:
    """Fill tiny 1-2px enclosed UV seam cracks inside reprojected islands without bleeding outward."""
    if passes <= 0:
        return 0
    total_filled = 0
    cur_mask = mask2d.copy()
    for _ in range(int(passes)):
        pm = np.pad(cur_mask, 1, mode="constant", constant_values=False)
        n_up = pm[:-2, 1:-1]
        n_dn = pm[2:, 1:-1]
        n_lt = pm[1:-1, :-2]
        n_rt = pm[1:-1, 2:]
        nbr_cnt = n_up.astype(np.int32) + n_dn.astype(np.int32) + n_lt.astype(np.int32) + n_rt.astype(np.int32)
        slivers = (~cur_mask) & (nbr_cnt >= 3)
        cnt = int(slivers.sum())
        if cnt == 0:
            break
        prgb = np.pad(tex_rgb, ((1, 1), (1, 1), (0, 0)), mode="edge")
        acc = (
            prgb[:-2, 1:-1] * n_up[:, :, None]
            + prgb[2:, 1:-1] * n_dn[:, :, None]
            + prgb[1:-1, :-2] * n_lt[:, :, None]
            + prgb[1:-1, 2:] * n_rt[:, :, None]
        )
        tex_rgb[slivers] = acc[slivers] / nbr_cnt[slivers, None].astype(np.float32)
        cur_mask |= slivers
        total_filled += cnt
    return total_filled


def make_diff_heatmap(ref_rgb: np.ndarray, mod_rgb: np.ndarray, low: float = 0.06, high: float = 0.28):
    """Return RGB heatmap highlighting pixel discrepancies in bright red over a dim grayscale base."""
    err = np.mean(np.abs(mod_rgb - ref_rgb), axis=2)
    luma = 0.299 * mod_rgb[:, :, 0] + 0.587 * mod_rgb[:, :, 1] + 0.114 * mod_rgb[:, :, 2]
    base = np.stack([luma, luma, luma], axis=2) * 0.45
    t = np.clip((err - low) / max(high - low, 1e-6), 0.0, 1.0)
    heat = base.copy()
    heat[:, :, 0] = np.clip(base[:, :, 0] * (1.0 - t) + 1.0 * t, 0.0, 1.0)
    heat[:, :, 1] = np.clip(base[:, :, 1] * (1.0 - t) + 0.12 * t, 0.0, 1.0)
    heat[:, :, 2] = np.clip(base[:, :, 2] * (1.0 - t) + 0.08 * t, 0.0, 1.0)
    return heat, err


def build_four_zone_qa(final_front: np.ndarray, ref_rgb: np.ndarray, model_eyes: np.ndarray,
                       R_m2r: np.ndarray, t_m2r: np.ndarray, out_dir: Path,
                       zones_board_name: str = "face_zones_1to1.png"):
    """Build unscaled 1:1 4-zone inspection sheet (Ref | Render | Red Diff Heatmap) + objective auto_flags.

    Zones (all IPD-relative, color-agnostic, works for any character):
      1. left_eye_brow  (left eye + upper lid + left brow)
      2. right_eye_brow (right eye + upper lid + right brow)
      3. ears_hairline  (left & right ear-to-cheek / side-hair junctions side-by-side)
      4. nose_mouth     (nose tip + lips)
    """
    h, w = final_front.shape[:2]
    le = np.asarray(model_eyes[0], dtype=np.float64)
    re = np.asarray(model_eyes[1], dtype=np.float64)
    ipd = float(np.linalg.norm(re - le))
    mid = 0.5 * (le + re)

    def crop_pair(x0, y0, x1, y1):
        ix0 = max(0, min(w - 2, int(round(x0))))
        iy0 = max(0, min(h - 2, int(round(y0))))
        ix1 = max(ix0 + 2, min(w, int(round(x1))))
        iy1 = max(iy0 + 2, min(h, int(round(y1))))
        mod_c = final_front[iy0:iy1, ix0:ix1]
        gy, gx = np.mgrid[iy0:iy1, ix0:ix1]
        grid_xy = np.column_stack((gx.ravel(), gy.ravel())).astype(np.float64) @ R_m2r.T + t_m2r
        ref_c = bilinear_sample(ref_rgb, grid_xy[:, 0], grid_xy[:, 1]).reshape(iy1 - iy0, ix1 - ix0, 3)
        return ref_c, mod_c, [ix0, iy0, ix1, iy1]

    # Define 4 universal IPD-relative zones
    z_le_ref, z_le_mod, box_le = crop_pair(le[0] - 0.45 * ipd, le[1] - 0.50 * ipd, le[0] + 0.40 * ipd, le[1] + 0.30 * ipd)
    z_re_ref, z_re_mod, box_re = crop_pair(re[0] - 0.40 * ipd, re[1] - 0.50 * ipd, re[0] + 0.45 * ipd, re[1] + 0.30 * ipd)

    # Ears / cheek-hairline: stitch left ear/cheek + right ear/cheek with a 8px divider
    el_ref, el_mod, box_el = crop_pair(le[0] - 0.85 * ipd, le[1] - 0.15 * ipd, le[0] - 0.35 * ipd, le[1] + 0.60 * ipd)
    er_ref, er_mod, box_er = crop_pair(re[0] + 0.35 * ipd, re[1] - 0.15 * ipd, re[0] + 0.85 * ipd, re[1] + 0.60 * ipd)
    eh = min(el_ref.shape[0], er_ref.shape[0])
    div = np.full((eh, 8, 3), 0.25, dtype=np.float32)
    z_ear_ref = np.concatenate([el_ref[:eh], div, er_ref[:eh]], axis=1)
    z_ear_mod = np.concatenate([el_mod[:eh], div, er_mod[:eh]], axis=1)

    z_nm_ref, z_nm_mod, box_nm = crop_pair(mid[0] - 0.45 * ipd, mid[1] + 0.18 * ipd, mid[0] + 0.45 * ipd, mid[1] + 0.85 * ipd)

    zones = [
        ("left_eye_brow", z_le_ref, z_le_mod, {"box": box_le, "p95_warn": 0.18, "high_pct_warn": 8.0,
         "hint": "Check left brow/eyelid/lash blur or bangs occlusion; adjust left box y0 or front_hair_guard_mm."}),
        ("right_eye_brow", z_re_ref, z_re_mod, {"box": box_re, "p95_warn": 0.18, "high_pct_warn": 8.0,
         "hint": "Check right brow/eyelid/lash blur or UV seam; adjust right box y0 or front_hair_guard_mm."}),
        ("ears_hairline", z_ear_ref, z_ear_mod, {"box": [box_el, box_er], "p95_warn": 0.28, "high_pct_warn": 18.0,
         "hint": "Check ear-to-cheek & side-hair junction blur; add ear/cheek feature_boxes with wider max_normal_angle_deg."}),
        ("nose_mouth", z_nm_ref, z_nm_mod, {"box": box_nm, "p95_warn": 0.16, "high_pct_warn": 6.0,
         "hint": "Check mouth seam/nose sharpness; verify mouth feature_box coverage."}),
    ]

    gap = 10
    row_imgs = []
    zone_metrics = {}
    auto_flags = []

    for name, r_img, m_img, meta in zones:
        heat, err = make_diff_heatmap(r_img, m_img)
        mae = float(err.mean())
        p95 = float(np.percentile(err, 95))
        high_pct = float((err > 0.14).mean() * 100.0)
        flagged = (p95 > meta["p95_warn"]) or (high_pct > meta["high_pct_warn"])
        zone_metrics[name] = {
            "mae": round(mae, 4),
            "p95": round(p95, 4),
            "high_diff_pct": round(high_pct, 2),
            "flagged": bool(flagged),
            "box": meta["box"],
        }
        if flagged:
            auto_flags.append({
                "zone": name,
                "mae": round(mae, 4),
                "p95": round(p95, 4),
                "high_diff_pct": round(high_pct, 2),
                "hint": meta["hint"],
            })

        zh, zw = r_img.shape[:2]
        # Colored status bar on left edge: red if flagged, green if clean
        bar = np.zeros((zh, 10, 3), dtype=np.float32)
        bar[:, :] = [0.95, 0.18, 0.15] if flagged else [0.18, 0.78, 0.32]
        sep = np.full((zh, gap, 3), 0.16, dtype=np.float32)
        row = np.concatenate([bar, sep, r_img, sep, m_img, sep, heat], axis=1)
        row_imgs.append(row)

    max_w = max(r.shape[1] for r in row_imgs)
    padded_rows = []
    for r in row_imgs:
        if r.shape[1] < max_w:
            pad = np.full((r.shape[0], max_w - r.shape[1], 3), 0.12, dtype=np.float32)
            r = np.concatenate([r, pad], axis=1)
        padded_rows.append(r)

    hsep = np.full((gap, max_w, 3), 0.12, dtype=np.float32)
    stacked = []
    for i, r in enumerate(padded_rows):
        if i > 0:
            stacked.append(hsep)
        stacked.append(r)
    zones_board = np.concatenate(stacked, axis=0)
    zones_path = out_dir / zones_board_name
    save_rgba_topdown(zones_board, zones_path)
    return zones_path, zone_metrics, auto_flags


def consolidate_and_purge(obj, job: dict):
    info = {}
    if job.get("consolidate_keys") and obj.data.shape_keys:
        keys = obj.data.shape_keys.key_blocks
        if len(keys) > 3:
            n = len(obj.data.vertices)
            basis_co = np.empty(n * 3, dtype=np.float64)
            keys[0].data.foreach_get("co", basis_co)
            basis_co = basis_co.reshape(-1, 3)
            mixed = basis_co.copy()
            old_count = len(keys) - 1
            for kb in list(keys)[1:]:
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
            info["consolidated_keys"] = {"from": old_count, "to": ["Basis", "Face_Shape"]}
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
        info["purged_unused_images"] = removed
    return info


def main():
    if "--" not in sys.argv:
        raise SystemExit("Usage: blender -b -P pass2_face_reproject.py -- path/to/job.json")
    cfg_path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    base_dir = cfg_path.parent
    job = json.loads(cfg_path.read_text(encoding="utf-8-sig"))

    src_blend = resolve_path(base_dir, job["blend"])
    ref_path = resolve_path(base_dir, job["reference_image"])
    out_dir = resolve_path(base_dir, job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(src_blend), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    scene.render.engine = eevee_engine_name()
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0

    render_size = int(job.get("render_size", 4096))
    samples = int(job.get("samples", 24))
    scene.render.resolution_x = render_size
    scene.render.resolution_y = render_size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = samples

    obj = bpy.data.objects.get(job["head"])
    if not obj or obj.type != "MESH":
        raise ValueError(f"Head object not found: {job['head']}")
    cam = bpy.data.objects.get(job["camera"])
    if not cam or cam.type != "CAMERA" or cam.data.type != "ORTHO":
        raise ValueError(f"Orthographic front camera not found: {job['camera']}")
    scene.camera = cam

    # Resolve target texture (if explicitly named, fail loudly if missing — never silently fall back!)
    tex_name = job.get("target_image")
    if tex_name:
        texture = bpy.data.images.get(tex_name)
        if texture is None:
            avail = [i.name for i in bpy.data.images if i.size[0] >= 512]
            raise ValueError(f"target_image '{tex_name}' not found! Available images: {avail}")
    else:
        texture = None
        for slot in obj.material_slots:
            if slot.material and slot.material.use_nodes:
                for node in slot.material.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image and node.image.size[0] >= 1024:
                        texture = node.image
                        break
            if texture:
                break
    if texture is None:
        raise ValueError(f"Target texture not found: {tex_name}")
    # Blender background mode lazy-loads packed images: touch pixels once to force decode
    if not texture.has_data:
        try:
            _ = len(texture.pixels)
        except Exception:
            pass
    if not texture.has_data or texture.size[0] == 0:
        raise ValueError(f"Target texture not loaded: {tex_name}")
    tw, th = int(texture.size[0]), int(texture.size[1])
    min_tex_px = int(job.get("min_target_texture_px", 8192))
    if not job.get("allow_low_res_texture", False) and min(tw, th) < min_tex_px:
        raise ValueError(
            f"PASS2_GATE_FAILED (Pre-flight): target_image '{texture.name}' is only {tw}x{th} (< {min_tex_px}px). "
            f"Upscale base texture to 8K (8192x8192) before Pass 2 eye/brow reprojection to prevent blurry eyes, "
            f"or explicitly set allow_low_res_texture=true only for quick drafts."
        )

    # Load high-res reference image (Blender native, zero PIL!)
    ref_rgba = load_image_rgba_topdown(ref_path)
    ref_rgb = ref_rgba[:, :, :3]
    rh, rw = ref_rgb.shape[:2]

    # Evaluated mesh in world coordinates (preserves all active identity shape keys; handles tris & quads)
    world, tris, normals, uv = evaluated_world_mesh(obj)

    # Determine selected facial feature triangles (explicit override OR automatic BVH raycast)
    model_eyes = np.asarray(job["model_eyes"], dtype=np.float64)
    ref_eyes = np.asarray(job["reference_eyes"], dtype=np.float64)
    if job.get("face_mask_npy"):
        selected = np.load(resolve_path(base_dir, job["face_mask_npy"]), allow_pickle=False).astype(bool)
        if selected.shape != (len(tris),):
            raise ValueError(f"face_mask_npy shape mismatch: {selected.shape} vs {(len(tris),)}")
        mask_info = {"mode": "explicit_npy", "selected_triangles": int(selected.sum())}
    else:
        selected, mask_info = auto_raycast_feature_mask(
            world=world,
            tris=tris,
            normals=normals,
            cam=cam,
            render_size=render_size,
            model_eyes=model_eyes,
            feature_boxes=job.get("feature_boxes"),
            ray_step_px=int(job.get("ray_step_px", 1)),
            max_normal_angle_deg=float(job.get("max_normal_angle_deg", 78.0)),
            front_hair_guard_mm=float(job.get("front_hair_guard_mm", 12.0)),
        )
        mask_info["mode"] = "auto_front_raycast"

    # Close tiny enclosed steep-wall / micro-groove triangle gaps so +-38 deg views have zero vertical streaks
    hole_hops = int(job.get("fill_mask_holes_hops", 4))
    filled_hole_tris = fill_enclosed_triangle_holes(tris, selected, hops=hole_hops)
    mask_info["filled_hole_triangles"] = filled_hole_tris

    # Optional front-facing floating bangs reprojection (clears baked grey edges & stray brow bleed on bangs)
    if job.get("reproject_front_bangs", False) and "pupil_depth_m" in mask_info:
        bangs_sel, bangs_info = auto_raycast_front_bangs(
            world=world,
            tris=tris,
            normals=normals,
            cam=cam,
            render_size=render_size,
            model_eyes=model_eyes,
            pupil_depth=float(mask_info["pupil_depth_m"]),
            bangs_box=job.get("bangs_box"),
            ray_step_px=int(job.get("ray_step_px", 2)),
            bangs_min_front_mm=float(job.get("bangs_min_front_mm", 4.0)),
            bangs_max_normal_deg=float(job.get("bangs_max_normal_deg", 55.0)),
        )
        selected |= bangs_sel
        mask_info["front_bangs"] = bangs_info
    mask_info["selected_triangles_final"] = int(selected.sum())

    # Optional toon ink thickness & thin-hair-tip outline attenuation in the same pass
    if "toon_ink_thickness" in job:
        for mod in obj.modifiers:
            if mod.type == "SOLIDIFY":
                mod.thickness = float(job["toon_ink_thickness"])
    ink_fade_info = None
    if job.get("auto_thin_hair_ink_fade", False):
        ink_fade_info = apply_thin_hair_ink_fade(
            obj=obj,
            tris=tris,
            normals=normals,
            thin_weight=float(job.get("thin_hair_ink_weight", 0.15)),
            sharp_angle_deg=float(job.get("thin_hair_sharp_angle_deg", 85.0)),
        )

    # Look up unique texels (zero atlas bleed!)
    cache_dir = resolve_path(base_dir, job.get("cache_dir", str(out_dir / "_uv_cache")))
    mapping = lookup(cache_dir, uv, (tw, th), selected)
    ids, tri_ids, b, c = mapping["ids"], mapping["j"], mapping["b"], mapping["c"]

    # Map each unique texel's 3D world point -> front ortho render pixel -> registered reference pixel
    bary = np.column_stack((1.0 - b - c, b, c))
    pts3d = (world[tris[tri_ids]] * bary[:, :, None]).sum(axis=1)

    frame = np.array(cam.data.view_frame(scene=scene), dtype=np.float64)[:, :2]
    lo, hi = frame.min(axis=0), frame.max(axis=0)
    cam_w, cam_h = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    cam_inv = np.array(cam.matrix_world.normalized().inverted(), dtype=np.float64)
    pts_cam = pts3d @ cam_inv[:3, :3].T + cam_inv[:3, 3]
    mod_px = (pts_cam[:, 0] - lo[0]) / cam_w * render_size - 0.5
    mod_py = (hi[1] - pts_cam[:, 1]) / cam_h * render_size - 0.5

    # Map model render px -> reference image px via similarity transform
    R_m2r, t_m2r = similarity_matrix(model_eyes, ref_eyes)
    ref_xy = np.column_stack((mod_px, mod_py)) @ R_m2r.T + t_m2r
    rx, ry = ref_xy[:, 0], ref_xy[:, 1]
    valid = (rx >= 0.0) & (ry >= 0.0) & (rx <= rw - 1.0) & (ry <= rh - 1.0)
    if float(valid.mean()) < float(job.get("min_valid_projection", 0.95)):
        raise ValueError(f"Only {valid.mean():.1%} selected texels project inside reference")

    # Read full RGBA texture (preserve original alpha!)
    raw_px = np.empty(tw * th * 4, dtype=np.float32)
    texture.pixels.foreach_get(raw_px)
    tex_rgba = raw_px.reshape(th, tw, 4)[::-1].copy()

    # Pure-numpy narrow feathering on UV island mask
    mask_flat = np.zeros(tw * th, dtype=bool)
    mask_flat[ids[valid]] = True
    mask_2d = mask_flat.reshape(th, tw)
    feather = int(job.get("feather_texels", 4))
    alpha_2d = pure_numpy_feather(mask_2d, feather)
    blend = alpha_2d.reshape(-1)[ids[valid]] * float(job.get("reproject_strength", 1.0))

    sampled_rgb = bilinear_sample(ref_rgb, rx[valid], ry[valid])
    flat_rgb = tex_rgba[:, :, :3].reshape(-1, 3)

    # Automatic skin-tone gain alignment (prevents pale/white halo patches around eye/mouth reprojection boxes)
    skin_match_info = {"applied": False}
    if job.get("auto_skin_color_match", True):
        # Identify bright low-chroma skin pixels in both existing model texels and sampled reference texels
        src_v = flat_rgb[ids[valid]]
        lum_ref = 0.299 * sampled_rgb[:, 0] + 0.587 * sampled_rgb[:, 1] + 0.114 * sampled_rgb[:, 2]
        lum_src = 0.299 * src_v[:, 0] + 0.587 * src_v[:, 1] + 0.114 * src_v[:, 2]
        # Skin pixels: warm (R > G > B - 0.02), bright (0.62..0.96), moderate saturation (not white sclera, not green iris)
        sat_ref = sampled_rgb.max(axis=1) - sampled_rgb.min(axis=1)
        sat_src = src_v.max(axis=1) - src_v.min(axis=1)
        skin_mask = (
            (lum_ref > 0.62) & (lum_ref < 0.96) & (sat_ref > 0.04) & (sat_ref < 0.30) &
            (sampled_rgb[:, 0] > sampled_rgb[:, 1] + 0.015) & (sampled_rgb[:, 1] > sampled_rgb[:, 2] - 0.02) &
            (lum_src > 0.55) & (lum_src < 0.96) & (sat_src > 0.03) & (sat_src < 0.32) &
            (src_v[:, 0] > src_v[:, 1] + 0.01)
        )
        if int(skin_mask.sum()) >= 200:
            mod_med = np.median(src_v[skin_mask], axis=0)
            ref_med = np.median(sampled_rgb[skin_mask], axis=0)
            gain = np.clip(mod_med / np.maximum(ref_med, 1e-4), 0.82, 1.18)
            # Apply gain smoothly weighted toward bright skin so dark lashes/pupils stay crisp
            w_skin = np.clip((lum_ref - 0.38) / 0.40, 0.0, 1.0)[:, None]
            sampled_rgb = np.clip(sampled_rgb * (1.0 - w_skin + w_skin * gain[None, :]), 0.0, 1.0)
            # Also match ref_rgb copy used for QA boards so QA reflects true target skin tone
            lum_full = 0.299 * ref_rgb[:, :, 0] + 0.587 * ref_rgb[:, :, 1] + 0.114 * ref_rgb[:, :, 2]
            w_full = np.clip((lum_full - 0.38) / 0.40, 0.0, 1.0)[:, :, None]
            ref_rgb = np.clip(ref_rgb * (1.0 - w_full + w_full * gain[None, None, :]), 0.0, 1.0)
            skin_match_info = {
                "applied": True,
                "skin_texels": int(skin_mask.sum()),
                "model_skin_median": [round(float(x), 4) for x in mod_med],
                "ref_skin_median": [round(float(x), 4) for x in ref_med],
                "gain": [round(float(x), 4) for x in gain],
            }

    flat_rgb[ids[valid]] = flat_rgb[ids[valid]] * (1.0 - blend[:, None]) + sampled_rgb * blend[:, None]

    # Optional enclosed 1px UV-seam sliver inpaint inside reprojected islands (zero outward bleed)
    seam_passes = int(job.get("uv_seam_inpaint_px", 2))
    inpainted_slivers = inpaint_uv_seam_slivers(tex_rgba[:, :, :3], mask_2d, passes=seam_passes)

    # Write back while strictly preserving alpha channel
    texture.pixels.foreach_set(tex_rgba[::-1].reshape(-1))
    texture.update()

    # Consolidate legacy shape keys & purge unused backup images if requested
    cleanup_info = consolidate_and_purge(obj, job)
    bpy.context.view_layer.update()

    # Compute 3D world positions of the two pupils from front ortho raycast (for auto oblique 1:1 cropping)
    bvh_front = BVHTree.FromPolygons(world.tolist(), tris.tolist())
    cam_mat_f = np.array(cam.matrix_world.normalized(), dtype=np.float64)
    cpos_f, cr_f, cu_f, cf_f = cam_mat_f[:3, 3], cam_mat_f[:3, 0], cam_mat_f[:3, 1], -cam_mat_f[:3, 2]
    pupil_pts3d = []
    for ex, ey in model_eyes:
        u = lo[0] + (float(ex) + 0.5) / render_size * cam_w
        v = hi[1] - (float(ey) + 0.5) / render_size * cam_h
        loc, _n, idx, _d = bvh_front.ray_cast(Vector(cpos_f + cr_f * u + cu_f * v), Vector(cf_f))
        if loc is not None:
            pupil_pts3d.append([float(loc.x), float(loc.y), float(loc.z)])
    pupil_pts3d = np.asarray(pupil_pts3d, dtype=np.float64) if len(pupil_pts3d) == 2 else None

    # Render front + oblique (+ optional 90-deg profiles) in the SAME Blender run
    pivot = Vector([float(cam.location.x), float(world[:, 1].mean()), float(cam.location.z)])
    dist = float((cam.location - pivot).length)
    orig_loc = cam.location.copy()
    orig_rot = cam.rotation_euler.copy()
    rendered = {}
    oblique_pupil_px = {}
    view_angles = [("front", 0.0), ("left38", -38.0), ("right38", 38.0)]
    if job.get("render_profiles", True):
        view_angles.extend([("left90", 90.0), ("right90", -90.0)])

    for label, yaw in view_angles:
        if yaw == 0.0:
            cam.location = orig_loc
            cam.rotation_euler = orig_rot
        else:
            ang = math.radians(yaw)
            direction = Vector((math.sin(ang), -math.cos(ang), 0.0))
            cam.location = pivot + direction * dist
            cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        if label in ("left38", "right38") and pupil_pts3d is not None:
            oblique_pupil_px[label] = project_world_to_ortho_px(pupil_pts3d, cam, scene, render_size)
        out_png = out_dir / f"final_{label}.png"
        scene.render.filepath = str(out_png)
        bpy.ops.render.render(write_still=True)
        rendered[label] = out_png

    # Restore original front camera before saving .blend
    cam.location = orig_loc
    cam.rotation_euler = orig_rot

    # Build unscaled 1:1 eye/brow/lip side-by-side comparison board (exact same IPD scale!)
    final_front = load_image_rgba_topdown(rendered["front"])[:, :, :3]
    ipd_mod = float(np.linalg.norm(model_eyes[1] - model_eyes[0]))
    mid_mod = 0.5 * (model_eyes[0] + model_eyes[1])
    crop_w = int(round(ipd_mod * 2.1))
    crop_h = int(round(ipd_mod * 1.45))
    fx0 = max(0, int(round(mid_mod[0] - crop_w * 0.5)))
    fy0 = max(0, int(round(mid_mod[1] - crop_h * 0.38)))
    fx1 = min(render_size, fx0 + crop_w)
    fy1 = min(render_size, fy0 + crop_h)
    ch, cw = fy1 - fy0, fx1 - fx0
    final_crop = final_front[fy0:fy1, fx0:fx1]

    # Sample reference at exact registered model crop grid (true 1:1 same-IPD comparison, no distorted stretch)
    gy, gx = np.mgrid[fy0:fy1, fx0:fx1]
    grid_xy = np.column_stack((gx.ravel(), gy.ravel())).astype(np.float64) @ R_m2r.T + t_m2r
    ref_crop = bilinear_sample(ref_rgb, grid_xy[:, 0], grid_xy[:, 1]).reshape(ch, cw, 3)

    gap = 12
    board = np.full((ch, cw * 2 + gap, 3), 0.15, dtype=np.float32)
    board[:, :cw] = ref_crop
    board[:, cw + gap:] = final_crop
    board_path = out_dir / job.get("eye_board", "eye_1to1_compare.png")
    save_rgba_topdown(board, board_path)

    # Build automatic 4-zone 1:1 inspection sheet (Ref | Render | Red Diff Heatmap) + objective auto_flags
    zones_path, zone_metrics, auto_flags = build_four_zone_qa(
        final_front=final_front,
        ref_rgb=ref_rgb,
        model_eyes=model_eyes,
        R_m2r=R_m2r,
        t_m2r=t_m2r,
        out_dir=out_dir,
        zones_board_name=job.get("zones_board", "face_zones_1to1.png"),
    )

    # Build automatic unscaled 1:1 +-38 deg oblique eye/brow inspection board (universal, zero hardcoded coords)
    oblique_board_path = None
    if "left38" in oblique_pupil_px and "right38" in oblique_pupil_px:
        oc_w = int(round(ipd_mod * 1.65))
        oc_h = int(round(ipd_mod * 1.15))
        ob_crops = []
        for lbl in ("left38", "right38"):
            img_ob = load_image_rgba_topdown(rendered[lbl])[:, :, :3]
            mid_ob = oblique_pupil_px[lbl].mean(axis=0)
            ox0 = max(0, min(render_size - oc_w, int(round(mid_ob[0] - oc_w * 0.5))))
            oy0 = max(0, min(render_size - oc_h, int(round(mid_ob[1] - oc_h * 0.45))))
            ox1 = min(render_size, ox0 + oc_w)
            oy1 = min(render_size, oy0 + oc_h)
            ob_crops.append(img_ob[oy0:oy1, ox0:ox1])
        oh = min(ob_crops[0].shape[0], ob_crops[1].shape[0])
        ogap = np.full((oh, 14, 3), 0.14, dtype=np.float32)
        ob_board = np.concatenate([ob_crops[0][:oh], ogap, ob_crops[1][:oh]], axis=1)
        oblique_board_path = out_dir / job.get("oblique_board", "oblique_1to1_qa.png")
        save_rgba_topdown(ob_board, oblique_board_path)

    # Save packed final blend with lossless Zstd compression
    out_blend = resolve_path(base_dir, job["out_blend"])
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), check_existing=False, compress=True)

    strict_zones = list(job.get("strict_zones", ["left_eye_brow", "right_eye_brow", "nose_mouth"]))
    failed_critical = [
        z for z in strict_zones
        if z in zone_metrics and bool(zone_metrics[z].get("flagged", False))
    ]
    gate_status = "PASS" if not failed_critical else "FAIL"

    report = {
        "source_blend": str(src_blend),
        "output_blend": str(out_blend),
        "engine": scene.render.engine,
        "gate_status": gate_status,
        "strict_zones": strict_zones,
        "failed_critical_zones": failed_critical,
        "target_image": texture.name,
        "texture_size": [tw, th],
        "reference_size": [rw, rh],
        "skin_color_match": skin_match_info,
        "mask": mask_info,
        "unique_uv_texels": int(len(ids)),
        "written_texels": int(valid.sum()),
        "inpainted_uv_seam_slivers": inpainted_slivers,
        "valid_projection_ratio": round(float(valid.mean()), 5),
        "feather_texels": feather,
        "thin_hair_ink_fade": ink_fade_info,
        "cleanup": cleanup_info,
        "renders": {k: str(v) for k, v in rendered.items()},
        "eye_1to1_board": str(board_path),
        "eye_1to1_crop_size": [cw, ch],
        "face_zones_1to1_board": str(zones_path),
        "oblique_1to1_board": str(oblique_board_path) if oblique_board_path else None,
        "zone_metrics": zone_metrics,
        "auto_flags": auto_flags,
    }
    report_path = out_dir / "pass2-report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if failed_critical:
        print(f"PASS2_GATE_FAILED: critical zones flagged={failed_critical} | report={report_path}")
        if job.get("strict_gate", True):
            sys.exit(2)
    else:
        print("PASS2_REPROJECT_OK:", report_path)


if __name__ == "__main__":
    main()
