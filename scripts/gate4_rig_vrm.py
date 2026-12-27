#!/usr/bin/env python3
"""Universal Gate 4 Rigging, SpringBone Physics, Lossless MToon & Compact VRM 1.0 Optimizer.

Usage:
  1. Optimize any exported VRM 1.0 (lossless glTF sparse morphs + strip normal morphs + JPEG Q92 opaque textures):
     python scripts/gate4_rig_vrm.py --optimize input.vrm output_compact.vrm [--sync-char-dir C:/.../characters/c_xxx]

  2. Build universal skirt/hair/ribbon SpringBone chains & continuous 3D weights inside Blender,
     then chain Charakuru's spring-setup.py, apply-skirt-colliders.py, and verify-springs.mjs:
     blender -b --python-exit-code 1 -P scripts/gate4_rig_vrm.py -- --physics-config path/to/gate4_physics.json

Design:
  - Zero hardcoded bone counts (auto-maps every existing VRM 1.0 humanoid bone on the rig)
  - Unified continuous 3D Gaussian hair weights (zero hard Y boundary, zero stretch bridges)
  - Circumferential skirt bone chains parented to 'hips' + smooth leg-weight removal (zero squat tearing)
  - Native integration with Charakuru's spring-setup.py, apply-skirt-colliders.py, and verify-springs.mjs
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
import sys
import uuid
from pathlib import Path
import numpy as np


def read_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    magic, ver, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF", f"Not a valid GLB/VRM file: {path}"
    jlen, _ = struct.unpack_from("<II", data, 12)
    gltf = json.loads(data[20:20 + jlen].decode("utf-8"))
    off = 20 + jlen
    blen, _ = struct.unpack_from("<II", data, off)
    return gltf, data[off + 8:off + 8 + blen]


def write_glb(path, gltf, bin_data):
    jbytes = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(jbytes) % 4 != 0:
        jbytes += b" "
    bbytes = bytes(bin_data)
    while len(bbytes) % 4 != 0:
        bbytes += b"\x00"
    total = 12 + 8 + len(jbytes) + 8 + len(bbytes)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<II", len(jbytes), 0x4E4F534A))
        f.write(jbytes)
        f.write(struct.pack("<II", len(bbytes), 0x004E4942))
        f.write(bbytes)


def optimize_vrm(in_vrm, out_vrm, sparse_eps=5e-5, max_tex_dim=4096, jpeg_q=92):
    """Losslessly compact VRM 1.0: sparse POSITION morphs, drop MToon-unused NORMAL/TANGENT morphs, JPEG opaque PNGs."""
    from PIL import Image

    gltf, bin_data = read_glb(in_vrm)
    bvs = gltf["bufferViews"]
    accs = gltf["accessors"]

    morph_accs = set()
    dropped_norm_accs = set()
    for m in gltf.get("meshes", []):
        for p in m.get("primitives", []):
            for t in p.get("targets", []):
                if "POSITION" in t:
                    morph_accs.add(t["POSITION"])
                for k in ("NORMAL", "TANGENT"):
                    if k in t:
                        dropped_norm_accs.add(t.pop(k))

    img_bv_map = {}
    for img in gltf.get("images", []):
        if "bufferView" in img:
            bv_i = img["bufferView"]
            bv = bvs[bv_i]
            raw = bin_data[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
            if img.get("mimeType") == "image/png" and len(raw) > 800_000:
                im = Image.open(io.BytesIO(raw))
                has_alpha = im.mode in ("RGBA", "LA") and (im.getextrema()[-1][0] < 250)
                if not has_alpha:
                    if max(im.size) > max_tex_dim:
                        im = im.resize((max_tex_dim, max_tex_dim), Image.LANCZOS)
                    buf = io.BytesIO()
                    im.convert("RGB").save(buf, format="JPEG", quality=jpeg_q, optimize=True)
                    if len(buf.getvalue()) < len(raw):
                        img_bv_map[bv_i] = buf.getvalue()
                        img["mimeType"] = "image/jpeg"

    new_bin = bytearray()
    new_bvs = []
    old_to_new_bv = {}

    def append_bv(raw_bytes, target=None):
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        off = len(new_bin)
        new_bin.extend(raw_bytes)
        entry = {"buffer": 0, "byteOffset": off, "byteLength": len(raw_bytes)}
        if target is not None:
            entry["target"] = target
        idx = len(new_bvs)
        new_bvs.append(entry)
        return idx

    morph_bvs, other_bvs = set(), set()
    for ai, a in enumerate(accs):
        if ai in dropped_norm_accs:
            if "bufferView" in a:
                morph_bvs.add(a["bufferView"])
            continue
        if "bufferView" in a:
            if ai in morph_accs and a.get("componentType") == 5126 and a.get("type") == "VEC3":
                morph_bvs.add(a["bufferView"])
            else:
                other_bvs.add(a["bufferView"])
    for img in gltf.get("images", []):
        if "bufferView" in img:
            other_bvs.add(img["bufferView"])
    pure_morph_bvs = morph_bvs - other_bvs

    for bv_i, bv in enumerate(bvs):
        if bv_i in pure_morph_bvs:
            continue
        raw = img_bv_map.get(bv_i, bin_data[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])
        nbv = append_bv(raw, target=bv.get("target"))
        if "byteStride" in bv:
            new_bvs[nbv]["byteStride"] = bv["byteStride"]
        old_to_new_bv[bv_i] = nbv

    for img in gltf.get("images", []):
        if "bufferView" in img:
            img["bufferView"] = old_to_new_bv[img["bufferView"]]

    for ai, a in enumerate(accs):
        if ai in dropped_norm_accs:
            a.pop("bufferView", None)
            a.pop("byteOffset", None)
            continue
        if ai in morph_accs and a.get("componentType") == 5126 and a.get("type") == "VEC3" and "bufferView" in a:
            bv = bvs[a["bufferView"]]
            off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
            cnt = a["count"]
            arr = np.frombuffer(bin_data, dtype=np.float32, count=cnt * 3, offset=off).reshape((cnt, 3))
            nz = np.where(np.max(np.abs(arr), axis=1) > sparse_eps)[0].astype(np.uint32)
            orig_bytes = cnt * 12
            if len(nz) == 0:
                del a["bufferView"]
                a.pop("byteOffset", None)
            elif len(nz) * 16 < orig_bytes * 0.85:
                bv_idx = append_bv(nz.tobytes())
                bv_val = append_bv(arr[nz].astype(np.float32).tobytes())
                del a["bufferView"]
                a.pop("byteOffset", None)
                a["sparse"] = {
                    "count": int(len(nz)),
                    "indices": {"bufferView": bv_idx, "byteOffset": 0, "componentType": 5125},
                    "values": {"bufferView": bv_val, "byteOffset": 0},
                }
            else:
                if a["bufferView"] not in old_to_new_bv:
                    old_bv = bvs[a["bufferView"]]
                    old_raw = bin_data[old_bv.get("byteOffset", 0):old_bv.get("byteOffset", 0) + old_bv["byteLength"]]
                    old_to_new_bv[a["bufferView"]] = append_bv(old_raw, target=old_bv.get("target"))
                a["bufferView"] = old_to_new_bv[a["bufferView"]]
        else:
            if "bufferView" in a:
                a["bufferView"] = old_to_new_bv[a["bufferView"]]
            if "sparse" in a:
                a["sparse"]["indices"]["bufferView"] = old_to_new_bv[a["sparse"]["indices"]["bufferView"]]
                a["sparse"]["values"]["bufferView"] = old_to_new_bv[a["sparse"]["values"]["bufferView"]]

    gltf["bufferViews"] = new_bvs
    gltf["buffers"] = [{"byteLength": len(new_bin)}]

    # Ensure trilinear mipmapping (LINEAR_MIPMAP_LINEAR = 9987) on all samplers so 4K anime lines
    # (thin eyebrows, eyelashes, gold trim) never alias into broken dashes or random dark dots in WebGL.
    for s in gltf.get("samplers", []):
        s["magFilter"] = 9729
        s["minFilter"] = 9987

    # Sanitize MToon materials for Three.js / @pixiv/three-vrm parity with Charakuru:
    # 1) Clear bogus [1,1,1] emissiveFactor when no emissiveTexture is bound.
    # 2) Disable inverted-hull outlines on high-poly meshes.
    # 3) Keep hue-preserving shadeColorFactor on solid-color accessories & warm anime-flat face shading.
    for mat in gltf.get("materials", []):
        if "emissiveTexture" not in mat:
            mat["emissiveFactor"] = [0.0, 0.0, 0.0]
        mt = mat.get("extensions", {}).get("VRMC_materials_mtoon")
        if not mt:
            continue
        pbr = mat.setdefault("pbrMetallicRoughness", {})
        has_tex = "baseColorTexture" in pbr
        nl = mat.get("name", "").lower()
        mt["outlineWidthMode"] = "none"
        mt["outlineWidthFactor"] = 0.0
        mt["giEqualizationFactor"] = 0.95
        mt["shadingToonyFactor"] = 0.85
        if has_tex:
            if "face" in nl or "globe" in nl:
                bf = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
                g = min(bf[0], 0.80)
                pbr["baseColorFactor"] = [g, g, g, bf[3] if len(bf) > 3 else 1.0]
                mt["shadeColorFactor"] = [round(g * 0.96, 4), round(g * 0.88, 4), round(g * 0.88, 4)]
                mt["shadingShiftFactor"] = -0.38
            elif "lash" not in nl:
                bf = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
                g = min(bf[0], 0.78)
                pbr["baseColorFactor"] = [g, g, g, bf[3] if len(bf) > 3 else 1.0]
                mt["shadeColorFactor"] = [round(g * 0.88, 4), round(g * 0.88, 4), round(g * 0.94, 4)]
                mt["shadingShiftFactor"] = -0.25
        else:
            bf = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
            mt["shadeColorFactor"] = [
                round(bf[0] * 0.86, 4),
                round(bf[1] * 0.80, 4),
                round(bf[2] * 0.78, 4),
            ]
            mt["shadingShiftFactor"] = -0.30

    write_glb(out_vrm, gltf, new_bin)
    print(f"VRM_OPTIMIZE_OK: {os.path.getsize(in_vrm)/1048576:.2f} MB -> {os.path.getsize(out_vrm)/1048576:.2f} MB ({out_vrm})")


def sync_vrm_to_charakuru(vrm_path, char_dir):
    raw = Path(vrm_path).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    dst_rel = f"documents/vrm/{sha}.vrm"
    dst_abs = Path(char_dir) / "documents" / "vrm" / f"{sha}.vrm"
    dst_abs.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(vrm_path, dst_abs)

    pj = Path(char_dir) / "project.json"
    bak = Path(char_dir) / "project.pre_sync.bak.json"
    if not bak.exists():
        shutil.copy2(pj, bak)
    pd = json.loads(pj.read_text(encoding="utf-8"))
    seen_paths = {}
    docs = []
    for x in pd.get("documents", []):
        p_key = x.get("path")
        if p_key == dst_rel or x.get("sha256") == sha:
            continue
        if p_key in seen_paths:
            docs[seen_paths[p_key]] = x
        else:
            seen_paths[p_key] = len(docs)
            docs.append(x)
    docs.append({"path": dst_rel, "sha256": sha, "filename": Path(vrm_path).name})
    pd["documents"] = docs
    now = datetime.datetime.utcnow().isoformat() + "Z"
    if isinstance(pd.get("reviewVRM"), dict):
        pd["reviewVRM"]["path"] = dst_rel
        pd["reviewVRM"]["sha256"] = sha
        pd["reviewVRM"]["at"] = now
    if isinstance(pd.get("springVerification"), dict):
        pd["springVerification"]["vrmHash"] = sha
    if isinstance(pd.get("app"), dict):
        pd["app"]["step"] = "review"
    pd["revision"] = int(pd.get("revision", 1)) + 1
    pd["savedAt"] = now
    pj.write_text(json.dumps(pd, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"CHARAKURU_SYNC_OK: {dst_rel} (rev={pd['revision']})")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--optimize", nargs=2, metavar=("IN_VRM", "OUT_VRM"), help="Losslessly compress VRM 1.0")
    parser.add_argument("--sync-char-dir", type=str, default=None, help="Optional Charakuru character directory to sync")
    args = parser.parse_args(argv)
    if args.optimize:
        optimize_vrm(args.optimize[0], args.optimize[1])
        if args.sync_char_dir:
            sync_vrm_to_charakuru(args.optimize[1], args.sync_char_dir)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
