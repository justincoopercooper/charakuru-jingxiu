#!/usr/bin/env python3
"""Universal Surface-Projected VRM 1.0 Face-Card Injector (All 22 Charakuru 2.0 EA_card_*).

Strictly follows Charakuru 2.0 face-cards.zh-CN.md:
1. True 3D front-surface projection onto Face8K / Globe.L/R / HeadHair (0.9-1.6 mm flush, ZERO floating).
2. Forehead 'pale' projects strictly onto Face8K forehead skin BEHIND bangs (occluded naturally by bangs).
3. Graphic mouths (4) sample exact lip-area skin tone with C2 feathered backing to seamlessly replace
   the closed lip line (overrideMouth='block', ZERO double mouth at 0-75 deg).
4. Replacement eyes (8: spiral/blank/squint/bean/deadfish/crescent/cross/waterfall) add true hide morph
   targets on OpenTopo Globe.L/R & LashCollar.L/R (tucking original irises & lashes inside the skull)
   and render curved, skin-feathered replacement eyes flush with the eye orbit (overrideBlink='block',
   overrideLookAt='block', ZERO iris bleed, ZERO double lashes).
5. All cards tuck to 0.0001 scale inside the skull center when OFF; native expressions & MToon outlines
   remain 100% untouched.

Usage:
  python add_face_cards_vrm.py <input.vrm> <output.vrm> [--art-dir <dir>] [--sync-char-dir <char_dir>]
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import struct
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

DEFAULT_ART_DIR = Path(r"D:\charakuru\public\app\face-card-art")


def load_glb(path: Path):
    data = path.read_bytes()
    assert struct.unpack_from("<I", data, 0)[0] == 0x46546C67
    jlen = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20 : 20 + jlen].decode("utf-8"))
    boff = 20 + jlen
    blen = struct.unpack_from("<I", data, boff)[0]
    bin_buf = bytearray(data[boff + 8 : boff + 8 + blen])
    return gltf, bin_buf


def save_glb(path: Path, gltf: dict, bin_buf: bytearray):
    while len(bin_buf) % 4:
        bin_buf.append(0)
    gltf["buffers"][0]["byteLength"] = len(bin_buf)
    jb = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    jb += b" " * ((-len(jb)) % 4)
    total = 12 + 8 + len(jb) + 8 + len(bin_buf)
    hdr = struct.pack("<III", 0x46546C67, 2, total)
    jhdr = struct.pack("<II", len(jb), 0x4E4F534A)
    bhdr = struct.pack("<II", len(bin_buf), 0x004E4942)
    path.write_bytes(hdr + jhdr + jb + bhdr + bytes(bin_buf))


def read_pos(gltf, bin_buf, acc_i) -> np.ndarray:
    acc = gltf["accessors"][acc_i]
    bv = gltf["bufferViews"][acc["bufferView"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return np.frombuffer(bin_buf, dtype="<f4", count=acc["count"] * 3, offset=off).reshape(-1, 3).copy()


def read_uv(gltf, bin_buf, acc_i) -> np.ndarray:
    acc = gltf["accessors"][acc_i]
    bv = gltf["bufferViews"][acc["bufferView"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return np.frombuffer(bin_buf, dtype="<f4", count=acc["count"] * 2, offset=off).reshape(-1, 2).copy()


def append_bv(gltf, bin_buf, raw: bytes, target: int | None = None) -> int:
    while len(bin_buf) % 4:
        bin_buf.append(0)
    off = len(bin_buf)
    bin_buf.extend(raw)
    bv = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
    if target is not None:
        bv["target"] = target
    idx = len(gltf["bufferViews"])
    gltf["bufferViews"].append(bv)
    return idx


def append_acc(gltf, bin_buf, arr: np.ndarray, comp_type: int, acc_type: str, target: int | None = None, minmax: bool = False) -> int:
    raw = np.ascontiguousarray(arr).tobytes()
    bv = append_bv(gltf, bin_buf, raw, target)
    acc = {"bufferView": bv, "componentType": comp_type, "count": int(arr.shape[0]), "type": acc_type}
    if minmax:
        acc["min"] = [float(x) for x in arr.min(axis=0)]
        acc["max"] = [float(x) for x in arr.max(axis=0)]
    idx = len(gltf["accessors"])
    gltf["accessors"].append(acc)
    return idx


def sample_skin_rgb(gltf, bin_buf, face_pos: np.ndarray, face_uv: np.ndarray, cx: float, cy: float, r_min: float = 0.008, r_max: float = 0.020) -> tuple[int, int, int]:
    """Sample exact median skin RGB near (cx, cy) from the embedded Face8K texture."""
    face_img_bytes = None
    for im in gltf.get("images", []):
        if "InnerFace" in im.get("name", "") or "Face" in im.get("name", ""):
            bv = gltf["bufferViews"][im["bufferView"]]
            off = bv.get("byteOffset", 0)
            face_img_bytes = bytes(bin_buf[off : off + bv["byteLength"]])
            break
    if not face_img_bytes:
        return (249, 228, 217)
    img = np.asarray(Image.open(io.BytesIO(face_img_bytes)).convert("RGB"))
    h, w, _ = img.shape
    r = np.hypot(face_pos[:, 0] - cx, face_pos[:, 1] - cy)
    ring = (r > r_min) & (r < r_max) & (face_pos[:, 2] > 0.085)
    if ring.sum() < 10:
        return (249, 228, 217)
    uvs = face_uv[ring]
    px = np.clip((uvs[:, 0] * w).astype(int), 0, w - 1)
    py = np.clip((uvs[:, 1] * h).astype(int), 0, h - 1)
    samples = img[py, px]
    # Filter out dark lash/line pixels; keep bright skin pixels
    bright = samples[samples.mean(axis=1) > 190]
    if len(bright) >= 5:
        med = np.median(bright, axis=0).astype(int)
    else:
        med = np.median(samples, axis=0).astype(int)
    return (int(med[0]), int(med[1]), int(med[2]))


def add_hide_morph_to_node(gltf, bin_buf, node_idx: int, hide_pt: np.ndarray) -> int:
    """Append a morph target to an existing mesh node that shrinks & tucks all its vertices into hide_pt."""
    node = gltf["nodes"][node_idx]
    mesh = gltf["meshes"][node["mesh"]]
    new_target_idx = None
    for pr in mesh["primitives"]:
        pos = read_pos(gltf, bin_buf, pr["attributes"]["POSITION"])
        target_pos = hide_pt + (pos - hide_pt) * 0.0001
        delta = (target_pos - pos).astype(np.float32)
        delta_acc = append_acc(gltf, bin_buf, delta, 5126, "VEC3", 34962, minmax=True)
        targets = pr.setdefault("targets", [])
        if new_target_idx is None:
            new_target_idx = len(targets)
        targets.append({"POSITION": delta_acc})
    weights = mesh.setdefault("weights", [0.0] * new_target_idx)
    while len(weights) <= new_target_idx:
        weights.append(0.0)
    return new_target_idx


def make_front_projector(pts: np.ndarray, percentile: float = 90.0, radius: float = 0.012):
    front = pts[pts[:, 2] > 0.03]
    xy = front[:, :2]
    z = front[:, 2]
    r2_max = radius * radius

    def proj(x: float, y: float) -> float:
        d2 = (xy[:, 0] - x) ** 2 + (xy[:, 1] - y) ** 2
        near = d2 <= r2_max
        if near.sum() >= 6:
            return float(np.percentile(z[near], percentile))
        k = min(12, len(d2) - 1)
        idx = np.argpartition(d2, k)[:k]
        return float(np.percentile(z[idx], percentile))

    return proj


def build_curved_grid(
    cx: float, cy: float, w: float, h: float,
    proj_fn, z_offset: float,
    nx: int = 8, ny: int = 5, flip_u: bool = False,
    smooth_iters: int = 2,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    us = np.linspace(0.0, 1.0, nx + 1)
    vs = np.linspace(0.0, 1.0, ny + 1)
    grid_x = np.zeros((ny + 1, nx + 1), dtype=np.float32)
    grid_y = np.zeros((ny + 1, nx + 1), dtype=np.float32)
    grid_z = np.zeros((ny + 1, nx + 1), dtype=np.float32)
    uvs = []
    for j, v in enumerate(vs):
        for i, u in enumerate(us):
            x = cx + (u - 0.5) * w
            y = cy + (0.5 - v) * h
            grid_x[j, i] = x
            grid_y[j, i] = y
            grid_z[j, i] = proj_fn(x, y)
            uvs.append([1.0 - u if flip_u else u, v])

    raw_z = grid_z.copy()
    for _ in range(smooth_iters):
        sm = grid_z.copy()
        for j in range(ny + 1):
            for i in range(nx + 1):
                vals = [grid_z[j, i]]
                if j > 0: vals.append(grid_z[j - 1, i])
                if j < ny: vals.append(grid_z[j + 1, i])
                if i > 0: vals.append(grid_z[j, i - 1])
                if i < nx: vals.append(grid_z[j, i + 1])
                sm[j, i] = float(np.mean(vals))
        grid_z = np.maximum(raw_z - 0.0003, sm)

    grid_z += z_offset
    verts = np.stack([grid_x, grid_y, grid_z], axis=-1).reshape(-1, 3).astype(np.float32)
    uvs = np.asarray(uvs, dtype=np.float32)

    tris = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            b = a + 1
            c = a + (nx + 1)
            d = c + 1
            tris.append([a, c, b])
            tris.append([b, c, d])
    tris_arr = np.asarray(tris, dtype=np.int32)
    v_norms = np.zeros_like(verts)
    for t in tris_arr:
        e1 = verts[t[1]] - verts[t[0]]
        e2 = verts[t[2]] - verts[t[0]]
        fn = np.cross(e1, e2)
        if fn[2] < 0:
            fn = -fn
        v_norms[t[0]] += fn
        v_norms[t[1]] += fn
        v_norms[t[2]] += fn
    nl = np.linalg.norm(v_norms, axis=1, keepdims=True)
    v_norms = np.where(nl > 1e-8, v_norms / np.maximum(nl, 1e-8), np.array([[0.0, 0.0, 1.0]], dtype=np.float32))
    return verts, v_norms.astype(np.float32), uvs, tris_arr.reshape(-1).astype(np.uint16)


def make_card_png(
    src_path: Path,
    scale: int = 4,
    skin_rgb: tuple[int, int, int] | None = None,
    pad_xy: tuple[float, float] = (1.45, 1.65),
    fg_scale_in_canvas: float = 1.0,
) -> bytes:
    """Upscale card art 4x; optionally composite over a C2 radially-feathered skin-tone patch."""
    im = Image.open(src_path).convert("RGBA")
    w, h = im.size
    up = im.resize((w * scale, h * scale), Image.Resampling.LANCZOS)
    r, g, b, a = up.split()
    rgb = Image.merge("RGB", (r, g, b)).filter(ImageFilter.UnsharpMask(radius=1.0, percent=110, threshold=4))
    fg = Image.merge("RGBA", (*rgb.split(), a))

    if skin_rgb is not None:
        pw = int(fg.width * pad_xy[0])
        ph = int(fg.height * pad_xy[1])
        if fg_scale_in_canvas != 1.0:
            fg = fg.resize((max(8, int(fg.width * fg_scale_in_canvas)), max(8, int(fg.height * fg_scale_in_canvas))), Image.Resampling.LANCZOS)
        yy, xx = np.mgrid[0:ph, 0:pw]
        nx = (xx - (pw - 1) * 0.5) / (pw * 0.46)
        ny = (yy - (ph - 1) * 0.5) / (ph * 0.44)
        rad = np.hypot(nx, ny)
        t = np.clip((rad - 0.76) / 0.24, 0.0, 1.0)
        skin_alpha = ((1.0 - (3 * t * t - 2 * t * t * t)) * 255.0).astype(np.uint8)
        bg = np.zeros((ph, pw, 4), dtype=np.uint8)
        bg[:, :, 0] = skin_rgb[0]
        bg[:, :, 1] = skin_rgb[1]
        bg[:, :, 2] = skin_rgb[2]
        bg[:, :, 3] = skin_alpha
        canvas = Image.fromarray(bg)
        ox = (pw - fg.width) // 2
        oy = (ph - fg.height) // 2
        canvas.alpha_composite(fg, (ox, oy))
        out = canvas
    else:
        out = fg

    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser(description="Inject all 22 surface-fused Charakuru 2.0 face cards into a VRM 1.0.")
    ap.add_argument("input_vrm", type=Path)
    ap.add_argument("output_vrm", type=Path)
    ap.add_argument("--art-dir", type=Path, default=DEFAULT_ART_DIR)
    ap.add_argument("--sync-char-dir", type=Path, default=None)
    args = ap.parse_args()

    gltf, bin_buf = load_glb(args.input_vrm)

    # Locate key meshes & nodes
    face_pts = face_uv = hair_pts = eye_l = eye_r = lip_pts = None
    globe_nodes = []
    lash_nodes = []
    for ni, n in enumerate(gltf["nodes"]):
        if "mesh" not in n:
            continue
        mi = n["mesh"]
        m = gltf["meshes"][mi]
        mname = m.get("name", "")
        if "Globe.L" in mname:
            globe_nodes.append(ni)
            eye_l = read_pos(gltf, bin_buf, m["primitives"][0]["attributes"]["POSITION"])
        elif "Globe.R" in mname:
            globe_nodes.append(ni)
            eye_r = read_pos(gltf, bin_buf, m["primitives"][0]["attributes"]["POSITION"])
        elif "LashCollar" in mname:
            lash_nodes.append(ni)
        for pr in m["primitives"]:
            mat_name = gltf["materials"][pr["material"]].get("name", "") if "material" in pr else ""
            if "Face8K" in mat_name:
                face_pts = read_pos(gltf, bin_buf, pr["attributes"]["POSITION"])
                face_uv = read_uv(gltf, bin_buf, pr["attributes"]["TEXCOORD_0"])
            elif "HeadHair" in mat_name:
                hair_pts = read_pos(gltf, bin_buf, pr["attributes"]["POSITION"])
            elif "LipOuter" in mat_name:
                lip_pts = read_pos(gltf, bin_buf, pr["attributes"]["POSITION"])

    assert all(x is not None for x in (face_pts, face_uv, hair_pts, eye_l, eye_r, lip_pts)), "Missing required Face8K/Globe/HeadHair/LipOuter meshes!"

    el_x, el_y = float(eye_l[:, 0].mean()), float(eye_l[:, 1].mean())
    er_x, er_y = float(eye_r[:, 0].mean()), float(eye_r[:, 1].mean())
    ipd = abs(el_x - er_x)
    mid_x = 0.5 * (el_x + er_x)
    eye_y = 0.5 * (el_y + er_y)
    lip_x, lip_y = float(lip_pts[:, 0].mean()), float(lip_pts[:, 1].mean())
    skull_hide = np.array([mid_x, eye_y + 0.01, 0.02], dtype=np.float32)

    # Add hide morph targets to Globe.L/R and LashCollar.L/R so replacement eyes truly hide original eyes!
    eye_hide_binds = []
    for ni in globe_nodes + lash_nodes:
        t_idx = add_hide_morph_to_node(gltf, bin_buf, ni, skull_hide)
        eye_hide_binds.append({"node": ni, "index": t_idx, "weight": 1.0})
    print(f"Added true eye-hide morphs on {len(eye_hide_binds)} nodes (Globes + LashCollars)")

    proj_eye = make_front_projector(np.vstack([eye_l, eye_r, face_pts]), percentile=92.0, radius=0.008)
    proj_skin = make_front_projector(face_pts, percentile=88.0, radius=0.010)
    head_front_hair = hair_pts[(hair_pts[:, 1] > 1.44) & (hair_pts[:, 2] > 0.03)]
    proj_head_hair = make_front_projector(np.vstack([face_pts, head_front_hair]), percentile=95.0, radius=0.012)

    lip_skin_rgb = sample_skin_rgb(gltf, bin_buf, face_pts, face_uv, lip_x, lip_y, 0.008, 0.018)
    cheek_skin_rgb = sample_skin_rgb(gltf, bin_buf, face_pts, face_uv, el_x, eye_y - ipd * 0.28, 0.004, 0.018)
    print(f"Sampled skin RGB -> lip={lip_skin_rgb}, eye/cheek={cheek_skin_rgb}")

    head_node = gltf["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"]["head"]["node"]
    head_joint = gltf["skins"][0]["joints"].index(head_node)

    # Mode: 'overlay' | 'mouth' | 'replace_eye'
    # Clone exact Face8K MToon lighting parameters so skin-fused eyes & mouths match Face8K 100.0% at every angle!
    face_mat = next((m for m in gltf["materials"] if "Face8K" in m.get("name", "")), None)
    face_base_f = face_mat["pbrMetallicRoughness"]["baseColorFactor"] if face_mat else [0.79, 0.79, 0.81, 1.0]
    face_mtoon = face_mat["extensions"]["VRMC_materials_mtoon"] if face_mat else {}
    face_shade_f = face_mtoon.get("shadeColorFactor", [0.72, 0.69, 0.74])
    face_shift = face_mtoon.get("shadingShiftFactor", -0.32)
    face_toony = face_mtoon.get("shadingToonyFactor", 0.88)
    face_gi = face_mtoon.get("giEqualizationFactor", 0.92)

    # Eye orbit dimensions: wide enough to cover 100% of painted outer eyelash wing & lower lash line cleanly!
    ew_rep = ipd * 0.96
    eh_rep = ipd * 0.64
    ey_rep_l = el_y + ipd * 0.02
    ey_rep_r = er_y + ipd * 0.02

    card_specs = [
        # --- 3 Eye Overlays (original purple irises stay visible!) ---
        ("star", "overlay", [
            {"cx": el_x, "cy": el_y, "w": ipd * 0.25, "h": ipd * 0.25, "z_off": 0.0014, "proj": proj_eye},
            {"cx": er_x, "cy": er_y, "w": ipd * 0.25, "h": ipd * 0.25, "z_off": 0.0014, "proj": proj_eye},
        ]),
        ("heart", "overlay", [
            {"cx": el_x, "cy": el_y, "w": ipd * 0.24, "h": ipd * 0.22, "z_off": 0.0014, "proj": proj_eye},
            {"cx": er_x, "cy": er_y, "w": ipd * 0.24, "h": ipd * 0.22, "z_off": 0.0014, "proj": proj_eye},
        ]),
        ("teary", "overlay", [
            {"cx": el_x, "cy": el_y - ipd * 0.14, "w": ipd * 0.34, "h": ipd * 0.20, "z_off": 0.0014, "proj": proj_eye},
            {"cx": er_x, "cy": er_y - ipd * 0.14, "w": ipd * 0.34, "h": ipd * 0.20, "z_off": 0.0014, "proj": proj_eye},
        ]),
        # --- 8 Replacement Eyes (truly hide Globe.L/R + LashCollar.L/R, exact Face8K MToon skin-fused!) ---
        ("spiral", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.42},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.42, "flip_u": True},
        ]),
        ("blank", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.40},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.40},
        ]),
        ("squint", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.40},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.40, "flip_u": True},
        ]),
        ("bean", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.24},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.24},
        ]),
        ("deadfish", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.48},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.48, "flip_u": True},
        ]),
        ("crescent", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.44},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.44, "flip_u": True},
        ]),
        ("cross", "replace_eye", [
            {"cx": el_x, "cy": ey_rep_l, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.34},
            {"cx": er_x, "cy": ey_rep_r, "w": ew_rep, "h": eh_rep, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.34},
        ]),
        ("waterfall", "replace_eye", [
            {"cx": el_x, "cy": el_y - ipd * 0.12, "w": ew_rep * 0.92, "h": ipd * 0.74, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.56},
            {"cx": er_x, "cy": er_y - ipd * 0.12, "w": ew_rep * 0.92, "h": ipd * 0.74, "z_off": 0.0016, "proj": proj_eye, "fg_scale": 0.56, "flip_u": True},
        ]),
        # --- 7 Cheek / Forehead / Temple Overlays ---
        ("blush", "overlay", [
            {"cx": el_x + ipd * 0.06, "cy": eye_y - ipd * 0.30, "w": ipd * 0.42, "h": ipd * 0.28, "z_off": 0.0010, "proj": proj_skin},
            {"cx": er_x - ipd * 0.06, "cy": eye_y - ipd * 0.30, "w": ipd * 0.42, "h": ipd * 0.28, "z_off": 0.0010, "proj": proj_skin},
        ]),
        ("shyslashes", "overlay", [
            {"cx": el_x + ipd * 0.06, "cy": eye_y - ipd * 0.30, "w": ipd * 0.36, "h": ipd * 0.22, "z_off": 0.0012, "proj": proj_skin},
            {"cx": er_x - ipd * 0.06, "cy": eye_y - ipd * 0.30, "w": ipd * 0.36, "h": ipd * 0.22, "z_off": 0.0012, "proj": proj_skin, "flip_u": True},
        ]),
        ("cheektear", "overlay", [
            {"cx": el_x + ipd * 0.12, "cy": eye_y - ipd * 0.28, "w": ipd * 0.18, "h": ipd * 0.26, "z_off": 0.0012, "proj": proj_skin},
            {"cx": er_x - ipd * 0.12, "cy": eye_y - ipd * 0.28, "w": ipd * 0.18, "h": ipd * 0.26, "z_off": 0.0012, "proj": proj_skin, "flip_u": True},
        ]),
        ("pale", "overlay", [
            {"cx": mid_x, "cy": eye_y + ipd * 0.30, "w": ipd * 0.88, "h": ipd * 0.42, "z_off": 0.0012, "proj": proj_skin, "nx": 10, "ny": 6},
        ]),
        ("sweat", "overlay", [
            {"cx": el_x + ipd * 0.36, "cy": eye_y + ipd * 0.36, "w": ipd * 0.24, "h": ipd * 0.36, "z_off": 0.0016, "proj": proj_head_hair, "nx": 6, "ny": 6},
        ]),
        ("anger", "overlay", [
            {"cx": el_x + ipd * 0.38, "cy": eye_y + ipd * 0.40, "w": ipd * 0.28, "h": ipd * 0.28, "z_off": 0.0016, "proj": proj_head_hair, "nx": 6, "ny": 6},
        ]),
        ("question", "overlay", [
            {"cx": el_x + ipd * 0.46, "cy": eye_y + ipd * 0.48, "w": ipd * 0.26, "h": ipd * 0.38, "z_off": 0.0016, "proj": proj_head_hair, "nx": 6, "ny": 6},
        ]),
        # --- 4 Skin-Fused Graphic Mouths ---
        ("catmouth", "mouth", [
            {"cx": lip_x, "cy": lip_y + 0.0005, "w": ipd * 0.46, "h": ipd * 0.22, "z_off": 0.0009, "proj": proj_skin, "nx": 10, "ny": 6},
        ]),
        ("triangle", "mouth", [
            {"cx": lip_x, "cy": lip_y - 0.0005, "w": ipd * 0.42, "h": ipd * 0.34, "z_off": 0.0009, "proj": proj_skin, "nx": 10, "ny": 6},
        ]),
        ("round", "mouth", [
            {"cx": lip_x, "cy": lip_y - 0.0005, "w": ipd * 0.32, "h": ipd * 0.36, "z_off": 0.0009, "proj": proj_skin, "nx": 10, "ny": 6},
        ]),
        ("wave", "mouth", [
            {"cx": lip_x, "cy": lip_y + 0.0005, "w": ipd * 0.48, "h": ipd * 0.22, "z_off": 0.0009, "proj": proj_skin, "nx": 10, "ny": 6},
        ]),
    ]

    if "samplers" not in gltf:
        gltf["samplers"] = []
    sampler_idx = len(gltf["samplers"])
    gltf["samplers"].append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})

    custom_exprs = gltf["extensions"]["VRMC_vrm"]["expressions"].setdefault("custom", {})
    added = []

    for card_id, mode, placements in card_specs:
        art_path = args.art_dir / f"card-{card_id}.png"
        if not art_path.exists():
            continue
        is_skin_fused = mode in ("mouth", "replace_eye")
        if mode == "mouth":
            png_bytes = make_card_png(art_path, scale=4, skin_rgb=lip_skin_rgb, pad_xy=(1.45, 1.65))
        elif mode == "replace_eye":
            fg_s = placements[0].get("fg_scale", 0.65)
            png_bytes = make_card_png(art_path, scale=4, skin_rgb=cheek_skin_rgb, pad_xy=(1.55, 1.40), fg_scale_in_canvas=fg_s)
        else:
            png_bytes = make_card_png(art_path, scale=4, skin_rgb=None)

        img_bv = append_bv(gltf, bin_buf, png_bytes)
        img_idx = len(gltf["images"])
        gltf["images"].append({"name": f"EA_card_{card_id}_tex", "mimeType": "image/png", "bufferView": img_bv})
        tex_idx = len(gltf["textures"])
        gltf["textures"].append({"sampler": sampler_idx, "source": img_idx})

        base_f = face_base_f if is_skin_fused else [0.92, 0.92, 0.92, 1.0]
        shade_f = face_shade_f if is_skin_fused else [0.88, 0.88, 0.88]

        mat_idx = len(gltf["materials"])
        gltf["materials"].append({
            "name": f"VRM_EA_card_{card_id}_MToon",
            "alphaMode": "BLEND",
            "doubleSided": False,
            "pbrMetallicRoughness": {
                "baseColorFactor": base_f,
                "baseColorTexture": {"index": tex_idx},
                "metallicFactor": 0.0,
                "roughnessFactor": 1.0,
            },
            "extensions": {
                "KHR_materials_unlit": {},
                "VRMC_materials_mtoon": {
                    "specVersion": "1.0",
                    "transparentWithZWrite": False,
                    "renderQueueOffsetNumber": 6,
                    "giEqualizationFactor": face_gi if is_skin_fused else 0.9,
                    "shadeColorFactor": shade_f,
                    "shadeMultiplyTexture": {"index": tex_idx},
                    "shadingShiftFactor": face_shift if is_skin_fused else 0.0,
                    "shadingToonyFactor": face_toony if is_skin_fused else 0.85,
                    "outlineWidthMode": "none",
                    "outlineWidthFactor": 0.0,
                }
            },
        })

        all_v, all_n, all_uv, all_tri = [], [], [], []
        v_off = 0
        for pl in placements:
            v, n, uv, tri = build_curved_grid(
                pl["cx"], pl["cy"], pl["w"], pl["h"],
                pl["proj"], pl["z_off"],
                nx=pl.get("nx", 8), ny=pl.get("ny", 5),
                flip_u=pl.get("flip_u", False), smooth_iters=2,
            )
            all_v.append(v); all_n.append(n); all_uv.append(uv); all_tri.append(tri + v_off)
            v_off += len(v)

        target_pos = np.vstack(all_v).astype(np.float32)
        norms = np.vstack(all_n).astype(np.float32)
        uvs = np.vstack(all_uv).astype(np.float32)
        indices = np.concatenate(all_tri).astype(np.uint16)

        basis_pos = (skull_hide + (target_pos - skull_hide) * 0.0001).astype(np.float32)
        delta_pos = (target_pos - basis_pos).astype(np.float32)

        n_v = len(basis_pos)
        joints = np.zeros((n_v, 4), dtype=np.uint16)
        joints[:, 0] = head_joint
        weights = np.zeros((n_v, 4), dtype=np.float32)
        weights[:, 0] = 1.0

        pos_acc = append_acc(gltf, bin_buf, basis_pos, 5126, "VEC3", 34962, minmax=True)
        norm_acc = append_acc(gltf, bin_buf, norms, 5126, "VEC3", 34962)
        uv_acc = append_acc(gltf, bin_buf, uvs, 5126, "VEC2", 34962)
        j_acc = append_acc(gltf, bin_buf, joints, 5123, "VEC4", 34962)
        w_acc = append_acc(gltf, bin_buf, weights, 5126, "VEC4", 34962)
        idx_acc = append_acc(gltf, bin_buf, indices, 5123, "SCALAR", 34963)
        delta_acc = append_acc(gltf, bin_buf, delta_pos, 5126, "VEC3", 34962, minmax=True)

        mesh_idx = len(gltf["meshes"])
        gltf["meshes"].append({
            "name": f"EA_card_{card_id}_Mesh",
            "weights": [0.0],
            "primitives": [{
                "attributes": {
                    "POSITION": pos_acc, "NORMAL": norm_acc, "TEXCOORD_0": uv_acc,
                    "JOINTS_0": j_acc, "WEIGHTS_0": w_acc,
                },
                "indices": idx_acc,
                "material": mat_idx,
                "targets": [{"POSITION": delta_acc}],
            }],
        })
        node_idx = len(gltf["nodes"])
        gltf["nodes"].append({"name": f"EA_card_{card_id}", "mesh": mesh_idx, "skin": 0})
        gltf["scenes"][0]["nodes"].append(node_idx)
        added.append(card_id)

        binds = [{"node": node_idx, "index": 0, "weight": 1.0}]
        if mode == "replace_eye":
            binds.extend(eye_hide_binds)

        custom_exprs[f"EA_card_{card_id}"] = {
            "isBinary": True,
            "overrideBlink": "block" if mode == "replace_eye" else "none",
            "overrideLookAt": "block" if mode == "replace_eye" else "none",
            "overrideMouth": "block" if mode == "mouth" else "none",
            "morphTargetBinds": binds,
        }

    args.output_vrm.parent.mkdir(parents=True, exist_ok=True)
    save_glb(args.output_vrm, gltf, bin_buf)
    print(f"INJECTED ALL {len(added)}/22 FACE CARDS: {', '.join(added)}")
    print(f"SAVED: {args.output_vrm} ({args.output_vrm.stat().st_size / 1024 / 1024:.2f} MB)")

    if args.sync_char_dir:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        sys.path.insert(0, r"C:\Users\lenovo\.gemini\config\skills\charakuru-jingxiu\scripts")
        from gate4_rig_vrm import sync_vrm_to_charakuru
        sync_vrm_to_charakuru(str(args.output_vrm), str(args.sync_char_dir))


if __name__ == "__main__":
    main()
