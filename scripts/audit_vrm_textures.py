r"""Universal VRM Texture & Neck Weight Hygiene Audit (Gates 7 & 8 helper).

Called automatically by audit_vrm_full_gates.mjs (or standalone):
  - Gate 7 (Texture & Skin Continuity):
      * Samples UV triangles of every primitive sharing the Hair/Body atlas to detect
        unbaked pure-black texels (RGB_max < 20 on > 2.5% of sampled UVs — catches
        Face_Morph chin black strips & forehead holes!).
      * Samples Face8K skin RGB vs BodySkin neck/hand RGB and checks ΔRGB color drift.
  - Gate 8 (Single-Surface Neck & Weight Purity):
      * Checks BodySkin neck vertices for shoulder/upper_arm weight contamination (> 0.08).
      * Checks Hair/Head lower-neck region for duplicate overlapping neck-stump geometry.

Exit code 0 = PASS (warnings allowed), 1 = FAIL.
"""
import io
import json
import struct
import sys
from functools import lru_cache
import numpy as np
from PIL import Image


def read_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    jlen = struct.unpack_from("<I", data, 12)[0]
    g = json.loads(data[20:20 + jlen].decode("utf-8"))
    bstart = 20 + jlen
    blen = struct.unpack_from("<I", data, bstart)[0]
    b = data[bstart + 8:bstart + 8 + blen]
    return g, b


def read_accessor_np(g, b, idx):
    acc = g["accessors"][idx]
    bv = g["bufferViews"][acc["bufferView"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    cnt = acc["count"]
    comp_map = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
    dim_map = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
    dtype = comp_map[acc["componentType"]]
    dim = dim_map[acc["type"]]
    stride = bv.get("byteStride")
    item_bytes = np.dtype(dtype).itemsize * dim
    if stride and stride != item_bytes:
        raw = np.frombuffer(b, dtype=np.uint8, count=stride * cnt, offset=off).reshape(cnt, stride)[:, :item_bytes]
        return np.frombuffer(raw.tobytes(), dtype=dtype).reshape(cnt, dim) if dim > 1 else np.frombuffer(raw.tobytes(), dtype=dtype)
    arr = np.frombuffer(b, dtype=dtype, count=cnt * dim, offset=off)
    return arr.reshape(cnt, dim) if dim > 1 else arr


def decode_material_image(g, b, mat):
    tex = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
    if not tex:
        return None
    t_idx = tex.get("index")
    if t_idx is None or t_idx >= len(g.get("textures", [])):
        return None
    img_idx = g["textures"][t_idx].get("source")
    if img_idx is None or img_idx >= len(g.get("images", [])):
        return None
    bv_idx = g["images"][img_idx].get("bufferView")
    if bv_idx is None:
        return None
    bv = g["bufferViews"][bv_idx]
    raw = b[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
    try:
        return np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
    except Exception:
        return None


def node_world_matrices(nodes):
    parents = {child: i for i, node in enumerate(nodes) for child in node.get('children', [])}

    @lru_cache(None)
    def world(i):
        node = nodes[i]
        if 'matrix' in node:
            local = np.asarray(node['matrix'], dtype=float).reshape(4, 4).T
        else:
            x, y, z, w = node.get('rotation', (0, 0, 0, 1))
            local = np.eye(4)
            local[:3, :3] = np.array([
                [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)],
            ]) * node.get('scale', (1, 1, 1))
            local[:3, 3] = node.get('translation', (0, 0, 0))
        return world(parents[i]) @ local if i in parents else local

    return world


def exposed_neck_faces(pos, tris, neck, head):
    # Require whole triangles within the exposed neck shaft, above the collar base.
    axis = head - neck
    length = np.linalg.norm(axis)
    if not np.isfinite(length) or length < 1e-6:
        return tris[:0]
    offset = pos - neck
    level = offset @ (axis / length**2)
    radial = np.linalg.norm(offset - level[:, None] * axis, axis=1)
    inside = (level > .27) & (level < .78) & (radial < .52 * length)
    valid = tris[inside[tris].all(axis=1)]
    a, b, c = pos[valid].transpose(1, 0, 2)
    return valid[np.linalg.norm(np.cross(b-a, c-a), axis=1) > 1e-12]


def sample_base_rgb(img, uv, wrap_s=10497, wrap_t=10497):
    def coord(x, size, wrap):
        if wrap == 10497:
            x = x % 1.0
        elif wrap == 33648:
            x = 1.0 - np.abs((x % 2.0) - 1.0)
        return np.clip(np.floor(x * size), 0, size-1).astype(int)

    # glTF UVs are top-left. Never choose V orientation using a color statistic.
    return img[coord(uv[:, 1], img.shape[0], wrap_t), coord(uv[:, 0], img.shape[1], wrap_s)]


def skin_mismatch(face_rgb, neck_rgb):
    diff = float(np.abs(np.asarray(face_rgb, dtype=float) - neck_rgb).max())
    return diff, diff > 14.0


def main():
    if len(sys.argv) < 2:
        print("Usage: python audit_vrm_textures.py <model.vrm>")
        sys.exit(1)

    g, b = read_glb(sys.argv[1])
    mats = g.get("materials", [])
    nodes = g.get("nodes", [])
    skins = g.get("skins", [])
    issues, warnings = [], []

    # Cache decoded images
    img_cache = {}
    def get_img(mi):
        if mi not in img_cache:
            img_cache[mi] = decode_material_image(g, b, mats[mi]) if 0 <= mi < len(mats) else None
        return img_cache[mi]

    # Use the actual humanoid axis for G7; leave legacy G8 coverage independent.
    hum = g.get("extensions", {}).get("VRMC_vrm", {}).get("humanoid", {}).get("humanBones", {})
    neck_nid = hum.get("neck", {}).get("node")
    head_nid = hum.get("head", {}).get("node")
    parent_map = {}
    for pi, nd in enumerate(nodes):
        for ch in nd.get("children", []):
            parent_map[ch] = pi

    world = node_world_matrices(nodes)
    landmarks = (world(neck_nid)[:3, 3], world(head_nid)[:3, 3]) if neck_nid is not None and head_nid is not None else None

    def legacy_world_y(nid):
        y = 0.0
        cur = nid
        while cur is not None:
            y += nodes[cur].get("translation", [0, 0, 0])[1]
            cur = parent_map.get(cur)
        return y

    neck_y = legacy_world_y(neck_nid) if neck_nid is not None else 1.40
    head_y = legacy_world_y(head_nid) if head_nid is not None else 1.48

    # Gate 7: Unbaked black texel check + Face vs BodySkin color match
    black_hits = []
    face_skin_samples = []
    neck_skin_samples = []
    neck_shoulder_contam = 0
    neck_total_verts = 0

    # Gate 8: Pure-head hair stump overlapping Body neck cylinder
    body_neck_y_max = -99.0
    hair_stump_verts = 0

    for node_id, nd in enumerate(nodes):
        if "mesh" not in nd:
            continue
        mesh = g["meshes"][nd["mesh"]]
        skin_idx = nd.get("skin")
        joint_names = []
        if skin_idx is not None and skin_idx < len(skins):
            joint_names = [nodes[jn].get("name", "").lower() for jn in skins[skin_idx].get("joints", [])]

        for prim in mesh.get("primitives", []):
            mi = prim.get("material")
            if mi is None or mi >= len(mats):
                continue
            mname = mats[mi].get("name", "")
            low = mname.lower()
            if "ea_card" in low or "oral" in low or "eye" in low or "lash" in low or "lip" in low or "tongue" in low or "teeth" in low:
                continue
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs or "TEXCOORD_0" not in attrs:
                continue
            pos = read_accessor_np(g, b, attrs["POSITION"])
            uv = read_accessor_np(g, b, attrs["TEXCOORD_0"])
            img = get_img(mi)

            # Sample up to 6000 vertices evenly
            step = max(1, len(pos) // 6000)
            ps = pos[::step]
            us = uv[::step]

            # (7a) Unbaked pure-black texels on primary hair/body/face primitives
            if img is not None and ("hair" in low or "face" in low or ("body" in low and "skin" not in low)):
                H, W, _ = img.shape
                px = np.clip((us[:, 0] % 1.0) * W, 0, W - 1).astype(int)
                py = np.clip((us[:, 1] % 1.0) * H, 0, H - 1).astype(int)
                rgb = img[py, px]
                # Count near-pure-black texels (max channel < 18)
                n_blk = int((rgb.max(axis=1) < 18).sum())
                pct = 100.0 * n_blk / max(1, len(rgb))
                if pct > 1.5 and len(pos) >= 300:
                    black_hits.append(f"{mname}({nd.get('name','')})={pct:.1f}%")

            # (7b) Face8K skin sample (mid-face band)
            if img is not None and "face" in low:
                H, W, _ = img.shape
                px = np.clip((us[:, 0] % 1.0) * W, 0, W - 1).astype(int)
                py = np.clip((us[:, 1] % 1.0) * H, 0, H - 1).astype(int)
                rgb = img[py, px]
                # Select bright skin pixels (exclude brows/lashes/mouth)
                m = (rgb[:, 0] > 195) & (rgb[:, 1] > 160) & (rgb[:, 2] > 140) & ((rgb[:, 0].astype(int) - rgb[:, 2].astype(int)) < 68)
                if m.sum() > 20:
                    face_skin_samples.append(rgb[m])

            # (7c + 8a) BodySkin neck sample & shoulder/arm weight check
            if "skin" in low and "body" in low:
                if img is not None and landmarks is not None and prim.get('mode', 4) == 4:
                    tex = mats[mi]['pbrMetallicRoughness']['baseColorTexture']
                    transform = tex.get('extensions', {}).get('KHR_texture_transform', {})
                    uv_key = f"TEXCOORD_{transform.get('texCoord', tex.get('texCoord', 0))}"
                    if uv_key in attrs:
                        indices = read_accessor_np(g, b, prim['indices']) if 'indices' in prim else np.arange(len(pos))
                        surface = pos
                        if skin_idx is None:
                            m = world(node_id)
                            surface = pos @ m[:3, :3].T + m[:3, 3]
                        # Blender VRM exports skinned POSITION in the bind coordinate system.
                        selected = exposed_neck_faces(surface, indices.reshape(-1, 3), *landmarks)
                        if len(selected) >= 6:
                            coords = read_accessor_np(g, b, attrs[uv_key])[selected].mean(axis=1)
                            angle = transform.get('rotation', 0)
                            ca, sa = np.cos(angle), np.sin(angle)
                            coords = (coords * transform.get('scale', (1, 1))) @ np.array([[ca, sa], [-sa, ca]])
                            coords += transform.get('offset', (0, 0))
                            sampler_id = g['textures'][tex['index']].get('sampler')
                            sampler = g['samplers'][sampler_id] if sampler_id is not None else {}
                            neck_skin_samples.append(sample_base_rgb(img, coords, sampler.get('wrapS', 10497), sampler.get('wrapT', 10497)))
                nmask_all = (pos[:, 1] > neck_y - 0.035) & (pos[:, 1] < head_y) & (np.abs(pos[:, 0]) < 0.068)
                if nmask_all.any():
                    body_neck_y_max = max(body_neck_y_max, float(pos[nmask_all, 1].max()))
                if nmask_all.any() and "JOINTS_0" in attrs and "WEIGHTS_0" in attrs and joint_names:
                    j0 = read_accessor_np(g, b, attrs["JOINTS_0"])[nmask_all]
                    w0 = read_accessor_np(g, b, attrs["WEIGHTS_0"])[nmask_all]
                    ny_pts = pos[nmask_all, 1]
                    # Check upper neck (> neck_y - 0.015) for shoulder/arm pull
                    for ji_row, wt_row, yv in zip(j0, w0, ny_pts):
                        if yv < neck_y - 0.012:
                            continue
                        neck_total_verts += 1
                        bad_w = 0.0
                        for jj, ww in zip(ji_row, wt_row):
                            if ww > 0.01 and jj < len(joint_names):
                                jn = joint_names[jj]
                                if "shoulder" in jn or "upperarm" in jn or "upper_arm" in jn:
                                    bad_w += float(ww)
                        if bad_w > 0.08:
                            neck_shoulder_contam += 1

            # (8b) HeadHair pure-head vertices hanging down into Body neck cylinder
            if "hair" in low and "face" not in nd.get("name", "").lower() and "JOINTS_0" in attrs and "WEIGHTS_0" in attrs and joint_names:
                # Only count non-hair-bone vertices inside tight neck cylinder below neck_y + 0.010
                cmask = (pos[:, 1] > neck_y - 0.020) & (pos[:, 1] < neck_y + 0.008) & (np.abs(pos[:, 0]) < 0.044) & (pos[:, 2] > -0.045) & (pos[:, 2] < 0.032)
                if cmask.any():
                    j0 = read_accessor_np(g, b, attrs["JOINTS_0"])[cmask]
                    w0 = read_accessor_np(g, b, attrs["WEIGHTS_0"])[cmask]
                    for ji_row, wt_row in zip(j0, w0):
                        has_hair_bone = any(
                            ww > 0.05 and jj < len(joint_names) and ("hair" in joint_names[jj] or "lock" in joint_names[jj] or "fringe" in joint_names[jj] or "ribbon" in joint_names[jj] or "bow" in joint_names[jj])
                            for jj, ww in zip(ji_row, wt_row)
                        )
                        if not has_hair_bone:
                            hair_stump_verts += 1

    print("\n[GATE 7] Shared-Material Unbaked Texels & Face/Neck Skin Match")
    if black_hits:
        issues.append(f"[FAIL G7-UnbakedBlack] Unbaked pure-black texels detected: {', '.join(black_hits)}")
        print(f"  [FAIL] Unbaked pure-black texels: {', '.join(black_hits)}")
    else:
        print("  [OK] Unbaked pure-black texels: 0 flagged primitives")

    if face_skin_samples and neck_skin_samples:
        f_rgb = np.median(np.vstack(face_skin_samples), axis=0)
        n_rgb = np.median(np.vstack(neck_skin_samples), axis=0)
        diff, mismatch = skin_mismatch(f_rgb, n_rgb)
        print(f"  Face8K median RGB={f_rgb.round(1).tolist()} vs BodySkin neck RGB={n_rgb.round(1).tolist()} (max Δ={diff:.1f}; {sum(map(len, neck_skin_samples))} neck triangles)")
        if mismatch:
            issues.append(f"[FAIL G7-SkinMismatch] Face-vs-Neck skin ΔRGB={diff:.1f} > 14.0 (hard fail)!")
    else:
        issues.append('[FAIL G7-MissingSamples] No paired face/neck skin samples; check semantic coverage.')

    print("\n[GATE 8] Neck Weight Purity & Duplicate Stump Check")
    if neck_total_verts > 0:
        pct_bad = 100.0 * neck_shoulder_contam / neck_total_verts
        print(f"  BodySkin neck shoulder/arm contam: {neck_shoulder_contam}/{neck_total_verts} ({pct_bad:.1f}%)")
        if pct_bad > 2.0:
            issues.append(f"[FAIL G8-NeckShoulderPull] {pct_bad:.1f}% of Body neck verts carry shoulder/arm weight > 0.08!")
    else:
        issues.append('[FAIL G8-MissingSamples] No neck vertices available for weight inspection.')
    if hair_stump_verts > 120:
        issues.append(f"[FAIL G8-DuplicateNeck] HeadHair has {hair_stump_verts} pure-head verts inside Body neck cylinder (> 120)!")
        print(f"  [FAIL] HeadHair pure-head neck-cylinder overlap: {hair_stump_verts} verts")
    else:
        print(f"  [OK] HeadHair pure-head neck-cylinder overlap: {hair_stump_verts} verts (clean single surface)")

    result = {"issues": issues, "warnings": warnings}
    print("__G78_JSON__:" + json.dumps(result, ensure_ascii=False))
    sys.exit(1 if issues else 0)


if __name__ == "__main__":
    main()
