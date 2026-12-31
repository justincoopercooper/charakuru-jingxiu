r"""Universal Pro-Anime VRM 1.0 MToon Upgrade (Character-Agnostic).

Upgrades any VRM 1.0 exported from Blender/Charakuru to crisp cel-shaded anime NPR
quality (eliminating flat/washed-out plastic initial renders):
  1. Auto-detects character palette (warm vs cool) from hair texture (or --palette).
  2. Procedurally generates & embeds a 256x256 silk Hair Angel-Ring MatCap texture.
  3. Applies crisp cel-shaded base/shade contrast, low-GI cloth fold depth,
     warm/cool Parametric Rim Light, clean tinted world-space outlines, and
     strictly zeros emissiveFactor = [0, 0, 0] on all main materials.
  4. Audits whether Face SDF (AnimeFaceSDF_Dual) is embedded and warns if missing.

Usage:
  python apply_pro_anime_mtoon.py --in <src.vrm> --out <dst.vrm> [--palette auto|warm|cool]
"""
import argparse
import io
import json
import struct
import sys
import numpy as np
from PIL import Image


def read_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    jlen = struct.unpack_from("<I", data, 12)[0]
    g = json.loads(data[20:20 + jlen].decode("utf-8"))
    bstart = 20 + jlen
    blen = struct.unpack_from("<I", data, bstart)[0]
    b = bytearray(data[bstart + 8:bstart + 8 + blen])
    return g, b


def write_glb(path, g, b):
    jb = json.dumps(g, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    while len(b) % 4:
        b.append(0)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(b)))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A))
        f.write(jb)
        f.write(struct.pack("<II", len(b), 0x004E4942))
        f.write(b)


def classify_material(name):
    low = name.lower()
    if "ea_card_" in low:
        return "face_card"
    if "face" in low or "head_face" in low:
        return "face"
    if "hair" in low:
        return "hair"
    if "skin" in low:
        return "skin"
    if "body" in low or "cloth" in low or "dress" in low or "lining" in low:
        return "body"
    return "other"


def detect_palette(g, b):
    """Infer warm vs cool palette from the hair material's baseColorTexture."""
    for m in g.get("materials", []):
        if classify_material(m.get("name", "")) != "hair":
            continue
        tex = m.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if not tex:
            continue
        t_idx = tex.get("index")
        if t_idx is None or t_idx >= len(g.get("textures", [])):
            continue
        img_idx = g["textures"][t_idx].get("source")
        if img_idx is None or img_idx >= len(g.get("images", [])):
            continue
        bv_idx = g["images"][img_idx].get("bufferView")
        if bv_idx is None:
            continue
        bv = g["bufferViews"][bv_idx]
        off = bv.get("byteOffset", 0)
        raw = bytes(b[off:off + bv["byteLength"]])
        try:
            im = Image.open(io.BytesIO(raw)).convert("RGB").resize((64, 64))
            arr = np.asarray(im, dtype=np.float32) / 255.0
            # Filter out near-white/black background padding
            mask = (arr.max(axis=-1) > 0.12) & (arr.min(axis=-1) < 0.96)
            if mask.sum() > 20:
                mean_rgb = arr[mask].mean(axis=0)
                warmth = float(mean_rgb[0] - mean_rgb[2])
                return "warm" if warmth >= 0.04 else "cool", mean_rgb.tolist()
        except Exception:
            pass
    return "warm", [0.8, 0.7, 0.6]


def make_hair_angel_ring_matcap(palette="warm", size=256):
    """Generate a smooth anime hair angel-ring MatCap texture (PNG bytes)."""
    y, x = np.mgrid[0:size, 0:size]
    nx = (x + 0.5) / size * 2.0 - 1.0
    ny = 1.0 - (y + 0.5) / size * 2.0
    r2 = nx * nx + ny * ny
    nz = np.sqrt(np.clip(1.0 - r2, 0.0, 1.0))

    band1 = np.exp(-((ny - 0.28) / 0.14) ** 2) * (0.55 + 0.45 * np.exp(-(nx / 0.62) ** 2))
    band2 = np.exp(-((ny + 0.10) / 0.22) ** 2) * 0.28
    fresnel = np.power(np.clip(1.0 - nz, 0.0, 1.0), 2.6) * 0.22
    val = np.clip(band1 * 0.85 + band2 + fresnel, 0.0, 1.0)

    tint = (255.0, 238.0, 196.0) if palette == "warm" else (218.0, 232.0, 255.0)
    rgb = np.zeros((size, size, 3), dtype=np.uint8)
    rgb[..., 0] = np.clip(val * tint[0], 0, 255).astype(np.uint8)
    rgb[..., 1] = np.clip(val * tint[1], 0, 255).astype(np.uint8)
    rgb[..., 2] = np.clip(val * tint[2], 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def get_profiles(palette, matcap_tex_idx):
    if palette == "cool":
        return {
            "body": {
                "base": [0.80, 0.81, 0.83, 1.0],
                "shade": [0.70, 0.72, 0.82],
                "shift": -0.10,
                "toony": 0.88,
                "gi": 0.66,
                "rim": [0.20, 0.22, 0.26],
                "rimPow": 4.2,
                "rimLift": 0.03,
                "outlineW": 0.00076,
                "outlineC": [0.34, 0.36, 0.48],
                "outlineMix": 0.74,
            },
            "skin": {
                "base": [0.87, 0.85, 0.85, 1.0],
                "shade": [0.83, 0.72, 0.74],
                "shift": -0.18,
                "toony": 0.86,
                "gi": 0.82,
                "rim": [0.16, 0.14, 0.16],
                "rimPow": 5.0,
                "rimLift": 0.02,
                "outlineW": 0.00056,
                "outlineC": [0.46, 0.36, 0.38],
                "outlineMix": 0.76,
            },
            "hair": {
                "base": [0.84, 0.85, 0.88, 1.0],
                "shade": [0.68, 0.71, 0.82],
                "shift": -0.16,
                "toony": 0.85,
                "gi": 0.76,
                "rim": [0.24, 0.28, 0.36],
                "rimPow": 3.8,
                "rimLift": 0.05,
                "matcap": matcap_tex_idx,
                "matcapFac": [0.26, 0.28, 0.34],
                "outlineW": 0.00070,
                "outlineC": [0.34, 0.38, 0.50],
                "outlineMix": 0.74,
            },
            "face": {
                "base": [0.88, 0.86, 0.86, 1.0],
                "shade": [0.85, 0.73, 0.75],
                "shift": -0.22,
                "toony": 0.85,
                "gi": 0.86,
                "rim": [0.12, 0.11, 0.13],
                "rimPow": 5.6,
                "rimLift": 0.01,
                "outlineW": 0.0,
                "outlineC": [0.0, 0.0, 0.0],
                "outlineMix": 0.0,
            },
        }
    return {
        "body": {
            # Euphilia-grade 3D studio reflectance anchor (0.78-0.82) so 3D lights + bloom
            # sculpt clean volume instead of blowing out 2D pastel albedo into neon washout
            "base": [0.80, 0.80, 0.82, 1.0],
            "shade": [0.70, 0.70, 0.78],
            "shift": -0.20,
            "toony": 0.84,
            "gi": 0.84,
            "rim": [0.20, 0.20, 0.24],
            "rimPow": 4.6,
            "rimLift": 0.02,
            "outlineW": 0.00090,
            "outlineC": [0.34, 0.26, 0.32],
            "outlineMix": 0.48,
        },
        "skin": {
            "base": [0.84, 0.83, 0.84, 1.0],
            "shade": [0.84, 0.73, 0.74],
            "shift": -0.22,
            "toony": 0.85,
            "gi": 0.88,
            "rim": [0.14, 0.12, 0.13],
            "rimPow": 5.4,
            "rimLift": 0.01,
            "outlineW": 0.00072,
            "outlineC": [0.46, 0.32, 0.32],
            "outlineMix": 0.46,
        },
        "hair": {
            "base": [0.82, 0.81, 0.80, 1.0],
            "shade": [0.74, 0.65, 0.58],
            "shift": -0.22,
            "toony": 0.84,
            "gi": 0.84,
            "rim": [0.28, 0.24, 0.18],
            "rimPow": 4.2,
            "rimLift": 0.04,
            "matcap": matcap_tex_idx,
            "matcapFac": [0.26, 0.24, 0.18],
            "outlineW": 0.00084,
            "outlineC": [0.38, 0.26, 0.18],
            "outlineMix": 0.50,
        },
        "face": {
            "base": [0.84, 0.83, 0.84, 1.0],
            "shade": [0.86, 0.75, 0.76],
            "shift": -0.24,
            "toony": 0.85,
            "gi": 0.90,
            "rim": [0.12, 0.10, 0.11],
            "rimPow": 6.0,
            "rimLift": 0.0,
            "outlineW": 0.0,
            "outlineC": [0.0, 0.0, 0.0],
            "outlineMix": 0.0,
        },
    }


def apply_pro_mtoon(in_vrm, out_vrm, palette="auto"):
    g, b = read_glb(in_vrm)
    if palette == "auto":
        palette, mean_rgb = detect_palette(g, b)
        print(f"Auto-detected palette='{palette}' from hair mean RGB={[round(c, 3) for c in mean_rgb]}")

    matcap_png = make_hair_angel_ring_matcap(palette=palette, size=256)
    while len(b) % 4:
        b.append(0)
    bv_idx = len(g["bufferViews"])
    g["bufferViews"].append({"buffer": 0, "byteOffset": len(b), "byteLength": len(matcap_png)})
    b.extend(matcap_png)
    g["buffers"][0]["byteLength"] = len(b)

    img_idx = len(g.setdefault("images", []))
    g["images"].append({"name": "AnimeHairAngelRing_MatCap", "bufferView": bv_idx, "mimeType": "image/png"})
    tex_idx = len(g.setdefault("textures", []))
    tex_entry = {"name": "AnimeHairAngelRing_MatCap", "source": img_idx}
    if g.get("samplers"):
        tex_entry["sampler"] = 0
    g["textures"].append(tex_entry)

    profiles = get_profiles(palette, tex_idx)
    skin_card_keys = (
        "spiral", "blank", "squint", "bean", "deadfish", "crescent",
        "cross", "waterfall", "catmouth", "triangle", "round", "wave",
    )

    updated = []
    for m in g.get("materials", []):
        name = m.get("name", "")
        m["emissiveFactor"] = [0.0, 0.0, 0.0]
        mt = m.get("extensions", {}).get("VRMC_materials_mtoon")
        if not mt:
            continue
        role = classify_material(name)
        if role in profiles:
            prof = profiles[role]
            m.setdefault("pbrMetallicRoughness", {})["baseColorFactor"] = prof["base"]
            mt["shadeColorFactor"] = prof["shade"]
            mt["shadingShiftFactor"] = prof["shift"]
            mt["shadingToonyFactor"] = prof["toony"]
            mt["giEqualizationFactor"] = prof["gi"]
            mt["parametricRimColorFactor"] = prof["rim"]
            mt["parametricRimFresnelPowerFactor"] = prof["rimPow"]
            mt["parametricRimLiftFactor"] = prof["rimLift"]
            mt["outlineWidthMode"] = "worldCoordinates" if prof["outlineW"] > 0 else "none"
            mt["outlineWidthFactor"] = prof["outlineW"]
            mt["outlineColorFactor"] = prof["outlineC"]
            mt["outlineLightingMixFactor"] = prof["outlineMix"]
            if "matcap" in prof:
                mt["matcapTexture"] = {"index": prof["matcap"]}
                mt["matcapFactor"] = prof["matcapFac"]
            updated.append(f"{name}({role})")
        elif role == "face_card" and any(k in name.lower() for k in skin_card_keys):
            p_face = profiles["face"]
            m.setdefault("pbrMetallicRoughness", {})["baseColorFactor"] = p_face["base"]
            mt["shadeColorFactor"] = p_face["shade"]
            mt["giEqualizationFactor"] = p_face["gi"]

    has_sdf = any("facesdf" in im.get("name", "").lower() for im in g.get("images", []))
    if not has_sdf:
        print("[WARNING] AnimeFaceSDF_Dual image not found in VRM! Run bake_anime_npr_vrm.py --sdf <dual_16bit.png> before delivery.")

    # Guardrail: warn if Body/Hair baseColor texture looks like an unbaked flat raw albedo
    for m in g.get("materials", []):
        role = classify_material(m.get("name", ""))
        if role not in ("body", "hair"):
            continue
        tex = m.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if not tex:
            continue
        im_idx = g["textures"][tex["index"]].get("source")
        bv_idx = g["images"][im_idx].get("bufferView")
        if bv_idx is None:
            continue
        bv = g["bufferViews"][bv_idx]
        raw = bytes(b[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])
        try:
            arr = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB").resize((512, 512)), dtype=np.float32) / 255.0
            lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
            grad = float((np.abs(np.diff(lum, axis=1)).mean() + np.abs(np.diff(lum, axis=0)).mean()) * 1000.0)
            p10, p90 = float(np.percentile(lum, 10)), float(np.percentile(lum, 90))
            if grad < 18.0 and (p90 - p10) < 0.52:
                print(f"[WARNING] {m.get('name')} texture looks like flat unbaked albedo (grad={grad:.1f}, p90-p10={p90-p10:.2f}). Run scripts/bake_toon_emit_4k.py first!")
        except Exception:
            pass

    write_glb(out_vrm, g, b)
    print(f"Applied Pro-Anime MToon ({palette}) to {len(updated)} materials: {', '.join(updated)} -> {out_vrm}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="in_vrm", required=True)
    ap.add_argument("--out", dest="out_vrm", required=True)
    ap.add_argument("--palette", choices=["auto", "warm", "cool"], default="auto")
    args = ap.parse_args()
    apply_pro_mtoon(args.in_vrm, args.out_vrm, args.palette)


if __name__ == "__main__":
    main()
