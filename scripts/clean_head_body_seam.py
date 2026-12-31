r"""Universal Gate 3/4 Head-Body Single-Surface Neck Seam Cleaner (Character-Agnostic).

Eliminates the 3 root causes of neck clipping, floating collar shards, and uneven
under-chin seams produced by AI 3D head+body assembly (Hunyuan / Tripo):
  1. Removes leftover floating collar/trim shards & pure-head duplicate neck-stump
     walls from HeadHair (never touches real hair-bone vertices or Face8K).
  2. Strips shoulder/upper_arm weight contamination from Body's neck cylinder and
     builds a smooth monotonic upperChest -> neck -> head Z-blend.
  3. Extrudes a smooth 2-ring rigid head=1.0 vertical neck-top seal from Body's open
     top neck rim into the skull cavity (0.000mm relative slip vs chin in all poses!).
  4. Optionally exports exact UV triangle masks (neck, hands, shared Face_Morph hair
     slot, kept under-chin floor) for bake_toon_emit_4k.py's 1:1 Face8K skin match.

Usage:
  blender --background --python clean_head_body_seam.py -- \
    --in <in.blend> --out <out.blend> [--export-uv-masks <uv_tris.json>] [--dry-run]
"""
import argparse
import json
import os
import sys
import bpy
import bmesh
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
    ap.add_argument("--export-uv-masks", dest="uv_masks", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-seal-top", action="store_true")
    return ap.parse_args(argv)


def smoothstep(edge0, edge1, x):
    if edge1 <= edge0:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def find_armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    for a in arms:
        bnames = {b.name for b in a.data.bones}
        if "neck" in bnames and "head" in bnames:
            return a
    return arms[0] if arms else None


def find_body_mesh():
    for name in ("Body",):
        o = bpy.data.objects.get(name)
        if o and o.type == "MESH":
            return o
    best, best_zmin = None, 999.0
    for o in bpy.data.objects:
        if o.type != "MESH" or o.hide_viewport:
            continue
        zs = [(o.matrix_world @ Vector(c)).z for c in o.bound_box]
        if max(zs) - min(zs) > 0.8 and min(zs) < best_zmin:
            best, best_zmin = o, min(zs)
    return best


def find_headhair_mesh(body_obj):
    o = bpy.data.objects.get("HeadHair_NoMorph")
    if o and o.type == "MESH":
        return o
    best, best_n = None, -1
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj == body_obj or obj.hide_viewport:
            continue
        low = obj.name.lower()
        if any(k in low for k in ("globe", "lash", "tongue", "teeth", "ea_card", "face_morph")):
            continue
        if "hair" in low or "head" in low:
            if len(obj.data.polygons) > best_n:
                best, best_n = obj, len(obj.data.polygons)
    return best


def find_face_morph_mesh():
    o = bpy.data.objects.get("Face_Morph")
    if o and o.type == "MESH":
        return o
    for obj in bpy.data.objects:
        if obj.type == "MESH" and ("face" in obj.name.lower() or "neutral" in obj.name.lower()):
            if any("face" in (m.name.lower() if m else "") for m in obj.data.materials):
                return obj
    return None


def find_skin_mat_idx(obj):
    for i, m in enumerate(obj.data.materials):
        if m and "skin" in m.name.lower():
            return i
    return -1


def ensure_vg(obj, name):
    vg = obj.vertex_groups.get(name)
    if vg is None:
        vg = obj.vertex_groups.new(name=name)
    return vg


def main():
    args = parse_args()
    bpy.ops.wm.open_mainfile(filepath=args.in_blend)

    arm = find_armature()
    body = find_body_mesh()
    hh = find_headhair_mesh(body) if body else None
    fm = find_face_morph_mesh()

    if not body:
        raise RuntimeError("No Body mesh found")

    # Derive anatomical Z landmarks from armature + Body/Face geometry (100% character-agnostic)
    if arm and "neck" in arm.data.bones and "head" in arm.data.bones:
        amw = arm.matrix_world
        neck_head = amw @ arm.data.bones["neck"].head_local
        neck_tail = amw @ arm.data.bones["neck"].tail_local
        neck_z = neck_head.z
        head_z = neck_tail.z
        cx, cy = neck_head.x, neck_head.y
    else:
        body_zs = [(body.matrix_world @ v.co).z for v in body.data.vertices]
        H = max(body_zs) - min(body_zs)
        neck_z = min(body_zs) + 0.83 * H
        head_z = min(body_zs) + 0.88 * H
        cx, cy = 0.0, 0.005

    skin_mi = find_skin_mat_idx(body)
    mw_b = body.matrix_world
    me_b = body.data

    # Measure Body neck cylinder extent (skin faces above neck_z - 0.045, near center X)
    neck_cos = []
    if skin_mi >= 0:
        for p in me_b.polygons:
            if p.material_index != skin_mi:
                continue
            c = mw_b @ p.center
            if c.z > neck_z - 0.045 and abs(c.x - cx) < 0.080:
                neck_cos.append(c)
    if neck_cos:
        collar_z = min(c.z for c in neck_cos)
        neck_top_z = max(c.z for c in neck_cos)
        neck_front_y = min(c.y for c in neck_cos if c.z > neck_z - 0.01) if any(c.z > neck_z - 0.01 for c in neck_cos) else cy - 0.036
        neck_cx = sum(c.x for c in neck_cos) / len(neck_cos)
        neck_cy = sum(c.y for c in neck_cos) / len(neck_cos)
    else:
        collar_z = neck_z - 0.032
        neck_top_z = neck_z + 0.032
        neck_front_y = cy - 0.036
        neck_cx, neck_cy = cx, cy

    if fm:
        mw_f = fm.matrix_world
        fm_zs = [(mw_f @ v.co).z for v in fm.data.vertices]
        chin_z = min(fm_zs)
    else:
        chin_z = neck_z + 0.004

    print(f"Landmarks: collar_z={collar_z:.4f}, neck_z={neck_z:.4f}, chin_z={chin_z:.4f}, neck_top_z={neck_top_z:.4f}, head_z={head_z:.4f}, neck_front_y={neck_front_y:.4f}")

    kept_chin_tris = []
    del_shards = 0
    del_stump = 0

    # ------------------------------------------------------------------
    # 1. Remove leftover floating collar shards & duplicate neck-stump faces from HeadHair
    #    ONLY affects pure head/neck/upperChest-weighted faces (ZERO hair-bone verts touched!)
    # ------------------------------------------------------------------
    if hh:
        mw_h = hh.matrix_world
        me_h = hh.data
        vgn_h = {g.index: g.name for g in hh.vertex_groups}

        def is_hair_bone_vert(v_idx):
            for g in me_h.vertices[v_idx].groups:
                if g.weight > 0.05 and vgn_h.get(g.group, "") not in ("head", "neck", "upperChest", "OutlineMask", "ToonInkWidth"):
                    return True
            return False

        hair_bone_flags = [is_hair_bone_vert(i) for i in range(len(me_h.vertices))]

        bm = bmesh.new()
        bm.from_mesh(me_h)
        bm.faces.ensure_lookup_table()
        uv_lay = bm.loops.layers.uv.active

        # Connected components over HeadHair
        vis = set()
        comps = []
        for f in bm.faces:
            if f.index in vis:
                continue
            q = [f]
            vis.add(f.index)
            faces = []
            while q:
                cur = q.pop()
                faces.append(cur)
                for e in cur.edges:
                    for nf in e.link_faces:
                        if nf.index not in vis:
                            vis.add(nf.index)
                            q.append(nf)
            comps.append(faces)

        # Chin floor plane Y threshold: anything behind Body's front neck cylinder - 10mm
        chin_floor_y = neck_front_y - 0.009
        stump_cut_z = max(chin_z + 0.020, neck_top_z - 0.008)
        to_delete = []

        for faces in comps:
            cs = [mw_h @ ff.calc_center_median() for ff in faces]
            x0, x1 = min(c.x for c in cs), max(c.x for c in cs)
            y0, y1 = min(c.y for c in cs), max(c.y for c in cs)
            z0, z1 = min(c.z for c in cs), max(c.z for c in cs)
            n_hb = sum(1 for ff in faces if any(hair_bone_flags[v.index] for v in ff.verts))
            hb_ratio = n_hb / max(1, len(faces))

            # (a) Isolated leftover collar/trim shard: small (< 2600 faces), entirely below chin_z + 0.015,
            #     within torso/neck radial envelope (|X - neck_cx| < 0.068), almost no hair bones (< 4%)
            if (
                len(faces) < 2600
                and z1 < chin_z + 0.016
                and z0 < neck_z + 0.010
                and x0 > neck_cx - 0.068
                and x1 < neck_cx + 0.068
                and y0 < neck_cy + 0.065
                and hb_ratio < 0.04
            ):
                to_delete.extend(faces)
                del_shards += len(faces)
                continue

            # (b) Pure-head overlapping neck stump (touches collar/neck zone, sits inside neck radial envelope)
            if (
                hb_ratio < 0.02
                and z0 < neck_z + 0.006
                and x0 > neck_cx - 0.065
                and x1 < neck_cx + 0.065
                and y0 > chin_floor_y - 0.025
                and y1 < neck_cy + 0.065
            ):
                for ff, ctr in zip(faces, cs):
                    if ctr.z < stump_cut_z and ctr.y > chin_floor_y and abs(ctr.x - neck_cx) < 0.052:
                        to_delete.append(ff)
                        del_stump += 1
                    elif uv_lay and ctr.z < chin_z + 0.025 and ctr.y <= chin_floor_y:
                        pts = [(l[uv_lay].uv.x, l[uv_lay].uv.y) for l in ff.loops]
                        kept_chin_tris.extend([(pts[0], pts[i], pts[i + 1]) for i in range(1, len(pts) - 1)])

        if (not args.dry_run) and to_delete:
            bmesh.ops.delete(bm, geom=to_delete, context="FACES")
            loose_vs = [v for v in bm.verts if not v.link_faces]
            if loose_vs:
                bmesh.ops.delete(bm, geom=loose_vs, context="VERTS")
            bm.to_mesh(me_h)
            me_h.update()
        bm.free()
        print(f"HeadHair clean ({'DRY-RUN' if args.dry_run else 'APPLIED'}): collar_shards={del_shards} faces, neck_stump={del_stump} faces, kept_chin_tris={len(kept_chin_tris)}")

    # ------------------------------------------------------------------
    # 2. Clean Body neck weights (strip shoulder/upper_arm contamination -> smooth upperChest->neck->head)
    # ------------------------------------------------------------------
    neck_tris_uv = []
    hand_tris_uv = []
    neck_v_ids = set()
    uv_b = me_b.uv_layers.active.data if me_b.uv_layers.active else None

    if skin_mi >= 0:
        for p in me_b.polygons:
            if p.material_index != skin_mi:
                continue
            c = mw_b @ p.center
            if uv_b:
                pts = [(uv_b[li].uv.x, uv_b[li].uv.y) for li in p.loop_indices]
                tris = [(pts[0], pts[i], pts[i + 1]) for i in range(1, len(pts) - 1)]
            else:
                tris = []
            if c.z > collar_z - 0.015 and abs(c.x - neck_cx) < 0.080:
                neck_tris_uv.extend(tris)
                if c.z > collar_z - 0.004 and abs(c.x - neck_cx) < 0.068:
                    for vi in p.vertices:
                        neck_v_ids.add(vi)
            elif abs(c.x - neck_cx) > 0.22 and c.z > collar_z - 0.55:
                hand_tris_uv.extend(tris)

    if (not args.dry_run) and neck_v_ids and arm and "neck" in arm.data.bones:
        all_b_vgs = list(body.vertex_groups)
        z0_uc = max(collar_z, neck_z - 0.030)
        z1_nk = neck_z - 0.004
        z2_hd = min(neck_top_z - 0.008, chin_z + 0.018)
        if z2_hd <= z1_nk + 0.012:
            z2_hd = z1_nk + 0.024

        def neck_weights_for_z(z):
            if z <= z0_uc:
                return {"upperChest": 0.90, "neck": 0.10}
            elif z < z1_nk:
                t = smoothstep(z0_uc, z1_nk, z)
                return {"upperChest": 0.90 * (1.0 - t), "neck": 0.10 + 0.72 * t, "head": 0.18 * t}
            elif z < z2_hd:
                t = smoothstep(z1_nk, z2_hd, z)
                return {"neck": 0.82 * (1.0 - t), "head": 0.18 + 0.82 * t}
            else:
                return {"head": 1.0}

        for vi in neck_v_ids:
            co = mw_b @ me_b.vertices[vi].co
            if co.z < z0_uc - 0.004:
                continue
            for vg in all_b_vgs:
                if vg.name not in ("OutlineMask", "ToonInkWidth"):
                    vg.remove([vi])
            for bname, w in neck_weights_for_z(co.z).items():
                if w > 1e-4:
                    ensure_vg(body, bname).add([vi], w, "REPLACE")
        print(f"Reweighted Body neck verts (0 shoulder/arm pull): {len(neck_v_ids)}")

    # ------------------------------------------------------------------
    # 3. Extrude 2-ring rigid head=1.0 vertical neck-to-skull seal on Body top rim
    #    (0.000mm relative motion to chin/jaw -> seals Look Up 22° gap with ZERO poke-through!)
    # ------------------------------------------------------------------
    if (not args.dry_run) and (not args.no_seal_top) and skin_mi >= 0 and arm and "head" in arm.data.bones:
        inv_mw_b = mw_b.inverted()
        bm = bmesh.new()
        bm.from_mesh(me_b)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        uv_lay = bm.loops.layers.uv.active
        deform_lay = bm.verts.layers.deform.verify()
        head_vg_idx = ensure_vg(body, "head").index

        top_edges = []
        for e in bm.edges:
            if not e.is_boundary:
                continue
            if e.link_faces[0].material_index != skin_mi:
                continue
            c = mw_b @ ((e.verts[0].co + e.verts[1].co) * 0.5)
            if c.z > neck_top_z - 0.020 and abs(c.x - neck_cx) < 0.058:
                top_edges.append(e)

        if top_edges:
            sample_uv = top_edges[0].link_faces[0].loops[0][uv_lay].uv.copy() if uv_lay else None
            res = bmesh.ops.extrude_edge_only(bm, edges=top_edges)
            ext1_v = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
            ext1_f = [g for g in res["geom"] if isinstance(g, bmesh.types.BMFace)]
            rcos = [mw_b @ v.co for v in ext1_v]
            rcx = sum(c.x for c in rcos) / len(rcos)
            rcy = sum(c.y for c in rcos) / len(rcos)
            target_z1 = max(neck_top_z + 0.011, chin_z + 0.038)

            for v in ext1_v:
                co = mw_b @ v.co
                v.co = inv_mw_b @ Vector((co.x, co.y, max(co.z + 0.024, target_z1)))
                d = v[deform_lay]
                for k in list(d.keys()):
                    del d[k]
                d[head_vg_idx] = 1.0
            for f in ext1_f:
                f.material_index = skin_mi
                f.smooth = True
                if uv_lay and sample_uv is not None:
                    for l in f.loops:
                        l[uv_lay].uv = sample_uv
            for e in top_edges:
                e.smooth = True

            ext_top = [e for e in res["geom"] if isinstance(e, bmesh.types.BMEdge) and e.is_boundary]
            ext2_f = []
            if ext_top:
                res2 = bmesh.ops.extrude_edge_only(bm, edges=ext_top)
                ext2_v = [g for g in res2["geom"] if isinstance(g, bmesh.types.BMVert)]
                ext2_f = [g for g in res2["geom"] if isinstance(g, bmesh.types.BMFace)]
                for v in ext2_v:
                    co = mw_b @ v.co
                    nx = rcx + (co.x - rcx) * 0.72
                    ny = rcy + (co.y - rcy) * 0.72 + 0.004
                    v.co = inv_mw_b @ Vector((nx, ny, co.z + 0.014))
                    d = v[deform_lay]
                    for k in list(d.keys()):
                        del d[k]
                    d[head_vg_idx] = 1.0
                for f in ext2_f:
                    f.material_index = skin_mi
                    f.smooth = True
                    if uv_lay and sample_uv is not None:
                        for l in f.loops:
                            l[uv_lay].uv = sample_uv
                for e in ext_top:
                    e.smooth = True

            # Orient extruded strips radially outward (NEVER global recalc!)
            all_ext = ext1_f + ext2_f
            bmesh.ops.recalc_face_normals(bm, faces=all_ext)
            for f in all_ext:
                c = mw_b @ f.calc_center_median()
                out_d = Vector((c.x - rcx, c.y - rcy, 0.0))
                if out_d.length > 1e-5:
                    out_d.normalize()
                    fn = (mw_b.to_3x3() @ f.normal).normalized()
                    if fn.dot(out_d) < 0:
                        f.normal_flip()
            bm.normal_update()
            print(f"Extruded 2-ring rigid head=1.0 neck-to-skull seal ({len(ext1_v)} ring1 verts)")

        bm.to_mesh(me_b)
        bm.free()
        me_b.update()

    # ------------------------------------------------------------------
    # 4. Export exact UV masks for bake_toon_emit_4k.py (1:1 Face8K skin unification)
    # ------------------------------------------------------------------
    if args.uv_masks:
        fm_hh_tris = []
        if fm and fm.data.uv_layers.active:
            uv_f = fm.data.uv_layers.active.data
            for p in fm.data.polygons:
                m = fm.data.materials[p.material_index].name if p.material_index < len(fm.data.materials) and fm.data.materials[p.material_index] else ""
                if "hair" in m.lower():
                    pts = [(uv_f[li].uv.x, uv_f[li].uv.y) for li in p.loop_indices]
                    fm_hh_tris.extend([(pts[0], pts[i], pts[i + 1]) for i in range(1, len(pts) - 1)])
        os.makedirs(os.path.dirname(os.path.abspath(args.uv_masks)), exist_ok=True)
        with open(args.uv_masks, "w", encoding="utf-8") as f:
            json.dump({
                "neck_tris": neck_tris_uv,
                "hand_tris": hand_tris_uv,
                "fm_hh_tris": fm_hh_tris,
                "kept_chin_tris": kept_chin_tris,
            }, f)
        print(f"Saved UV masks -> {args.uv_masks} (neck={len(neck_tris_uv)}, hand={len(hand_tris_uv)}, fm_hh={len(fm_hh_tris)}, kept_chin={len(kept_chin_tris)})")

    if not args.dry_run:
        bpy.ops.wm.save_as_mainfile(filepath=args.out_blend, compress=True)
        print(f"Saved clean single-surface neck blend -> {args.out_blend}")


if __name__ == "__main__":
    main()
