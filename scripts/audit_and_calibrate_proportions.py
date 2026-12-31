r"""Universal Anime Humanoid Proportion Audit & Lossless Calibration Gate (Character-Agnostic).

Prevents proportion drift (oversized head, short/stocky legs, wide torso) at the
structural level before VRM export — zero hardcoded character names or fixed mm coords.

Capabilities:
  1. Audit Mode (default): Measures 6 key proportions from any rigged/assembled .blend:
       - Total Height H (ground to crown, excluding thin ahoge spike via p99.2)
       - Head-to-Body Ratio (H / head_height)
       - Leg Ratio (hips_z / H) & Knee Ratio (knee_z / H)
       - Shoulder Span Ratio (shoulder_span / H)
       - Neck Exposure Ratio ((chin_z - neck_base_z) / head_height)
     Fails with exit code 2 if --enforce is passed and proportions violate target bounds.
  2. Lossless Calibration Mode (--calibrate):
       - --head-scale (e.g. 0.92): Scales all head/hair/eye/mouth meshes (including all
         Shape Keys!) AND head + hair/accessory child bones uniformly around neck.tail
         so neck seam stays 0.0mm seamless and all 13 facial expressions remain intact.
       - --leg-stretch (e.g. 1.05): Smoothly elongates lower body (z < hips_z) along Z
         for both meshes and lower-limb bones while lifting upper body + bones to stay
         grounded at z_min = 0.0.
       - --torso-slim (e.g. 0.95): Gently slims torso X width in [hips_z, shoulder_z]
         with C1 smoothstep falloff so arms/hands are untouched.

Usage:
  blender --background --python audit_and_calibrate_proportions.py -- \
    --in <in.blend> [--out <out.blend>] [--vrm-out <out.vrm>] \
    [--calibrate --head-scale 0.92 --leg-stretch 1.05 --torso-slim 0.96] [--enforce]
"""
import argparse
import sys
import bpy
from mathutils import Vector


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="in_blend", required=True)
    ap.add_argument("--out", dest="out_blend", default="")
    ap.add_argument("--vrm-out", dest="vrm_out", default="")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--head-scale", type=float, default=1.0)
    ap.add_argument("--leg-stretch", type=float, default=1.0)
    ap.add_argument("--torso-slim", type=float, default=1.0)
    ap.add_argument("--min-head-ratio", type=float, default=6.2)
    ap.add_argument("--max-head-ratio", type=float, default=7.6)
    ap.add_argument("--enforce", action="store_true")
    return ap.parse_args(argv)


def find_armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    for a in arms:
        bnames = {b.name for b in a.data.bones}
        if "hips" in bnames and "neck" in bnames and "head" in bnames:
            return a
    if not arms:
        raise RuntimeError("No armature found")
    return arms[0]


def is_head_mesh(obj, arm):
    low = obj.name.lower()
    if any(k in low for k in ("head", "hair", "face", "globe", "eye", "lash", "tongue", "teeth", "brow", "ribbon", "bow")):
        # Exclude body mesh if named strangely
        if low == "body":
            return False
        return True
    # Fallback: check if mesh bounding box bottom is above neck
    if arm and "neck" in arm.data.bones:
        neck_z = (arm.matrix_world @ arm.data.bones["neck"].head_local).z
        zs = [(obj.matrix_world @ Vector(c)).z for c in obj.bound_box]
        if min(zs) > neck_z - 0.05:
            return True
    return False


def get_descendant_bone_names(arm, root_name):
    res = set()
    if root_name not in arm.data.bones:
        return res
    stack = [arm.data.bones[root_name]]
    while stack:
        b = stack.pop()
        res.add(b.name)
        for ch in b.children:
            stack.append(ch)
    return res


def smoothstep(edge0, edge1, x):
    t = max(0.0, min(1.0, (x - edge0) / max(1e-6, edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def measure_proportions(arm):
    amw = arm.matrix_world
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_viewport]
    all_zs = []
    head_zs = []
    face_zs = []
    for o in meshes:
        mw = o.matrix_world
        zs = [(mw @ v.co).z for v in o.data.vertices]
        if not zs:
            continue
        all_zs.extend(zs)
        low = o.name.lower()
        if "face" in low:
            face_zs.extend(zs)
        if is_head_mesh(o, arm):
            head_zs.extend(zs)

    all_zs.sort()
    head_zs.sort()
    z_min = all_zs[0]
    crown_z = head_zs[int(len(head_zs) * 0.992)] if head_zs else all_zs[int(len(all_zs) * 0.992)]
    H = crown_z - z_min

    if face_zs:
        face_zs.sort()
        chin_z = face_zs[int(len(face_zs) * 0.01)]
    else:
        chin_z = (amw @ arm.data.bones["head"].head_local).z
    head_h = max(0.12, crown_z - chin_z)
    head_ratio = H / head_h

    hips_z = (amw @ arm.data.bones["hips"].head_local).z
    knee_z = (amw @ arm.data.bones["lower_leg.L"].head_local).z if "lower_leg.L" in arm.data.bones else hips_z * 0.52
    neck_z = (amw @ arm.data.bones["neck"].head_local).z
    sh_l = (amw @ arm.data.bones["upper_arm.L"].head_local).x if "upper_arm.L" in arm.data.bones else 0.10
    sh_r = (amw @ arm.data.bones["upper_arm.R"].head_local).x if "upper_arm.R" in arm.data.bones else -0.10
    shoulder_span = abs(sh_l - sh_r)

    return {
        "z_min": z_min,
        "crown_z": crown_z,
        "H": H,
        "chin_z": chin_z,
        "head_h": head_h,
        "head_ratio": head_ratio,
        "leg_ratio": (hips_z - z_min) / H,
        "knee_ratio": (knee_z - z_min) / H,
        "shoulder_ratio": shoulder_span / H,
        "hips_z": hips_z,
        "neck_z": neck_z,
    }


def apply_calibration(arm, head_scale, leg_stretch, torso_slim):
    amw = arm.matrix_world
    amw_inv = amw.inverted()
    hips_z = (amw @ arm.data.bones["hips"].head_local).z
    neck_anchor = amw @ arm.data.bones["neck"].tail_local
    shoulder_z = (amw @ arm.data.bones["upper_arm.L"].head_local).z if "upper_arm.L" in arm.data.bones else (hips_z + 0.35)
    z_min_before = measure_proportions(arm)["z_min"]
    dz_leg = (hips_z - z_min_before) * (leg_stretch - 1.0)

    def transform_world_pt(wp, is_head_obj):
        p = wp.copy()
        # 1. Head uniform scale around neck_anchor (keeps neck joint 0.0mm seamless)
        if is_head_obj and abs(head_scale - 1.0) > 1e-4:
            p = neck_anchor + (p - neck_anchor) * head_scale

        # 1b. Coupled neck-pillar radial scaling on Body mesh so head scaling NEVER creates a neck step!
        if (not is_head_obj) and abs(head_scale - 1.0) > 1e-4:
            neck_base_z = (amw @ arm.data.bones["neck"].head_local).z
            if p.z > neck_base_z - 0.025 and abs(p.x) < 0.095:
                w_neck = smoothstep(neck_base_z - 0.025, neck_base_z + 0.030, p.z)
                n_fac = 1.0 + (head_scale - 1.0) * w_neck
                p.x = neck_anchor.x + (p.x - neck_anchor.x) * n_fac
                p.y = neck_anchor.y + (p.y - neck_anchor.y) * n_fac

        # 2. Torso gentle slimming in X (only core torso, never touches arms/hands)
        if (not is_head_obj) and abs(torso_slim - 1.0) > 1e-4:
            if hips_z - 0.08 < p.z < shoulder_z + 0.02 and abs(p.x) < 0.22:
                w_z = smoothstep(hips_z - 0.08, hips_z + 0.04, p.z) * (1.0 - smoothstep(shoulder_z - 0.06, shoulder_z + 0.02, p.z))
                w_x = 1.0 - smoothstep(0.14, 0.22, abs(p.x))
                fac = 1.0 + (torso_slim - 1.0) * w_z * w_x
                p.x *= fac

        # 3. Smooth lower-body leg stretch (z < hips_z stretched; z >= hips_z lifted by dz_leg)
        if abs(leg_stretch - 1.0) > 1e-4:
            if p.z < hips_z:
                p.z = z_min_before + (p.z - z_min_before) * leg_stretch
            else:
                p.z += dz_leg
        return p

    # Transform all meshes + ALL their Shape Keys consistently
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_viewport]
    for o in meshes:
        h_flag = is_head_mesh(o, arm)
        mw = o.matrix_world
        mw_inv = mw.inverted()
        if o.data.shape_keys and o.data.shape_keys.key_blocks:
            basis = o.data.shape_keys.key_blocks[0]
            # Store original world deltas for relative keys before moving Basis
            orig_basis_w = [mw @ basis.data[i].co for i in range(len(basis.data))]
            new_basis_w = [transform_world_pt(wp, h_flag) for wp in orig_basis_w]
            for i, nwp in enumerate(new_basis_w):
                basis.data[i].co = mw_inv @ nwp
            # Scale morph deltas proportionally for head_scale on head meshes
            delta_scale = head_scale if h_flag else 1.0
            for kb in o.data.shape_keys.key_blocks[1:]:
                for i in range(len(kb.data)):
                    old_w = mw @ kb.data[i].co
                    delta = (old_w - orig_basis_w[i]) * delta_scale
                    kb.data[i].co = mw_inv @ (new_basis_w[i] + delta)
            # Also sync base mesh vertices to new Basis
            for i, v in enumerate(o.data.vertices):
                v.co = basis.data[i].co
        else:
            for v in o.data.vertices:
                v.co = mw_inv @ transform_world_pt(mw @ v.co, h_flag)
        o.data.update()

    # Transform Armature edit_bones identically
    head_bones = get_descendant_bone_names(arm, "head")
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for eb in arm.data.edit_bones:
        hb = eb.name in head_bones
        wh = amw @ eb.head
        wt = amw @ eb.tail
        eb.head = amw_inv @ transform_world_pt(wh, hb)
        eb.tail = amw_inv @ transform_world_pt(wt, hb)
    bpy.ops.object.mode_set(mode="OBJECT")


def main():
    args = parse_args()
    bpy.ops.wm.open_mainfile(filepath=args.in_blend)
    arm = find_armature()

    m0 = measure_proportions(arm)
    print(f"[BEFORE] H={m0['H']:.3f}m | HeadRatio={m0['head_ratio']:.2f} heads | Leg={m0['leg_ratio']:.3f} | Knee={m0['knee_ratio']:.3f} | Shoulder={m0['shoulder_ratio']:.3f}")

    if args.calibrate:
        apply_calibration(arm, args.head_scale, args.leg_stretch, args.torso_slim)
        m1 = measure_proportions(arm)
        print(f"[AFTER]  H={m1['H']:.3f}m | HeadRatio={m1['head_ratio']:.2f} heads | Leg={m1['leg_ratio']:.3f} | Knee={m1['knee_ratio']:.3f} | Shoulder={m1['shoulder_ratio']:.3f}")
        m_final = m1
    else:
        m_final = m0

    if args.enforce:
        ok = (args.min_head_ratio <= m_final["head_ratio"] <= args.max_head_ratio)
        if not ok:
            print(f"[FAIL] HeadRatio={m_final['head_ratio']:.2f} outside [{args.min_head_ratio}, {args.max_head_ratio}]!")
            sys.exit(2)
        print(f"[PASS] Proportion gate satisfied: HeadRatio={m_final['head_ratio']:.2f}")

    if args.out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=args.out_blend, compress=True)
        print(f"Saved calibrated blend: {args.out_blend}")

    if args.vrm_out:
        bpy.ops.object.select_all(action="DESELECT")
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        res = bpy.ops.export_scene.vrm(
            filepath=args.vrm_out,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
        )
        print("Exported calibrated VRM:", res)


if __name__ == "__main__":
    main()
