"""Universal bone-aligned 31-collider + full-quaternion zero-rest-overlap VRM 1.0 patcher.

Key root-cause fix:
  - In Blender-exported VRM 1.0, limb bones point along their child's local translation
    (typically +Y, NOT -Y or ±X!). Hardcoding [0, -0.39, 0] pointed thigh capsules UP
    into the chest instead of DOWN to the knee!
  - This script automatically reads each child bone's exact local `translation` vector
    for every limb capsule (upper_leg -> lower_leg, lower_leg -> foot, upper_arm ->
    lower_arm, lower_arm -> hand) and computes FULL quaternion+translation world
    matrices for exact zero-rest-overlap enforcement.
"""
import json
import math
import struct
import sys
from pathlib import Path


def read_glb(path: Path):
    data = path.read_bytes()
    magic, ver, length = struct.unpack_from("<III", data, 0)
    assert magic == 0x46546C67, "Not a GLB/VRM"
    c0_len, _ = struct.unpack_from("<II", data, 12)
    j = json.loads(data[20 : 20 + c0_len].decode("utf-8"))
    pos = 20 + c0_len
    c1_len, _ = struct.unpack_from("<II", data, pos)
    bin_chunk = data[pos + 8 : pos + 8 + c1_len]
    return j, bin_chunk


def write_glb(path: Path, j: dict, bin_chunk: bytes):
    jb = json.dumps(j, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    bb = bytearray(bin_chunk)
    while len(bb) % 4:
        bb.append(0)
    total = 12 + 8 + len(jb) + 8 + len(bb)
    out = bytearray()
    out += struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(jb), 0x4E4F534A)
    out += jb
    out += struct.pack("<II", len(bb), 0x004E4942)
    out += bb
    path.write_bytes(bytes(out))


def quat_mul(q1, q2):
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    return (
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    )


def quat_rot(q, v):
    qx, qy, qz, qw = q
    vx, vy, vz = v
    tx = 2.0 * (qy * vz - qz * vy)
    ty = 2.0 * (qz * vx - qx * vz)
    tz = 2.0 * (qx * vy - qy * vx)
    return (
        vx + qw * tx + (qy * tz - qz * ty),
        vy + qw * ty + (qz * tx - qx * tz),
        vz + qw * tz + (qx * ty - qy * tx),
    )


def compute_world_transforms(nodes):
    parent = {}
    for idx, n in enumerate(nodes):
        for c in n.get("children", []):
            parent[c] = idx
    cache = {}

    def xf(i):
        if i in cache:
            return cache[i]
        t = tuple(nodes[i].get("translation", [0.0, 0.0, 0.0]))
        q = tuple(nodes[i].get("rotation", [0.0, 0.0, 0.0, 1.0]))
        if i in parent:
            pt, pq = xf(parent[i])
            rt = quat_rot(pq, t)
            wt = (pt[0] + rt[0], pt[1] + rt[1], pt[2] + rt[2])
            wq = quat_mul(pq, q)
        else:
            wt, wq = t, q
        cache[i] = (wt, wq)
        return wt, wq

    return [xf(i) for i in range(len(nodes))]


def local_to_world(xf, v):
    wt, wq = xf
    rv = quat_rot(wq, v)
    return (wt[0] + rv[0], wt[1] + rv[1], wt[2] + rv[2])


def dist_point_seg(p, a, b):
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ap = (p[0] - a[0], p[1] - a[1], p[2] - a[2])
    ab2 = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2]
    if ab2 < 1e-10:
        return math.sqrt(ap[0] ** 2 + ap[1] ** 2 + ap[2] ** 2)
    t = max(0.0, min(1.0, (ap[0] * ab[0] + ap[1] * ab[1] + ap[2] * ab[2]) / ab2))
    cl = (a[0] + t * ab[0], a[1] + t * ab[1], a[2] + t * ab[2])
    return math.sqrt((p[0] - cl[0]) ** 2 + (p[1] - cl[1]) ** 2 + (p[2] - cl[2]) ** 2)


def patch_vrm(vrm_path: Path):
    j, bin_chunk = read_glb(vrm_path)
    nodes = j["nodes"]
    name_to_idx = {n.get("name", ""): i for i, n in enumerate(nodes)}
    wxf = compute_world_transforms(nodes)
    sb = j["extensions"]["VRMC_springBone"]

    def child_vec(parent_name, child_name, scale=1.0):
        c = nodes[name_to_idx[child_name]].get("translation", [0.0, 0.2, 0.0])
        return [round(c[0] * scale, 4), round(c[1] * scale, 4), round(c[2] * scale, 4)]

    def world_dir_to_local(node_name, wdir):
        _, wq = wxf[name_to_idx[node_name]]
        # inverse of unit quaternion is conjugate
        inv_q = (-wq[0], -wq[1], -wq[2], wq[3])
        return list(quat_rot(inv_q, wdir))

    def add_sphere(node_name, offset, radius):
        return {
            "node": name_to_idx[node_name],
            "shape": {"sphere": {"offset": [round(x, 4) for x in offset], "radius": float(radius)}},
        }

    def add_capsule(node_name, offset, tail, radius):
        return {
            "node": name_to_idx[node_name],
            "shape": {
                "capsule": {
                    "offset": [round(x, 4) for x in offset],
                    "tail": [round(x, 4) for x in tail],
                    "radius": float(radius),
                }
            },
        }

    def add_world_offset_sphere(node_name, w_offset, radius):
        loc = world_dir_to_local(node_name, w_offset)
        return add_sphere(node_name, loc, radius)

    colliders = []

    def reg(c):
        idx = len(colliders)
        colliders.append(c)
        return idx

    # Exact child bone vectors in parent local space (works for ANY rig orientation!)
    ul_l_tail = child_vec("upper_leg.L", "lower_leg.L", 1.02)
    ul_r_tail = child_vec("upper_leg.R", "lower_leg.R", 1.02)
    ll_l_tail = child_vec("lower_leg.L", "foot.L", 0.92)
    ll_r_tail = child_vec("lower_leg.R", "foot.R", 0.92)
    ua_l_tail = child_vec("upper_arm.L", "lower_arm.L", 1.0)
    ua_r_tail = child_vec("upper_arm.R", "lower_arm.R", 1.0)
    la_l_tail = child_vec("lower_arm.L", "hand.L", 1.0)
    la_r_tail = child_vec("lower_arm.R", "hand.R", 1.0)

    # Group 0: HairBackColliders (torso + true bone-aligned upper arms + capelet back shields)
    cg_hair_back = [
        reg(add_world_offset_sphere("head", (0.0, 0.04, 0.0), 0.095)),
        reg(add_world_offset_sphere("neck", (0.0, 0.02, 0.0), 0.060)),
        reg(add_world_offset_sphere("upperChest", (0.0, 0.03, 0.0), 0.145)),
        reg(add_world_offset_sphere("chest", (0.0, 0.02, 0.0), 0.148)),
        reg(add_world_offset_sphere("spine", (0.0, 0.02, 0.0), 0.135)),
        reg(add_world_offset_sphere("hips", (0.0, 0.0, 0.0), 0.132)),
        reg(add_capsule("upper_arm.L", [0.0, 0.0, 0.0], ua_l_tail, 0.082)),
        reg(add_capsule("upper_arm.R", [0.0, 0.0, 0.0], ua_r_tail, 0.082)),
        reg(add_world_offset_sphere("upperChest", (0.11, 0.02, -0.05), 0.090)),
        reg(add_world_offset_sphere("upperChest", (-0.11, 0.02, -0.05), 0.090)),
        reg(add_world_offset_sphere("chest", (0.12, -0.02, -0.06), 0.092)),
        reg(add_world_offset_sphere("chest", (-0.12, -0.02, -0.06), 0.092)),
    ]

    # Group 1: SkirtFrontColliders — ONLY for Skirt_F/FL/FR!
    # Forward-shifted (+3.5cm world +Z) overlapping thigh+knee+shin wall (radius ~0.10-0.11m):
    # - Because Skirt_B/L/R do NOT use this group, rest-overlap never shrinks the front wall!
    # - Overlapping radii at x=±0.066 (0.105*2 > 0.132) seal the gap between thighs so
    #   Skirt_F can NEVER tunnel backward between the legs during VRMA_02 deep squat!
    f_ul_l = world_dir_to_local("upper_leg.L", (0.0, 0.0, 0.038))
    f_ul_r = world_dir_to_local("upper_leg.R", (0.0, 0.0, 0.038))
    f_ll_l = world_dir_to_local("lower_leg.L", (0.0, 0.0, 0.025))
    f_ll_r = world_dir_to_local("lower_leg.R", (0.0, 0.0, 0.025))

    cg_skirt_front = [
        reg(add_world_offset_sphere("hips", (0.0, -0.02, 0.02), 0.105)),
        # Start thigh capsule 12cm below hip (0.32 * ul_tail) so Skirt_FL_01 at waist never shrinks it!
        reg(add_capsule(
            "upper_leg.L",
            [ul_l_tail[k] * 0.32 + f_ul_l[k] for k in range(3)],
            [ul_l_tail[k] + f_ul_l[k] for k in range(3)],
            0.115,
        )),
        reg(add_capsule(
            "upper_leg.R",
            [ul_r_tail[k] * 0.32 + f_ul_r[k] for k in range(3)],
            [ul_r_tail[k] + f_ul_r[k] for k in range(3)],
            0.115,
        )),
        reg(add_capsule("lower_leg.L", f_ll_l, [ll_l_tail[k] + f_ll_l[k] for k in range(3)], 0.095)),
        reg(add_capsule("lower_leg.R", f_ll_r, [ll_r_tail[k] + f_ll_r[k] for k in range(3)], 0.095)),
        reg(add_sphere("upper_leg.L", [ul_l_tail[k] + f_ul_l[k] for k in range(3)], 0.120)),
        reg(add_sphere("upper_leg.R", [ul_r_tail[k] + f_ul_r[k] for k in range(3)], 0.120)),
    ]

    # Group 4: SkirtBackSideColliders — slim capsules for Skirt_B/BL/BR/L/R
    cg_skirt_back = [
        reg(add_world_offset_sphere("hips", (0.0, -0.02, 0.0), 0.085)),
        reg(add_capsule("upper_leg.L", [0.0, 0.0, 0.0], ul_l_tail, 0.065)),
        reg(add_capsule("upper_leg.R", [0.0, 0.0, 0.0], ul_r_tail, 0.065)),
        reg(add_capsule("lower_leg.L", [0.0, 0.0, 0.0], ll_l_tail, 0.065)),
        reg(add_capsule("lower_leg.R", [0.0, 0.0, 0.0], ll_r_tail, 0.065)),
    ]

    # Group 2: HairSideColliders (slim torso/neck so front locks never rest-penetrate)
    cg_hair_side = [
        reg(add_world_offset_sphere("head", (0.0, 0.03, 0.0), 0.085)),
        reg(add_world_offset_sphere("neck", (0.0, 0.02, 0.0), 0.050)),
        reg(add_world_offset_sphere("upperChest", (0.0, 0.02, -0.01), 0.105)),
        reg(add_world_offset_sphere("chest", (0.0, 0.02, -0.01), 0.105)),
    ]

    # Group 3: ArmSkirtColliders (true bone-aligned arms + hands keep outer coat & front ruffle clear)
    cg_arm_skirt = [
        reg(add_capsule("upper_arm.L", [0.0, 0.0, 0.0], ua_l_tail, 0.072)),
        reg(add_capsule("upper_arm.R", [0.0, 0.0, 0.0], ua_r_tail, 0.072)),
        reg(add_capsule("lower_arm.L", [0.0, 0.0, 0.0], la_l_tail, 0.082)),
        reg(add_capsule("lower_arm.R", [0.0, 0.0, 0.0], la_r_tail, 0.082)),
        reg(add_sphere("hand.L", [0.0, 0.045, 0.0], 0.105)),
        reg(add_sphere("hand.R", [0.0, 0.045, 0.0], 0.105)),
        reg(add_world_offset_sphere("upperChest", (0.0, 0.02, 0.0), 0.120)),
        reg(add_world_offset_sphere("hips", (0.0, -0.01, 0.0), 0.110)),
    ]

    sb["colliders"] = colliders
    sb["colliderGroups"] = [
        {"name": "HairBackColliders", "colliders": cg_hair_back},
        {"name": "SkirtFrontColliders", "colliders": cg_skirt_front},
        {"name": "HairSideColliders", "colliders": cg_hair_side},
        {"name": "ArmSkirtColliders", "colliders": cg_arm_skirt},
        {"name": "SkirtBackSideColliders", "colliders": cg_skirt_back},
    ]

    hair_center = name_to_idx.get("upperChest")
    if hair_center is None:
        hair_center = name_to_idx.get("chest")
    skirt_center = name_to_idx.get("hips")

    for sp in sb.get("springs", []):
        j0_name = nodes[sp["joints"][0]["node"]].get("name", "")
        if j0_name.startswith("Hair_Side"):
            sp["colliderGroups"] = [2]
            if hair_center is not None:
                sp["center"] = hair_center
            n_j = max(1, len(sp["joints"]) - 1)
            for idx_j, jt in enumerate(sp["joints"]):
                t = idx_j / n_j
                jt["dragForce"] = 0.80
                jt["stiffness"] = round(2.0 - 0.6 * t, 3)
                jt["gravityPower"] = 0.12
                jt["hitRadius"] = 0.026
        elif j0_name.startswith("Hair_Back") or j0_name.startswith("BowTail"):
            sp["colliderGroups"] = [0]
            if hair_center is not None:
                sp["center"] = hair_center
            n_j = max(1, len(sp["joints"]) - 1)
            for idx_j, jt in enumerate(sp["joints"]):
                t = idx_j / n_j
                jt["dragForce"] = 0.82
                jt["stiffness"] = round(2.2 - 0.9 * t, 3)
                jt["gravityPower"] = 0.14
                jt["hitRadius"] = 0.036
        elif j0_name.startswith("Skirt_"):
            if skirt_center is not None:
                sp["center"] = skirt_center
            is_front = any(j0_name.startswith(p) for p in ("Skirt_F_", "Skirt_FL_", "Skirt_FR_"))
            is_side = j0_name.startswith("Skirt_L_") or j0_name.startswith("Skirt_R_")
            if is_front:
                sp["colliderGroups"] = [1, 3]
            elif is_side:
                sp["colliderGroups"] = [4, 3]
            else:
                sp["colliderGroups"] = [4]
            for idx_j, jt in enumerate(sp["joints"]):
                if is_front:
                    jt["dragForce"] = 0.72
                    jt["stiffness"] = 0.55 if idx_j < 2 else 0.45
                    jt["gravityPower"] = 0.10
                    jt["hitRadius"] = 0.052
                elif is_side:
                    # Soft & responsive so ArmSkirtColliders push the side coat cleanly inward away from hands
                    jt["dragForce"] = 0.72
                    jt["stiffness"] = 0.42 if idx_j < 2 else 0.30
                    jt["gravityPower"] = 0.14
                    jt["hitRadius"] = 0.055
                else:
                    jt["dragForce"] = 0.76
                    jt["stiffness"] = 1.05 if idx_j < 2 else 0.85
                    jt["gravityPower"] = 0.20
                    jt["hitRadius"] = 0.032

    # EXACT full-quaternion zero-rest-overlap enforcer
    shrunk = 0
    for _pass in range(3):
        for sp in sb.get("springs", []):
            c_indices = []
            for cg_i in sp.get("colliderGroups", []):
                c_indices.extend(sb["colliderGroups"][cg_i]["colliders"])
            for jt in sp["joints"]:
                jp, _ = wxf[jt["node"]]
                hr = jt.get("hitRadius", 0.02)
                for ci in c_indices:
                    col = colliders[ci]
                    cxf = wxf[col["node"]]
                    sh = col["shape"]
                    if "sphere" in sh:
                        cpos = local_to_world(cxf, sh["sphere"]["offset"])
                        d = math.sqrt(sum((jp[k] - cpos[k]) ** 2 for k in range(3)))
                        max_r = max(0.015, d - hr - 0.004)
                        if sh["sphere"]["radius"] > max_r:
                            sh["sphere"]["radius"] = round(max_r, 4)
                            shrunk += 1
                    elif "capsule" in sh:
                        a = local_to_world(cxf, sh["capsule"]["offset"])
                        b = local_to_world(cxf, sh["capsule"]["tail"])
                        d = dist_point_seg(jp, a, b)
                        max_r = max(0.015, d - hr - 0.004)
                        if sh["capsule"]["radius"] > max_r:
                            sh["capsule"]["radius"] = round(max_r, 4)
                            shrunk += 1

    write_glb(vrm_path, j, bin_chunk)
    print(f"PATCH_COLLIDERS_31_OK: colliders={len(colliders)}, shrunk_for_zero_overlap={shrunk}")
    # Print final SkirtFrontColliders radii to verify nothing collapsed to toothpick!
    for ci in cg_skirt_front:
        c = colliders[ci]
        print("  SkirtFrontCol:", nodes[c["node"]]["name"], c["shape"])


if __name__ == "__main__":
    patch_vrm(Path(sys.argv[1]))
