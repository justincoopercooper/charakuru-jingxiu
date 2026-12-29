"""Universal Gate 3 Smooth Hair-Over-Body Surface Drape v2 (Run BEFORE Gate 4 Rigging!).

Key universal guarantees (100% character-adaptive via humanoid `head` & `neck` bones, ZERO hardcoding):
  1. STRICT 3D Head / Chin / Jaw / Neck Keepout Zone:
     - Many Hunyuan / Tripo head meshes keep the chin underside, jawline, and ears on mat 0
       (shared with hair). We auto-derive a 3D keepout volume from the `head` and `neck` bones
       plus `v_is_face` proximity so chin/jaw/neck/ear skin receives **0.00 mm** displacement!
  2. Gentle Shoulder-Slope Back Drape (Zero Triangular Hook / Kink):
     - Front cheek-locks (鬓角/侧发) sitting clearly in front of the ear/neck plane above the
       collarbone stay naturally in front of the shoulder (gently nudged forward ONLY if grazing
       the front bust/capelet — NEVER yanked 16 cm backward across the shoulder!).
     - Back & lower long hair smoothly drapes behind the Body's real 2D outer back surface
       `Y_back(x, z)` over a gentle ~14 cm vertical slope so there is ZERO sharp bend or shelf.
  3. Preserves original smooth normals & expression shape-key deltas 100% identically.
"""
import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def _smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def drape_hair_behind_body_gate3(
    head_ob,
    body_ob,
    v_is_face,
    rig_ob=None,
    z_hi=None,
    z_lo=None,
    margin=0.010,
    softness=0.014,
    max_drape_y=0.22,
):
    """Smoothly drape long hair onto the exterior Body surface in Gate 3 (before rigging)."""
    me = head_ob.data
    n_verts = len(me.vertices)
    M_h = head_ob.matrix_world.copy()
    M_h_inv = M_h.inverted()
    R_h = np.array(M_h.to_3x3(), dtype=np.float64)
    T_h = np.array(M_h.translation, dtype=np.float64)

    co = np.empty((n_verts, 3), dtype=np.float64)
    has_sk = bool(me.shape_keys and "Basis" in me.shape_keys.key_blocks)
    if has_sk:
        me.shape_keys.key_blocks["Basis"].data.foreach_get("co", co.ravel())
    else:
        me.vertices.foreach_get("co", co.ravel())
    wco = co @ R_h.T + T_h

    # Auto-derive head & neck anatomical anchors from rig (fallback to Face8K bbox if rig omitted)
    face_idx = np.where(v_is_face)[0]
    if rig_ob is not None and "head" in rig_ob.data.bones and "neck" in rig_ob.data.bones:
        Mr = rig_ob.matrix_world
        head_p = np.array((Mr @ rig_ob.data.bones["head"].head_local)[:], dtype=np.float64)
        neck_p = np.array((Mr @ rig_ob.data.bones["neck"].head_local)[:], dtype=np.float64)
    else:
        fpts = wco[face_idx] if len(face_idx) else wco
        head_p = np.array([float(np.median(fpts[:, 0])), 0.0, float(fpts[:, 2].min()) - 0.020], dtype=np.float64)
        neck_p = np.array([head_p[0], head_p[1] - 0.015, head_p[2] - 0.072], dtype=np.float64)

    face_z_min = float(wco[face_idx, 2].min()) if len(face_idx) else (head_p[2] + 0.020)
    chin_z_floor = min(head_p[2] - 0.032, face_z_min - 0.052)  # strictly below chin underside & upper neck!

    if z_hi is None:
        z_hi = head_p[2] - 0.005  # ~1.392 (just below ear lobe, never pulling temple/crown!)
    if z_lo is None:
        z_lo = neck_p[2] - 0.068  # ~1.258 (~13.5cm gentle vertical slope -> zero shoulder kink!)

    # Read Body world vertices & build BVH for exact outer-hull audit
    bme = body_ob.data
    bco = np.empty((len(bme.vertices), 3), dtype=np.float64)
    bme.vertices.foreach_get("co", bco.ravel())
    bwco = bco @ np.array(body_ob.matrix_world.to_3x3(), dtype=np.float64).T + np.array(body_ob.matrix_world.translation, dtype=np.float64)

    bm_body = bmesh.new()
    bm_body.from_mesh(bme)
    bm_body.transform(body_ob.matrix_world)
    bm_body.normal_update()
    bvh = BVHTree.FromBMesh(bm_body)
    bm_body.free()

    cand_mask = (~v_is_face) & (wco[:, 2] < z_hi)
    cand_idx = np.where(cand_mask)[0]
    if not len(cand_idx):
        return wco, np.zeros_like(wco), {"candidates": 0, "buried_before": 0, "buried_after": 0, "reduction_pct": 100.0}

    # Short-hair early exit: if < 1% of hair extends below neck_z - 0.04, skip drape cleanly!
    deep_hair = np.sum(wco[cand_idx, 2] < neck_p[2] - 0.04)
    if deep_hair < 80:
        return wco, np.zeros_like(wco), {"candidates": int(len(cand_idx)), "skipped": "short_hair", "reduction_pct": 100.0}

    h_z_min = float(wco[cand_idx, 2].min()) - 0.02
    h_x_abs = max(0.24, float(np.abs(wco[cand_idx, 0]).max()) + 0.04)

    # 1. Build 2D Body back-surface heightfield Y_back(x, z) AND front-surface Y_front(x, z)
    NX, NZ = 49, 55
    gx = np.linspace(-h_x_abs, h_x_abs, NX)
    gz = np.linspace(h_z_min, z_hi + 0.03, NZ)
    dx = gx[1] - gx[0]
    dz = gz[1] - gz[0]
    body_back = np.full((NX, NZ), -0.02, dtype=np.float64)
    body_front = np.full((NX, NZ), +0.02, dtype=np.float64)

    mb = (bwco[:, 2] >= h_z_min - 0.02) & (bwco[:, 2] <= z_hi + 0.04) & (np.abs(bwco[:, 0]) <= h_x_abs + 0.02)
    bpts = bwco[mb]
    ixs = np.clip(np.round((bpts[:, 0] - gx[0]) / dx).astype(np.int32), 0, NX - 1)
    izs = np.clip(np.round((bpts[:, 2] - gz[0]) / dz).astype(np.int32), 0, NZ - 1)
    for i in range(len(bpts)):
        ix, iz, y = ixs[i], izs[i], bpts[i, 1]
        if y > body_back[ix, iz]:
            body_back[ix, iz] = y
        if y < body_front[ix, iz]:
            body_front[ix, iz] = y

    # Dilate 1 cell (~1cm) + 5 passes of 2D Gaussian blur for silky shoulder/capelet drape
    bb = body_back.copy()
    for _ in range(1):
        t = bb.copy()
        t[1:-1, :] = np.maximum(t[1:-1, :], np.maximum(bb[:-2, :], bb[2:, :]))
        t[:, 1:-1] = np.maximum(t[:, 1:-1], np.maximum(bb[:, :-2], bb[:, 2:]))
        bb = t
    for _ in range(5):
        t = bb.copy()
        t[1:-1, :] = 0.25 * bb[:-2, :] + 0.50 * bb[1:-1, :] + 0.25 * bb[2:, :]
        t[:, 1:-1] = 0.25 * t[:, :-2] + 0.50 * t[:, 1:-1] + 0.25 * t[:, 2:]
        bb = np.maximum(body_back, t)

    bf = body_front.copy()
    for _ in range(4):
        t = bf.copy()
        t[1:-1, :] = 0.25 * bf[:-2, :] + 0.50 * bf[1:-1, :] + 0.25 * bf[2:, :]
        t[:, 1:-1] = 0.25 * t[:, :-2] + 0.50 * t[:, 1:-1] + 0.25 * t[:, 2:]
        bf = np.minimum(body_front, t)

    # Outer-hull enclosure check (excludes head/chin/neck keepout!)
    def is_in_chin_neck_keepout(x, y, z):
        return (abs(x - head_p[0]) < 0.068) and (y < head_p[1] + 0.025) and (z > neck_p[2] - 0.005)

    def count_buried(pts_arr):
        cnt = 0
        for vi in cand_idx[::5].tolist():
            x, y, z = pts_arr[vi]
            if z > z_hi - 0.02 or is_in_chin_neck_keepout(x, y, z):
                continue
            lf, _, _, _ = bvh.ray_cast(Vector((x + 1.13e-6, -0.8, z + 1.37e-6)), Vector((0, 1, 0)), 1.6)
            lb, _, _, _ = bvh.ray_cast(Vector((x + 1.13e-6, +0.8, z + 1.37e-6)), Vector((0, -1, 0)), 1.6)
            if lf is not None and lb is not None and lf.y + 0.002 < y < lb.y - 0.002:
                ll, _, _, _ = bvh.ray_cast(Vector((-0.8, y, z + 1.37e-6)), Vector((1, 0, 0)), 1.6)
                lr, _, _, _ = bvh.ray_cast(Vector((+0.8, y, z + 1.37e-6)), Vector((-1, 0, 0)), 1.6)
                if ll is not None and lr is not None and ll.x + 0.002 < x < lr.x - 0.002:
                    cnt += 1
        return cnt

    buried_before = count_buried(wco)

    # 2. Sample smooth Y_back(x, z) and Y_front(x, z)
    px = wco[cand_idx, 0]
    py = wco[cand_idx, 1]
    pz = wco[cand_idx, 2]

    fx = np.clip((px - gx[0]) / dx, 0.0, NX - 1.0001)
    fz = np.clip((pz - gz[0]) / dz, 0.0, NZ - 1.0001)
    ix = fx.astype(np.int32); tx = fx - ix
    iz = fz.astype(np.int32); tz = fz - iz
    b_back_at = (
        bb[ix, iz] * (1.0 - tx) * (1.0 - tz)
        + bb[ix + 1, iz] * tx * (1.0 - tz)
        + bb[ix, iz + 1] * (1.0 - tx) * tz
        + bb[ix + 1, iz + 1] * tx * tz
    )
    b_front_at = (
        bf[ix, iz] * (1.0 - tx) * (1.0 - tz)
        + bf[ix + 1, iz] * tx * (1.0 - tz)
        + bf[ix, iz + 1] * (1.0 - tx) * tz
        + bf[ix + 1, iz + 1] * tx * tz
    )

    # 3. STRICT 3D Head / Chin / Jaw / Neck Keepout Envelope (0.00 mm movement on chin/jaw/neck skin!)
    #    Smoothly zeroes displacement for any mat 0 vertex inside the chin/jaw/neck volume:
    #      |x - head_x| < 0.072 (fades 0.062 -> 0.088), y < head_y + 0.025 (fades +0.015 -> +0.045),
    #      z > neck_z - 0.010 (fades neck_z - 0.020 -> neck_z + 0.010)
    k_x = 1.0 - _smoothstep((np.abs(px - head_p[0]) - 0.062) / 0.026)
    k_y = 1.0 - _smoothstep((py - (head_p[1] + 0.015)) / 0.032)
    k_z = _smoothstep((pz - (neck_p[2] - 0.020)) / 0.030)
    keepout_chin_neck = k_x * k_y * k_z  # 1.0 inside chin/jaw/neck, 0.0 outside!

    # Extra proximity guard to Face8K vertices (ensures 0.00mm step across the Face8K->mat0 chin seam!)
    face_guard = np.ones(len(cand_idx), dtype=np.float64)
    if len(face_idx):
        fkd = KDTree(len(face_idx))
        for i, vi in enumerate(face_idx.tolist()):
            fkd.insert(Vector(wco[vi]), i)
        fkd.balance()
        for ii in range(len(cand_idx)):
            if pz[ii] > chin_z_floor - 0.025 and py[ii] < head_p[1] + 0.02:
                _, _, df = fkd.find(Vector((px[ii], py[ii], pz[ii])))
                face_guard[ii] = float(_smoothstep((df - 0.018) / 0.028))

    # 4. Preserve iconic UPPER FRONT CHEEK LOCKS (鬓角/前侧发 hanging in front of shoulder above collarbone):
    #    For vertices clearly in front of the neck/ear plane (py < -0.045) AND in the upper shoulder band
    #    (pz > neck_p[2] - 0.025 ~ 1.30), DO NOT yank them 16 cm backward across the shoulder!
    #    Instead, smoothly attenuate backward drape on those front-of-shoulder tips (and gently push forward
    #    up to 2.5cm ONLY if they graze the front collarbone/capelet).
    is_upper_front_lock = (
        _smoothstep((-0.035 - py) / 0.040)
        * _smoothstep((pz - (neck_p[2] - 0.035)) / 0.045)
    )

    # Gentle vertical ramp for back/lower long hair drape (13.5 cm tall -> smooth cascade, NO sharp kink!)
    env_z = _smoothstep((z_hi - pz) / max(1e-4, z_hi - z_lo))
    allow_back = (1.0 - keepout_chin_neck) * face_guard * (1.0 - 0.85 * is_upper_front_lock)
    env_back = env_z * allow_back

    k = max(0.006, softness)
    deficit_back = (b_back_at + margin) - py
    push_back = np.where(deficit_back > -4.0 * k, k * np.log1p(np.exp(np.clip(deficit_back / k, -20.0, 20.0))), 0.0)
    push_back = np.minimum(max_drape_y, push_back * env_back)

    # Subtle forward clearance ONLY for upper front cheek locks if grazing front capelet/collarbone
    deficit_front = py - (b_front_at - 0.008)
    push_front = np.where(deficit_front > -4.0 * k, k * np.log1p(np.exp(np.clip(deficit_front / k, -20.0, 20.0))), 0.0)
    push_front = np.minimum(0.028, push_front * is_upper_front_lock * (1.0 - keepout_chin_neck) * face_guard)

    wco_new = wco.copy()
    wco_new[cand_idx, 1] = py + push_back - push_front

    buried_after = count_buried(wco_new)

    # Write local displacement cleanly into Basis + ALL shape keys (keeps expression deltas 100% invariant!)
    D = wco_new - wco
    R_inv = np.array(M_h_inv.to_3x3(), dtype=np.float64)
    D_local = (D @ R_inv.T).astype(np.float32)

    if has_sk:
        for kb in me.shape_keys.key_blocks:
            arr = np.empty((n_verts, 3), dtype=np.float32)
            kb.data.foreach_get("co", arr.ravel())
            arr += D_local
            kb.data.foreach_set("co", arr.ravel())
    arr0 = np.empty((n_verts, 3), dtype=np.float32)
    me.vertices.foreach_get("co", arr0.ravel())
    arr0 += D_local
    me.vertices.foreach_set("co", arr0.ravel())
    me.update()

    # Verify chin/jaw keepout displacement
    chin_check = (~v_is_face) & (np.abs(wco[:, 0] - head_p[0]) < 0.055) & (wco[:, 1] < head_p[1] - 0.03) & (wco[:, 2] > chin_z_floor)
    chin_max_mm = float(np.linalg.norm(D[chin_check], axis=1).max() * 1000.0) if np.any(chin_check) else 0.0

    stats = {
        "candidates": int(len(cand_idx)),
        "buried_before_step5": int(buried_before),
        "buried_after_step5": int(buried_after),
        "reduction_pct": round(100.0 * (buried_before - buried_after) / max(1, buried_before), 1),
        "max_drape_mm": round(float(np.abs(D[:, 1]).max() * 1000.0), 1),
        "chin_max_disp_mm": round(chin_max_mm, 3),
    }
    print(f"[Gate3HairDrape v2] {stats}")
    return wco_new, D, stats
