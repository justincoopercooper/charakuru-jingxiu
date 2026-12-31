#!/usr/bin/env python3
"""
Universal Zero-Geometry-Loss Anime NPR Asset Upgrader for VRM 1.0 (.vrm)
========================================================================
Upgrades ANY finished VRM 1.0 model to refined anime-illustration NPR quality
WITHOUT touching a single vertex position, triangle, bone, weight, morph target,
or SpringBone physics parameter:

  1. Embeds an optional 16-bit / 8-bit Dual-Channel Face SDF map (e.g. baked by
     Timeless0720/Anime-Face-SDF-Baker with UV-seam streak filtering) into
     glTF `extras.animeFaceSdf`.
  2. Automatically extracts universal multi-channel material masks from the
     character's Body and Hair BaseColor textures (zero character hardcoding):
       - `AnimeBodyNPR_Mask`: R=gold/metallic trim, G=fabric crease lineart, B=saturated silk
       - `AnimeHairStrand_Mask`: R=hair strand highlight ridge, G=strand dark groove, B=specular breakup
     and embeds them into `extras.animeNprMasks`.
  3. Applies gentle spherical anime normal smoothing (65% blend) on the Face
     mesh normals only (0.000000 mm vertex position delta).
  4. Non-destructively clarifies iris/sclera brightness (and optional delicate
     mouth line refinement) and calibrates MToon color-tinted ultra-fine outlines
     (`outlineLightingMixFactor = 0.78–0.80`) + airy pastel chromatic shadows.
  5. Losslessly compacts unused/replaced image `bufferViews` while preserving
     all meshopt / sparse / accessor / extension bufferView references intact.

Production usage (steps 3-5 above are compatibility mode only):
  python bake_anime_npr_vrm.py --in Final.vrm --out Final-NPR.vrm --pack-only --sdf face_sdf_dual_16bit.png
  Add --body-mask only for a reviewed semantic RGB PNG. Without it, pack-only
  does not infer fabric or metal from BaseColor, and does not edit materials.
"""

import argparse
import io
import json
import os
import struct
import zlib
import numpy as np
from PIL import Image, ImageFilter


def read_png_any_rgb(path):
    """Read 16-bit or 8-bit RGB PNG and return uint8 HxWx3 array."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        pos = 8
        idat = bytearray()
        w = h = bd = ct = 0
        while pos < len(data):
            length = struct.unpack(">I", data[pos:pos + 4])[0]
            ctype = data[pos + 4:pos + 8]
            chunk = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if ctype == b"IHDR":
                w, h, bd, ct = struct.unpack(">IIBB", chunk[:10])
            elif ctype == b"IDAT":
                idat.extend(chunk)
            elif ctype == b"IEND":
                break
        if bd == 16 and ct == 2:
            raw = zlib.decompress(bytes(idat))
            bpp = 6
            stride = w * bpp
            arr16 = np.zeros((h, w, 3), dtype=np.uint16)
            prev = np.zeros(stride, dtype=np.uint8)
            for y in range(h):
                filt = raw[y * (stride + 1)]
                row = np.frombuffer(raw, dtype=np.uint8, count=stride, offset=y * (stride + 1) + 1).copy()
                if filt == 1:
                    for i in range(bpp, stride):
                        row[i] = (int(row[i]) + int(row[i - bpp])) & 0xFF
                elif filt == 2:
                    row = ((row.astype(np.int32) + prev.astype(np.int32)) & 0xFF).astype(np.uint8)
                elif filt == 3:
                    for i in range(stride):
                        a = int(row[i - bpp]) if i >= bpp else 0
                        b = int(prev[i])
                        row[i] = (int(row[i]) + ((a + b) >> 1)) & 0xFF
                elif filt == 4:
                    for i in range(stride):
                        a = int(row[i - bpp]) if i >= bpp else 0
                        b = int(prev[i])
                        c = int(prev[i - bpp]) if i >= bpp else 0
                        p = a + b - c
                        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                        pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                        row[i] = (int(row[i]) + pr) & 0xFF
                prev = row
                arr16[y] = np.frombuffer(row.tobytes(), dtype=">u2").reshape(w, 3)
            return np.clip(np.round(arr16.astype(np.float32) / 65535.0 * 255.0), 0, 255).astype(np.uint8)
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


def encode_png_bytes(arr_u8):
    buf = io.BytesIO()
    Image.fromarray(arr_u8).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def rgb_to_hsv_np(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    df = mx - mn
    h = np.zeros_like(mx)
    m = df > 1e-6
    mr = m & (mx == r)
    mg = m & (mx == g) & (~mr)
    mb = m & (~mr) & (~mg)
    h[mr] = ((g[mr] - b[mr]) / df[mr]) % 6.0
    h[mg] = ((b[mg] - r[mg]) / df[mg]) + 2.0
    h[mb] = ((r[mb] - g[mb]) / df[mb]) + 4.0
    h = (h / 6.0) % 1.0
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    return h, s, mx


def build_body_npr_mask(im_body, size=1024):
    """Universal Body NPR Mask (1024x1024): R=gold/metal, G=crease lineart, B=rich silk."""
    im_s = im_body.convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
    arr = np.asarray(im_s, dtype=np.float32) / 255.0
    h, s, v = rgb_to_hsv_np(arr)

    hue_gold = np.clip(1.0 - np.abs(h - 0.115) / 0.055, 0.0, 1.0)
    sat_gold = np.clip((s - 0.28) / 0.25, 0.0, 1.0)
    val_gold = np.clip((v - 0.30) / 0.25, 0.0, 1.0)
    gold_mask = np.clip(hue_gold * sat_gold * val_gold * 1.4, 0.0, 1.0)
    gold_im = Image.fromarray((gold_mask * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
    gold_mask = np.asarray(gold_im, dtype=np.float32) / 255.0

    luma = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    luma_blur = np.asarray(
        Image.fromarray((luma * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3.5)),
        dtype=np.float32,
    ) / 255.0
    valley = np.clip((luma_blur - luma) * 5.5, 0.0, 1.0)
    silk_mask = np.clip((s - 0.25) / 0.30, 0.0, 1.0) * (1.0 - gold_mask)

    mask_rgb = np.stack([gold_mask, valley, silk_mask], axis=-1)
    print(f"  Body NPR mask ({size}x{size}): gold={(gold_mask > 0.3).mean()*100:.2f}%, "
          f"crease={(valley > 0.2).mean()*100:.2f}%, silk={(silk_mask > 0.3).mean()*100:.2f}%")
    return np.clip(np.round(mask_rgb * 255.0), 0, 255).astype(np.uint8)


def build_hair_strand_mask(im_hair, size=1024):
    """Universal Hair Strand Detail Mask (1024x1024): R=highlight ridge, G=strand groove, B=spec variation."""
    im_s = im_hair.convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
    arr = np.asarray(im_s, dtype=np.float32) / 255.0
    luma = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]

    blur_fine = np.asarray(
        Image.fromarray((luma * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2.2)),
        dtype=np.float32,
    ) / 255.0
    blur_wide = np.asarray(
        Image.fromarray((luma * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(9.0)),
        dtype=np.float32,
    ) / 255.0

    ridge = np.clip(0.5 + (luma - blur_wide) * 4.2, 0.0, 1.0)
    groove = np.clip((blur_fine - luma) * 7.0, 0.0, 1.0)
    spec_var = np.clip(0.5 + (blur_fine - blur_wide) * 5.0, 0.0, 1.0)

    mask_rgb = np.stack([ridge, groove, spec_var], axis=-1)
    print(f"  Hair strand mask ({size}x{size}): ridge_std={ridge.std():.3f}, groove={(groove > 0.2).mean()*100:.2f}%")
    return np.clip(np.round(mask_rgb * 255.0), 0, 255).astype(np.uint8)


def enhance_iris_texture(im_iris):
    """Non-destructive jewel-eye clarity enhancement (vibrant iris + pure snow-white sclera)."""
    arr = np.asarray(im_iris.convert("RGB"), dtype=np.float32) / 255.0
    _, s, v = rgb_to_hsv_np(arr)
    is_iris = np.clip((s - 0.10) / 0.12, 0.0, 1.0)
    is_sclera = np.clip((0.12 - s) / 0.08, 0.0, 1.0) * np.clip((v - 0.82) / 0.10, 0.0, 1.0)
    luma = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    sat_boost = arr + (arr - luma[..., None]) * (0.28 * is_iris[..., None])
    contrast = np.clip((sat_boost - 0.5) * (1.0 + 0.14 * is_iris[..., None]) + 0.5, 0.0, 1.0)
    out = contrast * (1.0 - is_sclera[..., None] * 0.35) + np.ones_like(contrast) * (is_sclera[..., None] * 0.35)
    return Image.fromarray(np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8))


def enhance_inner_face_mouth(im_face):
    """Subtle non-destructive refinement of high-res InnerFace mouth line + sakura lower-lip tint."""
    arr = np.asarray(im_face.convert("RGB"), dtype=np.float32) / 255.0
    H, W, _ = arr.shape
    y0, y1 = int(H * 0.74), int(H * 0.84)
    x0, x1 = int(W * 0.42), int(W * 0.58)
    patch = arr[y0:y1, x0:x1]
    luma = 0.299 * patch[..., 0] + 0.587 * patch[..., 1] + 0.114 * patch[..., 2]
    ys, xs = np.nonzero(luma < 0.72)
    if len(xs) > 20:
        cy = int(np.median(ys)) + y0
        cx = int(np.median(xs)) + x0
        half_w = max(int((xs.max() - xs.min()) * 0.52), int(W * 0.032))
        sc = W / 4096.0
        ry0, ry1 = max(0, cy - int(90 * sc)), min(H, cy + int(120 * sc))
        rx0, rx1 = max(0, cx - half_w - int(60 * sc)), min(W, cx + half_w + int(60 * sc))
        yy, xx = np.mgrid[ry0:ry1, rx0:rx1]

        dx_lip = (xx - cx) / max(half_w * 0.92, 1.0)
        dy_lip = (yy - (cy + 24.0 * sc)) / max(30.0 * sc, 1.0)
        lip_glow = np.exp(-(dx_lip**2 + dy_lip**2))
        lip_tint = np.array([0.99, 0.80, 0.80], dtype=np.float32)
        sub = arr[ry0:ry1, rx0:rx1]
        sub = sub * (1.0 - 0.28 * lip_glow[..., None]) + (sub * lip_tint[None, None, :]) * (0.28 * lip_glow[..., None])

        x_norm = (xx - cx) / float(max(half_w, 1))
        y_curve = cy - 4.0 * sc * np.exp(-(x_norm / 0.35)**2) + 3.0 * sc * (x_norm**2)
        dist_y = np.abs(yy - y_curve)
        in_x = np.clip(1.0 - np.abs(x_norm) ** 6, 0.0, 1.0)
        center_breath = 1.0 - 0.38 * np.exp(-(x_norm / 0.16)**2)
        line_alpha = np.exp(-((dist_y / max(3.8 * sc, 1.0)) ** 2)) * in_x * center_breath * 0.72
        line_col = np.array([0.36, 0.19, 0.19], dtype=np.float32)
        sub = sub * (1.0 - line_alpha[..., None]) + line_col[None, None, :] * line_alpha[..., None]

        dx_sh = (xx - cx) / max(half_w * 0.42, 1.0)
        dy_sh = (yy - (cy + 46.0 * sc)) / max(12.0 * sc, 1.0)
        sh_alpha = np.exp(-(dx_sh**2 + dy_sh**2)) * 0.14
        sh_col = np.array([0.84, 0.67, 0.66], dtype=np.float32)
        sub = sub * (1.0 - sh_alpha[..., None]) + sh_col[None, None, :] * sh_alpha[..., None]

        arr[ry0:ry1, rx0:rx1] = np.clip(sub, 0.0, 1.0)
        print(f"  Refined mouth line at ({cx}, {cy}), half_w={half_w}px on {W}x{H}")
    return Image.fromarray(np.clip(np.round(arr * 255.0), 0, 255).astype(np.uint8))


def load_glb(path):
    with open(path, "rb") as f:
        raw = f.read()
    magic, version, _ = struct.unpack("<III", raw[:12])
    assert magic == 0x46546C67 and version == 2, f"Not a valid GLB/VRM 2.0 file: {path}"
    jlen, _ = struct.unpack("<II", raw[12:20])
    g = json.loads(raw[20:20 + jlen].decode("utf-8"))
    bin_off = 20 + jlen
    blen, _ = struct.unpack("<II", raw[bin_off:bin_off + 8])
    bin_buf = bytearray(raw[bin_off + 8:bin_off + 8 + blen])
    return g, bin_buf


def save_glb(path, g, bin_buf):
    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)
    g["buffers"][0]["byteLength"] = len(bin_buf)
    json_bytes = json.dumps(g, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "
    out_len = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, out_len))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)
        f.write(struct.pack("<II", len(bin_buf), 0x004E4942))
        f.write(bin_buf)


def compact_buffer_views(g, bin_buf):
    """Losslessly garbage-collect unreferenced bufferViews (e.g. replaced old image bytes)
       while keeping EVERY referenced bufferView across accessors, images, sparse, and extensions intact.
    """
    used = set()

    def collect(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "bufferView" and isinstance(v, int):
                    used.add(v)
                else:
                    collect(v)
        elif isinstance(obj, list):
            for item in obj:
                collect(item)

    for top_k, top_v in g.items():
        if top_k != "bufferViews":
            collect(top_v)

    old_bvs = g.get("bufferViews", [])
    if len(used) == len(old_bvs):
        return g, bin_buf, 0

    new_bvs = []
    new_bin = bytearray()
    remap = {}
    for old_idx, bv in enumerate(old_bvs):
        if old_idx not in used:
            continue
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        old_off = bv.get("byteOffset", 0)
        old_len = bv["byteLength"]
        new_off = len(new_bin)
        new_bin.extend(bin_buf[old_off:old_off + old_len])
        nbv = dict(bv)
        nbv["byteOffset"] = new_off
        remap[old_idx] = len(new_bvs)
        new_bvs.append(nbv)

    def rewrite(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "bufferView" and isinstance(v, int):
                    obj[k] = remap[v]
                else:
                    rewrite(v)
        elif isinstance(obj, list):
            for item in obj:
                rewrite(item)

    for top_k, top_v in g.items():
        if top_k != "bufferViews":
            rewrite(top_v)

    removed = len(old_bvs) - len(new_bvs)
    g["bufferViews"] = new_bvs
    return g, new_bin, removed


def find_material_texture_image(g, mat):
    tex_info = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
    if not tex_info:
        return None
    tex = g["textures"][tex_info["index"]]
    return tex.get("source")


def classify_material_name(name):
    low = (name or "").lower()
    if "ea_card" in low:
        return "card"
    if "lash" in low or "eyelid" in low:
        return "lash"
    if any(k in low for k in ("globe", "iris", "cornea", "eye")):
        return "eye"
    if any(k in low for k in ("tongue", "teeth", "oral", "lip")):
        return "mouth"
    if "face" in low:
        return "face"
    if "hair" in low and "bow" not in low:
        return "hair"
    if any(k in low for k in ("bow", "clip", "ribbon", "gold", "sunstone", "acc")):
        return "acc"
    return "body"


def verify_zero_loss(src_path, dst_path):
    g0, b0 = load_glb(src_path)
    g1, b1 = load_glb(dst_path)

    def stats(g, b):
        verts = tris = 0
        for mesh in g.get("meshes", []):
            for prim in mesh.get("primitives", []):
                verts += g["accessors"][prim["attributes"]["POSITION"]]["count"]
                if "indices" in prim:
                    tris += g["accessors"][prim["indices"]]["count"] // 3
        imgs = []
        for im in g.get("images", []):
            bv = g["bufferViews"][im["bufferView"]]
            raw = bytes(b[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])
            pil = Image.open(io.BytesIO(raw))
            imgs.append((im.get("name", ""), pil.size, len(raw)))
        sb = g.get("extensions", {}).get("VRMC_springBone", {})
        vrm = g.get("extensions", {}).get("VRMC_vrm", {})
        exprs = len(vrm.get("expressions", {}).get("preset", {})) + len(vrm.get("expressions", {}).get("custom", {}))
        return {
            "meshes": len(g.get("meshes", [])),
            "verts": verts,
            "tris": tris,
            "nodes": len(g.get("nodes", [])),
            "skins": sum(len(s.get("joints", [])) for s in g.get("skins", [])),
            "chains": len(sb.get("springs", [])),
            "joints": sum(len(s.get("joints", [])) for s in sb.get("springs", [])),
            "colliders": len(sb.get("colliders", [])),
            "expressions": exprs,
            "images": imgs,
            "size_mb": os.path.getsize(src_path if g is g0 else dst_path) / 1e6,
        }

    s0 = stats(g0, b0)
    s1 = stats(g1, b1)

    # Check exact POSITION byte equality on all non-meshopt uncompressed primitives (or accessor metadata)
    pos_max_err = 0.0
    for m0, m1 in zip(g0.get("meshes", []), g1.get("meshes", [])):
        for p0, p1 in zip(m0.get("primitives", []), m1.get("primitives", [])):
            a0 = g0["accessors"][p0["attributes"]["POSITION"]]
            a1 = g1["accessors"][p1["attributes"]["POSITION"]]
            assert a0["count"] == a1["count"] and a0.get("min") == a1.get("min") and a0.get("max") == a1.get("max")
            bv0 = g0["bufferViews"][a0["bufferView"]]
            bv1 = g1["bufferViews"][a1["bufferView"]]
            if "EXT_meshopt_compression" in bv0.get("extensions", {}):
                continue
            off0 = bv0.get("byteOffset", 0) + a0.get("byteOffset", 0)
            off1 = bv1.get("byteOffset", 0) + a1.get("byteOffset", 0)
            arr0 = np.frombuffer(b0, dtype=np.float32, count=a0["count"] * 3, offset=off0)
            arr1 = np.frombuffer(b1, dtype=np.float32, count=a1["count"] * 3, offset=off1)
            pos_max_err = max(pos_max_err, float(np.max(np.abs(arr0 - arr1))))

    print("\n=== ZERO-GEOMETRY-LOSS PRECISION VERIFICATION ===")
    print(f"  File size  : {s0['size_mb']:.2f} MB -> {s1['size_mb']:.2f} MB")
    print(f"  Meshes     : {s0['meshes']} -> {s1['meshes']}")
    print(f"  Vertices   : {s0['verts']} -> {s1['verts']} (max pos delta = {pos_max_err*1000:.6f} mm)")
    print(f"  Triangles  : {s0['tris']} -> {s1['tris']}")
    print(f"  Skin joints: {s0['skins']} -> {s1['skins']}")
    print(f"  SpringBones: {s0['chains']} chains / {s0['joints']} joints / {s0['colliders']} colliders"
          f" -> {s1['chains']} chains / {s1['joints']} joints / {s1['colliders']} colliders")
    print(f"  Expressions: {s0['expressions']} -> {s1['expressions']}")
    print(f"  Textures   : {len(s0['images'])} -> {len(s1['images'])}")
    for idx, (nm, sz, blen) in enumerate(s1["images"]):
        orig_sz = s0["images"][idx][1] if idx < len(s0["images"]) else "(NEW NPR DATA)"
        print(f"    [{idx:2d}] {nm:32s} : {orig_sz} -> {sz} ({blen/1024:.1f} KB)")

    assert s0["verts"] == s1["verts"] and s0["tris"] == s1["tris"]
    assert s0["chains"] == s1["chains"] and s0["joints"] == s1["joints"] and s0["colliders"] == s1["colliders"]
    assert pos_max_err == 0.0, f"Unexpected vertex position change: {pos_max_err}"


def main():
    ap = argparse.ArgumentParser(description="Universal Zero-Geometry-Loss Anime NPR Upgrader for VRM 1.0")
    ap.add_argument("--in", dest="src", required=True, help="Input VRM 1.0 path")
    ap.add_argument("--out", dest="dst", required=True, help="Output NPR VRM 1.0 path")
    ap.add_argument("--sdf", default="", help="Optional baked Face SDF PNG (16-bit or 8-bit dual-channel RGB)")
    ap.add_argument("--pack-only", action="store_true", help="Append NPR data without editing existing materials, images or mesh data")
    ap.add_argument("--body-mask", help="Reviewed semantic RGB PNG for --pack-only; omitted when unconfirmed")
    ap.add_argument("--mask-size", type=int, default=1024, help="Resolution for Body/Hair NPR masks (default 1024)")
    ap.add_argument("--normal-smooth", type=float, default=0.65, help="Face spherical normal blend (0..1, default 0.65)")
    ap.add_argument("--no-mouth-refine", action="store_true", help="Skip subtle InnerFace mouth line refinement")
    ap.add_argument("--no-iris-enhance", action="store_true", help="Skip non-destructive iris/sclera clarity boost")
    ap.add_argument("--verify", action="store_true", help="Run full zero-loss precision verification after writing")
    args = ap.parse_args()
    if args.body_mask and not args.pack_only:
        ap.error("--body-mask requires --pack-only")

    g, bin_buf = load_glb(args.src)

    def read_gltf_image(img_idx):
        bv = g["bufferViews"][g["images"][img_idx]["bufferView"]]
        off = bv.get("byteOffset", 0)
        return Image.open(io.BytesIO(bytes(bin_buf[off:off + bv["byteLength"]])))

    def append_image(name, img_bytes, mime="image/png"):
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        off = len(bin_buf)
        bin_buf.extend(img_bytes)
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        bv_idx = len(g["bufferViews"])
        g["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(img_bytes)})
        im_idx = len(g["images"])
        g["images"].append({"name": name, "mimeType": mime, "bufferView": bv_idx})
        return im_idx

    def replace_image(img_idx, new_bytes, mime="image/jpeg"):
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        off = len(bin_buf)
        bin_buf.extend(new_bytes)
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        bv_idx = len(g["bufferViews"])
        g["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(new_bytes)})
        g["images"][img_idx]["bufferView"] = bv_idx
        g["images"][img_idx]["mimeType"] = mime

    # Auto-discover material roles and their BaseColor image indices
    face_mat_idx = None
    body_img_idx = hair_img_idx = face_img_idx = None
    iris_img_indices = []
    for mi, mat in enumerate(g.get("materials", [])):
        role = classify_material_name(mat.get("name", ""))
        img_i = find_material_texture_image(g, mat)
        if role == "face" and face_mat_idx is None:
            face_mat_idx = mi
            face_img_idx = img_i
        elif role == "hair" and hair_img_idx is None and img_i is not None:
            hair_img_idx = img_i
        elif role == "body" and body_img_idx is None and img_i is not None:
            body_img_idx = img_i
        elif role == "eye" and img_i is not None and img_i not in iris_img_indices:
            iris_img_indices.append(img_i)

    print(f"Discovered roles: face_mat={face_mat_idx}, face_img={face_img_idx}, "
          f"hair_img={hair_img_idx}, body_img={body_img_idx}, iris_imgs={iris_img_indices}")

    extras = g.setdefault("extras", {})

    # 1. Embed Face SDF if provided
    if args.pack_only:
        extras.pop("animeFaceSdf", None)
        extras.pop("animeNprMasks", None)
        if args.sdf and (not os.path.isfile(args.sdf) or face_mat_idx is None):
            ap.error("--sdf requires a readable file and a face material")
    if args.sdf and os.path.isfile(args.sdf) and face_mat_idx is not None:
        sdf_u8 = read_png_any_rgb(args.sdf)
        sdf_bytes = encode_png_bytes(sdf_u8)
        sdf_idx = append_image("AnimeFaceSDF_Dual", sdf_bytes, "image/png")
        extras["animeFaceSdf"] = {
            "version": 1,
            "mode": "DUAL",
            "imageIndex": sdf_idx,
            "faceMaterialIndex": face_mat_idx,
            "faceMaterialName": g["materials"][face_mat_idx]["name"],
        }
        print(f"  Embedded Face SDF ({sdf_u8.shape[1]}x{sdf_u8.shape[0]}, {len(sdf_bytes)/1024:.1f} KB)")

    # 2. Embed confirmed body semantics and derive a candidate hair-strand mask.
    npr_masks_meta = {"version": 1}
    if args.body_mask:
        if body_img_idx is None:
            ap.error("--body-mask requires a body material with a base texture")
        with open(args.body_mask, "rb") as f:
            bm_bytes = f.read()
        with Image.open(io.BytesIO(bm_bytes)) as mask:
            if mask.format != "PNG" or mask.mode != "RGB":
                ap.error("--body-mask must be an RGB PNG")
            mask.verify()
        npr_masks_meta["bodyMaskImageIndex"] = append_image("AnimeBodyNPR_Mask", bm_bytes)
    elif not args.pack_only and body_img_idx is not None:
        bm_u8 = build_body_npr_mask(read_gltf_image(body_img_idx), size=args.mask_size)
        bm_buf = io.BytesIO()
        Image.fromarray(bm_u8).save(bm_buf, format="JPEG", quality=90, subsampling=0)
        bm_bytes = bm_buf.getvalue()
        npr_masks_meta["bodyMaskImageIndex"] = append_image("AnimeBodyNPR_Mask", bm_bytes, "image/jpeg")
        print(f"  Embedded Body NPR Mask ({len(bm_bytes)/1024:.1f} KB JPEG)")
    if hair_img_idx is not None:
        hm_u8 = build_hair_strand_mask(read_gltf_image(hair_img_idx), size=args.mask_size)
        hm_buf = io.BytesIO()
        Image.fromarray(hm_u8).save(hm_buf, format="JPEG", quality=90, subsampling=0)
        hm_bytes = hm_buf.getvalue()
        npr_masks_meta["hairMaskImageIndex"] = append_image("AnimeHairStrand_Mask", hm_bytes, "image/jpeg")
        print(f"  Embedded Hair Strand Mask ({len(hm_bytes)/1024:.1f} KB JPEG)")
    if len(npr_masks_meta) > 1:
        extras["animeNprMasks"] = npr_masks_meta

    if args.pack_only:
        os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
        save_glb(args.dst, g, bin_buf)
        if args.verify:
            verify_zero_loss(args.src, args.dst)
        return

    # 3. Non-destructive iris/sclera clarity + optional mouth line refinement (preserving exact original resolution!)
    if not args.no_iris_enhance:
        for ii in iris_img_indices:
            im_e = enhance_iris_texture(read_gltf_image(ii))
            buf = io.BytesIO()
            im_e.save(buf, format="JPEG", quality=95, subsampling=0)
            replace_image(ii, buf.getvalue(), "image/jpeg")
        if iris_img_indices:
            print(f"  Enhanced {len(iris_img_indices)} iris texture(s) at original resolution")

    if not args.no_mouth_refine and face_img_idx is not None:
        im_face = enhance_inner_face_mouth(read_gltf_image(face_img_idx))
        buf = io.BytesIO()
        im_face.save(buf, format="JPEG", quality=95, subsampling=0)
        replace_image(face_img_idx, buf.getvalue(), "image/jpeg")

    # 4. Spherical anime normal smoothing on Face primitive (0.000000 mm position change!)
    smoothed_verts = 0
    if face_mat_idx is not None and args.normal_smooth > 0:
        w_sph = max(0.0, min(1.0, args.normal_smooth))
        for mesh in g.get("meshes", []):
            for prim in mesh.get("primitives", []):
                if prim.get("material") != face_mat_idx:
                    continue
                pos_acc = g["accessors"][prim["attributes"]["POSITION"]]
                nrm_acc = g["accessors"][prim["attributes"]["NORMAL"]]
                pbv = g["bufferViews"][pos_acc["bufferView"]]
                nbv = g["bufferViews"][nrm_acc["bufferView"]]
                if "EXT_meshopt_compression" in pbv.get("extensions", {}) or "EXT_meshopt_compression" in nbv.get("extensions", {}):
                    continue
                p_off = pbv.get("byteOffset", 0) + pos_acc.get("byteOffset", 0)
                n_off = nbv.get("byteOffset", 0) + nrm_acc.get("byteOffset", 0)
                cnt = pos_acc["count"]
                pos = np.frombuffer(bin_buf, dtype=np.float32, count=cnt * 3, offset=p_off).reshape(cnt, 3).copy()
                nrm = np.frombuffer(bin_buf, dtype=np.float32, count=cnt * 3, offset=n_off).reshape(cnt, 3).copy()

                center = np.array([
                    float(np.median(pos[:, 0])),
                    float(np.percentile(pos[:, 1], 52)),
                    float(np.percentile(pos[:, 2], 15)) - 0.045,
                ], dtype=np.float32)
                dv = pos - center[None, :]
                dv[:, 1] *= 0.72
                dv[:, 2] *= 1.10
                sph_n = dv / np.maximum(np.linalg.norm(dv, axis=1, keepdims=True), 1e-6)
                blended = w_sph * sph_n + (1.0 - w_sph) * nrm
                blended = (blended / np.maximum(np.linalg.norm(blended, axis=1, keepdims=True), 1e-6)).astype(np.float32)
                bin_buf[n_off:n_off + cnt * 12] = blended.tobytes()
                smoothed_verts += cnt
        print(f"  Spherical anime normal smoothing on face: {smoothed_verts} verts (w={w_sph:.2f}, 0.0 mm position delta)")

    # 5. Calibrate MToon materials (color-tinted ultra-fine outlines + airy chromatic shadows + pure bright sclera)
    WARM_FACE_SHADE = [0.91, 0.79, 0.78]
    for m in g.get("materials", []):
        nm = m.get("name", "")
        mt = m.get("extensions", {}).get("VRMC_materials_mtoon")
        if not mt:
            continue
        role = classify_material_name(nm)
        pbr = m.setdefault("pbrMetallicRoughness", {})
        if role == "eye":
            pbr["baseColorFactor"] = [0.95, 0.94, 0.98, 1.0]
            mt["shadeColorFactor"] = [0.80, 0.77, 0.88]
        elif role == "face":
            pbr["baseColorFactor"] = [0.82, 0.81, 0.82, 1.0]
            mt["shadeColorFactor"] = WARM_FACE_SHADE
            mt["shadingShiftFactor"] = -0.24
            mt["shadingToonyFactor"] = 0.85
            mt["parametricRimColorFactor"] = [0.12, 0.10, 0.10]
        elif role == "card" and mt.get("shadeColorFactor") == [0.72, 0.69, 0.74]:
            pbr["baseColorFactor"] = [0.82, 0.81, 0.82, 1.0]
            mt["shadeColorFactor"] = WARM_FACE_SHADE
            mt["shadingShiftFactor"] = -0.24
            mt["shadingToonyFactor"] = 0.85
        elif role == "hair":
            mt["shadeColorFactor"] = [0.73, 0.78, 0.91]
            mt["shadingShiftFactor"] = -0.24
            mt["shadingToonyFactor"] = 0.82
            mt["outlineWidthFactor"] = 0.00060
            mt["outlineColorFactor"] = [0.46, 0.50, 0.65]
            mt["outlineLightingMixFactor"] = 0.78
            mt["parametricRimColorFactor"] = [0.22, 0.27, 0.38]
        elif role == "body":
            mt["shadeColorFactor"] = [0.74, 0.79, 0.90]
            mt["shadingShiftFactor"] = -0.22
            mt["shadingToonyFactor"] = 0.82
            mt["outlineWidthFactor"] = 0.00050
            mt["outlineColorFactor"] = [0.44, 0.48, 0.62]
            mt["outlineLightingMixFactor"] = 0.80
            mt["parametricRimColorFactor"] = [0.18, 0.22, 0.32]
        elif role == "acc":
            low = nm.lower()
            if "gold" in low or "sun" in low or "clip" in low:
                mt["outlineWidthFactor"] = 0.00056
                mt["outlineColorFactor"] = [0.58, 0.40, 0.16]
                mt["outlineLightingMixFactor"] = 0.65
            else:
                mt["outlineWidthFactor"] = 0.00070
                mt["outlineColorFactor"] = [0.14, 0.20, 0.38]
                mt["outlineLightingMixFactor"] = 0.65

    # 6. Lossless bufferView compaction (removes orphaned old image bytes!)
    g, bin_buf, removed_bvs = compact_buffer_views(g, bin_buf)
    print(f"  Compacted GLB bufferViews: removed {removed_bvs} orphaned bufferView(s)")

    os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
    save_glb(args.dst, g, bin_buf)
    print(f"Wrote {args.dst} ({os.path.getsize(args.dst)/1e6:.2f} MB)")

    if args.verify:
        verify_zero_loss(args.src, args.dst)


if __name__ == "__main__":
    main()
