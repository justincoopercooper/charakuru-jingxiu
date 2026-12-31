r"""Universal Standing Posture & Ankle Pivot Calibrator for VRM 1.0 Armatures.

Fixes two common AI/auto-rig standing posture defects without hardcoding any bone
coordinates or character names:
  1. Eliminates front-back S-kink in `spine -> chest -> upperChest` by linearly
     aligning their Y coordinates between `hips.tail.y` and `neck.head.y`.
  2. Lowers overly high ankle pivots (`foot.L/R.head.z > 0.048 * H`) to a grounded
     anatomical ratio (`0.043 * H`), keeping `lower_leg.L/R.tail.z` pinned cleanly.

Usage:
  blender --background --python fix_standing_posture.py -- --in <in.blend> --out <out.blend> [--vrm-out <out.vrm>]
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
    ap.add_argument("--out", dest="out_blend", required=True)
    ap.add_argument("--vrm-out", dest="vrm_out", default="")
    ap.add_argument("--ankle-ratio", type=float, default=0.043, help="Target ankle height / total height (default 0.043)")
    return ap.parse_args(argv)


def find_armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        raise RuntimeError("No armature found in scene")
    # Prefer armature containing humanoid hips+neck
    for a in arms:
        bnames = {b.name for b in a.data.bones}
        if "hips" in bnames and "neck" in bnames:
            return a
    return arms[0]


def main():
    args = parse_args()
    bpy.ops.wm.open_mainfile(filepath=args.in_blend)
    arm = find_armature()

    # Estimate character height from mesh bounding boxes (or head tail fallback)
    max_z = 0.0
    arm_inv = arm.matrix_world.inverted()
    for o in bpy.data.objects:
        if o.type == "MESH" and not o.hide_viewport:
            for corner in o.bound_box:
                wz = (arm_inv @ (o.matrix_world @ Vector(corner))).z
                if wz > max_z:
                    max_z = wz
    if max_z < 0.8:
        # Reliable fallback from bone Z span
        zs = [b.tail_local.z for b in arm.data.bones]
        max_z = max(zs) * 1.08 if zs else 1.60

    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones

    # 1. Straighten spine / chest / upperChest Y linearly between hips and neck
    if "hips" in ebs and "neck" in ebs:
        hips = ebs["hips"]
        neck = ebs["neck"]
        y_h, z_h = hips.tail.y, hips.tail.z
        y_n, z_n = neck.head.y, neck.head.z

        def lerp_y(z):
            t = max(0.0, min(1.0, (z - z_h) / max(1e-5, z_n - z_h)))
            return y_h + (y_n - y_h) * t

        for bname in ("spine", "chest", "upperChest"):
            if bname in ebs:
                eb = ebs[bname]
                old_y = eb.head.y
                eb.head.y = lerp_y(eb.head.z)
                eb.tail.y = lerp_y(eb.tail.z)
                print(f"Aligned {bname}: head.y {old_y:.4f} -> {eb.head.y:.4f}")

    # 2. Ground overly high ankle pivots proportionally to character height
    target_ankle_z = max(0.055, min(0.080, max_z * args.ankle_ratio))
    high_thresh = max_z * 0.048
    for side in ("L", "R"):
        ll_name = f"lower_leg.{side}"
        ft_name = f"foot.{side}"
        if ll_name in ebs and ft_name in ebs:
            ll = ebs[ll_name]
            ft = ebs[ft_name]
            if ft.head.z > high_thresh:
                old_z = ft.head.z
                ft.head.z = target_ankle_z
                ll.tail.z = target_ankle_z
                print(f"Lowered ankle {ft_name}: Z {old_z:.4f} -> {target_ankle_z:.4f} (H~{max_z:.2f}m)")

    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend, compress=True)
    print(f"Saved posture-calibrated blend: {args.out_blend}")

    if args.vrm_out:
        res = bpy.ops.export_scene.vrm(
            filepath=args.vrm_out,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
        )
        print("Exported posture-calibrated VRM:", res)


if __name__ == "__main__":
    main()
