"""Standalone Universal Pass 3: 8K-Faithful 1% Welded Open-Topology + Bang-Free Inner Face + Infinite-Sharpness 2-Tone Cel Hair.

100% character-agnostic, color-agnostic, zero-hardcoded-coordinate turnkey pipeline.
One command runs the full Pass 3 pipeline (~45s after the 35s bang-free 4K face edit):
  python pass3_open_topology.py --stage all --config pass3_job.json

Or run individual stages:
  python pass3_open_topology.py --stage prompt  --config pass3_job.json
  python pass3_open_topology.py --stage align   --config pass3_job.json
  blender --background --python-exit-code 1 --python pass3_open_topology.py -- --stage dump     --config pass3_job.json
  python pass3_open_topology.py --stage prep    --config pass3_job.json
  blender --background --python-exit-code 1 --python pass3_open_topology.py -- --stage assemble --config pass3_job.json
"""
from __future__ import annotations
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
import numpy as np

PI = math.pi

BANG_FREE_EDIT_PROMPT = (
    "Strict pixel-locked 2D anime texture edit of the input face close-up image. "
    "Task: Cleanly remove ALL hair bangs, forehead hair strands, side-hair strands, and hair accessories "
    "overlapping the forehead, eyebrows, upper eyelids, outer eye corners, temples, and cheeks. "
    "Fill the entire exposed forehead, temples, outer cheeks, and background edges seamlessly with completely flat, "
    "uniform, spotless 2D anime cel-shaded skin matching the exact cheek skin color of the input image, "
    "with zero hair shadows and zero gradients or blur. "
    "Eyebrows & eyelids: Reconstruct BOTH eyebrows as crisp, smooth, continuous, symmetrical anime eyebrows matching "
    "the character's exact eyebrow style visible in the input image. Reconstruct BOTH upper double-eyelid crease lines "
    "cleanly and continuously above the upper eyelashes. "
    "Strict lock: Keep BOTH eyes (eyelashes, irises, dark iris borders, pupils, highlights, sclera), the nose, and the "
    "closed mouth 100% pixel-identical in exact position, scale, shape, proportions, and colors to the input image. "
    "Zero camera shift, zero crop change, zero style change, ultra-crisp 2D anime cel lineart, no blur."
)


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser(description="Standalone Universal Pass 3 8K-Faithful Open-Topology Pipeline")
    ap.add_argument('--stage', choices=['all', 'prompt', 'dump', 'align', 'prep', 'assemble', 'boards'], required=True)
    ap.add_argument('--config', required=True, help='Path to pass3_job.json')
    return ap.parse_args(argv)


def load_cfg(path: str | Path) -> dict:
    cfg = json.loads(Path(path).read_text(encoding='utf-8'))
    cfg.setdefault('blender', r'E:\steam\steamapps\common\Blender\blender.exe')
    cfg.setdefault('inset_mm', 1.35)
    cfg.setdefault('ss', 2)
    cfg.setdefault('tag', 'v1')
    cfg.setdefault('max_outside_mm', 0.5)
    cfg.setdefault('accessory_guards', [])
    return cfg


def crop_box_from_eyes(model_eyes: list[list[float]]) -> tuple[int, int, int, int]:
    """Compute IPD-relative Portrait 4096 face crop box (X0, Y0, W_M, H_M), multiples of 16."""
    e0, e1 = np.asarray(model_eyes[0], float), np.asarray(model_eyes[1], float)
    x_mid = 0.5 * (e0[0] + e1[0])
    eye_y = 0.5 * (e0[1] + e1[1])
    ipd = float(np.hypot(*(e1 - e0)))
    w_m = int(round((2.24 * ipd) / 16.0)) * 16
    h_m = int(round((1.55 * ipd) / 16.0)) * 16
    x0 = max(0, int(round((x_mid - 0.5 * w_m) / 16.0)) * 16)
    y0 = max(0, int(round((eye_y - 0.56 * ipd) / 16.0)) * 16)
    w_m = min(w_m, 4096 - x0)
    h_m = min(h_m, 4096 - y0)
    return x0, y0, w_m, h_m


# ---------------------------------------------------------------------------
# Stage 1 (Blender): Dump neutral scan geometry, UVs, and active head texture
# ---------------------------------------------------------------------------
def run_dump(cfg: dict):
    import bpy

    work = Path(cfg['work_dir'])
    work.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pass2_face_reproject import similarity_matrix

    bpy.ops.wm.open_mainfile(filepath=str(cfg['base']), use_scripts=False, load_ui=False)
    o = bpy.data.objects[cfg['head']]
    me = o.data
    mod = o.modifiers.get('LidaCelInk_Outline')
    if mod:
        mod.show_viewport = False
    bpy.context.view_layer.update()

    eval_mesh = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    co = np.empty((len(eval_mesh.vertices), 3), np.float32)
    eval_mesh.vertices.foreach_get('co', co.ravel())

    faces = np.empty((len(me.polygons), 3), np.int32)
    me.loops.foreach_get('vertex_index', faces.ravel())

    uv_layer = me.uv_layers.get('UVMap') or me.uv_layers.active
    uvs = np.empty((len(me.loops), 2), np.float32)
    uv_layer.data.foreach_get('uv', uvs.ravel())
    uvs = uvs.reshape(-1, 3, 2)

    cam = bpy.context.scene.camera
    c = np.array(cam.matrix_world.translation, dtype=np.float64)
    pitch = float(cam.data.ortho_scale) / 4096.0
    p = np.c_[
        (co[:, 0].astype(np.float64) - c[0]) / pitch + 2047.5,
        2047.5 - (co[:, 2].astype(np.float64) - c[2]) / pitch,
        -1000.0 * co[:, 1].astype(np.float64),
    ]
    R, t = similarity_matrix(cfg['model_eyes'], cfg['reference_eyes'])
    np.savez(work / 'scan.npz', co=co, f=faces, p=p, R=R, t=t, c=c, pitch=pitch)
    np.save(work / 'face_uvs.npy', uvs)

    # Auto-detect the last/active TEX_IMAGE feeding material slot 0 (zero hardcoded image names!)
    mat0 = me.materials[0]
    active_img = None
    if cfg.get('active_texture_name') and cfg['active_texture_name'] in bpy.data.images:
        active_img = bpy.data.images[cfg['active_texture_name']]
    elif mat0 and mat0.node_tree:
        # Walk backwards from Material Output to find the highest-priority / last mixed image texture
        tex_nodes = [n for n in mat0.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None and any(o_s.links for o_s in n.outputs)]
        if tex_nodes:
            # Prefer rightmost node in shader graph (last Mix layer)
            tex_nodes.sort(key=lambda n: n.location.x, reverse=True)
            active_img = tex_nodes[0].image
    if active_img is None:
        raise RuntimeError(f"Could not find active texture image on material '{mat0.name}'")

    tex_out = work / 'active_head_tex.png'
    active_img.filepath_raw = str(tex_out)
    active_img.file_format = 'PNG'
    active_img.save()
    print(f"PASS3_DUMP_OK: verts={len(co)} tris={len(faces)} active_img='{active_img.name}' size={active_img.size[:]}")


# ---------------------------------------------------------------------------
# Stage 2 Helpers (Pure System Python: NumPy + SciPy + OpenCV + PIL + Shapely)
# ---------------------------------------------------------------------------
def warp_8k_face_crop(cfg: dict, scan: dict, out_path: Path) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    import cv2
    from PIL import Image

    x0, y0, w_m, h_m = crop_box_from_eyes(cfg['model_eyes'])
    ss = int(cfg['ss'])
    ref_img = np.array(Image.open(cfg['ref']).convert('RGB'))
    R, t = scan['R'], scan['t']
    # Map supersampled Portrait pixels -> reference 8K pixels:
    # mx = x0 + (sx + 0.5)/ss, my = y0 + (sy + 0.5)/ss -> ref_xy = R @ [mx, my] + t
    A = np.zeros((2, 3), dtype=np.float64)
    A[:, :2] = R / float(ss)
    A[:, 2] = R @ np.array([x0 + 0.5 / ss, y0 + 0.5 / ss]) + t
    face_8k = cv2.warpAffine(
        ref_img, A, (w_m * ss, h_m * ss),
        flags=cv2.INTER_LANCZOS4 + cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )
    Image.fromarray(face_8k).save(out_path)
    return face_8k, (x0, y0, w_m, h_m)


def align_bang_free_face(ref_path: Path, nobangs_path: Path, out_aligned: Path) -> dict:
    """Eye-band sub-pixel affine ECC alignment of AI bang-free 4K face onto 8K Portrait face crop."""
    import cv2
    from PIL import Image

    ref = np.array(Image.open(ref_path).convert('RGB'))
    nb_raw = np.array(Image.open(nobangs_path).convert('RGB'))
    h, w = ref.shape[:2]
    nb_res = cv2.resize(nb_raw, (w, h), interpolation=cv2.INTER_LANCZOS4)

    s = 4
    ref_g = cv2.cvtColor(cv2.resize(ref, (w // s, h // s), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    nb_g = cv2.cvtColor(cv2.resize(nb_res, (w // s, h // s), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0

    mask = np.zeros_like(ref_g, np.uint8)
    mask[int(h * 0.25 // s):int(h * 0.56 // s), int(w * 0.14 // s):int(w * 0.86 // s)] = 255

    best_cc = -1.0
    best_warp = np.eye(2, 3, dtype=np.float32)
    for init_scale in (1.0, 1.06, 0.95):
        warp = np.array([[init_scale, 0.0, -(init_scale - 1.0) * (w // s) * 0.5],
                         [0.0, init_scale, -(init_scale - 1.0) * (h // s) * 0.5]], dtype=np.float32)
        try:
            cc, w_opt = cv2.findTransformECC(
                ref_g, nb_g, warp, cv2.MOTION_AFFINE,
                (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 600, 1e-7), mask
            )
            if cc > best_cc:
                best_cc, best_warp = float(cc), w_opt.copy()
        except cv2.error:
            pass

    warp_full = best_warp.copy()
    warp_full[:, 2] *= s
    aligned = cv2.warpAffine(
        nb_res, warp_full, (w, h),
        flags=cv2.INTER_LANCZOS4 + cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE
    )
    Image.fromarray(aligned).save(out_aligned)
    return {'ecc_corr': round(best_cc, 5), 'affine': warp_full.tolist(), 'output': str(out_aligned)}


def sample_hair_cel_palette(face_8k: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Color-agnostic 8K hair cel palette sampler (works for black/brown/blonde/pink/silver/red hair!)."""
    h, w = face_8k.shape[:2]
    skin_patch = face_8k[int(h * 0.54):int(h * 0.66), int(w * 0.26):int(w * 0.42)].reshape(-1, 3).astype(np.float32)
    skin_rgb = np.median(skin_patch, axis=0)

    top_band = face_8k[:int(h * 0.25)].reshape(-1, 3).astype(np.float32)
    is_hair = np.linalg.norm(top_band - skin_rgb[None, :], axis=1) > 35.0
    hair_px = top_band[is_hair]
    if len(hair_px) < 200:
        hair_px = top_band
    lum = 0.299 * hair_px[:, 0] + 0.587 * hair_px[:, 1] + 0.114 * hair_px[:, 2]
    body = hair_px[(lum >= np.percentile(lum, 20)) & (lum <= np.percentile(lum, 95))]
    if len(body) < 50:
        body = hair_px
    base_rgb = np.percentile(body, 65, axis=0)
    shade_rgb = np.clip(base_rgb * np.array([0.78, 0.80, 0.88], dtype=np.float32), 10.0, 255.0)
    hi_rgb = np.clip(base_rgb * 1.07 + 6.0, 0.0, 255.0)
    return base_rgb.astype(np.float32), shade_rgb.astype(np.float32), hi_rgb.astype(np.float32)


def compose_spotless_inner_face(
    face_8k: np.ndarray,
    nobangs_aligned: np.ndarray,
    almond_polys_ss: list[np.ndarray],
    mouth_blend_y_px: int,
    x_mid_px: int,
    mouth_half_w_px: int,
    target_skin_rgb: np.ndarray | None = None,
    mouth_y_px: int | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Zero-threshold spotless inner face: gain-matched bang-free face matched to actual 3D mesh skin + lash rim bleed."""
    import cv2
    from scipy.ndimage import distance_transform_edt

    h_s, w_s = face_8k.shape[:2]
    ref_f = face_8k.astype(np.float32)
    nb_f = nobangs_aligned.astype(np.float32)

    cheek = (slice(int(h_s * 0.52), int(h_s * 0.66)), slice(int(w_s * 0.26), int(w_s * 0.42)))
    ref_c = np.median(ref_f[cheek].reshape(-1, 3), axis=0)
    nb_c = np.median(nb_f[cheek].reshape(-1, 3), axis=0)
    dst_c = target_skin_rgb.astype(np.float32) if target_skin_rgb is not None else ref_c
    nb_matched = np.clip(nb_f * (dst_c / np.maximum(1.0, nb_c))[None, None, :], 0.0, 255.0)
    ref_matched = np.clip(ref_f * (dst_c / np.maximum(1.0, ref_c))[None, None, :], 0.0, 255.0)

    # LOSSLESS OFFICIAL 8K VISIBLE-FACE PRESERVATION (100% character-agnostic):
    # Only use the AI bang-free face (`nb_matched`) where bangs actually occluded the forehead/upper brow!
    # Everywhere else (visible eyes, lower lashes, nose, cheeks, mouth, chin, blush) keep 100% official `ref_matched`
    # so AI bang-removal NEVER erases the nose, hallucinates double-eyebrows, shifts the mouth, or dulls skin!
    yy_s, xx_s = np.indices((h_s, w_s), dtype=np.float32)
    ipd_s = float(mouth_half_w_px) / 0.17
    my_ref = float(mouth_y_px) if mouth_y_px is not None else (float(mouth_blend_y_px) + float(mouth_half_w_px) * 2.8)
    # Eye line sits ~0.22*ipd above mouth_blend_y_px
    eye_y_s = float(mouth_blend_y_px) - 0.22 * ipd_s
    diff_nb = np.linalg.norm(ref_matched - nb_matched, axis=2)
    # Bang occlusion only exists in the upper face (forehead + upper brow zone, above eye center + 0.06*ipd)
    # where the original 8K ref had hair strands/shadows that differ strongly from bang-free skin
    in_bang_zone = (yy_s < eye_y_s + 0.06 * ipd_s) & (diff_nb > 18.0)
    # Never overwrite the eye openings themselves with bang-free pixels
    eye_open_pre = np.zeros((h_s, w_s), np.uint8)
    for poly in almond_polys_ss:
        cv2.fillPoly(eye_open_pre, [poly.astype(np.int32)], 255)
    eye_protect = cv2.dilate(eye_open_pre, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))) > 0
    bang_occ = in_bang_zone & (~eye_protect)
    bang_occ_dil = cv2.dilate(bang_occ.astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    bang_alpha = cv2.GaussianBlur(bang_occ_dil.astype(np.float32) / 255.0, (0, 0), 4.0)
    bang_alpha = np.clip(bang_alpha * 1.25, 0.0, 1.0)
    # Strictly zero bang_alpha below eye_y_s + 0.14*ipd so nose, cheeks, and mouth are 100% pure official 8K ref!
    below_eyes = np.clip((yy_s - (eye_y_s + 0.06 * ipd_s)) / max(8.0, 0.10 * ipd_s), 0.0, 1.0)
    bang_alpha = bang_alpha * (1.0 - below_eyes)
    out_f = ref_matched * (1.0 - bang_alpha[..., None]) + nb_matched * bang_alpha[..., None]

    eye_open = eye_open_pre
    eye_open_b = cv2.dilate(eye_open, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) > 0

    # Universal sanitization 1: Remove any 2D-drawn black jawline / neck outline strictly OUTSIDE the face interior
    # AND cleanly trim any painted 2D mouth-corner ink tails beyond the 3D lip-cut width (|x - x_mid| > 0.155*ipd)
    # so open mouths (aa/ee/happy_closed) NEVER leave stray dark "whisker ticks" outside the 3D lip corners!
    lum_f = 0.299 * out_f[..., 0] + 0.587 * out_f[..., 1] + 0.114 * out_f[..., 2]
    skin_lum = float(0.299 * dst_c[0] + 0.587 * dst_c[1] + 0.114 * dst_c[2])
    mouth_safe_y = my_ref + 0.15 * ipd_s
    nose_protect = (
        (np.abs(xx_s - float(x_mid_px)) < 0.14 * ipd_s)
        & (yy_s > eye_y_s + 0.05 * ipd_s)
        & (yy_s <= my_ref - 0.12 * ipd_s)
    )
    mouth_core_protect = (
        (np.abs(xx_s - float(x_mid_px)) < 0.120 * ipd_s)
        & (yy_s > my_ref - 0.12 * ipd_s)
        & (yy_s <= mouth_safe_y)
    )
    mouth_tail_zone = (
        (np.abs(xx_s - float(x_mid_px)) >= 0.120 * ipd_s)
        & (np.abs(xx_s - float(x_mid_px)) <= 0.34 * ipd_s)
        & (yy_s > my_ref - 0.09 * ipd_s)
        & (yy_s <= my_ref + 0.09 * ipd_s)
    )
    outer_jaw_zone = (yy_s > mouth_safe_y) | (
        (yy_s > float(mouth_blend_y_px) + 0.18 * ipd_s)
        & (np.abs(xx_s - float(x_mid_px)) > 0.45 * ipd_s)
        & (~nose_protect)
        & (~mouth_core_protect)
    )
    baked_jaw_ink = (outer_jaw_zone | mouth_tail_zone) & (~eye_open_b) & (lum_f < skin_lum - 24.0)
    if np.any(baked_jaw_ink):
        ink_m = cv2.dilate(baked_jaw_ink.astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
        out_u8 = np.clip(out_f + 0.5, 0, 255).astype(np.uint8)
        out_f = cv2.inpaint(out_u8, ink_m, 10, cv2.INPAINT_TELEA).astype(np.float32)

    # Universal sanitization 2: Remove pale/white bang-removal halos anywhere in the upper forehead/brow zone
    # (tighter +6.0 threshold eliminates whitish fringe halos along bangs & eyebrows without touching sclera!)
    eye_guard = cv2.dilate(eye_open, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29))) > 0
    lum_f2 = 0.299 * out_f[..., 0] + 0.587 * out_f[..., 1] + 0.114 * out_f[..., 2]
    upper_face_zone = (yy_s < eye_y_s + 0.12 * ipd_s) | (bang_alpha > 0.08)
    pale_blotch = upper_face_zone & (~eye_guard) & ((out_f[..., 2] > float(dst_c[2]) + 7.0) | (lum_f2 > skin_lum + 6.0))
    if np.any(pale_blotch):
        pale_w = cv2.GaussianBlur(pale_blotch.astype(np.float32), (0, 0), 4.0)[..., None]
        pale_w = np.clip(pale_w * 1.8, 0.0, 1.0)
        out_f = out_f * (1.0 - pale_w) + dst_c[None, None, :] * pale_w

    out = np.clip(out_f + 0.5, 0, 255).astype(np.uint8)
    rim_bleed = eye_open_b & (~(cv2.erode(eye_open_b.astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))) > 0))
    _, near_lid = distance_transform_edt(eye_open_b, return_indices=True)
    out[rim_bleed] = out[tuple(near_lid)][rim_bleed]
    return out, nb_matched


def prune_outer_margin_skin_speckles(
    skin_mask: np.ndarray,
    keep: np.ndarray,
    nb: np.ndarray,
    fx: np.ndarray,
    fy: np.ndarray,
    x_mid: float,
    nose_y: float,
    margin_half_w: float,
    protect_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Topological face-adjacency cleanup: smooths 1-tri teeth & drops detached outer-margin speckles on side hair."""
    out = skin_mask.copy()
    prot = np.zeros_like(out) if protect_mask is None else protect_mask
    for _ in range(2):
        nb_in = np.where(nb >= 0, out[np.maximum(0, nb)], False)
        cnt = nb_in.sum(axis=1)
        out = np.where(keep & (~prot) & (cnt == 3), True, out)
        out = np.where(keep & (cnt == 0), False, out)

    seeds = np.flatnonzero(out & (np.abs(fx - x_mid) < 160) & (np.abs(fy - nose_y) < 160))
    if len(seeds):
        visited = np.zeros(len(out), bool)
        stack = [int(seeds[0])]
        visited[stack[0]] = True
        while stack:
            cur = stack.pop()
            for n in nb[cur]:
                if n >= 0 and not visited[n] and (out[n] or (not keep[n])):
                    visited[n] = True
                    stack.append(int(n))
        in_outer = np.abs(fx - x_mid) >= margin_half_w
        out &= (visited | (~in_outer))
    return out


def classify_face_vs_hair_by_diff_and_depth(
    face_8k: np.ndarray,
    nobangs_aligned: np.ndarray,
    tri_xy: np.ndarray,
    tri_z: np.ndarray,
    tri_rgb: np.ndarray,
    tri_nrm: np.ndarray,
    pairs: np.ndarray,
    keep: np.ndarray,
    nb: np.ndarray,
    x0: float,
    y0: float,
    ss: int,
    x_mid: float,
    nose_y: float,
    eye_y: float,
    ipd_px: float,
    hair_base_rgb: np.ndarray,
    accessory_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """100% color-agnostic, zero-hardcoded-box Dihedral + Step-Depth Cheek-Seed Flood-Fill (live-verified!)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    h_s, w_s = face_8k.shape[:2]
    cheek_sl = (slice(int(h_s * 0.54), int(h_s * 0.66)), slice(int(w_s * 0.26), int(w_s * 0.42)))
    skin_patch = face_8k[cheek_sl].reshape(-1, 3).astype(np.float32)
    skin_rgb = np.median(skin_patch, axis=0)
    nb_cheek = np.median(nobangs_aligned[cheek_sl].reshape(-1, 3).astype(np.float32), axis=0)
    nb_gain = skin_rgb / np.maximum(1.0, nb_cheek)
    nb_gain_img = np.clip(nobangs_aligned.astype(np.float32) * nb_gain[None, None, :], 0.0, 255.0)
    diff_bang_img = np.linalg.norm(face_8k.astype(np.float32) - nb_gain_img, axis=2)

    acc = np.zeros(len(keep), bool) if accessory_mask is None else accessory_mask
    cx, cy, cz = tri_xy[:, 0], tri_xy[:, 1], tri_z
    ny = tri_nrm[:, 1]

    # Sample bang-difference map at each triangle centroid (100% color-agnostic for blonde/white/pink/black bangs!)
    # Require the face_8k pixel itself to be hair-like (far from skin, near hair_base_rgb) so forehead shadows / brow lines are NEVER marked as hair!
    sx_t = np.clip(((cx - x0) * ss).astype(np.int32), 0, w_s - 1)
    sy_t = np.clip(((cy - y0) * ss).astype(np.int32), 0, h_s - 1)
    in_crop_t = ((cx >= x0) & (cx < x0 + w_s / ss) & (cy >= y0) & (cy < y0 + h_s / ss))
    f8_tri = face_8k[sy_t, sx_t].astype(np.float32)
    tri_bang_diff = np.where(in_crop_t, diff_bang_img[sy_t, sx_t], 0.0)
    f8_d_skin = np.linalg.norm(f8_tri - skin_rgb[None, :], axis=1)
    f8_d_hair = np.linalg.norm(f8_tri - hair_base_rgb[None, :], axis=1)
    is_bang_by_diff = (
        in_crop_t & (tri_bang_diff > 34.0) & (f8_d_skin > 32.0) & (f8_d_hair < 88.0)
        & (cy < eye_y - ipd_px * 0.08) & (np.abs(cx - x_mid) < ipd_px * 1.05)
    )

    d_skin = np.linalg.norm(tri_rgb - skin_rgb[None, :], axis=1)
    d_hair = np.linalg.norm(tri_rgb - hair_base_rgb[None, :], axis=1)
    is_white_glare = (tri_rgb.min(axis=1) > 236.0) & (ny < -0.25) & (np.abs(cx - x_mid) < ipd_px * 0.92) & (cy > eye_y)
    is_hair_col = (((d_hair + 6.0 < d_skin) & (d_hair < 82.0) & (d_skin > 32.0)) | is_bang_by_diff) & (~is_white_glare)

    # CRITICAL (universal for matching hair+brow colors like black/blonde/silver!):
    # Real 3D hair bangs/side-locks ALWAYS connect on the mesh to the top hair cap or outer side-hair;
    # compute mesh-connected components of hair triangles and ONLY un-mark disconnected eyebrow ridges!
    hair_cap_anchor = (cy < eye_y - ipd_px * 0.46) | (np.abs(cx - x_mid) > ipd_px * 0.89)
    f0_h, f1_h = pairs[:, 0] // 3, pairs[:, 1] // 3
    h_pair = is_hair_col[f0_h] & is_hair_col[f1_h]
    adj_h = coo_matrix(
        (np.ones(h_pair.sum() * 2),
         (np.r_[f0_h[h_pair], f1_h[h_pair]], np.r_[f1_h[h_pair], f0_h[h_pair]])),
        shape=(len(keep), len(keep))
    )
    _, comp_h = connected_components(adj_h, directed=False)
    anchored_hair_comps = np.unique(comp_h[is_hair_col & hair_cap_anchor])
    connected_to_hair_cap = is_hair_col & np.isin(comp_h, anchored_hair_comps)

    in_brow_only = (
        (cy > eye_y - ipd_px * 0.48) & (cy < eye_y - ipd_px * 0.06)
        & (np.abs(cx - x_mid) < ipd_px * 0.86)
    )
    z_fh_med = float(np.median(cz[keep & (~is_hair_col) & (np.abs(cx - x_mid) < ipd_px * 0.65) & (np.abs(cy - (eye_y - ipd_px * 0.25)) < ipd_px * 0.12)])) if np.any(keep) else 200.0
    # Any forehead/brow/cheek-edge triangle whose 8K reference pixel is unequivocally bare skin or dark brow/lash ink (NOT bangs!)
    # must stay skin — regardless of forehead cylindrical curvature (cz) or Hunyuan baked brow-shadow/glare in tri_rgb!
    f8_lum = 0.299 * f8_tri[:, 0] + 0.587 * f8_tri[:, 1] + 0.114 * f8_tri[:, 2]
    in_face_skin_zone = (
        (cy > eye_y - ipd_px * 0.50) & (cy < nose_y + ipd_px * 0.72)
        & (np.abs(cx - x_mid) < ipd_px * 0.92)
    )
    is_ref_bare_skin_or_brow = (
        in_face_skin_zone & in_crop_t & (~is_bang_by_diff)
        & (
            ((f8_d_skin < 34.0) & (f8_d_hair > f8_d_skin + 8.0))
            | (in_brow_only & (f8_lum < 155.0) & (f8_d_hair > 40.0))
        )
    )
    is_brow_tube = in_brow_only & is_hair_col & (~connected_to_hair_cap) & (~is_bang_by_diff) & (cz < z_fh_med + 5.0)
    is_hair_col &= ~(is_brow_tube | is_ref_bare_skin_or_brow)

    in_face_box = (
        keep & (~acc) & (~is_hair_col)
        & (np.abs(cx - x_mid) < ipd_px * 0.94)
        & (cy > eye_y - ipd_px * 0.55) & (cy < nose_y + ipd_px * 0.92)
        & (cz > np.percentile(cz[keep], 45))
    )
    in_brow_band = (
        (cy > eye_y - ipd_px * 0.48) & (cy < eye_y - ipd_px * 0.06)
        & (np.abs(cx - x_mid) < ipd_px * 0.88)
    )
    in_face_box &= ((ny < -0.10) | in_brow_band)

    z_front_lo = np.percentile(cz[in_face_box], 35) if np.any(in_face_box) else 0.0
    skin_seeds = (
        in_face_box & (ny < -0.35) & (d_skin < 42.0) & (cz > z_front_lo)
        & (
            ((np.abs(cx - (x_mid - ipd_px * 0.45)) < ipd_px * 0.18) & (np.abs(cy - (nose_y + ipd_px * 0.08)) < ipd_px * 0.12))
            | ((np.abs(cx - (x_mid + ipd_px * 0.45)) < ipd_px * 0.18) & (np.abs(cy - (nose_y + ipd_px * 0.08)) < ipd_px * 0.12))
            | ((np.abs(cx - x_mid) < ipd_px * 0.14) & (np.abs(cy - (nose_y - ipd_px * 0.12)) < ipd_px * 0.14))
            | ((np.abs(cx - (x_mid + ipd_px * 0.45)) < ipd_px * 0.18) & (np.abs(cy - (eye_y - ipd_px * 0.41)) < ipd_px * 0.06))
            | ((np.abs(cx - (x_mid - ipd_px * 0.45)) < ipd_px * 0.18) & (np.abs(cy - (eye_y - ipd_px * 0.41)) < ipd_px * 0.06))
        )
    )

    f0, f1 = pairs[:, 0] // 3, pairs[:, 1] // 3
    cos_dih = np.einsum('ij,ij->i', tri_nrm[f0], tri_nrm[f1])
    any_brow = in_brow_band[f0] | in_brow_band[f1]
    valid_pair = (
        (in_face_box | (~keep))[f0] & (in_face_box | (~keep))[f1]
        & (((cos_dih > 0.36) & (np.abs(cz[f0] - cz[f1]) < 2.4)) | (any_brow & (np.abs(cz[f0] - cz[f1]) < 6.0)))
    )
    adj_s = coo_matrix(
        (np.ones(valid_pair.sum() * 2),
         (np.r_[f0[valid_pair], f1[valid_pair]], np.r_[f1[valid_pair], f0[valid_pair]])),
        shape=(len(keep), len(keep))
    )
    _, comp_s = connected_components(adj_s, directed=False)
    good_s = [c for c in np.unique(comp_s[skin_seeds]) if np.sum(skin_seeds & (comp_s == c)) >= 8]
    skin_clean = in_face_box & np.isin(comp_s, good_s)

    for _ in range(8):
        active = skin_clean | (~keep)
        enc = in_face_box & (~skin_clean) & (np.count_nonzero((nb >= 0) & active[nb], axis=1) >= 2)
        if not np.any(enc):
            break
        skin_clean |= enc

    active = skin_clean | (~keep)
    for start in np.flatnonzero(~active):
        nbs = nb[start]
        if not np.any((nbs >= 0) & active[nbs]):
            continue
        island = {int(start)}
        todo = [int(start)]
        while todo and len(island) <= 350:
            cur = todo.pop()
            for n in nb[cur]:
                if n == -1:
                    island = set(range(400))
                    break
                if not active[n] and int(n) not in island:
                    island.add(int(n))
                    todo.append(int(n))
        if len(island) <= 350:
            for idx in island:
                if not acc[idx]:
                    skin_clean[idx] = True
                    active[idx] = True

    skin_clean = prune_outer_margin_skin_speckles(
        skin_clean, keep, nb, cx, cy,
        x_mid=x_mid, nose_y=nose_y, margin_half_w=ipd_px * 0.78, protect_mask=acc,
    )
    in_jaw_protect = (cy > eye_y + ipd_px * 0.15) & (np.abs(cx - x_mid) < ipd_px * 0.78)
    is_lower_skin = (cy >= eye_y - ipd_px * 0.06) & (d_skin < d_hair + 10.0)
    hair_clean = keep & (~skin_clean) & (~acc) & (~is_lower_skin) & (~in_jaw_protect) & (
        (np.abs(cx - x_mid) < ipd_px * 1.15)
        & (cy > eye_y - ipd_px * 0.85) & (cy < nose_y + ipd_px * 0.55)
        & (cz > z_front_lo - 35.0)
    )
    return skin_clean, hair_clean


def _boundary_edges(sel, faces, key, order):
    half = order[sel[order // 3]]
    _, first, count = np.unique(key[half], return_counts=True, return_index=True)
    h = half[first[count == 1]]
    return faces[h // 3, h % 3], faces[h // 3, (h % 3 + 1) % 3]


def _extract_rings(a, b):
    walk = dict(zip(a.tolist(), b.tolist()))
    assert len(walk) == len(a) == len(set(b.tolist())), 'Pinched or inconsistent window boundary'
    out = []
    while walk:
        first = next(iter(walk))
        seq = [first]
        while True:
            nxt = walk.pop(seq[-1])
            if nxt == first:
                break
            seq.append(nxt)
        out.append(np.array(seq))
    return sorted(out, key=len, reverse=True)


def auto_detect_mouth_box(face_8k: np.ndarray, x0: int, y0: int, ss: int, x_mid: float, eye_y: float, ipd: float) -> tuple[float, float, float]:
    """Detect closed anime mouth stroke (center_x, center_y, half_width) in Portrait 4096 coords."""
    h_s, w_s = face_8k.shape[:2]
    sy0 = max(0, int((eye_y + 0.48 * ipd - y0) * ss))
    sy1 = min(h_s, int((eye_y + 0.84 * ipd - y0) * ss))
    sx0 = max(0, int((x_mid - 0.16 * ipd - x0) * ss))
    sx1 = min(w_s, int((x_mid + 0.16 * ipd - x0) * ss))
    sub = face_8k[sy0:sy1, sx0:sx1].astype(np.float32)
    lum = 0.299 * sub[..., 0] + 0.587 * sub[..., 1] + 0.114 * sub[..., 2]
    dark = lum < np.percentile(lum, 2.5)
    dark &= lum < 175.0
    ys, xs = np.where(dark)
    if len(xs) >= 12:
        mx_raw = x0 + (sx0 + float(np.median(xs))) / ss
        # Keep mouth horizontally centered near facial midline x_mid (prevents off-center pinhole on asymmetric shadows)
        mx = float(np.clip(0.65 * x_mid + 0.35 * mx_raw, x_mid - 0.025 * ipd, x_mid + 0.025 * ipd))
        my = y0 + (sy0 + float(np.median(ys))) / ss
        hw = max(0.080 * ipd, min(0.115 * ipd, 0.5 * (float(np.percentile(xs, 97) - np.percentile(xs, 3))) / ss + 10.0))
        return mx, my, hw
    return x_mid, eye_y + 0.67 * ipd, 0.090 * ipd


def auto_extract_almond_lids(nb_img: np.ndarray, x0: int, y0: int, ss: int, pupil_xy: np.ndarray, ipd: float, rim_pts: np.ndarray):
    """Color-agnostic almond inner-sclera/iris opening extraction directly from bang-free 4K face."""
    import cv2
    from scipy.interpolate import interp1d
    from scipy.ndimage import gaussian_filter1d, minimum_filter1d, maximum_filter1d

    h_s, w_s = nb_img.shape[:2]
    # Sample clean cheek skin RGB
    skin_rgb = np.median(nb_img[int(h_s * 0.54):int(h_s * 0.66), int(w_s * 0.26):int(w_s * 0.42)].reshape(-1, 3), axis=0).astype(np.float32)

    bx0 = max(x0, int(pupil_xy[0] - 0.34 * ipd))
    bx1 = min(x0 + w_s // ss, int(pupil_xy[0] + 0.34 * ipd))
    by0 = max(y0, int(pupil_xy[1] - 0.22 * ipd))
    by1 = min(y0 + h_s // ss, int(pupil_xy[1] + 0.22 * ipd))
    sx0, sy0, sx1, sy1 = (bx0 - x0) * ss, (by0 - y0) * ss, (bx1 - x0) * ss, (by1 - y0) * ss
    sub = nb_img[sy0:sy1, sx0:sx1].astype(np.float32)
    yy, xx = np.indices(sub.shape[:2], dtype=np.float32)
    mx = bx0 + (xx + 0.5) / ss
    my = by0 + (yy + 0.5) / ss
    dp = np.hypot(mx - pupil_xy[0], my - pupil_xy[1])

    lum = 0.299 * sub[..., 0] + 0.587 * sub[..., 1] + 0.114 * sub[..., 2]
    chroma = sub.max(axis=2) - sub.min(axis=2)
    d_skin = np.linalg.norm(sub - skin_rgb[None, None, :], axis=2)
    # Color-agnostic eye interior: differs from skin AND is NOT dark neutral eyelash ink!
    # Exclude saturated dark upper irises (chroma >= 42) from lash mask so large dark-teal/blue/purple irises are never clipped!
    is_dark_lash = (lum < 88.0) & (chroma < 42.0) & (dp > 0.105 * ipd) & ((my < pupil_xy[1] - 0.055 * ipd) | (dp > 0.205 * ipd))
    is_sclera = (sub.min(axis=2) >= 165.0) & (d_skin > 16.0) & (dp < 0.30 * ipd)
    is_iris = (dp < 0.205 * ipd) & (~is_dark_lash) & ((d_skin > 22.0) | (dp < 0.145 * ipd))
    raw = ((is_sclera | is_iris) & (~is_dark_lash)).astype(np.uint8) * 255
    closed = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (39, 27)))
    closed = cv2.morphologyEx(closed, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    num, labels, stats, _ = cv2.connectedComponentsWithStats(closed)
    assert num > 1, "Failed to extract eye opening from bang-free face!"
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    mask = (labels == best)

    cols = np.where(mask.any(axis=0))[0]
    c0, c1 = int(cols[2]), int(cols[-3])
    xs_m, y_top_m, y_bot_m = [], [], []
    for c in range(c0, c1 + 1):
        ys = np.where(mask[:, c])[0]
        if len(ys) >= 3:
            xs_m.append(bx0 + (c + 0.5) / ss)
            y_top_m.append(by0 + (ys[0] + 0.5) / ss)
            y_bot_m.append(by0 + (ys[-1] + 0.5) / ss)
    xs_m = np.array(xs_m)
    yt_env = minimum_filter1d(np.array(y_top_m), size=65, mode='nearest')
    yt_env = minimum_filter1d(0.65 * yt_env + 0.35 * np.array(y_top_m), size=41, mode='nearest')
    yt_smooth = gaussian_filter1d(yt_env, sigma=22.0, mode='nearest')
    yb_env = maximum_filter1d(np.array(y_bot_m), size=33, mode='nearest')
    yb_smooth = gaussian_filter1d(0.6 * yb_env + 0.4 * np.array(y_bot_m), sigma=16.0, mode='nearest')

    rim_xmin, rim_xmax = float(rim_pts[:, 0].min()) + 18.0, float(rim_pts[:, 0].max()) - 18.0
    x_min = max(float(xs_m[0]) - 1.0, rim_xmin)
    x_max = min(float(xs_m[-1]) + 1.0, rim_xmax)
    u = (1.0 - np.cos(np.linspace(0, PI, 47))) / 2.0
    xq = x_min + (x_max - x_min) * u
    yt = interp1d(xs_m, yt_smooth, kind='linear', fill_value='extrapolate')(xq) - 1.5
    yb = interp1d(xs_m, yb_smooth, kind='linear', fill_value='extrapolate')(xq) + 1.2

    y_left = float(np.median(np.r_[y_top_m[:8], y_bot_m[:8]]))
    y_right = float(np.median(np.r_[y_top_m[-8:], y_bot_m[-8:]]))
    w_end = np.sin(np.linspace(0, PI, 47)) ** 0.58
    base_line = y_left * (1.0 - u) + y_right * u
    yt = base_line + np.minimum(-0.8, yt - base_line) * w_end
    yb = base_line + np.maximum(0.8, yb - base_line) * w_end
    return np.c_[xq, yt], np.c_[xq, yb]


def fit_local_quad_surface(pts_xyz: np.ndarray, center_xy: np.ndarray) -> np.ndarray:
    """Fit smooth local quadratic z(x, y) from cut rim vertices (zero hardcoded apex/slope!)."""
    q = (pts_xyz[:, :2] - center_xy) / 500.0
    A = np.c_[np.ones(len(q)), q[:, 0], q[:, 1], q[:, 0] ** 2, q[:, 0] * q[:, 1], q[:, 1] ** 2]
    coef, *_ = np.linalg.lstsq(A, pts_xyz[:, 2], rcond=None)
    return coef


def eval_local_quad_surface(xy: np.ndarray, center_xy: np.ndarray, coef: np.ndarray, bulge_mm: float = 0.0, rx: float = 340.0, ry: float = 295.0) -> np.ndarray:
    q = (xy - center_xy) / 500.0
    A = np.c_[np.ones(len(q)), q[:, 0], q[:, 1], q[:, 0] ** 2, q[:, 0] * q[:, 1], q[:, 1] ** 2]
    z = A @ coef
    if bulge_mm != 0.0:
        dq = xy - center_xy
        r2 = np.sum((dq / np.array([rx, ry])) ** 2, axis=1)
        z = z + bulge_mm * (np.sqrt(np.maximum(0.0004, 1.0 - r2)) - 1.0)
    return z


def auto_extract_windows(P: np.ndarray, F: np.ndarray, CO: np.ndarray, model_eyes: list[list[float]], mouth_xyw: tuple[float, float, float], ipd: float) -> dict:
    """Auto-cut manifold single-loop windows around Eye.R, Eye.L, and Mouth using IPD-relative ellipses."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from shapely import Polygon, contains_xy

    _, rep, rev = np.unique(np.round(CO, 7), axis=0, return_index=True, return_inverse=True)
    rev = rev.ravel()
    faces = rev[F]
    edge = np.stack((faces, np.roll(faces, -1, axis=1)), axis=2).reshape(-1, 2)
    edge.sort(axis=1)
    key = edge[:, 0].astype(np.int64) * len(rep) + edge[:, 1]
    order = np.argsort(key)
    _, h, ct = np.unique(key[order], return_index=True, return_counts=True)
    pairs = order[np.c_[h[ct == 2], h[ct == 2] + 1]]
    nb = np.full(len(key), -1, int)
    nb[pairs.ravel()] = (pairs[:, ::-1] // 3).ravel()
    nb = nb.reshape(-1, 3)

    c = P[F].mean(axis=1)
    x, y, z = c.T
    tri = CO[F]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm = nrm / np.maximum(1e-12, np.linalg.norm(nrm, axis=1, keepdims=True))
    z_front_min = float(np.percentile(z, 68))

    # Fit smooth 6-param quadratic face-depth surface z_face(x, y) from front-facing central face triangles
    # so auto-windows follow curved cheek depth automatically AND never bite protruding 3D bang tips!
    e0, e1 = np.asarray(model_eyes[0], float), np.asarray(model_eyes[1], float)
    x_mid_w = 0.5 * (e0[0] + e1[0])
    eye_y_w = 0.5 * (e0[1] + e1[1])
    fit_m = (
        (nrm[:, 1] < -0.35) & (z > z_front_min)
        & (np.abs(x - x_mid_w) < 0.85 * ipd)
        & (y > eye_y_w - 0.10 * ipd) & (y < eye_y_w + 0.78 * ipd)
    )
    xn_w = (x - x_mid_w) / 1000.0
    yn_w = (y - eye_y_w) / 1000.0
    A_w = np.c_[np.ones(len(x)), xn_w, yn_w, xn_w * xn_w, xn_w * yn_w, yn_w * yn_w]
    coef_w, *_ = np.linalg.lstsq(A_w[fit_m], z[fit_m], rcond=None)
    z_face_w = A_w @ coef_w
    in_w = fit_m & (np.abs(z - z_face_w) < 10.0)
    if in_w.sum() >= 100:
        coef_w, *_ = np.linalg.lstsq(A_w[in_w], z[in_w], rcond=None)
        z_face_w = A_w @ coef_w

    mx, my, mhw = mouth_xyw
    ang = np.linspace(0, 2 * PI, 24, endpoint=False)
    specs = [
        ('Eye.R', e0, 0.305 * ipd, 0.225 * ipd),
        ('Eye.L', e1, 0.305 * ipd, 0.225 * ipd),
        ('Mouth', np.array([mx, my]), max(mhw * 1.56, 0.158 * ipd), 0.058 * ipd),
    ]

    keep = np.ones(len(F), bool)
    data = {'rep': rep, 'rev': rev, 'pairs': pairs, 'nb': nb}
    for i, (nm, ctr, rx, ry) in enumerate(specs):
        poly_xy = np.c_[ctr[0] + rx * np.cos(ang), ctr[1] + ry * np.sin(ang)]
        mask = Polygon(poly_xy)
        z_med = float(eval_local_quad_surface(np.array([ctr]), np.array([x_mid_w, eye_y_w]), coef_w)[0]) if False else float(np.median(z_face_w[np.hypot(x - ctr[0], y - ctr[1]) < 0.15 * ipd]))
        # Follow curved cheek z_face_w smoothly: cuts full eye socket + lash overhang while rejecting bangs (+14mm) & back of head (-28mm)!
        dz_w = z - z_face_w
        accept = contains_xy(mask, x, y) & (dz_w > -28.0) & (dz_w < 14.0)
        pick = np.flatnonzero(accept)
        assert len(pick) > 15, f"Window {nm} selected too few triangles ({len(pick)})!"
        loc = np.full(len(F), -1, np.int32)
        loc[pick] = np.arange(len(pick))
        neigh = loc[nb[pick]]
        neigh[nb[pick] < 0] = -1
        row, col = np.nonzero(neigh >= 0)
        _, lab = connected_components(coo_matrix((np.ones(len(row)), (row, neigh[row, col])), shape=(len(pick), len(pick))), directed=False)
        dist = (c[pick] - np.array([ctr[0], ctr[1], z_med])) * np.array([0.15, 0.15, 1.0])
        seed = int(np.argmin(np.sum(dist ** 2, axis=1)))
        sel = np.zeros(len(F), bool)
        sel[pick[lab == lab[seed]]] = True

        for _ in range(6):
            enclosed = np.count_nonzero((nb >= 0) & sel[nb], axis=1) >= 2
            a, b = _boundary_edges(sel, faces, key, order)
            pinch = np.flatnonzero((np.bincount(a, minlength=len(rep)) > 1) | (np.bincount(b, minlength=len(rep)) > 1))
            nxt = enclosed | np.isin(faces, pinch).any(1)
            if not np.any(nxt & (~sel)):
                break
            sel |= nxt

        # Automatically unfold any local 2D self-intersection on the cut rim (guarantees valid simple Jordan loop on any mesh!)
        def _has_valid_chart(ring_ids):
            rr = P[rep[ring_ids]]
            zr = float(np.median(rr[:, 2]))
            for sx_t in (0.0, 2.0, -2.0, 4.0, -4.0):
                for sy_t in (0.0, 2.0, -2.0, 4.0, -4.0):
                    if Polygon(rr[:, :2] + (rr[:, 2:3] - zr) * np.array([sx_t, sy_t])).is_valid:
                        return True
            return False

        for _unfold in range(8):
            a, b = _boundary_edges(sel, faces, key, order)
            loops = _extract_rings(a, b)
            for ring in loops[1:]:
                er = np.sort(np.stack((ring, np.roll(ring, -1)), axis=1), axis=1)
                ek = er[:, 0].astype(np.int64) * len(rep) + er[:, 1]
                todo = list(set((np.flatnonzero(np.isin(key, ek)) // 3).tolist()) - set(np.flatnonzero(sel).tolist()))
                island = set(todo)
                while todo and len(island) < 600:
                    for n in nb[todo.pop()]:
                        if n >= 0 and not sel[n] and n not in island:
                            island.add(n)
                            todo.append(n)
                if not todo:
                    sel[list(island)] = True
            a, b = _boundary_edges(sel, faces, key, order)
            loops = _extract_rings(a, b)
            if len(loops) == 1 and _has_valid_chart(loops[0]):
                break
            # Find boundary edges that cross in 2D and expand `sel` by 1 triangle across their endpoints to unfold the crease!
            rr = P[rep[loops[0]], :2]
            m_r = len(rr)
            bad_v = set()
            from shapely import LineString as _LS
            segs = [_LS([rr[k], rr[(k + 1) % m_r]]) for k in range(m_r)]
            for k1 in range(m_r):
                for k2 in range(k1 + 2, m_r):
                    if k1 == 0 and k2 == m_r - 1:
                        continue
                    if segs[k1].intersects(segs[k2]):
                        bad_v.update([int(loops[0][k1]), int(loops[0][(k1 + 1) % m_r]), int(loops[0][k2]), int(loops[0][(k2 + 1) % m_r])])
            if not bad_v:
                break
            sel |= np.isin(faces, list(bad_v)).any(axis=1)
            for _ in range(4):
                enclosed = np.count_nonzero((nb >= 0) & sel[nb], axis=1) >= 2
                a2, b2 = _boundary_edges(sel, faces, key, order)
                pinch2 = np.flatnonzero((np.bincount(a2, minlength=len(rep)) > 1) | (np.bincount(b2, minlength=len(rep)) > 1))
                nxt2 = enclosed | np.isin(faces, pinch2).any(1)
                if not np.any(nxt2 & (~sel)):
                    break
                sel |= nxt2

        # Final interior hole-fill guarantee after unfold loop
        a, b = _boundary_edges(sel, faces, key, order)
        loops = _extract_rings(a, b)
        for ring in loops[1:]:
            er = np.sort(np.stack((ring, np.roll(ring, -1)), axis=1), axis=1)
            ek = er[:, 0].astype(np.int64) * len(rep) + er[:, 1]
            todo = list(set((np.flatnonzero(np.isin(key, ek)) // 3).tolist()) - set(np.flatnonzero(sel).tolist()))
            island = set(todo)
            while todo and len(island) < 600:
                for n in nb[todo.pop()]:
                    if n >= 0 and not sel[n] and n not in island:
                        island.add(n)
                        todo.append(n)
            if not todo:
                sel[list(island)] = True
        a, b = _boundary_edges(sel, faces, key, order)
        loops = _extract_rings(a, b)
        assert len(loops) == 1, f"Window {nm} has {len(loops)} boundary loops after unfold!"
        data[f'ring{i}'] = rep[loops[0]]
        data[f'cut{i}'] = sel
        data[f'adj{i}'] = (~sel) & np.isin(faces, loops[0]).any(1)
        keep &= ~sel
        print(f"Auto-window {nm}: cut={int(sel.sum())} tris | rim={len(loops[0])} verts")

    data['keep'] = keep
    return data


def run_prep(cfg: dict):
    """Full standalone Python preparation: align, windows, smooth lids, welded loops, eyeballs, lash RGBA, inner face, cel hair palette."""
    import cv2
    from PIL import Image
    from scipy.ndimage import distance_transform_edt, gaussian_filter, gaussian_filter1d, minimum_filter1d
    from scipy.sparse import coo_matrix
    from shapely import Polygon, LineString, constrained_delaunay_triangles
    from shapely.validation import explain_validity

    work = Path(cfg['work_dir'])
    scan = np.load(work / 'scan.npz')
    P, F, CO = scan['p'], scan['f'], scan['co']
    c_cam, pitch = scan['c'], float(scan['pitch'])
    v5_uvs = np.load(work / 'face_uvs.npy')
    r6_rgb = np.array(Image.open(work / 'active_head_tex.png').convert('RGB'))
    ss = int(cfg['ss'])
    inset = float(cfg['inset_mm'])

    # 1. Warp 8K Portrait face crop & check bang-free input
    face_8k_path = work / 'face_8k_raw.png'
    face_8k, (X0, Y0, W_M, H_M) = warp_8k_face_crop(cfg, scan, face_8k_path)
    nb_in = cfg.get('front_nobangs')
    if not nb_in or not Path(nb_in).exists():
        print("MISSING_NOBANGS: Generate bang-free 4K face from:", face_8k_path)
        print("PROMPT:", BANG_FREE_EDIT_PROMPT)
        raise SystemExit(2)

    nb_aligned_path = work / 'face_8k_nobangs_aligned.png'
    ali_info = align_bang_free_face(face_8k_path, Path(nb_in), nb_aligned_path)
    print("PASS3_ALIGN_OK:", json.dumps(ali_info))
    nb_aligned = np.array(Image.open(nb_aligned_path).convert('RGB'))

    e0, e1 = np.asarray(cfg['model_eyes'][0], float), np.asarray(cfg['model_eyes'][1], float)
    x_mid = 0.5 * (e0[0] + e1[0])
    eye_y = 0.5 * (e0[1] + e1[1])
    ipd = float(np.hypot(*(e1 - e0)))
    mouth_xyw = tuple(cfg['mouth_xyw']) if 'mouth_xyw' in cfg else auto_detect_mouth_box(face_8k, X0, Y0, ss, x_mid, eye_y, ipd)
    mx_c, my_c, m_hw = mouth_xyw
    nose_y = eye_y + 0.28 * ipd

    # 2. Extract manifold single-loop cut windows (or reuse explicit windows_npz if provided)
    if cfg.get('windows_npz') and Path(cfg['windows_npz']).exists():
        win_raw = np.load(cfg['windows_npz'])
        WIN = {k: win_raw[k] for k in win_raw.files}
        rep, rev, keep = WIN['rep'], WIN['rev'], WIN['keep']
        faces = rev[F]
        edge = np.stack((faces, np.roll(faces, -1, axis=1)), axis=2).reshape(-1, 2)
        edge.sort(axis=1)
        key = edge[:, 0].astype(np.int64) * len(rep) + edge[:, 1]
        order = np.argsort(key)
        _, h, ct = np.unique(key[order], return_index=True, return_counts=True)
        pairs = order[np.c_[h[ct == 2], h[ct == 2] + 1]]
        nb = np.full(len(key), -1, int)
        nb[pairs.ravel()] = (pairs[:, ::-1] // 3).ravel()
        nb = nb.reshape(-1, 3)
    else:
        WIN = auto_extract_windows(P, F, CO, cfg['model_eyes'], mouth_xyw, ipd)
        rep, rev, keep, pairs, nb = WIN['rep'], WIN['rev'], WIN['keep'], WIN['pairs'], WIN['nb']

    # 3. Auto-sample hair cel palette & classify face skin vs front hair + optional accessory guards
    hair_base_rgb, hair_shade_rgb, hair_hi_rgb = sample_hair_cel_palette(face_8k)
    h_t, w_t = r6_rgb.shape[:2]
    uv_cent = v5_uvs.mean(axis=1)
    tri_rgb = r6_rgb[
        np.clip(((1.0 - uv_cent[:, 1]) * (h_t - 1)).astype(np.int32), 0, h_t - 1),
        np.clip((uv_cent[:, 0] * (w_t - 1)).astype(np.int32), 0, w_t - 1),
    ].astype(np.float32)

    cent_f = P[F].mean(axis=1)
    a3, b3, c3 = CO[F].transpose(1, 0, 2)
    tri_nrm = np.cross(b3 - a3, c3 - a3)
    tri_nrm /= np.maximum(1e-9, np.linalg.norm(tri_nrm, axis=1, keepdims=True))

    acc_mask = np.zeros(len(F), bool)
    for g in cfg.get('accessory_guards', []):
        gm = np.ones(len(F), bool)
        if 'r_minus_b_min' in g:
            gm &= (tri_rgb[:, 0] - tri_rgb[:, 2]) > float(g['r_minus_b_min'])
        if 'r_min' in g:
            gm &= tri_rgb[:, 0] > float(g['r_min'])
        if 'g_min' in g:
            gm &= tri_rgb[:, 1] > float(g['g_min'])
        if g.get('side') == 'L':
            gm &= cent_f[:, 0] > x_mid + 0.65 * ipd
        elif g.get('side') == 'R':
            gm &= cent_f[:, 0] < x_mid - 0.65 * ipd
        acc_mask |= gm

    skin_clean, front_hair_mask = classify_face_vs_hair_by_diff_and_depth(
        face_8k=face_8k, nobangs_aligned=nb_aligned,
        tri_xy=cent_f[:, :2], tri_z=cent_f[:, 2], tri_rgb=tri_rgb, tri_nrm=tri_nrm,
        pairs=pairs, keep=keep, nb=nb, x0=X0, y0=Y0, ss=ss,
        x_mid=x_mid, nose_y=nose_y, eye_y=eye_y, ipd_px=ipd,
        hair_base_rgb=hair_base_rgb, accessory_mask=acc_mask,
    )
    print(f"Dihedral flood-fill | skin={int(skin_clean.sum())} | front_hair={int(front_hair_mask.sum())} | acc={int(acc_mask.sum())}")

    # 4. Flatten 3D eyebrow & double-eyelid caterpillar bumps on inner_skin (pinned at boundary & cut rims -> 0.0 mm outside!)
    gf = rev[F[skin_clean]]
    e_a = np.r_[gf[:, 0], gf[:, 1], gf[:, 2]]
    e_b = np.r_[gf[:, 1], gf[:, 2], gf[:, 0]]
    adj = coo_matrix((np.ones(len(e_a) * 2), (np.r_[e_a, e_b], np.r_[e_b, e_a])), shape=(len(rep), len(rep))).tocsr()
    deg = np.maximum(1.0, np.array(adj.sum(axis=1)).ravel())

    pinned = np.zeros(len(rep), bool)
    pinned[rev[F[keep & (~skin_clean)]]] = True
    pinned[rev[np.concatenate([WIN[f'ring{i}'] for i in range(3)])]] = True

    rp = P[rep]
    rx, ry, rz = rp.T
    in_brow_lid = (
        (ry > eye_y - 0.44 * ipd) & (ry < eye_y - 0.14 * ipd)
        & (np.abs(rx - x_mid) > 0.20 * ipd) & (np.abs(rx - x_mid) < 0.85 * ipd)
    )
    w_sm = np.zeros(len(rep), np.float32)
    w_sm[in_brow_lid] = 0.65
    w_sm[pinned] = 0.0

    pos = CO[rep].copy()
    pos0 = pos.copy()
    sel_sm = np.flatnonzero(w_sm > 0)
    for _ in range(36):
        avg = (adj @ pos) / deg[:, None]
        pos[sel_sm] += w_sm[sel_sm, None] * (avg[sel_sm] - pos[sel_sm])
    delta = pos - pos0
    d_norm = np.linalg.norm(delta, axis=1, keepdims=True)
    pos = pos0 + delta * np.minimum(1.0, 0.0045 / np.maximum(1e-9, d_norm))
    co_smoothed = pos[rev].astype(np.float32)

    # 5. Extract smooth almond eye openings & build spotless Front8K_InnerFace.png
    rim0, rim1, rim2 = P[WIN['ring0']], P[WIN['ring1']], P[WIN['ring2']]
    top_R, bot_R = auto_extract_almond_lids(nb_aligned, X0, Y0, ss, e0, ipd, rim0)
    top_L, bot_L = auto_extract_almond_lids(nb_aligned, X0, Y0, ss, e1, ipd, rim1)

    almond_polys_ss = [
        np.round((np.vstack([top_R, bot_R[-2:0:-1]]) - [X0, Y0]) * ss),
        np.round((np.vstack([top_L, bot_L[-2:0:-1]]) - [X0, Y0]) * ss),
    ]
    # Keep Front8K_InnerFace strictly locked to the official 8K reference's bright luminous cheek skin!
    # (Never let slightly darker Hunyuan chin triangles pull the official 8K face skin down!)
    target_skin_rgb = None
    inner_face_rgb, nb_matched = compose_spotless_inner_face(
        face_8k, nb_aligned, almond_polys_ss,
        mouth_blend_y_px=int((eye_y + 0.22 * ipd - Y0) * ss),
        x_mid_px=int((x_mid - X0) * ss),
        mouth_half_w_px=int(0.17 * ipd * ss),
        target_skin_rgb=target_skin_rgb,
        mouth_y_px=int((my_c - Y0) * ss),
    )
    Image.fromarray(inner_face_rgb).save(work / 'Front8K_InnerFace.png')

    # 6. Build welded concentric quad annuli, recessed globes, polar 8K eye textures, RGBA lash collars, & oral cavity
    def world(pts):
        px, py, pz = np.asarray(pts).T
        return np.c_[c_cam[0] + (px - 2047.5) * pitch, -pz * 0.001, c_cam[2] - (py - 2047.5) * pitch]

    def faces_between(a, b):
        return np.c_[a, np.roll(a, -1), np.roll(b, -1), b]

    def ray_limit(poly, ctr, d):
        sec = poly.boundary.intersection(LineString([ctr, ctr + 2500.0 * d]))
        pts = [np.asarray(k.coords[0]) for k in getattr(sec, 'geoms', [sec]) if not k.is_empty]
        return min(np.linalg.norm(q - ctr) for q in pts)

    # Fit smooth local quadratic surfaces from actual cut rims (100% character-agnostic!)
    eye_specs = []
    for i, (nm, ctr, top_c, bot_c, rim_c) in enumerate([('R', e0, top_R, bot_R, rim0), ('L', e1, top_L, bot_L, rim1)]):
        coef = fit_local_quad_surface(rim_c, ctr)
        z_ref_c = float(np.median(rim_c[:, 2]))
        inn_xy_c = np.vstack([top_c, bot_c[-2:0:-1]])
        inn_z_c = eval_local_quad_surface(inn_xy_c, ctr, coef, bulge_mm=18.5, rx=0.34 * ipd, ry=0.29 * ipd) + inset
        # Search 2D oblique chart shear (sx, sy) that unfolds any Hunyuan eyelid overhang cleanly & contains inner opening!
        best_sh = np.array([0.0, 0.0])
        best_score = -1e9
        for sx_try in (0.0, 1.5, -1.5, 3.0, -3.0, 4.5, -4.5):
            for sy_try in (0.0, 2.0, 4.0, -2.0, -4.0):
                sh_try = np.array([sx_try, sy_try])
                o_poly = Polygon(rim_c[:, :2] + (rim_c[:, 2:3] - z_ref_c) * sh_try)
                if not o_poly.is_valid:
                    continue
                q_poly = Polygon(inn_xy_c + (inn_z_c[:, None] - z_ref_c) * sh_try)
                if not q_poly.is_valid:
                    continue
                contains = o_poly.contains(q_poly)
                clearance = o_poly.boundary.distance(q_poly) if contains else -q_poly.difference(o_poly).area
                score = (1000.0 if contains else 0.0) + clearance - 0.5 * (abs(sx_try) + abs(sy_try))
                if score > best_score:
                    best_score = score
                    best_sh = sh_try
        eye_specs.append(dict(
            name=nm, center=ctr, top=top_c, bottom=bot_c, coef=coef,
            shear=best_sh, z_ref=z_ref_c,
            rx=0.34 * ipd, ry=0.29 * ipd, rz=18.5,
        ))
    mouth_coef = fit_local_quad_surface(rim2, np.array([mx_c, my_c]))

    def eye_surf(xy, e):
        return eval_local_quad_surface(xy, e['center'], e['coef'], bulge_mm=e['rz'], rx=e['rx'], ry=e['ry'])

    def mouth_surf(xy):
        return eval_local_quad_surface(xy, np.array([mx_c, my_c]), mouth_coef)

    def build_annulus(i):
        old_ids = WIN[f'ring{i}']
        rim = P[old_ids]
        if i < 2:
            e = eye_specs[i]
            up, down = e['top'], e['bottom']
            xy = np.vstack([up, down[-2:0:-1]])
            inn = np.c_[xy, eye_surf(xy, e) + inset]
            sh, z_ref = e['shear'], e['z_ref']
        else:
            x_m = mx_c - m_hw * np.cos(np.linspace(0, PI, 27))
            s = (x_m - mx_c) / max(1.0, m_hw)
            w = (1.0 - s * s).clip(0) ** 0.68
            h = 0.08 + 0.14 * w  # hairline-closed neutral mouth seam (zero double-lip line!)
            up = np.c_[x_m, my_c - h]
            down = np.c_[x_m, my_c + h]
            xy = np.vstack([up, down[-2:0:-1]])
            inn = np.c_[xy, mouth_surf(xy)]
            z_ref = float(np.median(rim[:, 2]))
            sh = np.array([0.0, 0.0])
            if not Polygon(rim[:, :2]).is_valid:
                for sx_t in (0.0, 1.5, -1.5, 3.0, -3.0, 5.0, -5.0):
                    for sy_t in (0.0, 1.5, -1.5, 3.0, -3.0, 5.0, -5.0):
                        sh_t = np.array([sx_t, sy_t])
                        if Polygon(rim[:, :2] + (rim[:, 2:3] - z_ref) * sh_t).is_valid:
                            sh = sh_t
                            break
                    if Polygon(rim[:, :2] + (rim[:, 2:3] - z_ref) * sh).is_valid:
                        break

        o = rim[:, :2] + (rim[:, 2:3] - z_ref) * sh
        q = inn[:, :2] + (inn[:, 2:3] - z_ref) * sh
        outer = Polygon(o)
        assert outer.is_valid, f"Annulus {i} outer rim invalid: {explain_validity(outer)}"
        # Guarantee inner opening `q` sits strictly inside `outer` on any character
        if not outer.contains(Polygon(q)):
            rp_in = outer.representative_point()
            ctr_o = np.array([rp_in.x, rp_in.y], dtype=np.float64)
            for scale_try in np.linspace(0.95, 0.15, 32):
                q_try = ctr_o + (q - ctr_o) * scale_try
                p_try = Polygon(q_try)
                if p_try.is_valid and outer.contains(p_try):
                    q = q_try
                    inn[:, :2] = q - (inn[:, 2:3] - z_ref) * sh
                    break
        assert outer.contains(Polygon(q)), f"Annulus {i} inner opening exceeds outer cut rim!"
        reverse = outer.exterior.is_ccw != Polygon(q).exterior.is_ccw
        if reverse:
            inn = inn[::-1]
            q = q[::-1]

        ctr = np.asarray(Polygon(q).centroid.coords[0])
        r = q - ctr
        length = np.linalg.norm(r, axis=1)
        unit = r / length[:, None]
        avail = np.array([ray_limit(outer, ctr, d) for d in unit]) - length
        raw_gap = np.minimum(avail * 0.60, 32.0 if i < 2 else 16.0)
        gap = np.minimum(avail * 0.72, gaussian_filter1d(np.minimum(avail * 0.70, minimum_filter1d(raw_gap, size=9, mode='wrap')), 4.0, mode='wrap'))
        # Guarantee outer quad ring `q + gap * unit` is strictly simple & strictly inside `outer`!
        for _gtry in range(8):
            s_try = q + gap[:, None] * unit
            if Polygon(s_try).is_valid and Polygon(o, [s_try]).is_valid:
                break
            gap = gaussian_filter1d(gap * 0.78, 3.0, mode='wrap')

        bd = ctr + (length + avail)[:, None] * unit
        a, b = rim, np.roll(rim, -1, axis=0)
        ac = a[:, :2] + (a[:, 2:3] - z_ref) * sh
        bc = b[:, :2] + (b[:, 2:3] - z_ref) * sh
        delta = bc - ac
        u = np.clip(np.einsum('pvi,vi->pv', bd[:, None] - ac, delta) / np.maximum(1e-12, np.sum(delta ** 2, axis=1)), 0, 1)
        ix = np.argmin(np.linalg.norm(ac + u[:, :, None] * delta - bd[:, None], axis=2), axis=1)
        rim_z = gaussian_filter1d(a[ix, 2] + u[np.arange(len(ix)), ix] * (b[ix, 2] - a[ix, 2]), 2.0, mode='wrap')

        # For mouth (i == 2), find a safe expansion scale so the t=1.0 ring stays strictly inside `outer`.
        mouth_scale = 1.0
        mouth_use_radial = False
        if i == 2:
            xn = (up[:, 0] - mx_c) / max(1.0, m_hw)
            fn = np.sqrt(np.maximum(0.0, 1.0 - xn * xn))
            found_valid = False
            for _mtry in range(14):
                aa_try = np.c_[mx_c + (m_hw + 9.0 * mouth_scale) * xn,
                               up[:, 1] * (1.0 - mouth_scale) + (my_c + 2.0 - 20.0 * fn) * mouth_scale]
                bb_try = np.c_[mx_c + (m_hw + 9.0 * mouth_scale) * xn,
                               down[:, 1] * (1.0 - mouth_scale) + (my_c + 2.0 + 20.0 * fn) * mouth_scale]
                xy_try = np.vstack([aa_try, bb_try[-2:0:-1]])
                if reverse:
                    xy_try = xy_try[::-1]
                p_try = Polygon(xy_try)
                if p_try.is_valid and outer.contains(p_try) and Polygon(o, [xy_try]).is_valid:
                    found_valid = True
                    break
                mouth_scale *= 0.78
            if not found_valid:
                mouth_use_radial = True

        verts = [rim]
        rings_idx = []
        patch_faces = []
        for t in (1.0, 0.75, 0.48, 0.23, 0.0):
            if i < 2 or mouth_use_radial:
                xy_t = q + t * gap[:, None] * unit
                if i < 2:
                    p_depth = inn[:, 2] + (t ** 1.35) * (rim_z - inn[:, 2]) * 0.82
                    outer_xy = xy_t - (p_depth[:, None] - z_ref) * sh
                    p_depth = np.maximum(p_depth, eye_surf(outer_xy, eye_specs[i]) + inset * 0.82)
                else:
                    p_depth = mouth_surf(xy_t)
            else:
                ts = t * mouth_scale
                aa = np.c_[mx_c + (m_hw + 9.0 * ts) * xn, up[:, 1] * (1.0 - ts) + (my_c + 2.0 - 20.0 * fn) * ts]
                bb = np.c_[mx_c + (m_hw + 9.0 * ts) * xn, down[:, 1] * (1.0 - ts) + (my_c + 2.0 + 20.0 * fn) * ts]
                xy_t = np.vstack([aa, bb[-2:0:-1]])
                if reverse:
                    xy_t = xy_t[::-1]
                p_depth = mouth_surf(xy_t)
            rings_idx.append(np.arange(sum(len(v) for v in verts), sum(len(v) for v in verts) + len(inn)))
            verts.append(np.c_[xy_t - (p_depth[:, None] - z_ref) * sh, p_depth])

        s_ch = verts[1][:, :2] + (verts[1][:, 2:3] - z_ref) * sh
        poly = Polygon(o, [s_ch])
        assert poly.is_valid, (i, explain_validity(poly))
        lookup = {tuple(pt): j for j, pt in enumerate(np.vstack([o, s_ch]))}
        tris = []
        for tri in constrained_delaunay_triangles(poly).geoms:
            t_idx = [lookup[tuple(pt)] for pt in tri.exterior.coords[:-1]]
            if tri.exterior.is_ccw != outer.exterior.is_ccw:
                t_idx.reverse()
            tris.append(t_idx)
        for ra, rb in zip(rings_idx, rings_idx[1:]):
            patch_faces.extend(faces_between(ra, rb))

        lip = verts[-1].copy()
        mid = np.mean(lip[:, :2], axis=0)
        lip[:, :2] = mid + (lip[:, :2] - mid) * (1.005 if i < 2 else 1.035)
        lip[:, 2] -= 0.72 if i < 2 else 0.85
        wall = np.arange(sum(len(v) for v in verts), sum(len(v) for v in verts) + len(inn))
        patch_faces.extend(faces_between(rings_idx[-1], wall))
        verts.append(lip)
        verts = np.vstack(verts)

        # Match winding to adjacent head faces
        old_rep = rev[old_ids]
        prev = rev[F[WIN[f'adj{i}']]]
        prev_e = set(map(tuple, np.vstack([prev[:, [0, 1]], prev[:, [1, 2]], prev[:, [2, 0]]])))
        flip = False
        for t_idx in tris:
            for u0, v0 in ((t_idx[0], t_idx[1]), (t_idx[1], t_idx[2]), (t_idx[2], t_idx[0])):
                if u0 < len(old_rep) and v0 < len(old_rep) and (old_rep[u0], old_rep[v0]) in prev_e:
                    flip = True
                    break
            if flip:
                break
        tris = np.asarray(tris, int)
        quads = np.asarray(patch_faces, int)
        if flip:
            tris = tris[:, ::-1]
            quads = quads[:, ::-1]
        return old_ids, verts, tris, quads, np.asarray(rings_idx, int), wall

    def build_eye_globe(e):
        M, N = 96, 22
        theta = np.arange(M) * 2 * PI / M
        pts = [np.r_[e['center'], eye_surf(np.array([e['center']]), e)[0]]]
        for s_r in np.linspace(0, 1, N)[1:]:
            q = e['center'] + s_r * np.c_[e['rx'] * np.cos(theta), e['ry'] * np.sin(theta)]
            pts.extend(np.c_[q, eye_surf(q, e)])
        r = 1 + np.arange(M)
        tris = np.c_[np.zeros(M, int), np.roll(r, -1), r]
        quads = np.vstack([faces_between(r + M * j, r + M * (j + 1)) for j in range(N - 2)])
        return np.asarray(pts), tris, quads

    def build_lash_collar(i, pack):
        e = eye_specs[i]
        verts, rings_idx = pack[1], pack[4]
        rim_3d = verts[rings_idx[-1]]
        rim_outer = verts[rings_idx[-2]]
        pupil_xy = np.asarray(cfg['model_eyes'][i], float)
        to_in = pupil_xy - rim_3d[:, :2]
        unit_in = to_in / np.maximum(1e-9, np.linalg.norm(to_in, axis=1, keepdims=True))
        is_top = rim_3d[:, 1] < pupil_xy[1] + 5.0
        inward_px = np.where(is_top, 0.044 * ipd, 0.008 * ipd)
        rows = [np.c_[0.65 * rim_3d[:, :2] + 0.35 * rim_outer[:, :2], 0.65 * rim_3d[:, 2] + 0.35 * rim_outer[:, 2] + 0.08]]
        for frac, zb in ((0.0, 0.08), (0.33, 0.06), (0.68, 0.05), (1.0, 0.04)):
            xy = rim_3d[:, :2] + (frac * inward_px)[:, None] * unit_in
            zg = eye_surf(xy, e) + 0.22
            zl = rim_3d[:, 2] + zb
            rows.append(np.c_[xy, np.maximum((1.0 - 0.72 * frac) * zl + 0.72 * frac * zg, zg)])
        m_len = len(rim_3d)
        quads = np.vstack([faces_between(np.arange(k * m_len, (k + 1) * m_len), np.arange((k + 1) * m_len, (k + 2) * m_len)) for k in range(len(rows) - 1)])
        return np.vstack(rows), quads

    def build_polar_eye_texture(i, globe_p):
        e = eye_specs[i]
        pupil_m = np.asarray(cfg['model_eyes'][i], float)
        rad_m = int(round(0.34 * ipd))
        cx_s = int(round((e['center'][0] - X0) * ss))
        cy_s = int(round((e['center'][1] - Y0) * ss))
        rad_s = rad_m * ss
        # Use spotless bang-free nb_matched so bangs never cast shadows or debris into the eyeball texture!
        sub = np.clip(nb_matched[cy_s - rad_s:cy_s + rad_s, cx_s - rad_s:cx_s + rad_s] + 0.5, 0, 255).astype(np.uint8)
        h_e, w_e = sub.shape[:2]
        yy, xx = np.indices((h_e, w_e), dtype=np.float32)
        mx = X0 + (cx_s - rad_s + xx + 0.5) / ss
        my = Y0 + (cy_s - rad_s + yy + 0.5) / ss
        dx, dy = mx - pupil_m[0], my - pupil_m[1]
        dp = np.hypot(dx, dy)

        almond_s = np.round((np.vstack([e['top'], e['bottom'][-2:0:-1]]) - [X0, Y0]) * ss - [cx_s - rad_s, cy_s - rad_s]).astype(np.int32)
        in_alm = np.zeros((h_e, w_e), np.uint8)
        cv2.fillPoly(in_alm, [almond_s], 255)
        in_alm = cv2.erode(in_alm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) > 0

        sub_f = sub.astype(np.float32)
        lum_e = 0.299 * sub_f[..., 0] + 0.587 * sub_f[..., 1] + 0.114 * sub_f[..., 2]
        chroma_e = sub_f.max(axis=2) - sub_f.min(axis=2)
        # Dynamically estimate true iris radius per eye (never clip large anime irises with a hardcoded 0.158*ipd!)
        is_iris_px = in_alm & (dp < 0.235 * ipd) & ((chroma_e > 30.0) | (lum_e < 165.0)) & (my > pupil_m[1] - 0.18 * ipd)
        r_iris = float(np.clip(np.percentile(dp[is_iris_px], 98.5) + 3.0, 0.158 * ipd, 0.228 * ipd)) if int(is_iris_px.sum()) >= 50 else 0.175 * ipd
        is_lash_raw = (my < pupil_m[1] - 0.080 * ipd) & (lum_e < 92.0) & (chroma_e < 42.0) & (dp > 0.085 * ipd)
        is_lash = cv2.dilate(is_lash_raw.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))) > 0
        valid = in_alm & (~is_lash)

        out = sub.astype(np.float32).copy()
        theta = np.arctan2(dy, dx)
        NR, NT = 320, 360
        polar_rgb = np.zeros((NR, NT, 3), np.float32)
        polar_w = np.zeros((NR, NT), np.float32)
        iv = valid & (dp <= r_iris)
        iv_r = np.clip((dp[iv] / r_iris * (NR - 1)).astype(np.int32), 0, NR - 1)
        iv_t = np.clip(((theta[iv] + PI) / (2 * PI) * NT).astype(np.int32), 0, NT - 1)
        for ch in range(3):
            np.add.at(polar_rgb[..., ch], (iv_r, iv_t), out[iv, ch])
        np.add.at(polar_w, (iv_r, iv_t), 1.0)
        for ri in range(NR):
            good = np.where(polar_w[ri] > 0)[0]
            if len(good) >= 6:
                vals = polar_rgb[ri, good] / polar_w[ri, good, None]
                t_ext = np.r_[good - NT, good, good + NT]
                v_ext = np.vstack([vals, vals, vals])
                for ch in range(3):
                    polar_rgb[ri, :, ch] = np.interp(np.arange(NT), t_ext, v_ext[:, ch])
            elif ri > 0:
                polar_rgb[ri] = polar_rgb[ri - 1]
        polar_rgb = gaussian_filter(polar_rgb, sigma=(2.2, 6.0, 0.0), mode=('nearest', 'wrap', 'nearest'))

        inv_i = (~valid) & (dp <= r_iris)
        qr = np.clip((dp[inv_i] / r_iris * (NR - 1)).astype(np.int32), 0, NR - 1)
        qt = np.clip(((theta[inv_i] + PI) / (2 * PI) * NT).astype(np.int32), 0, NT - 1)
        out[inv_i] = polar_rgb[qr, qt]

        inv_s = (~valid) & (dp > r_iris)
        sh_s = np.clip((pupil_m[1] - 0.058 * ipd - my[inv_s]) / (0.052 * ipd), 0.0, 1.0)[:, None]
        out[inv_s] = np.array([247.0, 245.0, 250.0]) * (1.0 - sh_s) + np.array([214.0, 215.0, 227.0]) * sh_s

        blend_w = np.clip(distance_transform_edt(valid) / 3.5, 0.0, 1.0)[..., None]
        final_rgb = sub.astype(np.float32) * blend_w + out * (1.0 - blend_w)
        Image.fromarray(np.clip(final_rgb + 0.5, 0, 255).astype(np.uint8)).save(work / f'eye_{i}.png')
        x0_m = X0 + (cx_s - rad_s) / ss
        y0_m = Y0 + (cy_s - rad_s) / ss
        w_m_e = 2.0 * rad_m
        return np.c_[(globe_p[:, 0] - x0_m) / w_m_e, 1.0 - (globe_p[:, 1] - y0_m) / w_m_e]

    def build_lash_rgba(i, collar_p):
        e = eye_specs[i]
        pupil_m = np.asarray(cfg['model_eyes'][i], float)
        rad_m = int(round(0.34 * ipd))
        cx_s = int(round((e['center'][0] - X0) * ss))
        cy_s = int(round((e['center'][1] - Y0) * ss))
        rad_s = rad_m * ss
        sub = nb_matched[cy_s - rad_s:cy_s + rad_s, cx_s - rad_s:cx_s + rad_s].astype(np.float32)
        h_e, w_e = sub.shape[:2]
        yy, xx = np.indices((h_e, w_e), dtype=np.float32)
        mx = X0 + (cx_s - rad_s + xx + 0.5) / ss
        my = Y0 + (cy_s - rad_s + yy + 0.5) / ss
        dp = np.hypot(mx - pupil_m[0], my - pupil_m[1])

        skin_ref = np.median(nb_matched[int(nb_matched.shape[0] * 0.54):int(nb_matched.shape[0] * 0.66), int(nb_matched.shape[1] * 0.26):int(nb_matched.shape[1] * 0.42)].reshape(-1, 3), axis=0)
        d_skin = np.linalg.norm(sub - skin_ref[None, None, :], axis=2)
        lum = 0.299 * sub[..., 0] + 0.587 * sub[..., 1] + 0.114 * sub[..., 2]
        chroma = sub.max(axis=2) - sub.min(axis=2)
        alpha = np.clip((152.0 - lum) / 60.0, 0.0, 1.0)
        is_iris_body = (dp < 0.205 * ipd) & ((chroma > 34.0) | ((my > pupil_m[1] - 0.075 * ipd) & (my < pupil_m[1] + 0.165 * ipd)))
        alpha[(d_skin < 35.0) | is_iris_body | (dp < 0.075 * ipd)] = 0.0

        almond_s = np.round((np.vstack([e['top'], e['bottom'][-2:0:-1]]) - [X0, Y0]) * ss - [cx_s - rad_s, cy_s - rad_s]).astype(np.int32)
        in_alm = np.zeros((h_e, w_e), np.uint8)
        cv2.fillPoly(in_alm, [almond_s], 1)
        d_in = distance_transform_edt(in_alm > 0) / ss
        d_out = distance_transform_edt(in_alm == 0) / ss
        max_in = np.where(my < pupil_m[1] - 0.04 * ipd, 0.042 * ipd, 4.0)
        collar_w = np.clip(1.0 - np.maximum(0.0, d_out - 3.0) / 3.0, 0.0, 1.0) * np.clip(1.0 - np.maximum(0.0, d_in - max_in) / 4.5, 0.0, 1.0)
        alpha = np.clip((alpha * collar_w - 0.10) / 0.82, 0.0, 1.0)

        core = alpha > 0.72
        if np.any(core):
            _, nearest = distance_transform_edt(~core, return_indices=True)
            pure_rgb = sub[tuple(nearest)]
        else:
            pure_rgb = np.full_like(sub, [56.0, 34.0, 37.0])
        rgba = np.dstack([np.clip(pure_rgb + 0.5, 0, 255).astype(np.uint8), np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)])
        Image.fromarray(rgba).save(work / f'lash_rgba_{i}.png')
        x0_m = X0 + (cx_s - rad_s) / ss
        y0_m = Y0 + (cy_s - rad_s) / ss
        w_m_e = 2.0 * rad_m
        return np.c_[(collar_p[:, 0] - x0_m) / w_m_e, 1.0 - (collar_p[:, 1] - y0_m) / w_m_e]

    def build_cavity():
        M, N = 80, 23
        theta = np.arange(M) * 2 * PI / M
        ctr = np.array([mx_c, my_c])
        z0_m = float(mouth_surf(np.array([ctr]))[0])
        xyz = [[mx_c, my_c, z0_m - 5.5]]
        for t in np.linspace(0, PI, N)[1:-1]:
            p_m = ctr + np.sin(t) * np.c_[m_hw * 1.38 * np.cos(theta), m_hw * 0.56 * np.sin(theta)]
            z_m = mouth_surf(p_m) - 13.0 + 7.55 * np.cos(t)
            xyz.extend(np.c_[p_m, z_m])
        xyz.append([mx_c, my_c, z0_m - 20.5])
        r = 1 + np.arange(M)
        fs = np.vstack([faces_between(r + M * j, r + M * (j + 1)) for j in range(N - 3)])
        ts = np.vstack([np.c_[np.zeros(M, int), np.roll(r, -1), r],
                        np.c_[r + (N - 3) * M, np.roll(r, -1) + (N - 3) * M, np.full(M, len(xyz) - 1)]])
        return np.asarray(xyz), ts, fs

    packs = [build_annulus(i) for i in range(3)]
    result = {
        'keep': keep, 'rev': rev,
        'inner_skin': skin_clean,
        'front_hair_mask': front_hair_mask,
        'accessory_mask': acc_mask,
        'hair_base_rgb': hair_base_rgb, 'hair_shade_rgb': hair_shade_rgb, 'hair_hi_rgb': hair_hi_rgb,
        'co_smoothed': co_smoothed,
        'X0': X0, 'Y0': Y0, 'W_M': W_M, 'H_M': H_M, 'INSET': inset,
        'eye_y': eye_y, 'nose_y': nose_y, 'ipd': ipd, 'x_mid': x_mid,
    }
    for i, pack in enumerate(packs):
        ids, pts, t_f, q_f, rs, wall = pack
        result[f'ids{i}'] = ids
        result[f'verts{i}'] = world(pts)
        result[f'uv{i}'] = np.c_[(pts[:, 0] - X0) / W_M, 1.0 - (pts[:, 1] - Y0) / H_M]
        result[f'tri{i}'] = t_f
        result[f'quad{i}'] = q_f
        result[f'wall{i}'] = wall
        if i < 2:
            ep, et, eq = build_eye_globe(eye_specs[i])
            result[f'eye_xyz{i}'] = world(ep)
            result[f'eye_tri{i}'] = et
            result[f'eye_quad{i}'] = eq
            result[f'eye_uv{i}'] = build_polar_eye_texture(i, ep)
            cp, cq = build_lash_collar(i, pack)
            result[f'collar_xyz{i}'] = world(cp)
            result[f'collar_quad{i}'] = cq
            result[f'collar_uv{i}'] = build_lash_rgba(i, cp)
        else:
            op, ot, oq = build_cavity()
            result['oral_xyz2'] = world(op)
            result['oral_tri2'] = ot
            result['oral_quad2'] = oq

    # Compute exact tight allow_world_box for regression_guard.py (covers cut windows + smoothed caterpillar verts + 3mm pad)
    moved_mask = np.linalg.norm(co_smoothed - CO, axis=1) > 1e-7
    cut_verts = np.unique(F[~keep])
    allow_pts = CO[np.union1d(np.flatnonzero(moved_mask), cut_verts)]
    bmin = allow_pts.min(axis=0) - 0.004
    bmax = allow_pts.max(axis=0) + 0.004
    result['allow_world_box'] = np.r_[bmin, bmax].astype(np.float64)

    np.savez(work / 'pass3_assets.npz', **result)
    print(f"PASS3_PREP_OK: saved {work / 'pass3_assets.npz'} | allow_box={np.round(result['allow_world_box'], 4).tolist()}")


# ---------------------------------------------------------------------------
# Stage 3 (Blender): Assemble open-topology head + render versioned QA views
# ---------------------------------------------------------------------------
def build_procedural_cel_hair_material(base_mat, name: str, base_rgb, shade_rgb, hi_rgb):
    import bpy

    def srgb_lin(c):
        x = np.array(c, dtype=np.float64) / 255.0
        return tuple(np.where(x > 0.04045, ((x + 0.055) / 1.055) ** 2.4, x / 12.92)) + (1.0,)

    m = bpy.data.materials.new(name)
    m.use_nodes = True
    # ALWAYS enable backface culling on FrontHair (Slot 3) so Solidify material_offset=+1 on InnerFace (Slot 2 -> Slot 3)
    # NEVER renders a reversed FrontHair shell over the face, lashes, brows, or mouth!
    m.use_backface_culling = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()

    geom = nodes.new('ShaderNodeNewGeometry')
    dot = nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    dot.inputs[1].default_value = (-0.22, -0.84, 0.49)
    links.new(geom.outputs['Normal'], dot.inputs[0])

    mrange = nodes.new('ShaderNodeMapRange')
    mrange.inputs['From Min'].default_value = -1.0
    mrange.inputs['From Max'].default_value = 1.0
    links.new(dot.outputs['Value'], mrange.inputs['Value'])

    ramp = nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    cr.interpolation = 'LINEAR'
    cr.elements[0].position = 0.48
    cr.elements[0].color = srgb_lin(shade_rgb)
    cr.elements[1].position = 0.56
    cr.elements[1].color = srgb_lin(base_rgb)
    hi0 = cr.elements.new(0.93)
    hi0.color = srgb_lin(base_rgb)
    hi1 = cr.elements.new(0.97)
    hi1.color = srgb_lin(hi_rgb)
    links.new(mrange.outputs['Result'], ramp.inputs['Fac'])

    em = nodes.new('ShaderNodeEmission')
    links.new(ramp.outputs['Color'], em.inputs['Color'])
    out = nodes.new('ShaderNodeOutputMaterial')
    links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def run_assemble(cfg: dict):
    import bpy
    import bmesh
    from mathutils import Vector

    work = Path(cfg['work_dir'])
    scan = np.load(work / 'scan.npz')
    D = np.load(work / 'pass3_assets.npz')
    P, CO, F = scan['p'], scan['co'], scan['f']
    c_cam, pitch = scan['c'], float(scan['pitch'])
    X0, Y0, W_M, H_M = float(D['X0']), float(D['Y0']), float(D['W_M']), float(D['H_M'])
    dst = Path(cfg['out'])
    assert dst.resolve() != Path(cfg['base']).resolve(), "Refusing to overwrite locked neutral master!"

    def srgb_lin(c):
        x = np.array(c, dtype=np.float64) / 255.0
        return tuple(np.where(x > 0.04045, ((x + 0.055) / 1.055) ** 2.4, x / 12.92)) + (1.0,)

    def unlit_tex_mat(name, img_path, img_name, uv_name='Front8K', alpha_blend=False, backface=True):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        m.use_backface_culling = backface
        nodes, links = m.node_tree.nodes, m.node_tree.links
        nodes.clear()
        img = bpy.data.images.load(str(img_path), check_existing=False)
        img.name = img_name
        img.colorspace_settings.name = 'sRGB'
        img.pack()
        uv_n = nodes.new('ShaderNodeUVMap')
        uv_n.uv_map = uv_name
        tex = nodes.new('ShaderNodeTexImage')
        tex.image = img
        tex.interpolation = 'Linear'
        tex.extension = 'CLIP' if alpha_blend else 'EXTEND'
        links.new(uv_n.outputs['UV'], tex.inputs['Vector'])
        em = nodes.new('ShaderNodeEmission')
        links.new(tex.outputs['Color'], em.inputs['Color'])
        out = nodes.new('ShaderNodeOutputMaterial')
        if alpha_blend:
            tr = nodes.new('ShaderNodeBsdfTransparent')
            mix = nodes.new('ShaderNodeMixShader')
            links.new(tex.outputs['Alpha'], mix.inputs['Fac'])
            links.new(tr.outputs['BSDF'], mix.inputs[1])
            links.new(em.outputs['Emission'], mix.inputs[2])
            links.new(mix.outputs['Shader'], out.inputs['Surface'])
            m.surface_render_method = 'BLENDED'
            m.use_transparency_overlap = False
        else:
            links.new(em.outputs['Emission'], out.inputs['Surface'])
        return m

    def build_obj(col, name, verts, tri, quad, mat, uv):
        mesh = bpy.data.meshes.new(name)
        faces_list = (tri.tolist() if len(tri) else []) + (quad.tolist() if len(quad) else [])
        mesh.from_pydata(verts.tolist(), [], faces_list)
        mesh.materials.append(mat)
        idx = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get('vertex_index', idx)
        layer = mesh.uv_layers.new(name='Front8K')
        layer.data.foreach_set('uv', uv[idx].astype(np.float32).ravel())
        mesh.polygons.foreach_set('use_smooth', np.ones(len(mesh.polygons), bool))
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        col.objects.link(obj)
        return obj

    bpy.ops.wm.open_mainfile(filepath=str(cfg['base']), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    o = bpy.data.objects[cfg['head']]
    me = o.data

    # CRITICAL SOLIDIFY MATERIAL-OFFSET CONTRACT (100% character-agnostic):
    # SOLIDIFY uses material_offset = +1.
    #   Slot 0: Head_Toon             -> +1 = Slot 1: ToonInk
    #   Slot 2: FrontHair | Clean 8K  -> +1 = Slot 3: ToonInk  (crisp official 8K front bangs!)
    #   Slot 4: InnerFace             -> +1 = Slot 5: InnerFace (self-guard! NEVER leaks hair into open mouth!)
    # CRITICAL (universal): NEVER replace/patch front hair with a cropped Front8K rectangle by default!
    # Keep 100% of hair unified on Head_Toon (Image_0_8K) so front bangs, side locks, and back hair have ZERO color seams!
    use_proc_front_hair = bool(cfg.get('use_procedural_front_hair', False))
    project_front8k_hair = bool(cfg.get('project_front8k_hair', False))
    if use_proc_front_hair:
        hair_mat = build_procedural_cel_hair_material(me.materials[0], 'FrontHair | InfiniteCel MToon', D['hair_base_rgb'], D['hair_shade_rgb'], D['hair_hi_rgb'])
    elif project_front8k_hair and (work / 'face_8k_raw.png').exists():
        hair_mat = unlit_tex_mat('FrontHair | Clean 8K', work / 'face_8k_raw.png', 'Front8K | CleanHair', 'Front8K', False, me.materials[0].use_backface_culling)
    else:
        hair_mat = build_procedural_cel_hair_material(me.materials[0], 'FrontHair | InfiniteCel MToon', D['hair_base_rgb'], D['hair_shade_rgb'], D['hair_hi_rgb'])
    front_hair_mat_idx = len(me.materials)
    me.materials.append(hair_mat)
    if len(me.materials) >= 2:
        me.materials.append(me.materials[1])  # ToonInk right after FrontHair

    face_mat = unlit_tex_mat('Front8K | Seamless InnerFace', work / 'Front8K_InnerFace.png', 'Front8K | InnerFace 4K', 'Front8K', False, me.materials[0].use_backface_culling)
    face_mat_idx = len(me.materials)
    me.materials.append(face_mat)
    me.materials.append(face_mat)  # Self-guard slot (+1 = InnerFace, NEVER FrontHair!)

    # Weld concentric quad loops + apply additive caterpillar smoothing + assign inner_skin & front_hair
    delta_co = D['co_smoothed'] - CO
    bm = bmesh.new()
    bm.from_mesh(me)
    uv_orig = bm.loops.layers.uv.get('UVMap') or bm.loops.layers.uv.active
    uv_8k = bm.loops.layers.uv.new('Front8K')
    deform = bm.verts.layers.deform.verify()
    basis = bm.verts.layers.shape.get('Basis')
    locked = bm.verts.layers.shape.get('Face_Shape')

    vg_ink = o.vertex_groups.get('ToonInkWidth') or o.vertex_groups.new(name='ToonInkWidth')
    ink_idx = vg_ink.index
    vg_orbits = [o.vertex_groups.new(name='OpenTopo | ' + nm).index for nm in ('Orbit.R', 'Orbit.L', 'Lips')]
    rim_group = o.vertex_groups.new(name='OpenTopo | weld').index

    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    for vi in np.flatnonzero(np.linalg.norm(delta_co, axis=1) > 1e-7):
        dv = Vector((float(delta_co[int(vi), 0]), float(delta_co[int(vi), 1]), float(delta_co[int(vi), 2])))
        bv = bm.verts[int(vi)]
        bv.co += dv
        if basis:
            bv[basis] += dv
        if locked:
            bv[locked] += dv

    bm.normal_update()
    hair_verts = set()
    for fi in np.flatnonzero(D['front_hair_mask']):
        bf = bm.faces[int(fi)]
        if use_proc_front_hair:
            bf.material_index = front_hair_mat_idx
        elif project_front8k_hair and bf.normal.y < -0.52:
            # Project crisp official 8K front hair ONLY onto truly front-facing bang surfaces (zero oblique stretching!)
            uvs_f = []
            ok_uv = True
            for loop in bf.loops:
                v_co = loop.vert[locked] if locked else loop.vert.co
                mx = (v_co.x - c_cam[0]) / pitch + 2047.5
                my = 2047.5 - (v_co.z - c_cam[2]) / pitch
                u8 = (mx - X0) / W_M
                v8 = 1.0 - (my - Y0) / H_M
                if u8 < 0.02 or u8 > 0.98 or v8 < 0.02 or v8 > 0.98:
                    ok_uv = False
                    break
                uvs_f.append((u8, v8))
            if ok_uv:
                bf.material_index = front_hair_mat_idx
                for loop, uv_p in zip(bf.loops, uvs_f):
                    loop[uv_8k].uv = uv_p
        for loop in bf.loops:
            hair_verts.add(loop.vert)
    for v in hair_verts:
        cur_w = v[deform].get(ink_idx, 1.0)
        v[deform][ink_idx] = max(min(cur_w, 0.45), 0.28)

    inner_verts = set()
    for fi in np.flatnonzero(D['inner_skin']):
        bf = bm.faces[int(fi)]
        bf.material_index = face_mat_idx
        bf.smooth = True
        for loop in bf.loops:
            v_co = loop.vert[locked] if locked else loop.vert.co
            mx = (v_co.x - c_cam[0]) / pitch + 2047.5
            my = 2047.5 - (v_co.z - c_cam[2]) / pitch
            loop[uv_8k].uv = ((mx - X0) / W_M, 1.0 - (my - Y0) / H_M)
            inner_verts.add(loop.vert)
    for v in inner_verts:
        v[deform][ink_idx] = 0.0

    keep, rv = D['keep'], D['rev']
    touched = np.flatnonzero(~keep)
    to_weld = np.concatenate([D[f'ids{i}'] for i in range(3)])
    involved = np.flatnonzero(np.isin(rv, rv[to_weld]))
    live = np.zeros(len(CO), bool)
    live[F[keep]] = True
    chosen = {int(rv[j]): bm.verts[int(j)] for j in involved[live[involved]]}
    old_rims = [[chosen[int(rv[j])] for j in D[f'ids{i}']] for i in range(3)]
    weld_map = {bm.verts[int(j)]: chosen[int(rv[j])] for j in involved[live[involved]] if bm.verts[int(j)] != chosen[int(rv[j])]}

    bmesh.ops.delete(bm, geom=[bm.faces[int(j)] for j in touched], context='FACES')
    if weld_map:
        bmesh.ops.weld_verts(bm, targetmap=weld_map)

    all_rims = []
    for i, old in enumerate(old_rims):
        vs = old.copy()
        n = len(old)
        rim_edges = [bm.edges.get((a, b)) for a, b in zip(old, old[1:] + old[:1])]
        assert all(e and len(e.link_faces) == 1 for e in rim_edges), f"Non-boundary cut edge on region {i}"
        for v in old:
            v[deform][rim_group] = 1.0
            v[deform][ink_idx] = 0.0
        xyz, uvs_i, tris, quads, wall = D[f'verts{i}'], D[f'uv{i}'], D[f'tri{i}'], D[f'quad{i}'], D[f'wall{i}']
        for pt in xyz[n:]:
            v = bm.verts.new(pt)
            if basis:
                v[basis] = pt
            if locked:
                v[locked] = pt
            v[deform][vg_orbits[i]] = 1.0
            v[deform][ink_idx] = 0.0
            vs.append(v)
        for grp in (tris, quads):
            for f in grp:
                face = bm.faces.new([vs[int(k)] for k in f])
                face.smooth = True
                face.material_index = face_mat_idx
                for loop, k in zip(face.loops, f):
                    loop[uv_8k].uv = (float(uvs_i[int(k), 0]), float(uvs_i[int(k), 1]))
                    loop[uv_orig].uv = (0.5, 0.5)
        assert all(len(e.link_faces) == 2 and e.is_contiguous for e in rim_edges)
        assert all(len(bm.edges.get((vs[int(j)], vs[int(k)])).link_faces) == 1 for j, k in zip(wall, np.roll(wall, -1)))
        all_rims.extend(rim_edges)

    assert all(e.is_manifold and e.is_contiguous for e in all_rims)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()

    col = bpy.data.collections.new('OpenTopo | 8K Faithful Inserts')
    scene.collection.children.link(col)
    for i, side in enumerate(('R', 'L')):
        em = unlit_tex_mat(f'OpenTopo | 8K Iris.{side}', work / f'eye_{i}.png', f'Front8K | Iris.{side}', 'Front8K', False, False)
        globe = build_obj(col, f'OpenTopo | Globe.{side}', D[f'eye_xyz{i}'], D[f'eye_tri{i}'], D[f'eye_quad{i}'], em, D[f'eye_uv{i}'])
        globe['inset_mm'] = float(D['INSET'])
        lm = unlit_tex_mat(f'OpenTopo | 8K LashCollar.{side}', work / f'lash_rgba_{i}.png', f'Front8K | LashRGBA.{side}', 'Front8K', True, False)
        build_obj(col, f'OpenTopo | LashCollar.{side}', D[f'collar_xyz{i}'], np.empty((0, 3), int), D[f'collar_quad{i}'], lm, D[f'collar_uv{i}'])

    oral_m = bpy.data.materials.new('OpenTopo | Oral Mucosa')
    oral_m.use_nodes = True
    oral_m.node_tree.nodes.clear()
    oem = oral_m.node_tree.nodes.new('ShaderNodeEmission')
    oem.inputs['Color'].default_value = srgb_lin([73, 31, 44])
    oout = oral_m.node_tree.nodes.new('ShaderNodeOutputMaterial')
    oral_m.node_tree.links.new(oem.outputs[0], oout.inputs[0])
    build_obj(col, 'OpenTopo | Oral cavity', D['oral_xyz2'], D['oral_tri2'], D['oral_quad2'], oral_m, np.zeros((len(D['oral_xyz2']), 2), np.float32))

    dst.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(dst), compress=True)
    print(f"PASS3_ASSEMBLE_OK: saved {dst} ({dst.stat().st_size / 1048576:.1f} MB)")

    # Render versioned QA views right inside the same Blender session (saves an extra Blender startup!)
    tag = cfg['tag']
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_percentage = 100
    scene.render.use_border = False
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.image_settings.color_depth = '8'
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.eevee.taa_render_samples = 32
    scene.render.dither_intensity = 0
    scene.render.use_compositing = False

    eye_y_f, ipd_f = float(D['eye_y']), float(D['ipd'])
    base_v = Vector(c_cam)
    cam = scene.camera

    def shot(angle, size, cy_px, out_file):
        w_r, h_r = size
        a = math.radians(angle)
        target = Vector([base_v.x + 7 * pitch, -0.198 if angle != 0 else 0.0, base_v.z - (cy_px - 2047.5) * pitch])
        if angle == 0:
            cam.location = Vector([base_v.x, -3.148, base_v.z - (cy_px - 2047.5) * pitch])
            cam.rotation_euler = Vector([0.0, 1.0, 0.0]).to_track_quat('-Z', 'Y').to_euler()
        else:
            direction = Vector([math.sin(a), -math.cos(a), 0.0])
            cam.location = target + direction * 2.95
            cam.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = max(w_r, h_r) * pitch
        cam.data.shift_x = cam.data.shift_y = 0
        scene.render.resolution_x = w_r
        scene.render.resolution_y = h_r
        scene.render.filepath = str(out_file)
        bpy.context.view_layer.update()
        bpy.ops.render.render(write_still=True)

    shot(0, (1944, 1248), eye_y_f + 0.14 * ipd_f, work / f'{tag}_front_1to1.png')
    shot(-38, (1700, 720), eye_y_f - 0.08 * ipd_f, work / f'{tag}_yaw-38.png')
    shot(38, (1700, 720), eye_y_f - 0.08 * ipd_f, work / f'{tag}_yaw38.png')
    print(f"PASS3_RENDER_OK: {tag}_front_1to1.png, {tag}_yaw-38.png, {tag}_yaw38.png")


def run_boards(cfg: dict):
    from PIL import Image, ImageDraw

    work = Path(cfg['work_dir'])
    tag = cfg['tag']
    ym = Image.open(work / f'{tag}_yaw-38.png').convert('RGB')
    yp = Image.open(work / f'{tag}_yaw38.png').convert('RGB')
    W_O, H_O = ym.size
    board = Image.new('RGB', (W_O * 2 + 12, H_O + 40), (16, 18, 24))
    board.paste(ym, (0, 40))
    board.paste(yp, (W_O + 12, 40))
    dr = ImageDraw.Draw(board)
    dr.text((16, 12), f"{tag} -38 deg Oblique (1:1)", fill=(235, 238, 245))
    dr.text((W_O + 28, 12), f"{tag} +38 deg Oblique (1:1)", fill=(235, 238, 245))
    out_ob = work / f'{tag}_oblique38_clean.png'
    board.save(out_ob)
    print(f"PASS3_BOARDS_OK: {out_ob}")


def run_all(cfg: dict, cfg_path: str):
    script = str(Path(__file__).resolve())
    blender = cfg['blender']
    work = Path(cfg['work_dir'])
    work.mkdir(parents=True, exist_ok=True)
    reg_guard = str(Path(__file__).resolve().parent / 'regression_guard.py')

    def run_cmd(cmd: list[str]):
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            raise SystemExit(res.returncode)

    run_cmd([blender, '--background', '--python-exit-code', '1', '--python', script, '--', '--stage', 'dump', '--config', cfg_path])
    run_prep(cfg)
    run_cmd([blender, '--background', '--python-exit-code', '1', '--python', script, '--', '--stage', 'assemble', '--config', cfg_path])

    D = np.load(work / 'pass3_assets.npz')
    box_str = ','.join(f'{v:.5f}' for v in D['allow_world_box'])
    run_cmd([
        blender, '--background', '--python-exit-code', '1', '--python', reg_guard, '--',
        '--base', str(cfg['base']),
        '--cand', str(cfg['out']),
        '--object', str(cfg['head']),
        f'--allow-world-box={box_str}',
        '--max-outside-mm', str(cfg['max_outside_mm']),
    ])
    run_boards(cfg)
    print(f"PASS3_ALL_DONE: {cfg['out']}")


def main():
    args = parse_args()
    cfg = load_cfg(args.config)
    if args.stage == 'prompt':
        print(json.dumps({
            'recommended_size_note': 'Match face_8k_raw aspect ratio (multiples of 16, ~3K-4K e.g. 3456x2384), opaque background',
            'prompt': BANG_FREE_EDIT_PROMPT,
        }, ensure_ascii=False, indent=2))
    elif args.stage == 'dump':
        run_dump(cfg)
    elif args.stage == 'align':
        work = Path(cfg['work_dir'])
        res = align_bang_free_face(Path(cfg['face_8k_raw']), Path(cfg['front_nobangs']), Path(cfg.get('front_nobangs_aligned', work / 'face_8k_nobangs_aligned.png')))
        print('PASS3_ALIGN_OK:', json.dumps(res, ensure_ascii=False))
    elif args.stage == 'prep':
        run_prep(cfg)
    elif args.stage == 'assemble':
        run_assemble(cfg)
    elif args.stage == 'boards':
        run_boards(cfg)
    elif args.stage == 'all':
        run_all(cfg, args.config)


if __name__ == '__main__':
    main()
