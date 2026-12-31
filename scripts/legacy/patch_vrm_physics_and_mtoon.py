#!/usr/bin/env python3
"""
Gate 4 universal VRM 1.0 physics calibration + MToon visual polish (MatCap & Rim).

What it does:
1. Calibrates VRMC_springBone colliders & parameters for anime long hair and skirts:
   - Keeps HairSideColliders on inner head/neck/chest + forearm/hand (no bulky shoulder/upper-arm
     spheres that push side locks outward at rest).
   - Caps ArmSkirtColliders hand/forearm radii (<= 4.4 cm) so arm swing never punches dents
     into outer coats/skirts.
   - Sets VRM 1.0 `center` anchors (upperChest for back hair, head for side hair & bow tails)
     and graduated root-to-tip stiffness/drag/gravity curves.
   - Uses a separate short-skirt curve when given a measured waist-to-hem height below 0.32 m.
   - Runs a full 4x4 quaternion world-matrix clearance audit to verify 0 rest-pose penetrations.
2. Upgrades native VRM 1.0 MToon materials (portable to Three.js, Unity UniVRM, Warudo, VNyan):
   - Procedural 256x256 anime Hair Angel-Ring MatCap + cool Parametric Rim on hair materials.
   - Procedural 256x256 warm Gold Metallic MatCap on gold/gem/bow accent materials.
   - Soft Parametric Rim on body/clothing materials while keeping Face8K clean for face cards.
3. Optional `--sync-char-dir` to sync the updated VRM directly into a Charakuru 2.0 character dir.

Usage:
  python scripts/patch_vrm_physics_and_mtoon.py <in.vrm> <out.vrm> [--skirt-length-m METERS]
    [--no-mtoon] [--sync-char-dir <dir>]
"""

import argparse
import datetime
import hashlib
import io
import json
import math
import os
import shutil
import struct
from pathlib import Path

import numpy as np
from PIL import Image


SHORT_SKIRT_MAX_M = 0.32


def positive_finite_length(value: str | float) -> float:
    length = float(value)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("skirt length must be finite and greater than zero")
    return length


def make_hair_matcap(size: int = 256) -> bytes:
    """Subtle anime silver-lavender horizontal angel-ring MatCap (additive in MToon)."""
    y, x = np.mgrid[-1:1:complex(0, size), -1:1:complex(0, size)]
    r2 = x * x + y * y
    mask = np.clip(1.0 - np.maximum(r2 - 0.88, 0.0) / 0.12, 0.0, 1.0)
    band = np.exp(-((y + 0.32) / 0.17) ** 2) * np.exp(-((x) / 0.72) ** 2)
    secondary = 0.32 * np.exp(-((y - 0.18) / 0.24) ** 2) * np.exp(-((x) / 0.85) ** 2)
    fresnel = 0.22 * np.clip(r2, 0.0, 1.0) ** 2.2
    val = np.clip((band * 0.72 + secondary + fresnel) * mask, 0.0, 1.0)
    rgb = np.zeros((size, size, 3), dtype=np.uint8)
    rgb[..., 0] = np.clip(val * 232, 0, 255).astype(np.uint8)
    rgb[..., 1] = np.clip(val * 238, 0, 255).astype(np.uint8)
    rgb[..., 2] = np.clip(val * 255, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def make_gold_matcap(size: int = 256) -> bytes:
    """Crisp warm golden metallic MatCap for hair clips, gems & satin gold bows."""
    y, x = np.mgrid[-1:1:complex(0, size), -1:1:complex(0, size)]
    r2 = x * x + y * y
    mask = np.clip(1.0 - np.maximum(r2 - 0.90, 0.0) / 0.10, 0.0, 1.0)
    spec1 = np.exp(-(((x + 0.25) ** 2 + (y + 0.35) ** 2) / 0.12))
    spec2 = 0.45 * np.exp(-(((x - 0.35) ** 2 + (y - 0.22) ** 2) / 0.22))
    rim = 0.35 * np.clip(r2, 0.0, 1.0) ** 2.4
    val = np.clip((spec1 * 0.95 + spec2 + rim) * mask, 0.0, 1.0)
    rgb = np.zeros((size, size, 3), dtype=np.uint8)
    rgb[..., 0] = np.clip(val * 255, 0, 255).astype(np.uint8)
    rgb[..., 1] = np.clip(val * 224, 0, 255).astype(np.uint8)
    rgb[..., 2] = np.clip(val * 140, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def append_png_texture(gltf: dict, bin_buf: bytearray, png_bytes: bytes, name: str) -> int:
    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)
    offset = len(bin_buf)
    bin_buf.extend(png_bytes)
    bv_idx = len(gltf["bufferViews"])
    gltf["bufferViews"].append({
        "buffer": 0,
        "byteOffset": offset,
        "byteLength": len(png_bytes),
    })
    img_idx = len(gltf["images"])
    gltf["images"].append({
        "name": name,
        "bufferView": bv_idx,
        "mimeType": "image/png",
    })
    samplers = gltf.setdefault("samplers", [])
    if not samplers:
        samplers.append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
    tex_idx = len(gltf["textures"])
    gltf["textures"].append({
        "name": name,
        "sampler": 0,
        "source": img_idx,
    })
    return tex_idx


def audit_rest_clearances(gltf: dict) -> tuple[int, list[tuple[str, float]]]:
    """Compute exact 4x4 quaternion world-matrix rest-pose clearances for all spring chains."""
    nodes = gltf.get("nodes", [])
    parent = {}
    for i, nd in enumerate(nodes):
        for ch in nd.get("children", []):
            parent[ch] = i

    def quat_to_mat(q):
        x, y, z, w = q
        return np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0],
            [0, 0, 0, 1],
        ], dtype=float)

    def local_mat(nd):
        m = np.eye(4)
        if "scale" in nd:
            m = np.diag([*nd["scale"], 1.0]) @ m
        if "rotation" in nd:
            m = quat_to_mat(nd["rotation"]) @ m
        if "translation" in nd:
            t = np.eye(4)
            t[:3, 3] = nd["translation"]
            m = t @ m
        return m

    cache = {}

    def world_mat(idx):
        if idx in cache:
            return cache[idx]
        m = local_mat(nodes[idx])
        if idx in parent:
            m = world_mat(parent[idx]) @ m
        cache[idx] = m
        return m

    def xform(idx, pt):
        return (world_mat(idx) @ np.array([pt[0], pt[1], pt[2], 1.0]))[:3]

    def dist_pt_seg(p, a, b):
        ab = b - a
        ap = p - a
        ab2 = float(np.dot(ab, ab))
        if ab2 < 1e-12:
            return float(np.linalg.norm(ap))
        t = max(0.0, min(1.0, float(np.dot(ap, ab)) / ab2))
        return float(np.linalg.norm(p - (a + t * ab)))

    sb = gltf.get("extensions", {}).get("VRMC_springBone", {})
    cols = sb.get("colliders", [])
    cgroups = sb.get("colliderGroups", [])
    pens = 0
    report = []
    for sp in sb.get("springs", []):
        cids = []
        for cg in sp.get("colliderGroups", []):
            cids.extend(cgroups[cg].get("colliders", []))
        min_clr = 999.0
        for j in sp.get("joints", []):
            jp = xform(j["node"], [0, 0, 0])
            hr = j.get("hitRadius", 0.0)
            for cid in cids:
                c = cols[cid]
                sh = c.get("shape", {})
                if "sphere" in sh:
                    cc = xform(c["node"], sh["sphere"]["offset"])
                    r = sh["sphere"]["radius"]
                    dist = float(np.linalg.norm(jp - cc))
                elif "capsule" in sh:
                    a = xform(c["node"], sh["capsule"]["offset"])
                    b = xform(c["node"], sh["capsule"]["tail"])
                    r = sh["capsule"]["radius"]
                    dist = dist_pt_seg(jp, a, b)
                else:
                    continue
                clr = dist - (r + hr)
                if clr < min_clr:
                    min_clr = clr
                if clr < -0.0005:
                    pens += 1
        report.append((sp.get("name", "?"), min_clr))
    return pens, report


def patch_vrm(
    src_path: Path,
    dst_path: Path,
    apply_mtoon: bool = True,
    skirt_length_m: float | None = None,
) -> bytes:
    short_skirt = skirt_length_m is not None and positive_finite_length(skirt_length_m) < SHORT_SKIRT_MAX_M

    raw = src_path.read_bytes()
    magic, version, _total_len = struct.unpack("<4sII", raw[:12])
    assert magic == b"glTF" and version == 2, "Not a valid GLB/VRM2 file"

    json_len, json_type = struct.unpack("<II", raw[12:20])
    assert json_type == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))

    bin_start = 20 + json_len
    bin_len, bin_type = struct.unpack("<II", raw[bin_start : bin_start + 8])
    assert bin_type == 0x004E4942
    bin_buf = bytearray(raw[bin_start + 8 : bin_start + 8 + bin_len])

    nodes = gltf["nodes"]
    node_by_name = {nd.get("name", ""): i for i, nd in enumerate(nodes)}
    head_idx = node_by_name.get("head")
    upper_chest_idx = node_by_name.get("upperChest")

    # --- 1. Calibrate VRMC_springBone colliders & joint parameters ---
    sb = gltf.get("extensions", {}).get("VRMC_springBone")
    if sb:
        colliders = sb.get("colliders", [])
        cgroups = sb.get("colliderGroups", [])

        arm_skirt_cids = set()
        for cg in cgroups:
            if cg.get("name") == "ArmSkirtColliders":
                arm_skirt_cids.update(cg.get("colliders", []))

        for idx, c in enumerate(colliders):
            nm = nodes[c["node"]].get("name", "")
            sh = c.get("shape", {})
            if "sphere" in sh:
                r = sh["sphere"]["radius"]
                if nm in ("chest", "upperChest") and r > 0.14:
                    sh["sphere"]["radius"] = 0.132
                elif nm == "spine" and r > 0.13:
                    sh["sphere"]["radius"] = 0.124
                elif nm in ("hand.L", "hand.R") and r > 0.05:
                    sh["sphere"]["radius"] = 0.042
            elif "capsule" in sh:
                r = sh["capsule"]["radius"]
                if nm in ("lower_arm.L", "lower_arm.R") and r > 0.05:
                    sh["capsule"]["radius"] = 0.044
                elif nm in ("upper_arm.L", "upper_arm.R") and idx in arm_skirt_cids and r > 0.055:
                    sh["capsule"]["radius"] = 0.048

        full_arm_ids = [
            i for i, c in enumerate(colliders)
            if nodes[c["node"]].get("name", "")
            in ("upper_arm.L", "upper_arm.R", "lower_arm.L", "lower_arm.R", "hand.L", "hand.R")
        ]
        forearm_hand_ids = [
            i for i, c in enumerate(colliders)
            if nodes[c["node"]].get("name", "") in ("lower_arm.L", "lower_arm.R", "hand.L", "hand.R")
        ]

        for cg in cgroups:
            cname = cg.get("name", "")
            if cname == "HairBackColliders":
                existing = list(cg["colliders"])
                for cid in full_arm_ids:
                    if cid not in existing:
                        existing.append(cid)
                cg["colliders"] = existing
            elif cname == "HairSideColliders":
                base_side = [
                    cid for cid in cg["colliders"]
                    if nodes[colliders[cid]["node"]].get("name", "") in ("head", "neck", "upperChest", "chest")
                ]
                for cid in forearm_hand_ids:
                    if cid not in base_side:
                        base_side.append(cid)
                cg["colliders"] = base_side

        curves = {
            "Hair_Back_": (upper_chest_idx, [1.55, 1.08, 0.76, 0.55], [0.68, 0.64, 0.60, 0.58], [0.14, 0.18, 0.22, 0.25], [0.030, 0.032, 0.034, 0.036]),
            "Hair_Side_": (head_idx, [1.45, 0.95, 0.62], [0.64, 0.60, 0.56], [0.14, 0.18, 0.22], [0.020, 0.022, 0.024]),
            "BowTail_": (head_idx, [1.25, 0.78, 0.50], [0.60, 0.56, 0.52], [0.18, 0.22, 0.26], [0.024, 0.026, 0.028]),
        }
        skirt_curves = {
            ("Skirt_F", "Skirt_FL", "Skirt_FR"): ([0.95, 0.80], [0.70, 0.68], [0.18, 0.20], [0.042, 0.044]),
            ("Skirt_L", "Skirt_R"): ([0.82, 0.68, 0.55, 0.48], [0.70, 0.68, 0.66, 0.65], [0.16, 0.18, 0.20, 0.20], [0.042, 0.044, 0.046, 0.048]),
            ("Skirt_BL", "Skirt_B", "Skirt_BR"): ([0.92, 0.80, 0.66, 0.56], [0.72, 0.70, 0.68, 0.66], [0.18, 0.20, 0.22, 0.22], [0.036, 0.038, 0.040, 0.042]),
        }

        if skirt_length_m is not None:
            print(f"Skirt profile: {'short' if short_skirt else 'legacy'} ({skirt_length_m:g} m)")

        for sp in sb.get("springs", []):
            sname = sp.get("name", "")
            joints = sp.get("joints", [])
            matched = False
            for prefix, (center_idx, st, dr, gr, hr) in curves.items():
                if sname.startswith(prefix):
                    if center_idx is not None:
                        sp["center"] = center_idx
                    for idx, j in enumerate(joints):
                        k = min(idx, len(st) - 1)
                        j["stiffness"] = st[k]
                        j["dragForce"] = dr[k]
                        j["gravityPower"] = gr[k]
                        j["hitRadius"] = hr[k]
                    matched = True
                    break
            if not matched:
                for names, (st, dr, gr, hr) in skirt_curves.items():
                    if sname in names:
                        if short_skirt:
                            last = max(1, len(joints) - 1)
                            for idx, j in enumerate(joints):
                                t = idx / last
                                j["stiffness"] = 1.65 + (1.15 - 1.65) * t
                                j["dragForce"] = 0.65
                                j["gravityPower"] = 0.12 + (0.22 - 0.12) * t
                        else:
                            for idx, j in enumerate(joints):
                                k = min(idx, len(st) - 1)
                                j["stiffness"] = st[k]
                                j["dragForce"] = dr[k]
                                j["gravityPower"] = gr[k]
                                j["hitRadius"] = hr[k]
                        break

    # --- 2. Optional native VRM 1.0 MToon MatCap + Parametric Rim polish ---
    if apply_mtoon:
        hair_matcap_tex = append_png_texture(gltf, bin_buf, make_hair_matcap(256), "MToon_HairAngelRing_MatCap")
        gold_matcap_tex = append_png_texture(gltf, bin_buf, make_gold_matcap(256), "MToon_GoldMetal_MatCap")
        for mat in gltf.get("materials", []):
            mname = mat.get("name", "")
            mt = mat.get("extensions", {}).get("VRMC_materials_mtoon")
            if not mt or mname.startswith("VRM_EA_card_"):
                continue
            lname = mname.lower()
            if "hair" in lname and "bow" not in lname:
                mt["matcapTexture"] = {"index": hair_matcap_tex}
                mt["matcapFactor"] = [0.30, 0.32, 0.38]
                mt["parametricRimColorFactor"] = [0.34, 0.39, 0.52]
                mt["parametricRimFresnelPowerFactor"] = 4.2
                mt["parametricRimLiftFactor"] = 0.04
                mt["rimLightingMixFactor"] = 0.65
            elif "sunstone" in lname or "metal" in lname or "gem" in lname:
                mt["matcapTexture"] = {"index": gold_matcap_tex}
                mt["matcapFactor"] = [0.62, 0.56, 0.36]
                mt["parametricRimColorFactor"] = [0.45, 0.38, 0.20]
                mt["parametricRimFresnelPowerFactor"] = 3.5
                mt["parametricRimLiftFactor"] = 0.05
                mt["rimLightingMixFactor"] = 0.50
            elif "gold" in lname and "bow" in lname:
                mt["matcapTexture"] = {"index": gold_matcap_tex}
                mt["matcapFactor"] = [0.24, 0.21, 0.14]
                mt["parametricRimColorFactor"] = [0.38, 0.33, 0.20]
                mt["parametricRimFresnelPowerFactor"] = 4.5
                mt["parametricRimLiftFactor"] = 0.03
                mt["rimLightingMixFactor"] = 0.60
            elif "bow" in lname:
                mt["parametricRimColorFactor"] = [0.22, 0.32, 0.52]
                mt["parametricRimFresnelPowerFactor"] = 4.4
                mt["parametricRimLiftFactor"] = 0.03
                mt["rimLightingMixFactor"] = 0.60
            elif "body" in lname:
                mt["parametricRimColorFactor"] = [0.26, 0.30, 0.40]
                mt["parametricRimFresnelPowerFactor"] = 4.8
                mt["parametricRimLiftFactor"] = 0.02
                mt["rimLightingMixFactor"] = 0.70
            elif "face8k" in lname:
                mt["parametricRimColorFactor"] = [0.10, 0.08, 0.09]
                mt["parametricRimFresnelPowerFactor"] = 6.0
                mt["parametricRimLiftFactor"] = 0.0
                mt["rimLightingMixFactor"] = 0.75

    # Audit rest-pose clearances
    pens, report = audit_rest_clearances(gltf)
    for name, clr in report:
        print(f"  {name:14s} | min_clearance={clr * 100:+6.2f} cm")
    print(f"AUDIT: rest-pose penetrations = {pens}")

    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)
    gltf["buffers"][0]["byteLength"] = len(bin_buf)

    json_bytes = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    json_chunk = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    bin_chunk = struct.pack("<II", len(bin_buf), 0x004E4942) + bytes(bin_buf)
    out_bytes = header + json_chunk + bin_chunk
    dst_path.write_bytes(out_bytes)
    print(f"Patched VRM written: {dst_path} ({total_len / (1024 * 1024):.2f} MB)")
    return out_bytes


def sync_charakuru(char_dir: Path, vrm_path: Path, raw: bytes) -> None:
    pjson = char_dir / "project.json"
    new_sha = hashlib.sha256(raw).hexdigest()
    new_rel = f"documents/vrm/{new_sha}.vrm"
    dst = char_dir / "documents" / "vrm" / f"{new_sha}.vrm"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(vrm_path, dst)

    d = json.loads(pjson.read_text(encoding="utf-8"))
    old_sha = d["reviewVRM"]["sha256"]
    old_rel = d["reviewVRM"]["path"]

    def replace_sha(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, str):
                    if v == old_sha:
                        obj[k] = new_sha
                    elif v == old_rel:
                        obj[k] = new_rel
                elif k != "documents":
                    replace_sha(v)
        elif isinstance(obj, list):
            for item in obj:
                replace_sha(item)

    replace_sha(d)
    if not any(doc.get("sha256") == new_sha for doc in d.get("documents", [])):
        d.setdefault("documents", []).append({
            "path": new_rel,
            "sha256": new_sha,
            "filename": vrm_path.name,
        })
    d["revision"] = int(d.get("revision", 1)) + 1
    d["savedAt"] = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    pjson.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Synced to Charakuru 2.0: {char_dir} (rev={d['revision']}, sha={new_sha[:12]})")


def main() -> None:
    ap = argparse.ArgumentParser(description="Calibrate VRM 1.0 physics clearances and MToon MatCap/Rim.")
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--no-mtoon", action="store_true", help="Skip MToon MatCap/Rim polish.")
    ap.add_argument("--sync-char-dir", type=Path, default=None, help="Sync output VRM into a Charakuru character directory.")
    ap.add_argument(
        "--skirt-length-m",
        type=float,
        help=f"Measured vertical skirt length in meters; values below {SHORT_SKIRT_MAX_M:g} use the short-skirt profile.",
    )
    args = ap.parse_args()
    if args.skirt_length_m is not None:
        try:
            positive_finite_length(args.skirt_length_m)
        except ValueError as exc:
            ap.error(str(exc))
    out_bytes = patch_vrm(
        args.src,
        args.dst,
        apply_mtoon=not args.no_mtoon,
        skirt_length_m=args.skirt_length_m,
    )
    if args.sync_char_dir:
        sync_charakuru(args.sync_char_dir, args.dst, out_bytes)


if __name__ == "__main__":
    main()
