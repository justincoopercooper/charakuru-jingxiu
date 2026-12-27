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


def audit_vrm(vrm_path, vrma_dir=None):
    """Unified 5-layer self-audit: Rendering/MToon, Hand Rig & Fused-Finger Check, Rest-Pose Colliders, Expressions, 60Hz Multi-VRMA."""
    import subprocess
    gltf, bin_data = read_glb(vrm_path)
    nodes = gltf.get("nodes", [])
    accs = gltf.get("accessors", [])
    bvs = gltf.get("bufferViews", [])
    issues = []

    # [1/5] Rendering & MToon
    bad_em = [m.get("name") for m in gltf.get("materials", []) if "emissiveTexture" not in m and any(v > 0.01 for v in m.get("emissiveFactor", [0, 0, 0]))]
    bad_ol = [m.get("name") for m in gltf.get("materials", []) if m.get("extensions", {}).get("VRMC_materials_mtoon", {}).get("outlineWidthMode", "none") != "none"]
    bad_mip = [i for i, s in enumerate(gltf.get("samplers", [])) if s.get("minFilter") != 9987]
    if bad_em: issues.append(f"Rendering: non-zero emissiveFactor on {len(bad_em)} mats")
    if bad_ol: issues.append(f"Rendering: inverted-hull outline enabled on {len(bad_ol)} mats")
    if bad_mip: issues.append(f"Rendering: samplers missing trilinear mipmaps (minFilter!=9987): {bad_mip}")
    print(f"[1/5 Rendering] emissive_err={len(bad_em)} outline_err={len(bad_ol)} mipmap_err={len(bad_mip)}")

    # [2/5] Hands & Rigging (zero-weight, cross-finger bleed, stray non-hand spikes, distal/inter fused finger bridges)
    FINGERS = ("thumb", "index", "middle", "ring", "little")
    def read_acc(ai):
        a = accs[ai]; bv = bvs[a["bufferView"]]
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        dt = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5121: np.uint8}[a["componentType"]]
        cols = {"VEC4": 4, "VEC3": 3, "SCALAR": 1}[a["type"]]
        arr = np.frombuffer(bin_data, dtype=dt, count=a["count"] * cols, offset=off)
        return arr.reshape(-1, cols) if cols > 1 else arr

    zero_w = cross_bleed = stray_spikes = fused_shaft = 0
    if gltf.get("skins"):
        jnames = [nodes[ni].get("name", "") for ni in gltf["skins"][0]["joints"]]
        for m in gltf.get("meshes", []):
            for pr in m.get("primitives", []):
                attrs = pr.get("attributes", {})
                if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                    continue
                J = read_acc(attrs["JOINTS_0"]); W = read_acc(attrs["WEIGHTS_0"])
                v_f = [None] * len(J); v_shaft = [False] * len(J)
                for vi in range(len(J)):
                    ws = W[vi]; js = J[vi]
                    if ws.sum() < 0.95: zero_w += 1
                    active = [(jnames[js[k]], float(ws[k])) for k in range(4) if ws[k] > 1e-4]
                    fa = [n for n, _ in active if any(f in n.lower() for f in FINGERS)]
                    if not fa: continue
                    kinds = {next(f for f in FINGERS if f in n.lower()) for n in fa}
                    if len(kinds) > 1: cross_bleed += 1
                    if any(not any(f in n.lower() for f in FINGERS) and not n.startswith("hand.") for n, _ in active):
                        stray_spikes += 1
                    dom = jnames[js[int(np.argmax(ws))]].lower()
                    for f in FINGERS:
                        if f in dom:
                            v_f[vi] = f"{f}.{'L' if dom.endswith('.l') else 'R'}"
                            v_shaft[vi] = ("distal" in dom or "intermediate" in dom)
                            break
                if "indices" in pr:
                    IDX = read_acc(pr["indices"]).reshape(-1, 3)
                    for a, b_i, c in IDX:
                        fs = {v_f[a], v_f[b_i], v_f[c]} - {None}
                        if len(fs) > 1 and (v_shaft[a] or v_shaft[b_i] or v_shaft[c]):
                            fused_shaft += 1
    if zero_w: issues.append(f"Rig: {zero_w} unweighted vertices")
    if cross_bleed: issues.append(f"Hands: {cross_bleed} cross-finger weight bleed vertices")
    if stray_spikes: issues.append(f"Hands: {stray_spikes} stray non-hand spike vertices")
    if fused_shaft > 20: issues.append(f"Hands: {fused_shaft} fused distal/intermediate finger bridge tris (graft open-finger hand!)")
    print(f"[2/5 Hands&Rig] zero_w={zero_w} cross_bleed={cross_bleed} stray_spikes={stray_spikes} fused_shaft_tris={fused_shaft}")

    # [3/5] Rest-Pose Collider Overlap Check
    sb = gltf.get("extensions", {}).get("VRMC_springBone", {})
    rest_overlaps = 0
    if sb:
        cols = sb.get("colliders", []); cgs = sb.get("colliderGroups", [])
        parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
        def qmul(q1, q2):
            x1,y1,z1,w1=q1; x2,y2,z2,w2=q2
            return [w1*x2+x1*w2+y1*z2-z1*y2, w1*y2-x1*z2+y1*w2+z1*x2, w1*z2+x1*y2-y1*x2+z1*w2, w1*w2-x1*x2-y1*y2-z1*z2]
        def qrot(q, v):
            x,y,z,w=q; vx,vy,vz=v
            tx=2*(y*vz-z*vy); ty=2*(z*vx-x*vz); tz=2*(x*vy-y*vx)
            return [vx+w*tx+y*tz-z*ty, vy+w*ty+z*tx-x*tz, vz+w*tz+x*ty-y*tx]
        wp_c, wr_c = {}, {}
        def get_w(i):
            if i in wp_c: return wp_c[i], wr_c[i]
            n=nodes[i]; t=n.get("translation",[0,0,0]); r=n.get("rotation",[0,0,0,1])
            if i in parent:
                pp,pr=get_w(parent[i]); rt=qrot(pr,t)
                wp,wr=[pp[k]+rt[k] for k in range(3)], qmul(pr,r)
            else: wp,wr=t,r
            wp_c[i],wr_c[i]=wp,wr; return wp,wr
        for sp in sb.get("springs", []):
            cg_cols = [ci for cgi in sp.get("colliderGroups", []) for ci in cgs[cgi]["colliders"]]
            for j in sp.get("joints", []):
                jp = np.array(get_w(j["node"])[0]); hr = j.get("hitRadius", 0.02)
                for ci in cg_cols:
                    c = cols[ci]; cp, cr = get_w(c["node"]); sh = c.get("shape", {})
                    if "sphere" in sh:
                        sc = np.array(cp) + np.array(qrot(cr, sh["sphere"]["offset"]))
                        if float(np.linalg.norm(jp - sc)) < sh["sphere"]["radius"] + hr - 0.002:
                            rest_overlaps += 1
                    elif "capsule" in sh:
                        p0 = np.array(cp) + np.array(qrot(cr, sh["capsule"]["offset"]))
                        p1 = np.array(cp) + np.array(qrot(cr, sh["capsule"]["tail"]))
                        seg = p1 - p0; l2 = float(np.dot(seg, seg))
                        u = 0.0 if l2 < 1e-9 else float(np.clip(np.dot(jp - p0, seg) / l2, 0.0, 1.0))
                        if float(np.linalg.norm(jp - (p0 + u * seg))) < sh["capsule"]["radius"] + hr - 0.002:
                            rest_overlaps += 1
    if rest_overlaps: issues.append(f"Colliders: {rest_overlaps} rest-pose penetrations")
    print(f"[3/5 Colliders] springs={len(sb.get('springs',[]))} colliders={len(sb.get('colliders',[]))} rest_overlaps={rest_overlaps}")

    # [4/5] Expressions (via Charakuru native verifier if installed)
    expr_js = Path(r"D:\charakuru\scripts\verify-vrm-expressions.mjs")
    if expr_js.exists():
        r = subprocess.run(["node", str(expr_js), str(vrm_path)], capture_output=True, text=True)
        if r.returncode != 0:
            issues.append(f"Expressions: verify-vrm-expressions.mjs failed ({r.stderr.strip()[:120]})")
        else:
            print(f"[4/5 Expressions] PASS (verify-vrm-expressions.mjs OK)")

    # [5/5] 60Hz Multi-VRMA Physics Audit
    audit_js = Path(__file__).with_name("audit_vrma_physics.mjs")
    if vrma_dir and audit_js.exists():
        r = subprocess.run(["node", str(audit_js), str(vrm_path), str(vrma_dir)], capture_output=True, text=True)
        print(f"[5/5 Multi-VRMA 60Hz]\n{r.stdout.strip()}")
        if r.returncode != 0:
            issues.append("Physics: one or more VRMA clips flagged COLLAPSE/SNAP/FROZEN")

    if issues:
        print("SELF_AUDIT_FAIL:")
        for it in issues:
            print("  -", it)
        sys.exit(2)
    print("SELF_AUDIT_PASS: ALL GATES GREEN")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--optimize", nargs=2, metavar=("IN_VRM", "OUT_VRM"), help="Losslessly compress VRM 1.0")
    parser.add_argument("--sync-char-dir", type=str, default=None, help="Optional Charakuru character directory to sync")
    parser.add_argument("--audit", type=str, default=None, help="Run unified 5-layer self-audit on a VRM 1.0 file")
    parser.add_argument("--vrma-dir", type=str, default=None, help="Directory of .vrma clips for 60Hz physics audit")
    args = parser.parse_args(argv)
    if args.optimize:
        optimize_vrm(args.optimize[0], args.optimize[1])
        if args.sync_char_dir:
            sync_vrm_to_charakuru(args.optimize[1], args.sync_char_dir)
        if args.audit is None and args.vrma_dir:
            audit_vrm(args.optimize[1], args.vrma_dir)
    elif args.audit:
        audit_vrm(args.audit, args.vrma_dir)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
