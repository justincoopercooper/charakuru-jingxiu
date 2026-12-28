"""Universal BVH Hair-vs-Body Zero-Penetration Clearance for VRM 1.0 Characters.

Eliminates rest-pose hair penetration into the torso, shoulders, capelet, and
collar using exact BVHTree nearest-surface signed distance + smooth neighbor
Laplacian displacement blending so long hair drapes cleanly outside clothes
with zero kinks or jagged edges.

Usage:
  blender -b --python clear_hair_body_bvh.py -- --blend <path.blend> [--out-vrm <path.vrm>] [--margin 0.010] [--passes 3]
"""
import argparse
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(description="Universal BVH Hair-vs-Body Clearance")
    p.add_argument("--blend", required=True, help="Target Gate 4 .blend file")
    p.add_argument("--out-vrm", default="", help="Optional VRM output path after saving .blend")
    p.add_argument("--margin", type=float, default=0.010, help="Target outward air cushion in meters (default 0.010)")
    p.add_argument("--passes", type=int, default=3, help="Number of BVH pushout passes (default 3)")
    p.add_argument("--smooth-iters", type=int, default=4, help="Laplacian smoothing iterations per pass (default 4)")
    return p.parse_args(argv)


def find_armature_body_head():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        raise RuntimeError("No ARMATURE found in scene")
    arm = arms[0]

    # Head mesh: mesh with a material containing 'Hair' (or largest mesh with shape keys / Neutral)
    head = None
    for o in bpy.data.objects:
        if o.type == "MESH" and any(m and "hair" in m.name.lower() for m in o.data.materials):
            if head is None or len(o.data.vertices) > len(head.data.vertices):
                head = o
    if head is None:
        raise RuntimeError("No head mesh with a Hair material found")

    # Body mesh: largest mesh that is not the head mesh
    body = None
    for o in bpy.data.objects:
        if o.type == "MESH" and o != head:
            if body is None or len(o.data.vertices) > len(body.data.vertices):
                body = o
    if body is None:
        raise RuntimeError("No body mesh found")
    return arm, body, head


def main():
    args = parse_args()
    bpy.ops.wm.open_mainfile(filepath=args.blend)
    arm, body, head = find_armature_body_head()

    mw_a = arm.matrix_world
    mw_b = body.matrix_world
    mw_h = head.matrix_world
    inv_h = mw_h.inverted()

    # Auto-derive vertical bounds from rig (hips -> head) so it works for any character height
    head_bone = arm.data.bones.get("head") or arm.data.bones.get("Head")
    neck_bone = arm.data.bones.get("neck") or arm.data.bones.get("Neck")
    hips_bone = arm.data.bones.get("hips") or arm.data.bones.get("Hips")
    if neck_bone:
        z_top = (mw_a @ neck_bone.head_local).z + 0.02
    elif head_bone:
        z_top = (mw_a @ head_bone.head_local).z - 0.02
    else:
        z_top = 1.36
    z_bot_body = (mw_a @ hips_bone.head_local).z - 0.35 if hips_bone else 0.55
    z_bot_hair = z_bot_body + 0.10

    # 1. Build exact BVH of body torso / capelet / shoulders / upper coat
    b_verts = [mw_b @ v.co for v in body.data.vertices]
    b_polys = [p.vertices[:] for p in body.data.polygons if b_verts[p.vertices[0]].z > z_bot_body]
    bvh = BVHTree.FromPolygons(b_verts, b_polys)

    # 2. Identify hair vertices
    hair_mat_idx = {i for i, m in enumerate(head.data.materials) if m and "hair" in m.name.lower()}
    hair_vidx = set()
    for p in head.data.polygons:
        if p.material_index in hair_mat_idx:
            hair_vidx.update(p.vertices)

    adj = {vi: [] for vi in hair_vidx}
    for e in head.data.edges:
        a, b = e.vertices[0], e.vertices[1]
        if a in adj and b in adj:
            adj[a].append(b)
            adj[b].append(a)

    def count_penetrations(thresh=0.002):
        cnt = 0
        for vi in hair_vidx:
            wp = mw_h @ head.data.vertices[vi].co
            if wp.z > z_top or wp.z < z_bot_hair:
                continue
            loc, norm, _, _ = bvh.find_nearest(wp)
            if loc is not None and (wp - loc).dot(norm) < thresh:
                cnt += 1
        return cnt

    before = count_penetrations(0.002)
    print(f"BVH Hair-vs-Body ({head.name} vs {body.name}, Z=[{z_bot_hair:.2f}, {z_top:.2f}]) BEFORE: {before}")

    # 3. Iterative exact BVH pushout + outward-preserving Laplacian smoothing
    target = args.margin
    for iteration in range(args.passes):
        disp = {}
        for vi in hair_vidx:
            wp = mw_h @ head.data.vertices[vi].co
            if wp.z > z_top or wp.z < z_bot_hair:
                continue
            loc, norm, _, dist = bvh.find_nearest(wp)
            if loc is None or dist > 0.06:
                continue
            signed = (wp - loc).dot(norm)
            if signed < target:
                fade = min(1.0, max(0.0, (z_top - wp.z) / 0.06))
                push = (target - signed) * fade
                disp[vi] = norm * push

        if not disp:
            break

        for _ in range(args.smooth_iters):
            new_disp = {}
            active = set(disp.keys())
            for vi in list(active):
                active.update(adj[vi])
            for vi in active:
                cur = disp.get(vi, Vector((0.0, 0.0, 0.0)))
                nbrs = adj[vi]
                if not nbrs:
                    new_disp[vi] = cur
                    continue
                avg = Vector((0.0, 0.0, 0.0))
                for nb in nbrs:
                    avg += disp.get(nb, Vector((0.0, 0.0, 0.0)))
                avg /= len(nbrs)
                if vi in disp and cur.length > 1e-6:
                    blended = cur * 0.65 + avg * 0.35
                    u = cur.normalized()
                    if blended.dot(u) < cur.length:
                        blended += u * (cur.length - blended.dot(u))
                    new_disp[vi] = blended
                else:
                    new_disp[vi] = avg * 0.70
            disp = new_disp

        for vi, d in disp.items():
            if d.length > 1e-6:
                wp = (mw_h @ head.data.vertices[vi].co) + d
                head.data.vertices[vi].co = inv_h @ wp

        head.data.update()
        rem = count_penetrations(0.002)
        print(f"  Pass {iteration + 1}: pushed {len(disp)} hair verts -> remaining penetrations = {rem}")
        if rem == 0:
            break

    after = count_penetrations(0.002)
    print(f"BVH Hair-vs-Body penetrating verts AFTER: {after}")

    bpy.ops.wm.save_as_mainfile(filepath=args.blend, compress=True)
    if args.out_vrm:
        bpy.ops.object.select_all(action="DESELECT")
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        res = bpy.ops.export_scene.vrm(
            filepath=args.out_vrm,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
        )
        print("VRM export result:", res)


if __name__ == "__main__":
    main()
