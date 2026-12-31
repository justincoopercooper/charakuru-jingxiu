"""Pass 4 Standalone Universal Expressions CLI (VRoid/Mihoyo Topology Upgrade + Tangential Slide + Watertight 3D Lips).

Runs seamlessly from system Python (auto-spawns Blender + composes 6-view & 15-expression QA boards):
    python scripts/pass4_expressions.py --config <pass3_job.json> [--out-blend <path>] [--boards]
    python scripts/pass4_expressions.py --config <pass3_job.json> --no-render

Universal, character-agnostic pipeline starting from any Pass 3 Open-Topology head:
  1. Shallow-curvature VRoid/Mihoyo recessed cornea (Globe.R/L, 2.85 mm chord clearance) -> ZERO forward shelf
     protrusion, ZERO side-view holes at +/-60 deg & +/-90 deg, ZERO iris clipping at 0..100% blink.
  2. Welded 92-vert dark eyelid-thickness inner seal ring on Orbit.R/L + LashCollar behind-seam tuck (-0.14 mm)
     on closed modes -> sleek fine anime closed-eye linework with zero outer-corner double stacking.
  3. Auto-detected lash top / eyelid crease / brow curves from Front8K_InnerFace.png + welded-rep UV-seam
     deformation + V5 relaxed closed-eye arc & outer-wing glide + C2 quintic skin stretch.
  4. Watertight 3D inward-rolled vermilion lips (3 rings, ~3.45 mm) welded directly to a deep shaded oral pocket
     (boundary_edges=0) + tucked 3D curved UpperTeeth & Rosy Tongue + anatomical 3D jaw-arc visemes.
  5. Writes BOTH atomic part keys (blink_L/R, happy_eye_L/R, brow_*, *_mouth) AND VRM 1.0 convenience keys
     (blink, blinkLeft, blinkRight, happy_soft, happy_closed, sad, angry, surprised, aa, ih, ou, ee, oh) with
     exact 0.000000 mm round-trip reset verification.
"""
from __future__ import annotations
import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path
import numpy as np

PI = math.pi
DEFAULT_BLENDER = r'E:\steam\steamapps\common\Blender\blender.exe'

def srgb_to_linear(rgb_255):
    x = np.asarray(rgb_255, dtype=np.float64) / 255.0
    lin = np.where(x > 0.04045, ((x + 0.055) / 1.055) ** 2.4, x / 12.92)
    return (float(lin[0]), float(lin[1]), float(lin[2]), 1.0)


def smoothstep5(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    return t * t * t * (10.0 + t * (-15.0 + 6.0 * t))


def gaussian1d_np(arr: np.ndarray, sigma: float, mode: str = 'nearest') -> np.ndarray:
    """Pure-NumPy 1D Gaussian filter (zero SciPy dependency inside Blender Python!)."""
    if sigma <= 0.1 or len(arr) <= 1:
        return arr.copy()
    rad = max(1, int(math.ceil(3.0 * sigma)))
    x = np.arange(-rad, rad + 1, dtype=np.float64)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    k /= k.sum()
    if mode == 'wrap':
        pad = np.concatenate([arr[-rad:], arr, arr[:rad]])
    else:
        pad = np.pad(arr, rad, mode='edge')
    return np.convolve(pad, k, mode='valid')


def load_image_rgb(path: Path) -> np.ndarray:
    """Load RGB uint8 image inside Blender via bpy.data.images WITHOUT touching existing scene images."""
    import bpy
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size[0], img.size[1]
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    # Blender stores bottom-to-top; flip vertically to top-to-bottom standard image coords!
    arr = (px.reshape(h, w, 4)[::-1, :, :3] * 255.0).clip(0, 255).astype(np.uint8)
    bpy.data.images.remove(img)
    return arr


def fit_quad_2d(xy: np.ndarray, z: np.ndarray, ctr: np.ndarray, scale: float = 500.0) -> np.ndarray:
    q = (xy - ctr) / scale
    A = np.c_[np.ones(len(q)), q[:, 0], q[:, 1], q[:, 0] ** 2, q[:, 0] * q[:, 1], q[:, 1] ** 2]
    coef, *_ = np.linalg.lstsq(A, z, rcond=None)
    return coef


def eval_quad_2d(xy: np.ndarray, ctr: np.ndarray, coef: np.ndarray, scale: float = 500.0) -> np.ndarray:
    q = (xy - ctr) / scale
    A = np.c_[np.ones(len(q)), q[:, 0], q[:, 1], q[:, 0] ** 2, q[:, 0] * q[:, 1], q[:, 1] ** 2]
    return A @ coef


def make_unlit_color_mat(name: str, rgb_255, backface: bool = False):
    import bpy
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = backface
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    em = nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = srgb_to_linear(rgb_255)
    out = nodes.new('ShaderNodeOutputMaterial')
    links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def make_depth_shaded_oral_mat(name: str, front_rgb, deep_rgb, y_front: float, y_deep: float):
    """Unlit anime oral pocket material: warm rose near lips smoothly darkening deeper in mouth."""
    import bpy
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()

    geom = nodes.new('ShaderNodeNewGeometry')
    sep = nodes.new('ShaderNodeSeparateXYZ')
    links.new(geom.outputs['Position'], sep.inputs['Vector'])

    mr = nodes.new('ShaderNodeMapRange')
    mr.clamp = True
    mr.inputs['From Min'].default_value = float(y_front)
    mr.inputs['From Max'].default_value = float(y_deep)
    links.new(sep.outputs['Y'], mr.inputs['Value'])

    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = srgb_to_linear(front_rgb)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = srgb_to_linear(deep_rgb)
    links.new(mr.outputs['Result'], ramp.inputs['Fac'])

    em = nodes.new('ShaderNodeEmission')
    links.new(ramp.outputs['Color'], em.inputs['Color'])
    out = nodes.new('ShaderNodeOutputMaterial')
    links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def make_cel_grad_z_mat(name: str, bot_rgb, top_rgb, z_bot: float, z_top: float, backface: bool = False):
    """Unlit soft vertical gradient material (for anime teeth gum-line & rosy tongue)."""
    import bpy
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = backface
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()

    texc = nodes.new('ShaderNodeTexCoord')
    sep = nodes.new('ShaderNodeSeparateXYZ')
    links.new(texc.outputs['Object'], sep.inputs['Vector'])

    mr = nodes.new('ShaderNodeMapRange')
    mr.clamp = True
    mr.inputs['From Min'].default_value = float(z_bot)
    mr.inputs['From Max'].default_value = float(z_top)
    links.new(sep.outputs['Z'], mr.inputs['Value'])

    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = srgb_to_linear(bot_rgb)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = srgb_to_linear(top_rgb)
    links.new(mr.outputs['Result'], ramp.inputs['Fac'])

    em = nodes.new('ShaderNodeEmission')
    links.new(ramp.outputs['Color'], em.inputs['Color'])
    out = nodes.new('ShaderNodeOutputMaterial')
    links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def make_lip_vermilion_mat(name: str, base_rgb, shade_rgb):
    """Soft MToon-style cel-shaded lip vermilion material so 3D lip roll catches gentle anime shading."""
    import bpy
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()

    geom = nodes.new('ShaderNodeNewGeometry')
    dot = nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    dot.inputs[1].default_value = (0.0, -0.78, 0.62)
    links.new(geom.outputs['Normal'], dot.inputs[0])

    mr = nodes.new('ShaderNodeMapRange')
    mr.clamp = True
    mr.inputs['From Min'].default_value = -0.35
    mr.inputs['From Max'].default_value = 0.65
    links.new(dot.outputs['Value'], mr.inputs['Value'])

    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.25
    ramp.color_ramp.elements[0].color = srgb_to_linear(shade_rgb)
    ramp.color_ramp.elements[1].position = 0.72
    ramp.color_ramp.elements[1].color = srgb_to_linear(base_rgb)
    links.new(mr.outputs['Result'], ramp.inputs['Fac'])

    em = nodes.new('ShaderNodeEmission')
    links.new(ramp.outputs['Color'], em.inputs['Color'])
    out = nodes.new('ShaderNodeOutputMaterial')
    links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def walk_boundary_loop(b_edges):
    """Walk a single closed loop of bmesh boundary edges -> ordered list of BMVerts."""
    adj = {}
    for e in b_edges:
        v0, v1 = e.verts[0], e.verts[1]
        adj.setdefault(v0, []).append(v1)
        adj.setdefault(v1, []).append(v0)
    start = next(iter(adj.keys()))
    loop = [start]
    prev = None
    cur = start
    while True:
        nbs = [v for v in adj[cur] if v != prev]
        if not nbs:
            break
        nxt = nbs[0]
        if nxt == start:
            break
        loop.append(nxt)
        prev, cur = cur, nxt
    return loop


def detect_eye_landmarks(
    face_img: np.ndarray,
    X0: float, Y0: float, ss: float,
    inner_rim_px: np.ndarray,
    pupil_px: np.ndarray,
    ipd: float,
    side: str,
) -> dict:
    """Auto-detect smooth per-column eye curves (y_top, y_bot, y_lash_top, y_crease, y_brow)
    directly from Front8K_InnerFace.png. 100% character-agnostic!
    """
    h_s, w_s = face_img.shape[:2]
    skin_rgb = np.median(
        face_img[int(h_s * 0.54):int(h_s * 0.66), int(w_s * 0.26):int(w_s * 0.42)].reshape(-1, 3),
        axis=0,
    ).astype(np.float32)
    lum_map = 0.299 * face_img[..., 0] + 0.587 * face_img[..., 1] + 0.114 * face_img[..., 2]
    dsk_map = np.linalg.norm(face_img.astype(np.float32) - skin_rgb[None, None, :], axis=2)

    cx, cy = float(pupil_px[0]), float(pupil_px[1])
    xmin, xmax = float(inner_rim_px[:, 0].min()), float(inner_rim_px[:, 0].max())
    N = 96
    xs = np.linspace(xmin, xmax, N)
    u = (xs - xmin) / max(1.0, xmax - xmin)

    # Split inner_rim_px into upper and lower curves cleanly using corner indices (min x, max x)
    i_left = int(np.argmin(inner_rim_px[:, 0]))
    i_right = int(np.argmax(inner_rim_px[:, 0]))
    M = len(inner_rim_px)
    # Two arcs between i_left and i_right
    arc1 = []
    k = i_left
    while True:
        arc1.append(k)
        if k == i_right:
            break
        k = (k + 1) % M
    arc2 = []
    k = i_left
    while True:
        arc2.append(k)
        if k == i_right:
            break
        k = (k - 1) % M
    p1, p2 = inner_rim_px[arc1], inner_rim_px[arc2]
    if p1[:, 1].mean() < p2[:, 1].mean():
        top_arc, bot_arc = p1, p2
    else:
        top_arc, bot_arc = p2, p1

    # Sort by X for clean interpolation
    ot = np.argsort(top_arc[:, 0])
    ob = np.argsort(bot_arc[:, 0])
    top_x, top_y, top_z = top_arc[ot, 0], top_arc[ot, 1], top_arc[ot, 2]
    bot_x, bot_y, bot_z = bot_arc[ob, 0], bot_arc[ob, 1], bot_arc[ob, 2]

    yt_raw = np.interp(xs, top_x, top_y)
    yb_raw = np.interp(xs, bot_x, bot_y)
    zt_raw = np.interp(xs, top_x, top_z)
    zb_raw = np.interp(xs, bot_x, bot_z)

    # Keep exact corner heights while smoothing interior
    y_left = float(inner_rim_px[i_left, 1])
    y_right = float(inner_rim_px[i_right, 1])
    yt = gaussian1d_np(yt_raw, 2.0)
    yb = gaussian1d_np(yb_raw, 2.0)
    yt[0], yt[-1] = y_left, y_right
    yb[0], yb[-1] = y_left, y_right
    zt = gaussian1d_np(zt_raw, 2.5)
    zb = gaussian1d_np(zb_raw, 2.5)

    # Auto-detect upper lash thickness, crease line, and brow height from Front8K
    lash_thick = np.full(N, 0.068 * ipd, dtype=np.float64)
    y_crease = np.full(N, np.nan, dtype=np.float64)
    y_brow = np.full(N, np.nan, dtype=np.float64)
    lash_samples_rgb = []

    for idx in range(N):
        xq = xs[idx]
        yt_i = yt[idx]
        sx = int(np.clip(round((xq - X0) * ss), 3, w_s - 4))
        col_lum = lum_map[:, sx - 2:sx + 3].mean(axis=1)
        col_dsk = dsk_map[:, sx - 2:sx + 3].mean(axis=1)
        sy_top = int(np.clip(round((yt_i - Y0) * ss), 0, h_s - 1))

        # Sample lash color from dark pixels right above rim
        if 0.25 <= u[idx] <= 0.75:
            patch = face_img[max(0, sy_top - int(50 * ss)):max(1, sy_top - int(5 * ss)), sx - 2:sx + 3].reshape(-1, 3)
            pl = 0.299 * patch[:, 0] + 0.587 * patch[:, 1] + 0.114 * patch[:, 2]
            dark_p = patch[pl < 85.0]
            if len(dark_p):
                lash_samples_rgb.append(np.median(dark_p, axis=0))

        # Scan UP from yt_i - 8px (inside lash body, skips any 1-2px bright sclera bleed at rim!)
        # Find where the contiguous dark lash band ends (4 consecutive non-dark pixels col_lum > 155,
        # which works even when bangs sit right above the upper lash!).
        sy_scan0 = max(10, sy_top - int(8 * ss))
        sy_scan1 = max(10, sy_top - int(135 * ss))
        found_top = None
        for sy in range(sy_scan0, sy_scan1, -1):
            if np.all(col_lum[max(0, sy - 4):sy + 1] > 155.0):
                found_top = Y0 + sy / ss
                break
        if found_top is not None:
            th = max(14.0, min(0.125 * ipd, yt_i - found_top))
            lash_thick[idx] = th
        else:
            lash_thick[idx] = np.nan

        # Detect eyebrow (very dark line in band 135..265 px above yt_i)
        b_lo = max(0, sy_top - int(0.275 * ipd * ss))
        b_hi = max(b_lo + 1, sy_top - int(0.135 * ipd * ss))
        b_min_i = b_lo + int(np.argmin(col_lum[b_lo:b_hi]))
        if col_lum[b_min_i] < 175.0:
            y_brow[idx] = Y0 + b_min_i / ss

        # Detect double-eyelid crease between lash_top and brow - 26px
        y_lt_cur = yt_i - lash_thick[idx]
        sy_lt = int(np.clip(round((y_lt_cur - Y0) * ss), 0, h_s - 1))
        c_hi = max(1, sy_lt - int(0.018 * ipd * ss))
        c_lo = max(0, sy_lt - int(0.095 * ipd * ss))
        if not np.isnan(y_brow[idx]):
            c_lo = max(c_lo, int(round((y_brow[idx] + 0.032 * ipd - Y0) * ss)))
        if c_hi > c_lo + 4:
            c_min_i = c_lo + int(np.argmin(col_lum[c_lo:c_hi]))
            if col_lum[c_min_i] < 218.0:
                y_crease[idx] = Y0 + c_min_i / ss

    # Robust fill & smooth for lash_thick, y_crease, y_brow
    # Interpolate any NaN columns from valid neighbors (never fall back to a short constant!)
    good_lt = np.isfinite(lash_thick)
    if good_lt.sum() >= 6:
        lash_thick = np.interp(xs, xs[good_lt], lash_thick[good_lt])
    else:
        lash_thick = np.full(N, 0.080 * ipd, dtype=np.float64)
    # CRITICAL (universal): Never let Gaussian smoothing dip below the true peak of the black upper lash!
    # Take max(smoothed, raw) + 10px clean-skin safety buffer so ZERO dark lash pixels EVER enter the stretched eyelid skin band!
    raw_lt = np.clip(lash_thick.copy(), 0.020 * ipd, 0.125 * ipd)
    med_thick = float(np.clip(np.median(raw_lt[int(0.25 * N):int(0.75 * N)]), 0.020 * ipd, 0.115 * ipd))
    lt_clamped = np.clip(raw_lt, 0.45 * med_thick, min(1.50 * med_thick, 0.128 * ipd))
    lash_thick = np.maximum(gaussian1d_np(lt_clamped, 4.0), lt_clamped) + 10.0
    lash_thick = gaussian1d_np(lash_thick, 2.0)
    y_lash_top = yt - lash_thick

    # Fill NaNs in y_crease and y_brow by interpolation then smooth
    good_c = np.isfinite(y_crease)
    if good_c.sum() >= 6:
        y_crease = np.interp(xs, xs[good_c], y_crease[good_c])
    else:
        y_crease = y_lash_top - 0.055 * ipd
    y_crease = np.minimum(y_crease, y_lash_top - 0.035 * ipd)
    y_crease = gaussian1d_np(y_crease, 6.0)

    good_b = np.isfinite(y_brow)
    if good_b.sum() >= 6:
        y_brow = np.interp(xs, xs[good_b], y_brow[good_b])
    else:
        y_brow = y_crease - 0.088 * ipd
    y_brow = np.minimum(y_brow, y_crease - 0.055 * ipd)
    y_brow = gaussian1d_np(y_brow, 7.0)

    lash_rgb = np.median(lash_samples_rgb, axis=0) if lash_samples_rgb else np.array([56.0, 38.0, 38.0])
    print(f"  Eye.{side} landmarks: x=[{xmin:.1f},{xmax:.1f}], H_max={(yb-yt).max():.1f}px, "
          f"lash_thick_med={med_thick:.1f}px, skin_gap_med={(y_lash_top-y_crease).mean():.1f}px, "
          f"brow_y_med={np.median(y_brow):.1f}, lash_rgb={np.round(lash_rgb,0)}")

    return dict(
        side=side, xs=xs, u=u, xmin=xmin, xmax=xmax, cx=cx, cy=cy,
        yt=yt, yb=yb, zt=zt, zb=zb,
        y_lash_top=y_lash_top, y_crease=y_crease, y_brow=y_brow,
        y_left=y_left, y_right=y_right,
        lash_rgb=lash_rgb, skin_rgb=skin_rgb,
        H_max=float((yb - yt).max()),
    )


def build_eye_socket_surface(lm: dict, orbit_px: np.ndarray, lid_bulge_mm: float = 0.90) -> dict:
    """Build smooth C2 natural eyelid socket surface z_lid(x, y_px) AND straight-chord surface
    z_chord(x, y_px) fitted directly to the actual neutral Orbit vertices + inner rim depths.

    At v=0 (upper rim): z_lid == z_chord == z_top (exact neutral match).
    At v=1 (lower rim): z_lid == z_chord == z_bot (exact neutral match).
    z_chord has 0.0 mm bulge -> recessing Globe behind z_chord guarantees ZERO linear-interpolation
    clipping at Blink 25% / 50% / 75% / 100%!
    """
    ctr = np.array([lm['cx'], lm['cy']], dtype=np.float64)
    coef = fit_quad_2d(orbit_px[:, :2], orbit_px[:, 2], ctr, scale=500.0)

    xs = lm['xs']
    zt_q = eval_quad_2d(np.c_[xs, lm['yt']], ctr, coef, scale=500.0)
    zb_q = eval_quad_2d(np.c_[xs, lm['yb']], ctr, coef, scale=500.0)
    dr_t = gaussian1d_np(lm['zt'] - zt_q, 3.0)
    dr_b = gaussian1d_np(lm['zb'] - zb_q, 3.0)

    def eval_chord_and_lid(xy_px: np.ndarray, bulge_scale: float = 1.0) -> np.ndarray:
        x = xy_px[:, 0]
        y = xy_px[:, 1]
        z_base = eval_quad_2d(xy_px, ctr, coef, scale=500.0)

        u_raw = (x - lm['xmin']) / max(1.0, lm['xmax'] - lm['xmin'])
        u_c = np.clip(u_raw, 0.0, 1.0)
        yt_i = np.interp(x, xs, lm['yt'])
        yb_i = np.interp(x, xs, lm['yb'])
        drt_i = np.interp(x, xs, dr_t)
        drb_i = np.interp(x, xs, dr_b)

        H = np.maximum(4.0, yb_i - yt_i)
        v_raw = (y - yt_i) / H
        v_c = np.clip(v_raw, 0.0, 1.0)

        wx_out = np.exp(-0.5 * (np.maximum(0.0, np.maximum(lm['xmin'] - x, x - lm['xmax'])) / 45.0) ** 2)
        wy_out = np.exp(-0.5 * (np.maximum(0.0, np.maximum(yt_i - y, y - yb_i)) / 55.0) ** 2)
        dr_interp = ((1.0 - v_c) * drt_i + v_c * drb_i) * wx_out * wy_out

        # True linear chord between top rim and bottom rim (even if z_base itself curves slightly!)
        zt_col = eval_quad_2d(np.c_[x, yt_i], ctr, coef, scale=500.0) + drt_i
        zb_col = eval_quad_2d(np.c_[x, yb_i], ctr, coef, scale=500.0) + drb_i
        z_lin_in = (1.0 - v_c) * zt_col + v_c * zb_col
        inside_box = ((u_raw >= 0.0) & (u_raw <= 1.0) & (v_raw >= 0.0) & (v_raw <= 1.0)).astype(np.float64)
        z_chord = np.where(inside_box > 0.5, z_lin_in, z_base + dr_interp)

        if bulge_scale == 0.0:
            return z_chord

        in_x = np.sin(PI * u_c) ** 0.85 * ((u_raw >= 0.0) & (u_raw <= 1.0))
        in_y = np.sin(PI * v_c) ** 0.90 * ((v_raw >= 0.0) & (v_raw <= 1.0))
        bulge = (lid_bulge_mm * bulge_scale) * in_x * in_y
        return z_chord + bulge

    return dict(
        coef=coef, ctr=ctr, dr_t=dr_t, dr_b=dr_b,
        eval=lambda xy: eval_chord_and_lid(xy, 1.0),
        eval_chord=lambda xy: eval_chord_and_lid(xy, 0.0),
    )


def build_teeth_and_tongue_objects(
    col,
    mouth_ctr_w: np.ndarray,
    mouth_half_w_m: float,
    mouth_fwd_m: float,
    mouth_coef_px: np.ndarray,
    c_cam: np.ndarray,
    pitch: float,
    mouth_px_ctr: np.ndarray,
):
    """Build crisp 3D curved anime Upper Teeth and Rosy Tongue meshes cleanly tucked inside the
    watertight oral pocket (100% invisible when closed, revealed naturally in aa/ih/ee/oh/surprised!).
    """
    import bpy

    def px_to_world(x_px, y_px, fwd_mm):
        return np.c_[
            c_cam[0] + (x_px - 2047.5) * pitch,
            -fwd_mm * 0.001,
            c_cam[2] - (y_px - 2047.5) * pitch,
        ]

    # 1. Curved 3D Upper Teeth Arc (smooth anime U-band with rounded bottom incisal edge!)
    # Placed ~3.8 mm behind closed front lip center, bottom edge ~0.6 mm above closed mouth midline
    # so 100% hidden behind closed upper lip, and immediately visible when upper lip lifts +2mm in aa/ee/ih!
    NU, NV = 28, 7
    u_arr = np.linspace(-1.0, 1.0, NU)
    v_arr = np.linspace(0.0, 1.0, NV)  # 0 = bottom incisal edge, 1 = top gum edge

    teeth_hw = mouth_half_w_m * 0.86
    teeth_h = 0.0052  # 5.2 mm tall dental band
    z_bot_center = mouth_ctr_w[2] + 0.0005  # 0.5 mm above closed midline (hidden when closed!)
    y_front_center = -mouth_fwd_m + 0.0038  # 3.8 mm deeper (+Y) than front lip surface

    # Build front surface + slight 1.6mm thickness back surface so teeth have true 3D solid edge
    pts_t = []
    # Cross-section loop around thickness: front(v=0..1) -> top -> back(v=1..0) -> bottom
    # Simpler clean closed smooth dental arch ribbon:
    for layer, dy_back in ((0, 0.0), (1, 0.0018)):
        for j, vv in enumerate(v_arr):
            for i, uu in enumerate(u_arr):
                ang = uu * (PI * 0.44)
                x = mouth_ctr_w[0] + teeth_hw * math.sin(ang) / math.sin(PI * 0.44)
                # U-curve receding back into jaw + tiny forward tilt at top gum
                curve_back = 0.0075 * (1.0 - math.cos(ang))
                y = y_front_center + curve_back + dy_back + 0.0005 * (1.0 - vv)
                # Gentle anime smile-arc on bottom incisal edge (slightly lower at front incisors)
                incisal_arc = -0.0007 * (1.0 - uu * uu)
                z = z_bot_center + incisal_arc + vv * teeth_h
                pts_t.append((x, y, z))

    faces_t = []
    stride = NU * NV
    # Front faces (facing -Y)
    for j in range(NV - 1):
        for i in range(NU - 1):
            a = j * NU + i
            b = a + 1
            c = a + NU + 1
            d = a + NU
            faces_t.append((a, b, c, d))
    # Back faces (facing +Y)
    for j in range(NV - 1):
        for i in range(NU - 1):
            a = stride + j * NU + i
            b = a + 1
            c = a + NU + 1
            d = a + NU
            faces_t.append((a, d, c, b))
    # Bottom incisal rim (j=0)
    for i in range(NU - 1):
        a, b = i, i + 1
        c, d = stride + i + 1, stride + i
        faces_t.append((a, d, c, b))
    # Top gum rim (j=NV-1)
    for i in range(NU - 1):
        a = (NV - 1) * NU + i
        b = a + 1
        c = stride + b
        d = stride + a
        faces_t.append((a, b, c, d))
    # Side caps
    for j in range(NV - 1):
        # left (i=0)
        a, d = j * NU, (j + 1) * NU
        faces_t.append((a, d, stride + d, stride + a))
        # right (i=NU-1)
        a, d = j * NU + NU - 1, (j + 1) * NU + NU - 1
        faces_t.append((a, stride + a, stride + d, d))

    teeth_me = bpy.data.meshes.new('OpenTopo | UpperTeeth')
    teeth_me.from_pydata(pts_t, [], faces_t)
    teeth_me.polygons.foreach_set('use_smooth', [True] * len(teeth_me.polygons))
    teeth_mat = make_cel_grad_z_mat(
        'T2 | Anime Teeth',
        bot_rgb=[252, 248, 250],
        top_rgb=[228, 198, 206],
        z_bot=z_bot_center + 0.0022,
        z_top=z_bot_center + teeth_h,
        backface=False,
    )
    teeth_me.materials.append(teeth_mat)
    teeth_me.update()
    teeth_obj = bpy.data.objects.new('OpenTopo | UpperTeeth', teeth_me)
    col.objects.link(teeth_obj)

    # 2. 3D Rosy Anime Tongue (smooth rounded anatomical pillow tucked on floor of oral pocket)
    # Center sits behind lower lip (~9 mm back), tip at ~4.6 mm back, height nestled inside aa/oh!
    NT_U, NT_V = 24, 14
    t_pts = []
    t_faces = []
    tongue_hw = mouth_half_w_m * 0.74
    tongue_len = 0.0175  # 17.5 mm front-to-back
    tongue_th = 0.0038   # 3.8 mm half-thickness
    y_tip = -mouth_fwd_m + 0.0046  # 4.6 mm behind closed lip (100% hidden when closed!)
    z_tongue_mid = mouth_ctr_w[2] - 0.0068  # 6.8 mm below closed midline (sits on pocket floor!)

    # Ellipsoid surface parameterized by longitudinal v in [0, pi] (0=tip, pi=root) and radial u in [0, 2pi)
    t_pts.append((mouth_ctr_w[0], y_tip, z_tongue_mid - 0.0005))  # pole 0: tip
    for j in range(1, NT_V):
        phi = PI * j / NT_V  # 0 at tip, pi at back root
        y_frac = 0.5 * (1.0 - math.cos(phi))  # 0..1 front-to-back
        rad_scale = math.sin(phi) ** 0.78
        w_local = tongue_hw * rad_scale * (0.82 + 0.28 * y_frac)
        h_local = tongue_th * math.sin(phi) ** 0.85
        y_local = y_tip + y_frac * tongue_len
        # Gentle upward arch in middle-back of tongue
        z_arch = z_tongue_mid + 0.0018 * math.sin(PI * y_frac) - 0.0012 * (y_frac ** 1.6)
        for i in range(NT_U):
            th = 2.0 * PI * i / NT_U
            cx_l = math.cos(th)
            sz_l = math.sin(th)
            # Subtle median groove on upper surface (sz_l > 0)
            groove = -0.00055 * max(0.0, sz_l) * math.exp(-((cx_l / 0.30) ** 2)) * math.sin(phi)
            x = mouth_ctr_w[0] + w_local * cx_l
            z = z_arch + h_local * sz_l + groove
            t_pts.append((x, y_local, z))
    t_pts.append((mouth_ctr_w[0], y_tip + tongue_len, z_tongue_mid - 0.0012))  # pole -1: root

    # Tip fan
    for i in range(NT_U):
        t_faces.append((0, 1 + i, 1 + (i + 1) % NT_U))
    # Middle quad rings
    for j in range(NT_V - 2):
        r0 = 1 + j * NT_U
        r1 = 1 + (j + 1) * NT_U
        for i in range(NT_U):
            ni = (i + 1) % NT_U
            t_faces.append((r0 + i, r1 + i, r1 + ni, r0 + ni))
    # Root fan
    last_r = 1 + (NT_V - 2) * NT_U
    root_p = len(t_pts) - 1
    for i in range(NT_U):
        t_faces.append((last_r + i, root_p, last_r + (i + 1) % NT_U))

    tongue_me = bpy.data.meshes.new('OpenTopo | Tongue')
    tongue_me.from_pydata(t_pts, [], t_faces)
    tongue_me.polygons.foreach_set('use_smooth', [True] * len(tongue_me.polygons))
    tongue_mat = make_depth_shaded_oral_mat(
        'T2 | Anime Tongue',
        front_rgb=[238, 134, 148],
        deep_rgb=[178, 76, 94],
        y_front=y_tip + 0.001,
        y_deep=y_tip + tongue_len * 0.85,
    )
    tongue_me.materials.append(tongue_mat)
    tongue_me.update()
    tongue_obj = bpy.data.objects.new('OpenTopo | Tongue', tongue_me)
    col.objects.link(tongue_obj)

    return teeth_obj, tongue_obj


def run_in_blender(cfg_path: Path, pass3_blend: Path, out_blend: Path, render_dir: Path | None, prefix: str, do_render: bool, do_compact: bool = True, max_bg_tex: int = 4096):
    import bpy
    import bmesh
    from mathutils import Vector

    t0 = time.perf_counter()
    job = json.loads(cfg_path.read_text(encoding='utf-8'))
    work_dir = Path(job['work_dir'])
    scan_path = work_dir / 'scan.npz'
    assets_path = work_dir / 'pass3_assets.npz'
    front8k_png = work_dir / 'Front8K_InnerFace.png'
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    if render_dir is not None:
        render_dir.mkdir(parents=True, exist_ok=True)
    scan = np.load(scan_path)
    D = np.load(assets_path)
    c_cam, pitch = scan['c'], float(scan['pitch'])
    X0, Y0, W_M, H_M = float(D['X0']), float(D['Y0']), float(D['W_M']), float(D['H_M'])
    eye_y, ipd, x_mid = float(D['eye_y']), float(D['ipd']), float(D['x_mid'])
    model_eyes = [np.asarray(e, dtype=np.float64) for e in job['model_eyes']]

    def world_to_px(pts_w: np.ndarray) -> np.ndarray:
        return np.c_[
            (pts_w[:, 0] - c_cam[0]) / pitch + 2047.5,
            2047.5 - (pts_w[:, 2] - c_cam[2]) / pitch,
            -1000.0 * pts_w[:, 1],
        ]

    def px_to_world(pts_px: np.ndarray) -> np.ndarray:
        return np.c_[
            c_cam[0] + (pts_px[:, 0] - 2047.5) * pitch,
            -pts_px[:, 2] * 0.001,
            c_cam[2] - (pts_px[:, 1] - 2047.5) * pitch,
        ]

    print(f"[Pass4] Opening Pass 3 locked head: {pass3_blend}")
    bpy.ops.wm.open_mainfile(filepath=str(pass3_blend), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    head = bpy.data.objects[job['head']]
    me = head.data

    # Load Front8K_InnerFace.png for universal texture-driven landmark detection
    face_img = load_image_rgb(front8k_png)
    ss = float(face_img.shape[1]) / W_M
    print(f"[Pass4] Loaded Front8K_InnerFace: {face_img.shape[1]}x{face_img.shape[0]} (ss={ss:.2f})")

    # -------------------------------------------------------------------------
    # STEP 1: Inspect neutral Orbit.R/L, Lips loops, and detect eye landmarks
    # -------------------------------------------------------------------------
    eye_lms = {}
    eye_surfs = {}
    for i, side in enumerate(('R', 'L')):
        v_raw = D[f'verts{i}']
        n_old = len(D[f'ids{i}'])
        n_ring = len(D[f'wall{i}'])
        inner_rim_w = v_raw[n_old + 4 * n_ring: n_old + 5 * n_ring]
        orbit_w = v_raw[:n_old + 5 * n_ring]
        inner_rim_px = world_to_px(inner_rim_w)
        orbit_px = world_to_px(orbit_w)
        lm = detect_eye_landmarks(face_img, X0, Y0, ss, inner_rim_px, model_eyes[i], ipd, side)
        surf = build_eye_socket_surface(lm, orbit_px, lid_bulge_mm=0.90)
        eye_lms[side] = lm
        eye_surfs[side] = surf

    # Scale-invariant unit factor: canonical normalized anime head has IPD ~ 88 mm (head_scale ~= 1.0).
    # Scaling physical mm constants by head_scale makes Pass 4 100% invariant to head world scale!
    head_scale = float(np.clip((ipd * pitch) / 0.088, 0.5, 4.0))
    print(f"[Pass4] Auto head_scale={head_scale:.3f} (IPD={ipd*pitch*1000:.1f} mm)")

    # -------------------------------------------------------------------------
    # STEP 2: VRoid Shallow-Curvature Recessed Cornea on OpenTopo | Globe.R/L
    #         + Flush Neutral Alignment on OpenTopo | LashCollar.R/L
    # -------------------------------------------------------------------------
    for i, side in enumerate(('R', 'L')):
        globe = bpy.data.objects[f'OpenTopo | Globe.{side}']
        gme = globe.data
        gco = np.empty((len(gme.vertices), 3), dtype=np.float64)
        gme.vertices.foreach_get('co', gco.ravel())
        gpx = world_to_px(gco)

        lm = eye_lms[side]
        surf = eye_surfs[side]
        z_chord_g = surf['eval_chord'](gpx[:, :2])

        # Normalized radial distance from eye center across the globe
        rx_px = 0.34 * ipd
        ry_px = 0.29 * ipd
        r2 = ((gpx[:, 0] - lm['cx']) / rx_px) ** 2 + ((gpx[:, 1] - lm['cy']) / ry_px) ** 2
        r2 = np.clip(r2, 0.0, 1.4)

        # VRoid / Genshin shallow recessed cornea scaled by head_scale:
        # Strictly 3.90 * head_scale mm behind the STRAIGHT rim-to-rim CHORD at apex so upper white sclera
        # NEVER pokes through descending upper-eyelid skin under the eyebrows during Blink 50-100% / angry!
        clearance_mm = 3.90 * head_scale
        shallow_curve_mm = 2.60 * head_scale
        z_new_mm = z_chord_g - clearance_mm - shallow_curve_mm * r2

        old_max_fwd = float(gpx[:, 2].max())
        gpx[:, 2] = z_new_mm
        gco_new = px_to_world(gpx)
        gme.vertices.foreach_set('co', gco_new.astype(np.float32).ravel())
        gme.update()
        min_clear = float((z_chord_g - z_new_mm).min())
        print(f"[Pass4] Globe.{side} VRoid-recessed: apex_fwd {old_max_fwd:.2f} -> {z_new_mm.max():.2f} mm | "
              f"min_chord_clearance={min_clear:.2f} mm")

        # Align LashCollar.R/L neutral depth cleanly onto z_lid + 0.14 mm (never floating ahead!)
        collar = bpy.data.objects[f'OpenTopo | LashCollar.{side}']
        cme = collar.data
        cco = np.empty((len(cme.vertices), 3), dtype=np.float64)
        cme.vertices.foreach_get('co', cco.ravel())
        cpx = world_to_px(cco)
        z_lid_c = surf['eval'](cpx[:, :2])
        # Keep outer row smoothly matching Orbit rim, inner overhang hugging z_lid + 0.14 mm
        cpx[:, 2] = np.minimum(cpx[:, 2], z_lid_c + 0.22)
        cpx[:, 2] = np.maximum(cpx[:, 2], z_lid_c + 0.08)
        cco_new = px_to_world(cpx)
        cme.vertices.foreach_set('co', cco_new.astype(np.float32).ravel())
        cme.update()

    # -------------------------------------------------------------------------
    # STEP 3: Topology Upgrades on Head Mesh (bmesh):
    #   3a) Sealed dark inward-tucked eyelid-thickness rim ring on Orbit.R & Orbit.L
    #   3b) Watertight 3D inward-rolled vermilion lips (3 rings) + welded deep oral pocket (6 rings + cap)
    # -------------------------------------------------------------------------
    # Append new materials cleanly (ToonInkWidth = 0.0 on all new verts -> zero Solidify outline bleed!)
    # Ensure any SOLIDIFY outline modifier on head has use_rim=False and all T2 eye/lip/oral mats use backface culling
    # so Solidify(material_offset=+1) NEVER draws a reversed pink lip shell over Eyelid RimDark or caps Oral Pocket shut!
    for _mod in head.modifiers:
        if _mod.type == 'SOLIDIFY':
            _mod.use_rim = False
    avg_lash_rgb = 0.5 * (eye_lms['R']['lash_rgb'] + eye_lms['L']['lash_rgb'])
    mat_eye_rim = make_unlit_color_mat('OpenTopo | Eyelid RimDark', avg_lash_rgb * 0.88, backface=True)
    mat_lip_outer = make_lip_vermilion_mat('T2 | Lip Vermilion Outer', [240, 184, 178], [218, 152, 150])
    mat_lip_outer.use_backface_culling = True
    mat_lip_inner = make_lip_vermilion_mat('T2 | Lip Vermilion Inner', [216, 134, 140], [182, 98, 108])
    mat_lip_inner.use_backface_culling = True

    # Measure mouth center from assets before editing bmesh
    v2 = D['verts2']
    n_old2 = len(D['ids2'])
    n_r2 = len(D['wall2'])
    lip_inner_rim_w = v2[n_old2 + 4 * n_r2: n_old2 + 5 * n_r2]
    mouth_ctr_w = lip_inner_rim_w.mean(axis=0)
    mouth_half_w_m = 0.5 * float(lip_inner_rim_w[:, 0].max() - lip_inner_rim_w[:, 0].min())
    mouth_fwd_m = float(-np.median(lip_inner_rim_w[:, 1]))
    mouth_px_all = world_to_px(v2[:n_old2 + 5 * n_r2])
    mouth_px_ctr = np.array([
        (mouth_ctr_w[0] - c_cam[0]) / pitch + 2047.5,
        2047.5 - (mouth_ctr_w[2] - c_cam[2]) / pitch,
    ], dtype=np.float64)
    mouth_coef_px = fit_quad_2d(mouth_px_all[:, :2], mouth_px_all[:, 2], mouth_px_ctr, scale=200.0)

    mat_oral_pocket = make_depth_shaded_oral_mat(
        'T2 | Oral Pocket',
        front_rgb=[138, 60, 74],
        deep_rgb=[74, 28, 42],
        y_front=-mouth_fwd_m + 0.0030,
        y_deep=-mouth_fwd_m + 0.0220,
    )

    # SOLIDIFY-SAFE SLOT PADDING: duplicate each non-outline Pass 4 material right after itself so
    # SOLIDIFY(material_offset=+1) NEVER leaks Eyelid RimDark -> Lip Pink or Lip -> Oral Pocket!
    idx_mat_eye_rim = len(me.materials)
    me.materials.append(mat_eye_rim)
    me.materials.append(mat_eye_rim)
    idx_mat_lip_outer = len(me.materials)
    me.materials.append(mat_lip_outer)
    me.materials.append(mat_lip_outer)
    idx_mat_lip_inner = len(me.materials)
    me.materials.append(mat_lip_inner)
    me.materials.append(mat_lip_inner)
    idx_mat_oral = len(me.materials)
    me.materials.append(mat_oral_pocket)

    # Create vertex groups to track our new watertight topology cleanly!
    vg_ink = head.vertex_groups['ToonInkWidth'].index
    vg_orbit_r = head.vertex_groups['OpenTopo | Orbit.R'].index
    vg_orbit_l = head.vertex_groups['OpenTopo | Orbit.L'].index
    vg_lips = head.vertex_groups['OpenTopo | Lips'].index
    vg_lip_roll = head.vertex_groups.new(name='T2 | LipRoll').index
    vg_oral_pocket = head.vertex_groups.new(name='T2 | OralPocket').index
    vg_eye_seal_r = head.vertex_groups.new(name='T2 | EyeSeal.R').index
    vg_eye_seal_l = head.vertex_groups.new(name='T2 | EyeSeal.L').index

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    deform = bm.verts.layers.deform.verify()
    basis_lay = bm.verts.layers.shape.get('Basis')
    face_lay = bm.verts.layers.shape.get('Face_Shape')
    uv_orig = bm.loops.layers.uv.get('UVMap') or bm.loops.layers.uv.active
    uv_8k = bm.loops.layers.uv.get('Front8K')

    def get_v_co(v):
        return Vector(v[face_lay]) if face_lay else v.co.copy()

    def set_v_all_co(v, pt):
        pv = Vector(pt)
        v.co = pv
        if basis_lay:
            v[basis_lay] = pv
        if face_lay:
            v[face_lay] = pv

    def add_quad_consistent(v0, v1, v2_n, v3_n, ref_edge, mat_idx):
        """Create quad (v0, v1, v2_n, v3_n) with winding consistent with ref_edge's existing face."""
        f_exist = ref_edge.link_faces[0]
        # Find direction of (v0 -> v1) in existing face; new face must traverse (v1 -> v0)
        verts_f = list(f_exist.verts)
        i0 = verts_f.index(v0)
        i1 = verts_f.index(v1)
        if (i0 + 1) % len(verts_f) == i1:
            # Existing face has v0 -> v1, so new face should have v1 -> v0 -> v3_n -> v2_n
            seq = [v1, v0, v3_n, v2_n]
        else:
            seq = [v0, v1, v2_n, v3_n]
        f = bm.faces.new(seq)
        f.smooth = True
        f.material_index = mat_idx
        for lp in f.loops:
            lp[uv_orig].uv = (0.5, 0.5)
            if uv_8k:
                lp[uv_8k].uv = (0.5, 0.5)
        return f

    # 3a) Seal Orbit.R and Orbit.L with an inward-tucked dark eyelid-thickness rim ring (ring6)
    for side, vg_orb, vg_seal in (('R', vg_orbit_r, vg_eye_seal_r), ('L', vg_orbit_l, vg_eye_seal_l)):
        b_edges = [
            e for e in bm.edges
            if len(e.link_faces) == 1 and all(vg_orb in v[deform] and v[deform][vg_orb] > 0.5 for v in e.verts)
        ]
        loop = walk_boundary_loop(b_edges)
        assert len(loop) == 92, f"Expected 92 Orbit.{side} boundary verts, got {len(loop)}"
        lm = eye_lms[side]
        surf = eye_surfs[side]
        loop_co = np.array([list(get_v_co(v)) for v in loop], dtype=np.float64)
        loop_px = world_to_px(loop_co)
        ctr_xy = np.array([lm['cx'], lm['cy']], dtype=np.float64)

        # Tuck inward ~5.5 px toward eye center & recess to z_chord - 2.30 * head_scale mm
        to_in = ctr_xy[None, :] - loop_px[:, :2]
        to_in_u = to_in / np.maximum(1e-6, np.linalg.norm(to_in, axis=1, keepdims=True))
        seal_xy = loop_px[:, :2] + 5.5 * to_in_u
        seal_z = surf['eval_chord'](seal_xy) - 2.30 * head_scale
        seal_w = px_to_world(np.c_[seal_xy, seal_z])

        new_ring = []
        for k, pt in enumerate(seal_w):
            nv = bm.verts.new(pt)
            set_v_all_co(nv, pt)
            nv[deform][vg_orb] = 1.0
            nv[deform][vg_seal] = 1.0
            nv[deform][vg_ink] = 0.0
            new_ring.append(nv)

        m_l = len(loop)
        for k in range(m_l):
            v0, v1 = loop[k], loop[(k + 1) % m_l]
            e_ref = bm.edges.get((v0, v1))
            add_quad_consistent(v0, v1, new_ring[(k + 1) % m_l], new_ring[k], e_ref, idx_mat_eye_rim)
        print(f"[Pass4] Orbit.{side}: welded {m_l}-vert dark eyelid-thickness seal ring")

    # 3b) Watertight 3D Inward-Rolled Lips + Welded Deep Oral Cavity on OpenTopo | Lips
    lip_b_edges = [
        e for e in bm.edges
        if len(e.link_faces) == 1 and all(vg_lips in v[deform] and v[deform][vg_lips] > 0.5 for v in e.verts)
    ]
    lip_loop = walk_boundary_loop(lip_b_edges)
    assert len(lip_loop) == 52, f"Expected 52 Lips boundary verts, got {len(lip_loop)}"

    # Identify exact upper vs lower half of lip_loop (using neighbor ring4 or loop order between min_x & max_x!)
    lip_co = np.array([list(get_v_co(v)) for v in lip_loop], dtype=np.float64)
    lip_px = world_to_px(lip_co)
    i_ml = int(np.argmin(lip_co[:, 0]))
    i_mr = int(np.argmax(lip_co[:, 0]))
    M_lip = len(lip_loop)

    # Walk the two arcs between left & right mouth corners to tag upper vs lower lip strictly by topology!
    arc_a, arc_b = [], []
    k = i_ml
    while True:
        arc_a.append(k)
        if k == i_mr:
            break
        k = (k + 1) % M_lip
    k = i_ml
    while True:
        arc_b.append(k)
        if k == i_mr:
            break
        k = (k - 1) % M_lip

    # Look at the outer skin (2-hop away from lip_loop) to reliably determine which arc is upper (+Z) vs lower (-Z),
    # and also record the topological upper/lower polarity of the immediate outer neighbor ring (ring4)!
    lip_set = set(lip_loop)
    def arc_mean_z(idxs):
        zs = []
        for idx in idxs[1:-1]:
            v = lip_loop[idx]
            for e in v.link_edges:
                ov = e.other_vert(v)
                if ov not in lip_set:
                    for e2 in ov.link_edges:
                        ov2 = e2.other_vert(ov)
                        if ov2 not in lip_set and ov2 != v:
                            zs.append(get_v_co(ov2).z)
        return float(np.mean(zs)) if zs else float(lip_co[idxs, 2].mean())

    if arc_mean_z(arc_a) >= arc_mean_z(arc_b):
        upper_arc_set = set(arc_a[1:-1])
        lower_arc_set = set(arc_b[1:-1])
    else:
        upper_arc_set = set(arc_b[1:-1])
        lower_arc_set = set(arc_a[1:-1])

    # Signed lip polarity per vertex in lip_loop: +1 upper, -1 lower, 0 corners
    lip_pol = np.zeros(M_lip, dtype=np.float64)
    for k in range(M_lip):
        if k in upper_arc_set:
            lip_pol[k] = 1.0
        elif k in lower_arc_set:
            lip_pol[k] = -1.0
    # Smooth lip horizontal u in [-1, 1] and corner-taper s_mid in [0, 1]
    lip_u = np.clip((lip_co[:, 0] - mouth_ctr_w[0]) / max(1e-5, mouth_half_w_m), -1.0, 1.0)
    lip_mid = np.sqrt(np.maximum(0.0, 1.0 - lip_u * lip_u))

    # Slightly soften existing wall2 (lip_loop) so it forms a gentle 0.45mm beveled lip edge
    # (Find ring4 coordinates right behind each lip_loop vert)
    ring4_co = np.zeros_like(lip_co)
    for k, v in enumerate(lip_loop):
        nbs = [e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in lip_loop]
        ring4_co[k] = np.mean([list(get_v_co(nv)) for nv in nbs], axis=0) if nbs else lip_co[k]

    # Place existing lip_loop cleanly at +0.48 mm deeper (+Y) with gentle outward lip curve
    for k, v in enumerate(lip_loop):
        pt = ring4_co[k].copy()
        pt[1] += 0.00048
        pt[2] += lip_pol[k] * 0.00010 * lip_mid[k]
        set_v_all_co(v, pt)
        v[deform][vg_lip_roll] = 0.35
        lip_co[k] = pt

    # Extrude 3 inward-rolled vermilion lip rings + 6 expanding/receding deep oral pocket rings!
    # Each spec: (depth_from_ring4_mm, x_scale, z_expand_mm, mat_idx, is_roll, roll_w, pocket_w)
    ring_specs = [
        # 3 inward-rolled 3D vermilion lip rings (smooth rounded cross-section, ~3.4 mm deep!)
        (1.18, 1.015, 0.32, idx_mat_lip_outer, True,  0.85, 0.15),
        (2.20, 1.035, 0.80, idx_mat_lip_inner, True,  1.00, 0.35),
        (3.45, 1.060, 1.55, idx_mat_oral,      True,  0.75, 0.65),
        # 6 deep welded oral pocket rings expanding cleanly inside the head!
        (6.40,  1.16, 4.20, idx_mat_oral, False, 0.35, 0.90),
        (10.50, 1.28, 7.20, idx_mat_oral, False, 0.12, 1.00),
        (15.20, 1.32, 9.20, idx_mat_oral, False, 0.00, 1.00),
        (19.80, 1.22, 8.60, idx_mat_oral, False, 0.00, 1.00),
        (23.50, 0.90, 6.20, idx_mat_oral, False, 0.00, 1.00),
        (25.80, 0.45, 3.00, idx_mat_oral, False, 0.00, 1.00),
    ]

    # Store per-vertex metadata (ring index, lip_pol, lip_u) by tracking newly created BMVerts
    oral_ring_verts = [lip_loop]  # ring index 0 = wall2, 1..3 = lip roll, 4..9 = deep pocket
    prev_ring = lip_loop
    for r_idx, (d_mm, xs_sc, z_exp_mm, m_idx, is_roll, w_roll, w_pock) in enumerate(ring_specs, start=1):
        cur_ring = []
        for k in range(M_lip):
            base_pt = ring4_co[k]
            # Expand x relative to mouth center
            x_n = mouth_ctr_w[0] + (base_pt[0] - mouth_ctr_w[0]) * xs_sc
            # Smoothly recess along +Y (follow face curvature on outer rings, flatten slightly deeper inside)
            y_flat = -mouth_fwd_m
            t_flat = min(1.0, max(0.0, (d_mm - 3.0) / 14.0))
            y_base = (1.0 - t_flat) * base_pt[1] + t_flat * y_flat
            # Slight dome-recession at corners for deep rings
            y_n = y_base + d_mm * 0.001 + (0.0015 * (lip_u[k] ** 2) * (1.0 - t_flat))
            # Vertical opening of inner pocket cavity (strictly inside head, never poking skin!)
            # Shift pocket floor slightly lower (-1.8mm) for tongue room as it goes deep
            z_center_shift = -0.0018 * min(1.0, max(0.0, (d_mm - 4.0) / 10.0))
            z_n = base_pt[2] + z_center_shift + lip_pol[k] * (z_exp_mm * 0.001) * (0.20 + 0.80 * lip_mid[k])

            nv = bm.verts.new((x_n, y_n, z_n))
            set_v_all_co(nv, (x_n, y_n, z_n))
            nv[deform][vg_lips] = 1.0
            if w_roll > 0.0:
                nv[deform][vg_lip_roll] = w_roll
            if w_pock > 0.0:
                nv[deform][vg_oral_pocket] = w_pock
            nv[deform][vg_ink] = 0.0
            cur_ring.append(nv)

        for k in range(M_lip):
            v0, v1 = prev_ring[k], prev_ring[(k + 1) % M_lip]
            e_ref = bm.edges.get((v0, v1))
            add_quad_consistent(v0, v1, cur_ring[(k + 1) % M_lip], cur_ring[k], e_ref, m_idx)
        oral_ring_verts.append(cur_ring)
        prev_ring = cur_ring

    # Watertight back cap pole closing the oral pocket completely!
    cap_pt = (mouth_ctr_w[0], -mouth_fwd_m + 0.0268, mouth_ctr_w[2] - 0.0018)
    cap_v = bm.verts.new(cap_pt)
    set_v_all_co(cap_v, cap_pt)
    cap_v[deform][vg_lips] = 1.0
    cap_v[deform][vg_oral_pocket] = 1.0
    cap_v[deform][vg_ink] = 0.0
    for k in range(M_lip):
        v0, v1 = prev_ring[k], prev_ring[(k + 1) % M_lip]
        e_ref = bm.edges.get((v0, v1))
        f_exist = e_ref.link_faces[0]
        verts_f = list(f_exist.verts)
        i0, i1 = verts_f.index(v0), verts_f.index(v1)
        seq = [v1, v0, cap_v] if ((i0 + 1) % len(verts_f) == i1) else [v0, v1, cap_v]
        f = bm.faces.new(seq)
        f.smooth = True
        f.material_index = idx_mat_oral
        for lp in f.loops:
            lp[uv_orig].uv = (0.5, 0.5)
            if uv_8k:
                lp[uv_8k].uv = (0.5, 0.5)

    # Verify ZERO boundary edges remain on OpenTopo | Lips (100% watertight!)
    rem_lip_be = [
        e for e in bm.edges
        if len(e.link_faces) == 1 and all(vg_lips in v[deform] and v[deform][vg_lips] > 0.5 for v in e.verts)
    ]
    assert len(rem_lip_be) == 0, f"Oral pocket not watertight! {len(rem_lip_be)} boundary edges remain!"
    print(f"[Pass4] Watertight 3D Lips + Welded Oral Pocket built: 3 lip-roll rings + 6 pocket rings + cap | boundary_edges=0!")

    # Record per-vertex index mapping for exact oral ring/polarity lookup AFTER bm.to_mesh(me)
    bm.verts.index_update()
    oral_meta = {}  # vert_idx -> (ring_idx 0..10, lip_pol, lip_u, lip_mid)
    for r_i, ring_vs in enumerate(oral_ring_verts):
        for k, v in enumerate(ring_vs):
            oral_meta[v.index] = (r_i, float(lip_pol[k]), float(lip_u[k]), float(lip_mid[k]))
    oral_meta[cap_v.index] = (len(oral_ring_verts), 0.0, 0.0, 0.0)

    n_verts_total = len(bm.verts)
    # Record eye-seal vertex indices for R and L so they strictly follow their rim!
    seal_r_set = {v.index for v in bm.verts if vg_eye_seal_r in v[deform] and v[deform][vg_eye_seal_r] > 0.5}
    seal_l_set = {v.index for v in bm.verts if vg_eye_seal_l in v[deform] and v[deform][vg_eye_seal_l] > 0.5}

    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()

    # Hide/remove detached Pass 3 Oral cavity (replaced by our 100% watertight welded oral pocket!)
    old_oral = bpy.data.objects.get('OpenTopo | Oral cavity')
    if old_oral:
        old_oral.hide_viewport = True
        old_oral.hide_render = True

    # -------------------------------------------------------------------------
    # STEP 4: Create Separate 3D Curved Upper Teeth & Rosy Tongue inside pocket
    # -------------------------------------------------------------------------
    col = bpy.data.collections.get('OpenTopo | 8K Faithful Inserts') or scene.collection
    teeth_obj, tongue_obj = build_teeth_and_tongue_objects(
        col, mouth_ctr_w, mouth_half_w_m, mouth_fwd_m, mouth_coef_px, c_cam, pitch, mouth_px_ctr
    )
    print(f"[Pass4] Built 3D UpperTeeth ({len(teeth_obj.data.vertices)} verts) & Tongue ({len(tongue_obj.data.vertices)} verts)")

    # -------------------------------------------------------------------------
    # STEP 5: Compute Studio-Grade Tangential C2 Expression & Viseme Shape Keys!
    #   CRITICAL: Compute ALL deformations & Laplacian smoothing on WELDED UNIQUE
    #   3D POSITIONS (rep/rev) so coincident UV-seam duplicate vertices ALWAYS
    #   receive bit-for-bit identical displacement (ZERO hairline UV-seam cracks!).
    # -------------------------------------------------------------------------
    sk_head = me.shape_keys
    if sk_head is None:
        head.shape_key_add(name='Basis', from_mix=False)
        sk_head = me.shape_keys
    basis_co = np.empty((n_verts_total, 3), dtype=np.float64)
    neutral_co = np.empty((n_verts_total, 3), dtype=np.float64)
    sk_head.key_blocks['Basis'].data.foreach_get('co', basis_co.ravel())
    if 'Face_Shape' in sk_head.key_blocks:
        sk_head.key_blocks['Face_Shape'].data.foreach_get('co', neutral_co.ravel())
    else:
        neutral_co[:] = basis_co

    _, rep, rev = np.unique(np.round(neutral_co, 6), axis=0, return_index=True, return_inverse=True)
    rev = rev.ravel()
    n_rep = len(rep)
    rep_co = neutral_co[rep]
    rep_px = world_to_px(rep_co)

    # Vectorized per-unique-3D-point material membership (0=HeadToon, 1/4=Ink, 2=InnerFace, 3=FrontHair, >=5=T2)
    n_mats = len(me.materials)
    rep_has_mat = np.zeros((n_rep, n_mats), dtype=bool)
    n_polys = len(me.polygons)
    poly_mats = np.empty(n_polys, dtype=np.int32)
    poly_ltot = np.empty(n_polys, dtype=np.int32)
    me.polygons.foreach_get('material_index', poly_mats)
    me.polygons.foreach_get('loop_total', poly_ltot)
    loop_vi = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get('vertex_index', loop_vi)
    loop_mi = np.repeat(poly_mats, poly_ltot)
    rep_has_mat[rev[loop_vi], loop_mi] = True

    # Identify strict hair/accessory exclusion on welded 3D points BY MATERIAL NAME (slot-index agnostic!):
    # - NEVER move FrontHair or any point touching FrontHair!
    # - For eye/brow/mouth skin: allow InnerFace, T2 seal/oral mats, AND adjacent mat 0 skin
    is_front_hair_rep = np.zeros(n_rep, dtype=bool)
    inner_face_rep = np.zeros(n_rep, dtype=bool)
    is_t2_or_inner = np.zeros(n_rep, dtype=bool)
    for mi, mat in enumerate(me.materials):
        mname = mat.name if mat else ''
        if 'FrontHair' in mname:
            is_front_hair_rep |= rep_has_mat[:, mi]
        elif ('InnerFace' in mname) or ('Front8K' in mname):
            inner_face_rep |= rep_has_mat[:, mi]
            is_t2_or_inner |= rep_has_mat[:, mi]
        elif mname.startswith('T2 |') or ('EyeSeal' in mname) or ('Eyelid' in mname) or ('RimDark' in mname) or ('Oral' in mname) or ('Lip' in mname):
            is_t2_or_inner |= rep_has_mat[:, mi]

    # Fit smooth global front-face quadratic z_face_global(x, y) from pure inner-face points (uses head_scale defined in STEP 2)
    face_fit_m = inner_face_rep & (~is_front_hair_rep) & (np.abs(rep_px[:, 0] - x_mid) < 0.85 * ipd)
    face_ctr_g = np.array([x_mid, eye_y + 0.15 * ipd], dtype=np.float64)
    face_coef_g = fit_quad_2d(rep_px[face_fit_m, :2], rep_px[face_fit_m, 2], face_ctr_g, scale=700.0)
    z_face_rep = eval_quad_2d(rep_px[:, :2], face_ctr_g, face_coef_g, scale=700.0)
    is_near_face_depth = (rep_px[:, 2] > z_face_rep - 32.0 * head_scale) & (rep_px[:, 2] < z_face_rep + 12.0 * head_scale)
    # CRITICAL: Never freeze InnerFace / EyeSeal / Oral vertices during blink even if a boundary edge touches FrontHair!
    is_movable_rep = is_t2_or_inner | ((~is_front_hair_rep) & rep_has_mat[:, 0] & is_near_face_depth)
    # Never move gold hairpin or outer side-hair strands far outside eye outer corner
    # (keep threshold beyond out_pad = 0.11*ipd so wx smoothly hits 0.0 BEFORE is_temple_hair begins -> ZERO 14mm edge cliff!)
    is_temple_hair = (
        rep_has_mat[:, 0] & (~is_t2_or_inner)
        & (
            (rep_px[:, 0] < eye_lms['R']['xmin'] - 0.14 * ipd)
            | (rep_px[:, 0] > eye_lms['L']['xmax'] + 0.14 * ipd)
        )
        & (rep_px[:, 1] < eye_y + 0.25 * ipd)
    )
    is_movable_rep &= ~is_temple_hair

    # Map seal sets and oral_meta onto welded rep indices!
    seal_r_rep = {int(rev[vi]) for vi in seal_r_set}
    seal_l_rep = {int(rev[vi]) for vi in seal_l_set}
    oral_meta_rep = {}
    for vi, meta in oral_meta.items():
        oral_meta_rep[int(rev[vi])] = meta

    # Build welded adjacency graph on rep (connecting across ALL UV seams -> zero cracks!)
    edge_v = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get('vertices', edge_v)
    edge_v = edge_v.reshape(-1, 2)
    ra_all = rev[edge_v[:, 0]]
    rb_all = rev[edge_v[:, 1]]
    keep_e = (ra_all != rb_all) & is_movable_rep[ra_all] & is_movable_rep[rb_all]
    e_pairs = np.c_[np.minimum(ra_all[keep_e], rb_all[keep_e]), np.maximum(ra_all[keep_e], rb_all[keep_e])]
    e_pairs = np.unique(e_pairs, axis=0)
    edge_a = e_pairs[:, 0]
    edge_b = e_pairs[:, 1]
    print(f"[Pass4] Welded rep graph: {n_rep} unique 3D pts (from {n_verts_total} verts), movable={int(is_movable_rep.sum())}, welded_edges={len(edge_a)}")

    # Also prepare LashCollar.R, LashCollar.L, UpperTeeth, Tongue base coords & shape keys
    collar_r = bpy.data.objects['OpenTopo | LashCollar.R']
    collar_l = bpy.data.objects['OpenTopo | LashCollar.L']
    aux_objs = [collar_r, collar_l, teeth_obj, tongue_obj]
    for ob in aux_objs:
        if not ob.data.shape_keys:
            ob.shape_key_add(name='Basis', from_mix=False)

    def get_obj_co(ob):
        arr = np.empty((len(ob.data.vertices), 3), dtype=np.float64)
        ob.data.shape_keys.key_blocks['Basis'].data.foreach_get('co', arr.ravel())
        return arr

    cr_co = get_obj_co(collar_r)
    cl_co = get_obj_co(collar_l)
    cr_px = world_to_px(cr_co)
    cl_px = world_to_px(cl_co)
    teeth_co = get_obj_co(teeth_obj)
    tongue_co = get_obj_co(tongue_obj)

    def add_head_key_from_rep(name: str, delta_rep: np.ndarray):
        kb = head.shape_key_add(name=name, from_mix=False)
        kb.value = 0.0
        kb.slider_min = 0.0
        kb.slider_max = 1.0
        out = basis_co + delta_rep[rev]
        kb.data.foreach_set('co', out.astype(np.float32).ravel())
        return kb

    def add_aux_key(ob, base_arr: np.ndarray, name: str, delta_w: np.ndarray):
        kb = ob.shape_key_add(name=name, from_mix=False)
        kb.value = 0.0
        kb.slider_min = 0.0
        kb.slider_max = 1.0
        out = base_arr + delta_w
        kb.data.foreach_set('co', out.astype(np.float32).ravel())
        return kb

    def laplacian_smooth_masked_y_rep(delta_rep: np.ndarray, weight_mask: np.ndarray, iters: int = 8, lam: float = 0.45):
        """Smooth ONLY the Y (depth) component on the WELDED rep graph inside weight_mask > 0.05!
        Guarantees glass-smooth C2 eyelid profile AND bit-for-bit welded UV seams!
        """
        y_pos = rep_co[:, 1] + delta_rep[:, 1]
        deg = np.zeros(n_rep, dtype=np.float64)
        np.add.at(deg, edge_a, 1.0)
        np.add.at(deg, edge_b, 1.0)
        valid_deg = np.maximum(1.0, deg)
        w = np.clip(weight_mask, 0.0, 1.0)
        for _ in range(iters):
            acc = np.zeros(n_rep, dtype=np.float64)
            np.add.at(acc, edge_a, y_pos[edge_b])
            np.add.at(acc, edge_b, y_pos[edge_a])
            avg = acc / valid_deg
            y_pos = y_pos + (lam * w) * (avg - y_pos)
        out = delta_rep.copy()
        out[:, 1] = (y_pos - rep_co[:, 1]) * (weight_mask > 0.0)
        return out

    # -------------------------------------------------------------------------
    # 5A. Universal Tangential Spherical-Slide Eye Deformation Engine
    # -------------------------------------------------------------------------
    def compute_eye_delta(
        pts_px: np.ndarray,
        side: str,
        mode: str,
        valid_mask: np.ndarray,
        is_collar: bool = False,
        seal_indices: set[int] | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Compute pure tangential eyelid slide delta (world coords) + smooth weight mask.
        mode in ('blink', 'happy', 'sad', 'angry', 'surprised').
        """
        lm = eye_lms[side]
        surf = eye_surfs[side]
        x = pts_px[:, 0]
        y = pts_px[:, 1]
        z0 = pts_px[:, 2]

        # Generous horizontal ROI (covers full outer lash wings cleanly without touching side-hair!)
        out_pad = 0.085 * ipd
        in_pad = 0.065 * ipd
        x_lo = lm['xmin'] - (out_pad if side == 'R' else in_pad)
        x_hi = lm['xmax'] + (in_pad if side == 'R' else out_pad)
        y_lo = float(lm['y_brow'].min()) - 0.05 * ipd
        y_hi = float(lm['yb'].max()) + 0.18 * ipd

        roi = valid_mask & (x >= x_lo) & (x <= x_hi) & (y >= y_lo) & (y <= y_hi)
        idx = np.flatnonzero(roi)
        delta_w = np.zeros((len(pts_px), 3), dtype=np.float64)
        w_out = np.zeros(len(pts_px), dtype=np.float64)
        if len(idx) == 0:
            return delta_w, w_out

        xi = x[idx]
        yi = y[idx]
        zi = z0[idx]

        # Interpolate per-column eye landmarks (clamped smoothly beyond corners)
        xs = lm['xs']
        yt = np.interp(xi, xs, lm['yt'])
        yb = np.interp(xi, xs, lm['yb'])
        y_lt = np.interp(xi, xs, lm['y_lash_top'])
        y_cr = np.interp(xi, xs, lm['y_crease'])
        y_br = np.interp(xi, xs, lm['y_brow'])
        H = np.maximum(0.0, yb - yt)

        u_raw = (xi - lm['xmin']) / max(1.0, lm['xmax'] - lm['xmin'])
        u_c = np.clip(u_raw, 0.0, 1.0)
        # Smooth horizontal fade beyond inner & outer corners (preserves outer lash wings cleanly!)
        pad_left = out_pad if side == 'R' else in_pad
        pad_right = in_pad if side == 'R' else out_pad
        wx_left = smoothstep5(1.0 - np.maximum(0.0, lm['xmin'] - xi) / pad_left)
        wx_right = smoothstep5(1.0 - np.maximum(0.0, xi - lm['xmax']) / pad_right)
        wx = wx_left * wx_right

        # Chord between exact inner and outer corners
        y_chord = lm['y_left'] * (1.0 - u_c) + lm['y_right'] * u_c

        # Compute target upper rim drop (dy_up) and lower rim lift (dy_dn) in Portrait px (+y = downward!)
        # Outer side is u_raw <= 0 for Eye.R (viewer left), u_raw >= 1 for Eye.L (viewer right)
        u_out_dist = np.maximum(0.0, 0.16 - u_raw) / 0.16 if side == 'R' else np.maximum(0.0, u_raw - 0.84) / 0.16
        w_outer_wing = smoothstep5(1.0 - np.maximum(0.0, (np.abs(u_raw - (0.0 if side == 'R' else 1.0)) - 0.04) / 0.16))
        if mode == 'blink':
            # V6: Delicate, razor-clean anime closed-eye arc (︶):
            arc_blink = 0.22 * lm['H_max'] * (np.sin(PI * u_c) ** 0.95)
            end_relax = 0.05 * lm['H_max']
            y_close = y_chord + end_relax + arc_blink
            seam_w = 0.22 + 0.78 * (np.sin(PI * u_c) ** 0.30)
            dy_up_rim = (y_close - yt) + 2.4 * seam_w
            dy_dn_rim = (y_close - yb) - 2.0 * seam_w
            wing_drop = 0.042 * ipd * w_outer_wing
            dy_up_rim = dy_up_rim + wing_drop * wx * (1.0 - np.sin(PI * u_c) ** 0.50)
            dy_dn_rim = dy_dn_rim + 0.45 * wing_drop * wx * (1.0 - np.sin(PI * u_c) ** 0.50)
            w_crease_fac = 0.04
        elif mode == 'happy':
            # V6: Joyful single-stroke anime (^ ^) crescent smile:
            arch = 0.24 * lm['H_max'] * (np.sin(PI * u_c) ** 1.00)
            y_close = y_chord - arch - 0.04 * lm['H_max'] * w_outer_wing
            seam_w = 0.26 + 0.74 * (np.sin(PI * u_c) ** 0.28)
            dy_up_rim = (y_close - yt) + 2.6 * seam_w
            dy_dn_rim = (y_close - yb) - 2.2 * seam_w
            dy_dn_rim = dy_dn_rim - 0.022 * ipd * w_outer_wing * wx
            w_crease_fac = 0.04
        elif mode == 'sad':
            # Expressive worried/gentle sad eye: inner upper lid lifts clearly, outer upper lid droops softly
            u_in = u_c if side == 'R' else (1.0 - u_c)  # 0=outer, 1=inner
            dy_up_rim = (0.22 * H) * (1.0 - u_in) ** 1.15 - (0.08 * H) * (u_in ** 1.3)
            dy_dn_rim = -(0.10 * H) * (np.sin(PI * u_c) ** 0.95)
            w_crease_fac = 0.26
        elif mode == 'angry':
            # Sharp unmistakable anime glare: inner upper lid tilts cleanly downward without heavy bar bunching
            u_in = u_c if side == 'R' else (1.0 - u_c)  # 0=outer, 1=inner
            dy_up_rim = (0.28 * H) * (0.14 + 0.86 * (u_in ** 1.15)) * (np.sin(PI * u_c) ** 0.55)
            dy_dn_rim = -(0.18 * H) * (np.sin(PI * u_c) ** 0.85)
            w_crease_fac = 0.24
        elif mode == 'surprised':
            # Wide-eyed anime surprise: upper lid lifts clearly, lower lid drops cleanly
            dy_up_rim = -(0.145 * H) * (np.sin(PI * u_c) ** 0.80)
            dy_dn_rim = +(0.075 * H) * (np.sin(PI * u_c) ** 0.85)
            w_crease_fac = 0.40
        else:
            raise ValueError(mode)

        # Determine whether each vertex belongs to upper lid or lower lid cleanly
        # Split line: mid-opening between yt and yb (with smooth handling right near corners)
        y_split = 0.52 * yt + 0.48 * yb
        # For LashCollar, upper collar overhangs downward past yt into the opening -> classify by distance to yt vs yb!
        is_up = yi <= y_split

        # Vertical weights & sleek anime closed-lash slimming (V7 — STRICT EYEBROW FREEZE!):
        # CRITICAL (universal): Blinking MUST NEVER move or distort the eyebrows!
        # Hard-lock y_brow_guard strictly BELOW the eyebrows (y_br + 18.0) so w_up == 0.0 everywhere on/above eyebrows!
        y_brow_guard = y_br + 18.0
        y_cr_eff = np.maximum(y_brow_guard + 12.0, np.minimum(y_cr, y_lt - 0.042 * ipd))
        w_up = np.zeros_like(yi)
        m_rigid = is_up & (yi >= y_lt)
        m_skin = is_up & (yi < y_lt) & (yi >= y_cr_eff)
        m_above = is_up & (yi < y_cr_eff) & (yi > y_brow_guard)

        w_up[m_rigid] = 1.0
        s_skin = (yi[m_skin] - y_cr_eff[m_skin]) / np.maximum(14.0, y_lt[m_skin] - y_cr_eff[m_skin])
        w_up[m_skin] = w_crease_fac + (1.0 - w_crease_fac) * smoothstep5(s_skin)
        s_abv = (yi[m_above] - y_brow_guard[m_above]) / np.maximum(12.0, y_cr_eff[m_above] - y_brow_guard[m_above])
        w_up[m_above] = w_crease_fac * smoothstep5(s_abv)

        if (not is_collar) and (mode in ('blink', 'happy', 'angry')):
            # Compress lash thickness smoothly: at yi=yt -> extra_dn=0; at yi=y_lt -> extra_dn=(1 - keep_r)*(yt - y_lt)
            # Allow full detected lash_h up to 0.125*ipd so ZERO black lash pixels leak into the stretched skin band!
            # In 'angry', 0.48 compression keeps the descending upper lash sleek instead of a thick boxy bar.
            keep_r = 0.20 if mode in ('blink', 'happy') else 0.48
            lash_h = np.clip(yt - y_lt, 0.0, 0.135 * ipd)
            comp_env = 0.78 + 0.22 * (np.sin(PI * u_c) ** 0.35)
            extra_at_ylt = (1.0 - keep_r) * lash_h * comp_env
            dy_up_base = np.zeros_like(yi)
            s_lash = np.clip((yt[m_rigid] - yi[m_rigid]) / np.maximum(6.0, lash_h[m_rigid]), 0.0, 1.0)
            dy_up_base[m_rigid] = dy_up_rim[m_rigid] + extra_at_ylt[m_rigid] * s_lash
            dy_at_ylt = dy_up_rim + extra_at_ylt
            dy_up_base[m_skin] = w_up[m_skin] * dy_at_ylt[m_skin]
            dy_up_base[m_above] = w_up[m_above] * dy_at_ylt[m_above]
        elif is_collar and (mode in ('blink', 'happy')):
            # CRITICAL (universal): Collapse ENTIRE LashCollar (upper + lower) onto closed seam AND tuck -3.2 mm
            # cleanly behind the opaque closed eyelid skin so ZERO spiky black chunks or hanging lumps appear!
            y_target_c = yt + dy_up_rim
            dy_up_base = (y_target_c - yi) * 0.96
        else:
            dy_up_base = w_up * dy_up_rim

        # LOWER LID:
        #   - Between y_split and yb: w = 1.0
        #   - Below yb down to yb + lower_falloff: C2 smoothstep from 1.0 to 0.0
        low_span = (0.165 if mode == 'happy' else 0.130) * ipd
        w_dn = np.zeros_like(yi)
        m_dn_rim = (~is_up) & (yi <= yb + 4.0)
        m_dn_chk = (~is_up) & (yi > yb + 4.0) & (yi < yb + low_span)
        w_dn[m_dn_rim] = 1.0
        s_dn = 1.0 - (yi[m_dn_chk] - (yb[m_dn_chk] + 4.0)) / max(10.0, low_span - 4.0)
        w_dn[m_dn_chk] = smoothstep5(s_dn)

        # Combine with smooth horizontal falloff (full-width collapse for LashCollar in closed modes!)
        if is_collar and mode in ('blink', 'happy'):
            dy_px = dy_up_base
        else:
            dy_px = wx * (dy_up_base + w_dn * dy_dn_rim)
        w_tot = wx * np.maximum(w_up, w_dn)

        x_new = xi.copy()
        y_new = yi + dy_px

        # PURE TANGENTIAL SOCKET DEPTH PROJECTION (ZERO ARTIFICIAL PROTRUSION!)
        z_surf_0 = surf['eval'](np.c_[xi, yi])
        z_surf_1 = surf['eval'](np.c_[x_new, y_new])
        res_0 = zi - z_surf_0

        if is_collar:
            # Open modes: collar hugs z_lid + 0.14 mm strictly; closed modes: tucks -3.2 mm cleanly behind
            # opaque closed eyelid skin so ONLY the sleek compressed lash line on Mesh_0 is visible!
            if mode in ('blink', 'happy'):
                z_new = z_surf_1 - 3.20 * head_scale
            else:
                z_new = z_surf_1 + 0.14
        else:
            # Smoothly relax any minor neutral triangle bumps on the sliding eyelid onto the glass-smooth z_lid!
            # IMPORTANT: preserve seal ring offset (-1.55 mm behind z_lid) so the dark inner thickness rim
            # stays tucked cleanly behind the closed lash line and seals 100% against any side-view gap!
            is_seal_arr = np.zeros(len(idx), dtype=bool)
            if seal_indices:
                for local_k, vi in enumerate(idx):
                    if int(vi) in seal_indices:
                        is_seal_arr[local_k] = True
            relax = np.where(is_seal_arr, 0.0, 0.80 * w_tot)
            z_new = z_surf_1 + (1.0 - relax) * res_0
            # Keep non-seal eyelid rim strictly >= z_surf_1 - 0.15 mm when sliding over globe
            over_eye = (~is_seal_arr) & (u_raw > 0.02) & (u_raw < 0.98) & (y_new > yt - 5.0) & (y_new < yb + 5.0) & (w_tot > 0.35)
            z_new = np.where(over_eye, np.maximum(z_new, z_surf_1 - 0.10), z_new)
            # At closed seam (blink / happy), upper lid glides +0.28 mm cleanly in front of lower lid
            # so overlapping upper lash cleanly covers lower lid edge with zero Z-fighting!
            if mode in ('blink', 'happy'):
                z_new = z_new + np.where((~is_seal_arr) & is_up, 0.28 * w_up * wx, 0.0)
                z_new = z_new - np.where((~is_seal_arr) & (~is_up), 0.18 * w_dn * wx, 0.0)

        new_w = px_to_world(np.c_[x_new, y_new, z_new])
        old_w = px_to_world(np.c_[xi, yi, zi])
        delta_w[idx] = new_w - old_w
        w_out[idx] = w_tot
        return delta_w, w_out

    def enforce_eye_chord_clearance_rep(delta_rep: np.ndarray, side: str, seal_indices: set[int]) -> np.ndarray:
        """Post-smoothing safety guard on welded rep: ensures no non-seal eyelid vertex sliding
        across the eye opening dips behind z_chord + 0.15 mm (ZERO iris clipping at 25/50/75/100%).
        """
        lm = eye_lms[side]
        surf = eye_surfs[side]
        new_px = world_to_px(rep_co + delta_rep)
        x, y, z = new_px[:, 0], new_px[:, 1], new_px[:, 2]
        in_eye = (x > lm['xmin'] + 4.0) & (x < lm['xmax'] - 4.0) & (y > lm['yt'].min() - 10.0) & (y < lm['yb'].max() + 10.0)
        moved = np.linalg.norm(delta_rep, axis=1) > 1e-4
        cand = np.flatnonzero(in_eye & moved)
        if len(cand) == 0:
            return delta_rep
        if seal_indices:
            cand = np.array([v for v in cand if int(v) not in seal_indices], dtype=np.int32)
        if len(cand) == 0:
            return delta_rep
        z_min_req = surf['eval_chord'](new_px[cand, :2]) + 0.15
        z_cur = new_px[cand, 2]
        fix = z_cur < z_min_req
        if np.any(fix):
            out = delta_rep.copy()
            fix_v = cand[fix]
            out[fix_v, 1] = (-0.001 * z_min_req[fix]) - rep_co[fix_v, 1]
            return out
        return delta_rep

    # Build atomic eye keys (Head on welded rep + synchronized LashCollar.R / LashCollar.L!)
    for side, col_ob, col_px, col_co, seal_s in (
        ('R', collar_r, cr_px, cr_co, seal_r_rep),
        ('L', collar_l, cl_px, cl_co, seal_l_rep),
    ):
        for k_prefix, mode in (('blink', 'blink'), ('happy_eye', 'happy')):
            kname = f'{k_prefix}_{side}'
            dw, wm = compute_eye_delta(rep_px, side, mode, is_movable_rep, is_collar=False, seal_indices=seal_s)
            sm_mask = wm.copy()
            for vi in seal_s:
                sm_mask[vi] = 0.0
            dw = laplacian_smooth_masked_y_rep(dw, sm_mask, iters=18, lam=0.50)
            dw = enforce_eye_chord_clearance_rep(dw, side, seal_s)
            add_head_key_from_rep(kname, dw)

            dc, _ = compute_eye_delta(col_px, side, mode, np.ones(len(col_px), bool), is_collar=True)
            add_aux_key(col_ob, col_co, kname, dc)

    # Bilateral emotion eye keys (sad_eye, angry_eye, surprised_eye)
    for kname, mode in (('sad_eye', 'sad'), ('angry_eye', 'angry'), ('surprised_eye', 'surprised')):
        dw_r, wm_r = compute_eye_delta(rep_px, 'R', mode, is_movable_rep, False, seal_r_rep)
        dw_l, wm_l = compute_eye_delta(rep_px, 'L', mode, is_movable_rep, False, seal_l_rep)
        dw = dw_r + dw_l
        sm_mask = np.maximum(wm_r, wm_l)
        for vi in (seal_r_rep | seal_l_rep):
            sm_mask[vi] = 0.0
        dw = laplacian_smooth_masked_y_rep(dw, sm_mask, iters=10, lam=0.45)
        add_head_key_from_rep(kname, dw)

        dc_r, _ = compute_eye_delta(cr_px, 'R', mode, np.ones(len(cr_px), bool), True)
        dc_l, _ = compute_eye_delta(cl_px, 'L', mode, np.ones(len(cl_px), bool), True)
        add_aux_key(collar_r, cr_co, kname, dc_r)
        add_aux_key(collar_l, cl_co, kname, dc_l)

    print("[Pass4] Built welded-rep tangential eye shape keys (blink_L/R, happy_eye_L/R, sad/angry/surprised_eye)")

    # -------------------------------------------------------------------------
    # 5B. Pure Tangential Eyebrow Shape Keys (strictly inside is_movable_rep!)
    # -------------------------------------------------------------------------
    brow_y_med = 0.5 * (float(np.median(eye_lms['R']['y_brow'])) + float(np.median(eye_lms['L']['y_brow'])))
    fh_mask = (
        is_movable_rep
        & (np.abs(rep_px[:, 0] - x_mid) < 0.90 * ipd)
        & (rep_px[:, 1] > brow_y_med - 0.16 * ipd)
        & (rep_px[:, 1] < brow_y_med + 0.14 * ipd)
    )
    fh_ctr = np.array([x_mid, brow_y_med], dtype=np.float64)
    fh_coef = fit_quad_2d(rep_px[fh_mask, :2], rep_px[fh_mask, 2], fh_ctr, scale=600.0)

    def build_brow_key(kname: str, dy_inner_px: float, dy_mid_px: float, dy_outer_px: float, dx_inward_px: float = 0.0):
        delta_rep = np.zeros((n_rep, 3), dtype=np.float64)
        for side in ('R', 'L'):
            lm = eye_lms[side]
            x_lo = lm['xmin'] - 0.10 * ipd
            x_hi = lm['xmax'] + 0.10 * ipd
            y_hi = float(lm['y_crease'].min()) - 6.0  # strictly above double-eyelid crease!
            y_lo = float(lm['y_brow'].min()) - 0.13 * ipd
            roi = is_movable_rep & (rep_px[:, 0] >= x_lo) & (rep_px[:, 0] <= x_hi) & (rep_px[:, 1] >= y_lo) & (rep_px[:, 1] <= y_hi)
            idx = np.flatnonzero(roi)
            if len(idx) == 0:
                continue
            xi, yi, zi = rep_px[idx, 0], rep_px[idx, 1], rep_px[idx, 2]
            yb = np.interp(xi, lm['xs'], lm['y_brow'])
            yc = np.interp(xi, lm['xs'], lm['y_crease'])

            u = np.clip((xi - lm['xmin']) / max(1.0, lm['xmax'] - lm['xmin']), 0.0, 1.0)
            u_in = u if side == 'R' else (1.0 - u)
            wx = smoothstep5(1.0 - np.maximum(0.0, lm['xmin'] - xi) / (0.09 * ipd)) * smoothstep5(1.0 - np.maximum(0.0, xi - lm['xmax']) / (0.09 * ipd))

            span_dn = np.maximum(14.0, (yc - 8.0) - yb)
            span_up = 0.11 * ipd
            wy = np.where(
                yi >= yb,
                smoothstep5(1.0 - (yi - yb) / span_dn),
                smoothstep5(1.0 - (yb - yi) / span_up),
            )
            w = wx * wy

            dy_curve = (
                dy_outer_px * (1.0 - u_in) ** 2
                + 2.0 * dy_mid_px * u_in * (1.0 - u_in)
                + dy_inner_px * (u_in ** 2)
            )
            sign_in = 1.0 if side == 'R' else -1.0
            dx_px = w * sign_in * dx_inward_px * (0.3 + 0.7 * u_in)
            dy_px = w * dy_curve

            x_new = xi + dx_px
            y_new = yi + dy_px
            dz_surf = eval_quad_2d(np.c_[x_new, y_new], fh_ctr, fh_coef, 600.0) - eval_quad_2d(np.c_[xi, yi], fh_ctr, fh_coef, 600.0)
            z_new = zi + dz_surf

            delta_rep[idx] += px_to_world(np.c_[x_new, y_new, z_new]) - px_to_world(np.c_[xi, yi, zi])
        # Smooth brow displacement field across welded forehead mesh so surprised/angry brows NEVER show serrated edges!
        b_sm = (np.linalg.norm(delta_rep, axis=1) > 1e-5).astype(np.float64)
        delta_rep = laplacian_smooth_masked_y_rep(delta_rep, b_sm, iters=8, lam=0.45)
        add_head_key_from_rep(kname, delta_rep)

    # Note: -y_px is UPWARD on the face, +y_px is DOWNWARD!
    build_brow_key('brow_happy',     dy_inner_px=-18.0, dy_mid_px=-22.0, dy_outer_px=-14.0)
    build_brow_key('brow_sad',       dy_inner_px=-32.0, dy_mid_px=-6.0,  dy_outer_px=+20.0, dx_inward_px=+10.0)
    build_brow_key('brow_angry',     dy_inner_px=+38.0, dy_mid_px=+10.0, dy_outer_px=-18.0, dx_inward_px=+12.0)
    build_brow_key('brow_surprised', dy_inner_px=-32.0, dy_mid_px=-36.0, dy_outer_px=-22.0)
    print("[Pass4] Built welded-rep tangential brow shape keys (brow_happy/sad/angry/surprised)")

    # -------------------------------------------------------------------------
    # 5C. Watertight 3D Anatomical Jaw-Arc Mouth Visemes & Emotions (welded rep!)
    # -------------------------------------------------------------------------
    jaw_hinge_y = -mouth_fwd_m + 0.085 * head_scale
    jaw_hinge_z = mouth_ctr_w[2] + 0.058 * head_scale

    def jaw_arc_offset(pts_w: np.ndarray, dz_drop_m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        ry = pts_w[:, 1] - jaw_hinge_y
        rz = pts_w[:, 2] - jaw_hinge_z
        theta = dz_drop_m / np.maximum(0.045 * head_scale, -ry)
        c_t = np.cos(theta)
        s_t = np.sin(theta)
        dy = (ry * c_t + rz * s_t) - ry
        dz = (-ry * s_t + rz * c_t) - rz
        return dy, dz

    mx_c, my_c = float(mouth_px_ctr[0]), float(mouth_px_ctr[1])
    mouth_roi_mask = (
        is_movable_rep
        & (np.abs(rep_px[:, 0] - mx_c) < 0.44 * ipd)
        & (rep_px[:, 1] > my_c - 0.16 * ipd)
        & (rep_px[:, 1] < my_c + 0.36 * ipd)
    )
    m_idx = np.flatnonzero(mouth_roi_mask)

    m_ring_id = np.full(len(m_idx), -1, dtype=np.int32)
    m_pol = np.zeros(len(m_idx), dtype=np.float64)
    m_lip_u = np.zeros(len(m_idx), dtype=np.float64)
    for loc_k, ri_v in enumerate(m_idx):
        if int(ri_v) in oral_meta_rep:
            ri, pol, lu, _ = oral_meta_rep[int(ri_v)]
            m_ring_id[loc_k] = ri
            m_pol[loc_k] = pol
            m_lip_u[loc_k] = lu

    m_co0 = rep_co[m_idx]
    is_outer_skin = (m_ring_id < 0)

    def build_mouth_key(
        kname: str,
        up_lift_mm: float,
        dn_drop_mm: float,
        width_scale: float,
        corner_dz_mm: float,
        pucker_fwd_mm: float = 0.0,
        up_arch_pow: float = 0.72,
        dn_arch_pow: float = 0.78,
        tongue_dz_mm: float = 0.0,
        tongue_dy_mm: float = 0.0,
        teeth_dz_mm: float = 0.0,
    ):
        # Scale all physical mm displacements by head_scale so visemes open identically on 64mm real heads and ~213mm raw Hunyuan heads!
        up_lift_mm = up_lift_mm * head_scale
        dn_drop_mm = dn_drop_mm * head_scale
        corner_dz_mm = corner_dz_mm * head_scale
        pucker_fwd_mm = pucker_fwd_mm * head_scale
        tongue_dz_mm = tongue_dz_mm * head_scale
        tongue_dy_mm = tongue_dy_mm * head_scale
        teeth_dz_mm = teeth_dz_mm * head_scale

        delta_rep = np.zeros((n_rep, 3), dtype=np.float64)
        dx_m = np.zeros(len(m_idx), dtype=np.float64)
        dy_m = np.zeros(len(m_idx), dtype=np.float64)
        dz_m = np.zeros(len(m_idx), dtype=np.float64)

        u_raw = (m_co0[:, 0] - mouth_ctr_w[0]) / max(1e-5, mouth_half_w_m)
        u_c = np.clip(u_raw, -1.0, 1.0)
        bell_up = np.maximum(0.0, 1.0 - u_c * u_c) ** up_arch_pow
        bell_dn = np.maximum(0.0, 1.0 - u_c * u_c) ** dn_arch_pow

        dist_out_x = np.maximum(0.0, np.abs(m_co0[:, 0] - mouth_ctr_w[0]) - mouth_half_w_m)
        wx_cheek = smoothstep5(1.0 - dist_out_x / (0.026 * head_scale))

        up_dz_rim = (up_lift_mm * 0.001) * bell_up + (corner_dz_mm * 0.001) * (1.0 - bell_up) * wx_cheek
        dn_dz_rim = (dn_drop_mm * 0.001) * bell_dn + (corner_dz_mm * 0.001) * (1.0 - bell_dn) * wx_cheek

        dz_from_seam = m_co0[:, 2] - mouth_ctr_w[2]
        # Propagate topological upper/lower polarity from lip_loop (ring 0) outward 5 hops across the entire
        # mouth annulus (ring4->ring3->ring2->ring1->ring0) via BFS on the welded graph so even strongly smiling
        # anime mouths open wide & symmetric with ZERO pinched corners!
        is_up_skin = is_outer_skin & (dz_from_seam >= 0.0)
        is_dn_skin = is_outer_skin & (dz_from_seam < 0.0)
        if not hasattr(build_mouth_key, '_adj_pol_override'):
            loc_of_rep = {int(ri_v): lk for lk, ri_v in enumerate(m_idx)}
            # Build local adjacency list for mouth ROI
            loc_adj = [[] for _ in range(len(m_idx))]
            for ea, eb in zip(edge_a, edge_b):
                ea_i, eb_i = int(ea), int(eb)
                la, lb = loc_of_rep.get(ea_i), loc_of_rep.get(eb_i)
                if la is not None and lb is not None:
                    loc_adj[la].append(lb)
                    loc_adj[lb].append(la)
            ov_pol = np.zeros(len(m_idx), dtype=np.float64)
            frontier = []
            for lk in range(len(m_idx)):
                if m_ring_id[lk] == 0 and abs(m_pol[lk]) > 0.5:
                    ov_pol[lk] = float(m_pol[lk])
                    frontier.append(lk)
            for _hop in range(5):
                nxt_frontier = []
                for lk in frontier:
                    p_val = ov_pol[lk]
                    for nb_lk in loc_adj[lk]:
                        if m_ring_id[nb_lk] < 0 and ov_pol[nb_lk] == 0.0:
                            if abs(m_co0[nb_lk, 0] - mouth_ctr_w[0]) < mouth_half_w_m * 1.18:
                                ov_pol[nb_lk] = p_val
                                nxt_frontier.append(nb_lk)
                frontier = nxt_frontier
            build_mouth_key._adj_pol_override = ov_pol
        ov_p = build_mouth_key._adj_pol_override
        is_up_skin = np.where(ov_p > 0.5, True, np.where(ov_p < -0.5, False, is_up_skin))
        is_dn_skin = np.where(ov_p < -0.5, True, np.where(ov_p > 0.5, False, is_dn_skin))

        # CRITICAL (universal): Keep mouth-open lower-lip falloff strictly ABOVE the chin silhouette!
        # chin_span_m = 0.020 * head_scale (~20mm below mouth) ensures opening aa/oh/happy_closed NEVER elongates or bulges the chin!
        nose_guard_m = 0.015 * head_scale
        w_up_skin = smoothstep5(1.0 - np.maximum(0.0, dz_from_seam) / nose_guard_m) * wx_cheek
        chin_span_m = 0.020 * head_scale
        w_dn_skin = smoothstep5(1.0 - np.maximum(0.0, -dz_from_seam) / chin_span_m) * wx_cheek

        dz_up_s = w_up_skin * up_dz_rim
        dx_up_s = w_up_skin * (m_co0[:, 0] - mouth_ctr_w[0]) * (width_scale - 1.0)
        dy_up_s = -w_up_skin * (pucker_fwd_mm * 0.001) * bell_up + 0.14 * np.abs(dx_up_s) * (1.0 if width_scale > 1.0 else -0.5)

        dz_dn_target = w_dn_skin * dn_dz_rim
        dy_jaw, dz_jaw = jaw_arc_offset(m_co0, dz_dn_target)
        dx_dn_s = w_dn_skin * (m_co0[:, 0] - mouth_ctr_w[0]) * (width_scale - 1.0)
        dy_dn_s = dy_jaw - w_dn_skin * (pucker_fwd_mm * 0.001) * bell_dn

        dx_m = np.where(is_up_skin, dx_up_s, np.where(is_dn_skin, dx_dn_s, 0.0))
        dy_m = np.where(is_up_skin, dy_up_s, np.where(is_dn_skin, dy_dn_s, 0.0))
        dz_m = np.where(is_up_skin, dz_up_s, np.where(is_dn_skin, dz_jaw, 0.0))

        in_oral = (m_ring_id >= 0)
        if np.any(in_oral):
            ring_follow = np.array([1.00, 0.96, 0.90, 0.80, 0.58, 0.34, 0.15, 0.04, 0.0, 0.0, 0.0], dtype=np.float64)
            rf = ring_follow[np.clip(m_ring_id, 0, len(ring_follow) - 1)]

            bu = np.maximum(0.0, 1.0 - m_lip_u * m_lip_u) ** up_arch_pow
            bd = np.maximum(0.0, 1.0 - m_lip_u * m_lip_u) ** dn_arch_pow
            lip_up_t = (up_lift_mm * 0.001) * bu + (corner_dz_mm * 0.001) * (1.0 - bu)
            lip_dn_t = (dn_drop_mm * 0.001) * bd + (corner_dz_mm * 0.001) * (1.0 - bd)
            lip_mid_t = (corner_dz_mm * 0.001) * np.ones_like(m_lip_u)

            o_dz_req = rf * np.where(m_pol > 0.5, lip_up_t, np.where(m_pol < -0.5, lip_dn_t, lip_mid_t))
            o_dy_jaw, o_dz_jaw = jaw_arc_offset(m_co0, o_dz_req)
            o_dz = np.where(m_pol < -0.5, o_dz_jaw, o_dz_req)
            o_dy = np.where(m_pol < -0.5, o_dy_jaw, 0.0)
            open_mag = max(0.0, (-dn_drop_mm + up_lift_mm) / 14.0)
            is_roll_ring = (m_ring_id >= 1) & (m_ring_id <= 2)
            o_dy -= np.where(is_roll_ring, (pucker_fwd_mm * 0.001) * rf * np.maximum(bu, bd), 0.0)
            o_dz += np.where(is_roll_ring, m_pol * 0.00035 * open_mag * np.maximum(bu, bd), 0.0)
            o_dx = rf * (m_co0[:, 0] - mouth_ctr_w[0]) * (width_scale - 1.0)

            dx_m = np.where(in_oral, o_dx, dx_m)
            dy_m = np.where(in_oral, o_dy, dy_m)
            dz_m = np.where(in_oral, o_dz, dz_m)

        delta_rep[m_idx, 0] = dx_m
        delta_rep[m_idx, 1] = dy_m
        delta_rep[m_idx, 2] = dz_m
        # Smooth closed-mouth emotion keys (happy_soft / sad_mouth) across welded mouth vertices so smile/frown curves are butter-smooth
        if abs(up_lift_mm - dn_drop_mm) < 2.2 * head_scale:
            m_sm = np.zeros(n_rep, dtype=np.float64)
            m_sm[m_idx] = 1.0
            delta_rep = laplacian_smooth_masked_y_rep(delta_rep, m_sm, iters=8, lam=0.50)
        add_head_key_from_rep(kname, delta_rep)

        t_delta = np.zeros_like(tongue_co)
        if abs(tongue_dz_mm) > 1e-4 or abs(tongue_dy_mm) > 1e-4:
            y_norm = np.clip((tongue_co[:, 1] - tongue_co[:, 1].min()) / max(1e-5, tongue_co[:, 1].max() - tongue_co[:, 1].min()), 0.0, 1.0)
            w_tip = smoothstep5(1.0 - y_norm)
            t_delta[:, 2] = (tongue_dz_mm * 0.001) * (0.35 + 0.65 * w_tip)
            t_delta[:, 1] = (tongue_dy_mm * 0.001) * w_tip
        add_aux_key(tongue_obj, tongue_co, kname, t_delta)

        te_delta = np.zeros_like(teeth_co)
        if abs(teeth_dz_mm) > 1e-4:
            te_delta[:, 2] = teeth_dz_mm * 0.001
        add_aux_key(teeth_obj, teeth_co, kname, te_delta)

    # Visemes (tuned to authentic VRoid / Genshin anime proportions!)
    build_mouth_key('aa', up_lift_mm=+2.8, dn_drop_mm=-13.6, width_scale=1.14, corner_dz_mm=+0.7,
                    pucker_fwd_mm=0.4, up_arch_pow=0.60, dn_arch_pow=0.68,
                    tongue_dz_mm=-3.0, tongue_dy_mm=-1.1, teeth_dz_mm=+0.2)
    build_mouth_key('ih', up_lift_mm=+1.6, dn_drop_mm=-4.8,  width_scale=1.24, corner_dz_mm=+1.4,
                    pucker_fwd_mm=-0.3, up_arch_pow=0.58, dn_arch_pow=0.68,
                    tongue_dz_mm=-1.0, teeth_dz_mm=-0.3)
    build_mouth_key('ou', up_lift_mm=+1.6, dn_drop_mm=-6.2,  width_scale=0.66, corner_dz_mm=-0.4,
                    pucker_fwd_mm=2.2, up_arch_pow=0.72, dn_arch_pow=0.76,
                    tongue_dz_mm=-2.0, tongue_dy_mm=+1.2, teeth_dz_mm=+1.2)
    build_mouth_key('ee', up_lift_mm=+2.0, dn_drop_mm=-6.4,  width_scale=1.30, corner_dz_mm=+2.0,
                    pucker_fwd_mm=-0.2, up_arch_pow=0.55, dn_arch_pow=0.66,
                    tongue_dz_mm=-1.4, teeth_dz_mm=-0.2)
    build_mouth_key('oh', up_lift_mm=+3.2, dn_drop_mm=-12.2, width_scale=0.68, corner_dz_mm=-0.4,
                    pucker_fwd_mm=2.2, up_arch_pow=0.78, dn_arch_pow=0.82,
                    tongue_dz_mm=-3.0, tongue_dy_mm=+0.8, teeth_dz_mm=+0.8)

    # Emotion mouths
    build_mouth_key('happy_mouth_soft',  up_lift_mm=+0.2, dn_drop_mm=-0.4, width_scale=1.22, corner_dz_mm=+4.4,
                    up_arch_pow=0.78, dn_arch_pow=0.78)
    build_mouth_key('happy_mouth_smile', up_lift_mm=+2.0, dn_drop_mm=-8.6, width_scale=1.22, corner_dz_mm=+4.4,
                    pucker_fwd_mm=-0.8, up_arch_pow=0.54, dn_arch_pow=0.68, tongue_dz_mm=-2.2, teeth_dz_mm=-0.1)
    build_mouth_key('sad_mouth',         up_lift_mm=+0.8, dn_drop_mm=-0.4, width_scale=0.88, corner_dz_mm=-4.2,
                    up_arch_pow=0.75, dn_arch_pow=0.75)
    build_mouth_key('angry_mouth',       up_lift_mm=+2.0, dn_drop_mm=-6.2, width_scale=1.10, corner_dz_mm=-4.2,
                    up_arch_pow=0.62, dn_arch_pow=0.68, tongue_dz_mm=-1.6, teeth_dz_mm=-0.3)
    build_mouth_key('surprised_mouth',   up_lift_mm=+2.8, dn_drop_mm=-11.2, width_scale=0.78, corner_dz_mm=-0.4,
                    pucker_fwd_mm=1.6, up_arch_pow=0.66, dn_arch_pow=0.72,
                    tongue_dz_mm=-2.8, tongue_dy_mm=+0.8, teeth_dz_mm=+0.8)

    print("[Pass4] Built watertight 3D jaw-arc mouth visemes & emotions (Head + UpperTeeth + Tongue)")

    # Build VRM 1.0 single-slider convenience keys (combining atomic keys additively onto Basis)
    def add_combined_key(new_name: str, parts: list[tuple[str, float]]):
        for ob in [head, collar_r, collar_l, teeth_obj, tongue_obj]:
            sk = ob.data.shape_keys
            if not sk:
                continue
            kbs = sk.key_blocks
            if new_name in kbs:
                continue
            n_v = len(ob.data.vertices)
            basis = np.empty(n_v * 3, np.float64)
            kbs['Basis'].data.foreach_get('co', basis)
            acc = np.zeros(n_v * 3, np.float64)
            any_found = False
            for src_k, w_k in parts:
                if src_k in kbs:
                    arr = np.empty(n_v * 3, np.float64)
                    kbs[src_k].data.foreach_get('co', arr)
                    acc += float(w_k) * (arr - basis)
                    any_found = True
            if any_found:
                nk = ob.shape_key_add(name=new_name, from_mix=False)
                nk.value = 0.0
                nk.data.foreach_set('co', (basis + acc).astype(np.float32))

    add_combined_key('blink', [('blink_L', 1.0), ('blink_R', 1.0)])
    add_combined_key('blinkLeft', [('blink_L', 1.0)])
    add_combined_key('blinkRight', [('blink_R', 1.0)])
    add_combined_key('happy_soft', [('happy_mouth_soft', 1.0), ('brow_happy', 0.65)])
    add_combined_key('happy_closed', [('happy_eye_L', 1.0), ('happy_eye_R', 1.0), ('happy_mouth_smile', 1.0), ('brow_happy', 1.0)])
    add_combined_key('sad', [('sad_eye', 1.0), ('brow_sad', 1.0), ('sad_mouth', 1.0)])
    add_combined_key('angry', [('angry_eye', 1.0), ('brow_angry', 1.0), ('angry_mouth', 1.0)])
    add_combined_key('surprised', [('surprised_eye', 1.0), ('brow_surprised', 1.0), ('surprised_mouth', 1.0)])
    print('[Pass4] Added VRM 1.0 convenience keys (blink, blinkLeft, blinkRight, happy_soft, happy_closed, sad, angry, surprised)')

    # -------------------------------------------------------------------------
    # STEP 5b: Universal Lossless <100 MB Auto-Compaction (prunes dead shader
    # branches, bypassed MIX(Fac=0/1) history layers, hidden archival backup meshes,
    # bakes Face_Shape into Basis & keeps the 13 clean VRM 1.0 expression keys,
    # and caps >4K non-face background textures without touching Front8K face/iris/lash!)
    # -------------------------------------------------------------------------
    if do_compact:
        # 0. Bake Face_Shape into Basis on head & remove intermediate sub-part keys so VRM has 14 clean keys (Basis + 13 VRM!)
        vrm_keep = {
            'Basis', 'blink', 'blinkLeft', 'blinkRight',
            'happy_soft', 'happy_closed', 'sad', 'angry', 'surprised',
            'aa', 'ih', 'ou', 'ee', 'oh',
        }
        if head.data.shape_keys and 'Face_Shape' in head.data.shape_keys.key_blocks:
            kbs_h = head.data.shape_keys.key_blocks
            nv_h = len(head.data.vertices)
            b_arr = np.empty(nv_h * 3, np.float64)
            f_arr = np.empty(nv_h * 3, np.float64)
            kbs_h['Basis'].data.foreach_get('co', b_arr)
            kbs_h['Face_Shape'].data.foreach_get('co', f_arr)
            fs_delta = f_arr - b_arr
            # Shift Basis AND every expression key by fs_delta so every key stays 100% identical relative to neutral!
            kbs_h['Basis'].data.foreach_set('co', f_arr.astype(np.float32))
            for kb in kbs_h:
                if kb.name in ('Basis', 'Face_Shape'):
                    continue
                k_arr = np.empty(nv_h * 3, np.float64)
                kb.data.foreach_get('co', k_arr)
                kb.data.foreach_set('co', (k_arr + fs_delta).astype(np.float32))
            head.shape_key_remove(kbs_h['Face_Shape'])
            head.data.vertices.foreach_set('co', f_arr.astype(np.float32))
            head.data.update()

        for ob in [head, collar_r, collar_l, teeth_obj, tongue_obj]:
            if not ob.data.shape_keys:
                continue
            for kb in list(ob.data.shape_keys.key_blocks):
                if kb.name not in vrm_keep:
                    ob.shape_key_remove(kb)

        # 1. Remove hidden unrendered archival/legacy backup mesh objects (e.g. HY | archival source, hidden Oral cavity)
        removed_objs = []
        for ob in list(bpy.data.objects):
            if ob.type == 'MESH' and ob != head and ob.hide_viewport and ob.hide_render:
                removed_objs.append(ob.name)
                bpy.data.objects.remove(ob, do_unlink=True)

        # 2. Collapse constant-factor (0.0 / 1.0) PURE MIX nodes ONLY (NEVER MULTIPLY/ADD!) & prune dead nodes
        pruned_nodes = 0
        for mat in list(bpy.data.materials):
            if not mat or not mat.use_nodes or not mat.node_tree:
                continue
            nt = mat.node_tree
            changed = True
            while changed:
                changed = False
                for n in list(nt.nodes):
                    if n.type == 'MIX_RGB' and n.blend_type == 'MIX' and not n.inputs[0].is_linked:
                        fac = float(n.inputs[0].default_value)
                        src_inp = n.inputs[2] if fac >= 0.9999 else (n.inputs[1] if fac <= 0.0001 else None)
                        if src_inp is not None and src_inp.is_linked:
                            src_sock = src_inp.links[0].from_socket
                            for out_lk in list(n.outputs[0].links):
                                nt.links.new(src_sock, out_lk.to_socket)
                            nt.nodes.remove(n)
                            pruned_nodes += 1
                            changed = True
                            break
                    elif n.type == 'MIX' and n.data_type == 'RGBA' and n.blend_type == 'MIX' and not n.inputs[0].is_linked:
                        fac = float(n.inputs[0].default_value)
                        src_inp = n.inputs[7] if fac >= 0.9999 else (n.inputs[6] if fac <= 0.0001 else None)
                        if src_inp is not None and src_inp.is_linked:
                            src_sock = src_inp.links[0].from_socket
                            for out_lk in list(n.outputs[2].links):
                                nt.links.new(src_sock, out_lk.to_socket)
                            nt.nodes.remove(n)
                            pruned_nodes += 1
                            changed = True
                            break
            outs = [n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL']
            if outs:
                live = set(outs)
                stack = list(outs)
                while stack:
                    cur = stack.pop()
                    for inp in cur.inputs:
                        for lk in inp.links:
                            if lk.from_node not in live:
                                live.add(lk.from_node)
                                stack.append(lk.from_node)
                for n in list(nt.nodes):
                    if n not in live:
                        nt.nodes.remove(n)
                        pruned_nodes += 1

        # 3. Purge all orphaned images / meshes / materials recursively
        for _ in range(4):
            bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)

        # 4. Cap >max_bg_tex non-face background textures (NEVER touches Front8K face/iris/lash!)
        resized_imgs = []
        if max_bg_tex > 0:
            for im in list(bpy.data.images):
                if im.users == 0 or im.name.startswith('Front8K') or im.name == 'Render Result':
                    continue
                w_im, h_im = int(im.size[0]), int(im.size[1])
                if max(w_im, h_im) > max_bg_tex:
                    scale_f = float(max_bg_tex) / float(max(w_im, h_im))
                    nw = max(64, int(round(w_im * scale_f)))
                    nh = max(64, int(round(h_im * scale_f)))
                    # Load pixels into memory first, scale cleanly, then re-pack!
                    _ = im.pixels[0]
                    im.scale(nw, nh)
                    im.pack()
                    resized_imgs.append(f'{im.name}({w_im}x{h_im}->{nw}x{nh})')
        print(f'[Pass4] Lossless compact: removed_hidden_objs={removed_objs}, pruned_dead_nodes={pruned_nodes}, capped_bg_imgs={resized_imgs}')

    # Save Pass 4 .blend!
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)
    build_sec = time.perf_counter() - t0
    print(f"[Pass4] SAVED {out_blend} ({out_blend.stat().st_size / 1048576:.1f} MB) in {build_sec:.1f}s")


    # -------------------------------------------------------------------------
    # STEP 6: Standardized Self-Contained 6-View Render & 0% Reset Verification
    # -------------------------------------------------------------------------
    sk_objs = [head, collar_r, collar_l, teeth_obj, tongue_obj]

    def set_weights(wdict: dict[str, float]):
        for ob in sk_objs:
            if not ob.data.shape_keys:
                continue
            for kb in ob.data.shape_keys.key_blocks:
                if kb.name in ('Basis', 'Face_Shape'):
                    continue
                kb.value = float(wdict.get(kb.name, 0.0))

    set_weights({})
    bpy.context.view_layer.update()
    ev0 = head.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    co_ref = np.empty((len(ev0.vertices), 3), np.float64)
    ev0.vertices.foreach_get('co', co_ref.ravel())

    if do_render and render_dir is not None:
        scene.render.engine = 'BLENDER_EEVEE'
        scene.render.resolution_percentage = 100
        scene.render.use_border = False
        scene.render.film_transparent = False
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGB'
        scene.render.image_settings.color_depth = '8'
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.look = 'None'
        scene.eevee.taa_render_samples = 16
        scene.render.dither_intensity = 0
        scene.render.use_compositing = False

        mat_w = np.array(head.matrix_world)
        co_w = co_ref @ mat_w[:3, :3].T + mat_w[:3, 3]
        y_front = float(np.percentile(co_w[:, 1], 5))
        y_tgt_34 = y_front + 0.035
        y_tgt_prof = y_front + 0.055

        cam = scene.camera
        base_v = Vector(c_cam)
        cy_face = eye_y + 0.24 * ipd
        cy_oblique = eye_y + 0.14 * ipd

        def shot(angle_deg: float, ortho_px: float, cy_px: float, y_tgt: float, fname: str):
            a = math.radians(angle_deg)
            if angle_deg == 0:
                cam.location = Vector([base_v.x, -3.148, base_v.z - (cy_px - 2047.5) * pitch])
                cam.rotation_euler = Vector([0.0, 1.0, 0.0]).to_track_quat('-Z', 'Y').to_euler()
            else:
                target = Vector([base_v.x, y_tgt, base_v.z - (cy_px - 2047.5) * pitch])
                direction = Vector([math.sin(a), -math.cos(a), 0.0])
                cam.location = target + direction * 2.95
                cam.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
            cam.data.type = 'ORTHO'
            cam.data.ortho_scale = float(ortho_px) * pitch
            scene.render.resolution_x = 640
            scene.render.resolution_y = 560
            scene.render.filepath = str(render_dir / fname)
            bpy.context.view_layer.update()
            bpy.ops.render.render(write_still=True)

        multiview_angles = [
            ('0', 0.0, 2120.0, cy_face, 0.0),
            ('p38', 38.0, 1920.0, cy_oblique, -0.198),
            ('m38', -38.0, 1920.0, cy_oblique, -0.198),
            ('p60', 60.0, 2150.0, cy_face, y_tgt_34),
            ('p90', 90.0, 2300.0, cy_face, y_tgt_prof),
            ('m90', -90.0, 2300.0, cy_face, y_tgt_prof),
        ]
        core_map = {
            'neutral': {},
            'blink50': {'blink': 0.50},
            'blink100': {'blink': 1.00},
            'happy_closed': {'happy_closed': 1.00},
            'aa': {'aa': 1.00},
        }
        for ename, wdict in core_map.items():
            set_weights(wdict)
            for atag, ang, osc, cy_p, yt in multiview_angles:
                shot(ang, osc, cy_p, yt, f'{prefix}_{atag}_{ename}.png')

        extra_map = {
            'blink25': {'blink': 0.25},
            'blink75': {'blink': 0.75},
            'happy_soft': {'happy_soft': 1.00},
            'sad': {'sad': 1.00},
            'angry': {'angry': 1.00},
            'surprised': {'surprised': 1.00},
            'ih': {'ih': 1.00},
            'ou': {'ou': 1.00},
            'ee': {'ee': 1.00},
            'oh': {'oh': 1.00},
        }
        for ename, wdict in extra_map.items():
            set_weights(wdict)
            shot(0.0, 2120.0, cy_face, 0.0, f'{prefix}_0_{ename}.png')

    # Verify exact 0% round-trip reset!
    set_weights({'blink': 1.0, 'aa': 1.0})
    bpy.context.view_layer.update()
    set_weights({})
    bpy.context.view_layer.update()
    ev1 = head.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    co_reset = np.empty((len(ev1.vertices), 3), np.float64)
    ev1.vertices.foreach_get('co', co_reset.ravel())
    reset_err_mm = float(np.max(np.abs(co_reset - co_ref)) * 1000.0)
    total_sec = time.perf_counter() - t0

    stats = {
        'build_sec': round(build_sec, 2),
        'total_sec': round(total_sec, 2),
        'reset_err_mm': round(reset_err_mm, 6),
        'pass3_blend': str(pass3_blend),
        'out_blend': str(out_blend),
        'render_dir': str(render_dir) if render_dir else None,
    }
    stats_path = out_blend.with_name(f'{prefix}_pass4_stats.json')
    stats_path.write_text(json.dumps(stats, indent=2), encoding='utf-8')
    print(f'[Pass4] COMPLETE: {json.dumps(stats)}')
    assert reset_err_mm < 1e-3, f'Reset error too large: {reset_err_mm} mm'


def compose_boards(render_dir: Path, out_dir: Path, prefix: str, char_label: str):
    """Compose 6-view QA board and 15-expression front overview sheet using system Python PIL."""
    from PIL import Image, ImageDraw, ImageFont

    def load_font(sz=20):
        for fp in (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\arialbd.ttf', r'C:\Windows\Fonts\arial.ttf'):
            if Path(fp).exists():
                try:
                    return ImageFont.truetype(fp, sz)
                except Exception:
                    pass
        return ImageFont.load_default()

    exprs = [
        ('neutral', 'Neutral'), ('blink50', 'Blink 50%'), ('blink100', 'Blink 100%'),
        ('happy_closed', 'happy_closed (^ ^)'), ('aa', 'Open Mouth aa'),
    ]
    angles = [
        ('0', 'Front 0°'), ('p38', '+38° Oblique'), ('m38', '-38° Oblique'),
        ('p60', '+60° Side'), ('p90', '+90° Right Prof'), ('m90', '-90° Left Prof'),
    ]
    tw, th, bar, pad, hdr = 380, 332, 30, 8, 48
    canvas = Image.new('RGB', (len(angles) * (tw + pad) + pad, hdr + len(exprs) * (th + bar + pad) + pad), (18, 20, 26))
    ImageDraw.Draw(canvas).text((14, 10), f'{char_label} Pass 4 Expressions (VRoid Topo + Tangential Slide + Watertight 3D Lips)', fill=(255, 255, 255), font=load_font(24))
    fl = load_font(18)
    for r, (en, el) in enumerate(exprs):
        y0 = hdr + pad + r * (th + bar + pad)
        for c, (at, al) in enumerate(angles):
            x0 = pad + c * (tw + pad)
            tile = Image.new('RGB', (tw, th + bar), (28, 32, 42))
            ImageDraw.Draw(tile).text((10, 5), f'{el} | {al}', fill=(242, 245, 252), font=fl)
            p = render_dir / f'{prefix}_{at}_{en}.png'
            if p.exists():
                tile.paste(Image.open(p).convert('RGB').resize((tw, th), Image.Resampling.LANCZOS), (0, bar))
            canvas.paste(tile, (x0, y0))
    mv_path = out_dir / f'{prefix}_multiview_board.png'
    canvas.save(mv_path, optimize=True)
    print('[Pass4] Saved:', mv_path)

    items = [
        ('neutral', 'Neutral'), ('blink25', 'Blink 25%'), ('blink50', 'Blink 50%'), ('blink75', 'Blink 75%'), ('blink100', 'Blink 100%'),
        ('happy_soft', 'happy_soft'), ('happy_closed', 'happy_closed'), ('sad', 'sad'), ('angry', 'angry'), ('surprised', 'surprised'),
        ('aa', 'aa'), ('ih', 'ih'), ('ou', 'ou'), ('ee', 'ee'), ('oh', 'oh'),
    ]
    cols, rows = 5, 3
    tw2, th2 = 400, 350
    c2 = Image.new('RGB', (cols * (tw2 + pad) + pad, hdr + rows * (th2 + bar + pad) + pad), (18, 20, 26))
    ImageDraw.Draw(c2).text((14, 10), f'{char_label} Pass 4 - All 15 Front Expressions', fill=(255, 255, 255), font=load_font(24))
    for i, (en, el) in enumerate(items):
        r, c = divmod(i, cols)
        x0, y0 = pad + c * (tw2 + pad), hdr + pad + r * (th2 + bar + pad)
        tile = Image.new('RGB', (tw2, th2 + bar), (28, 32, 42))
        ImageDraw.Draw(tile).text((10, 5), el, fill=(242, 245, 252), font=fl)
        p = render_dir / f'{prefix}_0_{en}.png'
        if p.exists():
            tile.paste(Image.open(p).convert('RGB').resize((tw2, th2), Image.Resampling.LANCZOS), (0, bar))
        c2.paste(tile, (x0, y0))
    fs_path = out_dir / f'{prefix}_front_sheet.png'
    c2.save(fs_path, optimize=True)
    print('[Pass4] Saved:', fs_path)


def parse_args(argv):
    ap = argparse.ArgumentParser(description='Pass 4 Universal VRoid-Topology Expressions Builder & 6-View Verifier')
    ap.add_argument('--config', required=True, help='Path to pass3_job.json')
    ap.add_argument('--pass3-blend', default=None, help='Override input Pass 3 .blend (defaults to job out_blend)')
    ap.add_argument('--out-blend', default=None, help='Output Pass 4 .blend (defaults to <pass3_stem>-Pass4.blend)')
    ap.add_argument('--render-dir', default=None, help='Directory for 6-view PNG renders (defaults to <work_dir>/<prefix>_renders)')
    ap.add_argument('--prefix', default='pass4_v1', help='Versioned output filename prefix (avoid IDE preview cache!)')
    ap.add_argument('--blender', default=None, help='Override Blender executable path')
    ap.add_argument('--no-render', action='store_true', help='Build & save Pass 4 .blend + reset check only (~6s, skip renders)')
    ap.add_argument('--no-compact', action='store_true', help='Skip lossless <100MB auto-compaction of dead history layers & hidden backup meshes')
    ap.add_argument('--max-bg-tex', type=int, default=4096, help='Max side for non-face background textures during compaction (0 keeps 8K; Front8K face/iris/lash never resized)')
    ap.add_argument('--boards', action='store_true', help='Compose 6-view & 15-expression QA boards after rendering')
    ap.add_argument('--in-blender', action='store_true', help='Internal flag when already running inside Blender Python')
    return ap.parse_args(argv)


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    args = parse_args(argv)
    cfg_path = Path(args.config).resolve()
    job = json.loads(cfg_path.read_text(encoding='utf-8'))
    work_dir = Path(job['work_dir'])
    pass3_blend = Path(args.pass3_blend).resolve() if args.pass3_blend else Path(job.get('out') or job['out_blend']).resolve()
    if args.out_blend:
        out_blend = Path(args.out_blend).resolve()
    else:
        out_blend = pass3_blend.with_name(pass3_blend.stem.replace('Pass3', 'Pass4') + '.blend' if 'Pass3' in pass3_blend.stem else pass3_blend.stem + '-Pass4.blend')
    render_dir = Path(args.render_dir).resolve() if args.render_dir else (work_dir / f'{args.prefix}_renders')

    if args.in_blender:
        run_in_blender(cfg_path, pass3_blend, out_blend, None if args.no_render else render_dir, args.prefix, not args.no_render, do_compact=(not args.no_compact), max_bg_tex=args.max_bg_tex)
        return

    blender_exe = args.blender or job.get('blender') or DEFAULT_BLENDER
    cmd = [
        str(blender_exe), '-b', '--python', str(Path(__file__).resolve()), '--',
        '--in-blender', '--config', str(cfg_path),
        '--pass3-blend', str(pass3_blend),
        '--out-blend', str(out_blend),
        '--render-dir', str(render_dir),
        '--prefix', str(args.prefix),
        '--max-bg-tex', str(args.max_bg_tex),
    ]
    if args.no_render:
        cmd.append('--no-render')
    if args.no_compact:
        cmd.append('--no-compact')
    print('[Pass4] Launching Blender:', ' '.join(cmd))
    res = subprocess.run(cmd, check=False)
    if res.returncode != 0:
        sys.exit(res.returncode)

    if (not args.no_render) and args.boards:
        char_label = job.get('head', out_blend.stem).split('|')[0].strip()
        compose_boards(render_dir, work_dir, args.prefix, char_label)


if __name__ == '__main__':
    main()
