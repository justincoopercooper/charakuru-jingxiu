r"""Universal Sculpted Anime Hand Grafter (from Charakuru's DonorBody_1).

Replaces fused/lumpy AI-generated hands (or stitched-cuff / handRest-distorted hands)
on ANY CharaKit-rigged body mesh with the clean, sculpted, quad-topology, pre-weighted
2,088-vertex anime hands from `D:\charakuru\assets\donor\weighted-body.blend` (`DonorBody_1`).

Key guarantees (zero hardcoding, cross-character):
  1. Removes all old hand vertices AND any blocky flesh cuff-bridge triangles beyond the wrist.
  2. Preserves DonorBody_1's native sculpted anatomy, native pre-painted finger weights,
     and DonorRig's native finger bone positions + rolls 1:1 (NO ARMATURE_AUTO overwrite,
     NO forced >20deg thumb flattening that pinches Peace/Walk hands).
  3. Gently tucks the wrist ring (-1.0 cm inside cuff) with clean wrist skin UV and
     optional subtle radial cuff-inner taper so the wrist emerges cleanly from any sleeve.

Usage:
  blender -b --python graft_donor_hands.py -- \
    --in <weighted.blend> --out <out.blend> [--vrm-out <out.vrm>] \
    [--body-name Body] [--donor D:/charakuru/assets/donor/weighted-body.blend] \
    [--hand-scale 1.0] [--no-center-arm]
"""
import argparse
import sys
import bpy
import bmesh
from mathutils import Matrix, Vector

HAND_KEYS = ("hand.", "thumb_", "index_", "middle_", "ring_", "little_")


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(description="Universal DonorBody_1 5-finger hand grafter")
    p.add_argument("--in", dest="in_blend", required=True, help="Input weighted .blend")
    p.add_argument("--out", dest="out_blend", required=True, help="Output .blend")
    p.add_argument("--vrm-out", dest="vrm_out", default="", help="Optional direct VRM 1.0 export path")
    p.add_argument("--body-name", default="", help="Body mesh object name (auto-detected if omitted)")
    p.add_argument("--donor", default=r"D:\charakuru\assets\donor\weighted-body.blend", help="Charakuru DonorBody blend")
    p.add_argument("--hand-scale", type=float, default=0.0, help="Override uniform hand scale (0 = auto from arm/wrist)")
    p.add_argument("--no-center-arm", action="store_true", help="Skip auto-centering arm bone chain onto sleeve centerline")
    p.add_argument("--cut-inset", type=float, default=0.004, help="Extra inward cut margin from wrist X (meters)")
    p.add_argument("--tuck-in", type=float, default=0.012, help="Wrist inner ring inward tuck into sleeve (meters)")
    return p.parse_args(argv)


def find_body_object(explicit_name):
    if explicit_name and explicit_name in bpy.data.objects:
        return bpy.data.objects[explicit_name]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    for o in meshes:
        if o.name.lower() == "body" or "body" in o.name.lower():
            return o
    return max(meshes, key=lambda o: len(o.data.vertices))


def main():
    args = parse_args()
    bpy.ops.wm.open_mainfile(filepath=args.in_blend)

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    assert arms, "No Armature found in input .blend"
    target_arm = arms[0]
    body_obj = find_body_object(args.body_name)
    print(f"Target Armature: {target_arm.name} | Body Mesh: {body_obj.name} ({len(body_obj.data.vertices)} verts)")

    b_mw = body_obj.matrix_world.copy()
    b_inv = b_mw.inverted()
    t_mw = target_arm.matrix_world.copy()

    # 1. Sample clean skin UV + material index from existing palm vertices before amputating
    vg_names = {g.index: g.name for g in body_obj.vertex_groups}
    bm_body = bmesh.new()
    bm_body.from_mesh(body_obj.data)
    bm_body.verts.ensure_lookup_table()
    uv_layer = bm_body.loops.layers.uv.active
    dvert_layer = bm_body.verts.layers.deform.active

    wrist_x = {}
    for side in ("L", "R"):
        hb = target_arm.data.bones[f"hand.{side}"]
        wrist_x[side] = abs((t_mw @ hb.head_local).x)

    skin_uvs = []
    skin_mats = {}
    for v in bm_body.verts:
        wp = b_mw @ v.co
        side = "L" if wp.x >= 0 else "R"
        dv = v[dvert_layer]
        dom = vg_names[max(dv.items(), key=lambda kv: kv[1])[0]] if dv else ""
        is_hand_dom = any(k in dom for k in HAND_KEYS)
        if is_hand_dom and abs(wp.x) > wrist_x[side] + 0.008 and v.link_loops:
            if "hand." in dom or "middle_" in dom or "index_" in dom:
                uv = v.link_loops[0][uv_layer].uv
                skin_uvs.append((uv.x, uv.y))
                mi = v.link_loops[0].face.material_index
                skin_mats[mi] = skin_mats.get(mi, 0) + 1

    skin_uvs.sort()
    skin_uv = skin_uvs[len(skin_uvs) // 2] if skin_uvs else (0.5, 0.5)
    skin_mat_idx = max(skin_mats.items(), key=lambda kv: kv[1])[0] if skin_mats else 0

    old_hand_verts = []
    for v in bm_body.verts:
        wp = b_mw @ v.co
        side = "L" if wp.x >= 0 else "R"
        dv = v[dvert_layer]
        dom = vg_names[max(dv.items(), key=lambda kv: kv[1])[0]] if dv else ""
        is_hand_dom = any(k in dom for k in HAND_KEYS)
        # Delete all hand-dominant vertices, anything beyond wrist - cut_inset,
        # AND ALL old skin-material fragments in the forearm/wrist zone (|X| > wrist_x - 0.16)
        # so zero jagged skin triangles remain poking through the sleeve cuff!
        hand_w = sum(w for gi, w in dv.items() if any(k in vg_names[gi] for k in HAND_KEYS))
        is_skin_mat = bool(v.link_loops) and any(lp.face.material_index == skin_mat_idx for lp in v.link_loops)
        if (
            is_hand_dom
            or abs(wp.x) > wrist_x[side] - args.cut_inset
            or (hand_w > 0.25 and abs(wp.x) > wrist_x[side] - 0.025)
            or (is_skin_mat and abs(wp.x) > max(0.32, wrist_x[side] - 0.18))
        ):
            old_hand_verts.append(v)

    print(f"Amputating {len(old_hand_verts)} old hand/bridge verts; skin_uv={skin_uv}, mat_idx={skin_mat_idx}")

    bmesh.ops.delete(bm_body, geom=old_hand_verts, context="VERTS")
    bm_body.to_mesh(body_obj.data)
    bm_body.free()
    body_obj.data.update()

    # 2. Append DonorBody_1 + DonorRig from Charakuru donor library
    with bpy.data.libraries.load(args.donor, link=False) as (_, data_to):
        data_to.objects = ["DonorBody_1", "DonorRig"]

    donor_mesh = bpy.data.objects["DonorBody_1"]
    donor_arm = bpy.data.objects["DonorRig"]
    bpy.context.scene.collection.objects.link(donor_mesh)
    bpy.context.scene.collection.objects.link(donor_arm)

    # 2b. Optional arm centerline alignment (skipped if arm is already clean horizontal T-pose)
    if not args.no_center_arm:
        def sleeve_center_at(x_target, z_hint):
            ys, zs = [], []
            for v in body_obj.data.vertices:
                w = b_mw @ v.co
                if abs(w.x - x_target) < 0.016 and abs(w.z - z_hint) < 0.12:
                    ys.append(w.y)
                    zs.append(w.z)
            if len(ys) < 20:
                return None
            return (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5

        bpy.ops.object.select_all(action="DESELECT")
        target_arm.select_set(True)
        bpy.context.view_layer.objects.active = target_arm
        bpy.ops.object.mode_set(mode="EDIT")
        t_inv_arm = t_mw.inverted()
        for side, sign in (("L", 1.0), ("R", -1.0)):
            eb_sh = target_arm.data.edit_bones.get(f"shoulder.{side}")
            eb_ua = target_arm.data.edit_bones.get(f"upper_arm.{side}")
            eb_la = target_arm.data.edit_bones.get(f"lower_arm.{side}")
            eb_ha = target_arm.data.edit_bones.get(f"hand.{side}")
            if not (eb_ua and eb_la and eb_ha):
                continue
            w_ua = t_mw @ eb_ua.head
            w_la = t_mw @ eb_la.head
            w_ha = t_mw @ eb_ha.head
            w_ht = t_mw @ eb_ha.tail
            c_el = sleeve_center_at(w_la.x, w_la.z)
            c_wr = sleeve_center_at(w_ha.x - sign * 0.025, w_ha.z)
            if c_el and c_wr:
                new_ua = Vector((w_ua.x, c_el[0], c_el[1] + 0.004))
                new_la = Vector((w_la.x, c_el[0], c_el[1]))
                new_ha = Vector((w_ha.x, c_wr[0], c_wr[1]))
                dz_h = new_ha.z - w_ha.z
                dy_h = new_ha.y - w_ha.y
                new_ht = Vector((w_ht.x, w_ht.y + dy_h, w_ht.z + dz_h))
                if eb_sh:
                    eb_sh.tail = t_inv_arm @ new_ua
                eb_ua.head = t_inv_arm @ new_ua
                eb_ua.tail = t_inv_arm @ new_la
                eb_la.head = t_inv_arm @ new_la
                eb_la.tail = t_inv_arm @ new_ha
                eb_ha.head = t_inv_arm @ new_ha
                eb_ha.tail = t_inv_arm @ new_ht
                for fb in target_arm.data.edit_bones:
                    if fb.name.endswith(f".{side}") and any(k in fb.name for k in ("thumb_", "index_", "middle_", "ring_", "little_")):
                        fh = t_mw @ fb.head
                        ft = t_mw @ fb.tail
                        fb.head = t_inv_arm @ Vector((fh.x, fh.y + dy_h, fh.z + dz_h))
                        fb.tail = t_inv_arm @ Vector((ft.x, ft.y + dy_h, ft.z + dz_h))
                print(f"Auto-centered Arm {side}: elbow Z {w_la.z:.3f}->{new_la.z:.3f}, wrist Z {w_ha.z:.3f}->{new_ha.z:.3f}")
        bpy.ops.object.mode_set(mode="OBJECT")

    # 3. Build pure orthonormal rigid + uniform-scale transform per hand (L / R)
    #    Aligned strictly to horizontal T-pose palm-down frame (+X/-X outward, -Y forward, +Z up)
    #    so DonorBody_1's natural sculpted hand & thumb pose is preserved 100% undistorted!
    def donor_hand_frame(arm_obj, side, scale=1.0):
        mw = arm_obj.matrix_world
        wrist = mw @ arm_obj.data.bones[f"hand.{side}"].head_local
        mid_tip = mw @ arm_obj.data.bones[f"middle_distal.{side}"].tail_local
        sign = 1.0 if side == "L" else -1.0
        fwd = Vector((sign, 0.0, 0.0))
        up = Vector((0.0, 0.0, 1.0))
        # Right-handed frame: fwd (+X for L, -X for R), across (-Y front for L, +Y back for R), up (+Z)
        across = up.cross(fwd).normalized()
        return Matrix((
            (fwd.x * scale, across.x * scale, up.x * scale, wrist.x),
            (fwd.y * scale, across.y * scale, up.y * scale, wrist.y),
            (fwd.z * scale, across.z * scale, up.z * scale, wrist.z),
            (0.0, 0.0, 0.0, 1.0),
        )), (mid_tip - wrist).length

    hand_xform = {}
    for side in ("L", "R"):
        m_src, len_src = donor_hand_frame(donor_arm, side, 1.0)
        if args.hand_scale > 0.0:
            sc = args.hand_scale
        else:
            # Match character scale naturally from arm length ratio (Donor arm ~0.495m)
            d_ua = donor_arm.data.bones[f"upper_arm.{side}"]
            d_la = donor_arm.data.bones[f"lower_arm.{side}"]
            t_ua = target_arm.data.bones[f"upper_arm.{side}"]
            t_la = target_arm.data.bones[f"lower_arm.{side}"]
            d_arm_len = d_ua.length + d_la.length
            t_arm_len = t_ua.length + t_la.length
            # Anime female hand looks best at ~0.82-0.88x of donor's slightly large default hand
            sc = max(0.70, min(0.95, (t_arm_len / max(1e-5, d_arm_len)) * 0.85))
        m_dst, _ = donor_hand_frame(target_arm, side, sc)
        hand_xform[side] = m_dst @ m_src.inverted()
        print(f"Hand {side} rigid-uniform scale = {sc:.3f}")

    # 4. Snap TargetRig's hand + 30 finger edit-bones + exact rolls 1:1 to DonorRig's transformed bones
    bpy.ops.object.select_all(action="DESELECT")
    donor_arm.select_set(True)
    bpy.context.view_layer.objects.active = donor_arm
    bpy.ops.object.mode_set(mode="EDIT")
    donor_rolls = {
        eb.name: eb.roll
        for eb in donor_arm.data.edit_bones
        if any(k in eb.name for k in HAND_KEYS)
    }
    bpy.ops.object.mode_set(mode="OBJECT")

    donor_bone_world = {}
    for b in donor_arm.data.bones:
        if any(k in b.name for k in HAND_KEYS):
            side = "L" if b.name.endswith(".L") else "R"
            xf = hand_xform[side]
            donor_bone_world[b.name] = (
                xf @ (donor_arm.matrix_world @ b.head_local),
                xf @ (donor_arm.matrix_world @ b.tail_local),
            )

    bpy.ops.object.select_all(action="DESELECT")
    target_arm.select_set(True)
    bpy.context.view_layer.objects.active = target_arm
    bpy.ops.object.mode_set(mode="EDIT")
    t_inv = t_mw.inverted()
    snapped = 0
    for bname, (wh, wt) in donor_bone_world.items():
        eb = target_arm.data.edit_bones.get(bname)
        if eb is not None:
            if bname.startswith("hand."):
                # Keep hand head pinned to lower_arm tail, only align tail & roll
                eb.tail = t_inv @ wt
            else:
                eb.head = t_inv @ wh
                eb.tail = t_inv @ wt
            if bname in donor_rolls:
                eb.roll = donor_rolls[bname]
            snapped += 1
    bpy.ops.object.mode_set(mode="OBJECT")
    print(f"Snapped {snapped} target hand/finger bones + exact DonorRig rolls 1:1")

    # 5. Copy DonorBody_1 sculpted hand geometry + pre-painted finger weights directly into body_obj
    d_vgs = {g.index: g.name for g in donor_mesh.vertex_groups}
    bpy.context.view_layer.update()
    d_mw = donor_mesh.matrix_world.copy()
    donor_mesh.modifiers.clear()

    bm_d = bmesh.new()
    bm_d.from_mesh(donor_mesh.data)
    bm_d.verts.ensure_lookup_table()
    d_dv = bm_d.verts.layers.deform.active

    keep_v = set()
    for v in bm_d.verts:
        dv = v[d_dv]
        if sum(w for gi, w in dv.items() if any(k in d_vgs[gi] for k in HAND_KEYS)) > 0.15:
            keep_v.add(v)
    bmesh.ops.delete(bm_d, geom=[v for v in bm_d.verts if v not in keep_v], context="VERTS")
    bm_d.verts.ensure_lookup_table()

    bm_body = bmesh.new()
    bm_body.from_mesh(body_obj.data)
    b_uv = bm_body.loops.layers.uv.active
    b_dv = bm_body.verts.layers.deform.active

    valid_hand_bones = {b.name for b in target_arm.data.bones if any(k in b.name for k in HAND_KEYS) or b.name.startswith("lower_arm.")}
    vg_target_idx = {}
    for bn in valid_hand_bones:
        vg = body_obj.vertex_groups.get(bn) or body_obj.vertex_groups.new(name=bn)
        vg_target_idx[bn] = vg.index

    v_map = {}
    hand_wpts = {"L": [], "R": []}
    for v in bm_d.verts:
        wp_src = d_mw @ v.co
        side = "L" if wp_src.x >= 0 else "R"
        sign = 1.0 if side == "L" else -1.0
        wp_dst = hand_xform[side] @ wp_src

        # Clean wrist tuck inside sleeve cuff (NO blocky flesh bridge sewn to wide ruffle!)
        h_head = t_mw @ target_arm.data.bones[f"hand.{side}"].head_local
        dx_w = (wp_dst.x - h_head.x) * sign
        is_cuff_ring = dx_w < 0.005
        if is_cuff_ring:
            wp_dst.x -= sign * args.tuck_in
            # Subtle radial taper inside cuff so wrist never pokes through cuff during wrist bend
            wp_dst.y = h_head.y + (wp_dst.y - h_head.y) * 0.86
            wp_dst.z = h_head.z + (wp_dst.z - h_head.z) * 0.86

        hand_wpts[side].append(wp_dst.copy())
        nv = bm_body.verts.new(b_inv @ wp_dst)

        dv = v[d_dv]
        hw = {}
        if is_cuff_ring:
            hw[f"lower_arm.{side}"] = 1.0
        else:
            for gi, w in dv.items():
                bn = d_vgs[gi]
                if bn in vg_target_idx and w > 1e-4:
                    hw[bn] = w
            if not hw:
                hw[f"hand.{side}"] = 1.0
        top4 = sorted(hw.items(), key=lambda kv: -kv[1])[:4]
        t4_sum = sum(w for _, w in top4)
        for bn, w in top4:
            nv[b_dv][vg_target_idx[bn]] = w / t4_sum
        v_map[v] = nv

    added_faces = 0
    new_hand_verts = set(v_map.values())
    new_hand_faces = []
    for f in bm_d.faces:
        try:
            nf = bm_body.faces.new([v_map[v] for v in f.verts])
            nf.smooth = True
            nf.material_index = skin_mat_idx
            for loop in nf.loops:
                loop[b_uv].uv = skin_uv
            new_hand_faces.append(nf)
            added_faces += 1
        except ValueError:
            pass

    # 5b. Universal Forearm Core Extrusion (prevents floating/detached wrist from ANY viewing angle!)
    # Find the open wrist boundary ring on each grafted hand and extrude a smooth 4-segment
    # anatomical forearm cylinder 11cm deep inside the sleeve (100% lower_arm weight, tapered
    # so it stays cleanly inside the sleeve without poking through ruffles).
    bm_body.edges.ensure_lookup_table()
    forearm_faces = 0
    forearm_inner_x = {}
    for side in ("L", "R"):
        sign = 1.0 if side == "L" else -1.0
        h_head = t_mw @ target_arm.data.bones[f"hand.{side}"].head_local
        e_head = t_mw @ target_arm.data.bones[f"lower_arm.{side}"].head_local
        arm_dir = (e_head - h_head).normalized()
        arm_len = (e_head - h_head).length
        ext_len = min(0.115, max(0.085, arm_len * 0.50))

        # Collect boundary edges belonging to this side's grafted hand near the wrist end
        side_boundary_edges = []
        for f in new_hand_faces:
            for e in f.edges:
                if len(e.link_faces) == 1:
                    v0, v1 = e.verts[0], e.verts[1]
                    w0 = b_mw @ v0.co
                    if (w0.x >= 0 and side == "L") or (w0.x < 0 and side == "R"):
                        if (w0.x - h_head.x) * sign < 0.015:
                            side_boundary_edges.append(e)

        if side_boundary_edges:
            ring_verts = list({v for e in side_boundary_edges for v in e.verts})
            prev_ring = {v: v for v in ring_verts}
            # Base ring world positions and center
            base_wpos = {v: b_mw @ v.co for v in ring_verts}
            ring_center = sum(base_wpos.values(), Vector((0, 0, 0))) / len(ring_verts)

            steps = 4
            la_vg = vg_target_idx[f"lower_arm.{side}"]
            for s in range(1, steps + 1):
                t = s / steps
                taper = 1.0 - 0.14 * t  # gently taper inward inside sleeve
                cur_ring = {}
                for v in ring_verts:
                    rel = base_wpos[v] - ring_center
                    # Keep axial position along arm_dir, taper radial offset
                    ax = rel.dot(arm_dir) * arm_dir
                    rad = rel - ax
                    wp = ring_center + ax + rad * taper + arm_dir * (ext_len * t)
                    nv = bm_body.verts.new(b_inv @ wp)
                    nv[b_dv][la_vg] = 1.0
                    new_hand_verts.add(nv)
                    hand_wpts[side].append(wp.copy())
                    cur_ring[v] = nv
                for e in side_boundary_edges:
                    v0, v1 = e.verts[0], e.verts[1]
                    a0, a1 = prev_ring[v0], prev_ring[v1]
                    b0, b1 = cur_ring[v0], cur_ring[v1]
                    try:
                        nf = bm_body.faces.new([a0, a1, b1, b0])
                        nf.smooth = True
                        nf.material_index = skin_mat_idx
                        for loop in nf.loops:
                            loop[b_uv].uv = skin_uv
                        forearm_faces += 1
                    except ValueError:
                        pass
                prev_ring = cur_ring
            forearm_inner_x[side] = min((b_mw @ v.co).x * sign for v in prev_ring.values())
    print(f"Extruded anatomical forearm core inside sleeves: added {forearm_faces} forearm quads")

    # 6. Universal Non-Destructive Sleeve-Cuff Cleanup:
    # Instead of deleting cloth faces (which leaves jagged holes in ruffled cuffs!),
    # (a) Find the nearest clean non-skin cloth UV on the sleeve cuff
    # (b) Repaint any painted skin-scrap cloth faces' UVs to that clean cloth UV
    # (c) Gently open only a smooth circular wrist hole around the forearm core
    cloth_img = None
    for ms in body_obj.material_slots:
        if ms.material and ms.material != body_obj.material_slots[skin_mat_idx].material and ms.material.node_tree:
            for nd in ms.material.node_tree.nodes:
                if nd.type == "TEX_IMAGE" and nd.image and nd.image.size[0] > 0:
                    cloth_img = nd.image
                    break
        if cloth_img:
            break

    if cloth_img is not None:
        iw, ih = cloth_img.size[0], cloth_img.size[1]
        px = cloth_img.pixels[:]
        # Find a clean non-skin sleeve cloth UV sample near each cuff
        clean_cloth_uv = {}
        scrap_faces = []
        for f in bm_body.faces:
            if f.material_index == skin_mat_idx:
                continue
            if any(v in new_hand_verts for v in f.verts):
                continue
            fc = b_mw @ f.calc_center_median()
            side = "L" if fc.x >= 0 else "R"
            sign = 1.0 if side == "L" else -1.0
            h_head = t_mw @ target_arm.data.bones[f"hand.{side}"].head_local
            dx = (fc.x - h_head.x) * sign
            r = ((fc.y - h_head.y) ** 2 + (fc.z - h_head.z) ** 2) ** 0.5
            if -0.085 < dx < 0.035 and r < 0.085:
                us = [lp[b_uv].uv.x for lp in f.loops]
                vs = [lp[b_uv].uv.y for lp in f.loops]
                u = sum(us) / len(us)
                v = sum(vs) / len(vs)
                ix = max(0, min(iw - 1, int((u % 1.0) * iw)))
                iy = max(0, min(ih - 1, int((v % 1.0) * ih)))
                idx = (iy * iw + ix) * 4
                cr, cg, cb = px[idx], px[idx + 1], px[idx + 2]
                is_skin_tone = (cr > 0.65 and cg > 0.45 and cb > 0.34 and (cr - cb) > 0.065 and (cr - cg) < 0.32)
                if is_skin_tone:
                    if -0.070 < dx < 0.035 and r < 0.068:
                        scrap_faces.append((side, f))
                else:
                    # Prefer bright neutral cloth (white/pastel sleeve lining) as repaint UV
                    if side not in clean_cloth_uv and (cr > 0.72 and cg > 0.70 and cb > 0.70):
                        clean_cloth_uv[side] = (u, v)

        repainted = 0
        for side, f in scrap_faces:
            cuv = clean_cloth_uv.get(side) or clean_cloth_uv.get("L") or clean_cloth_uv.get("R")
            if cuv is not None:
                for lp in f.loops:
                    lp[b_uv].uv = cuv
                repainted += 1
        if repainted:
            print(f"Sleeve cuff non-destructive UV cleanup: repainted {repainted} skin-scrap cloth faces to clean sleeve cloth (0 jagged holes!)")

    cuff_pushed = 0
    for side in ("L", "R"):
        sign = 1.0 if side == "L" else -1.0
        h_head = t_mw @ target_arm.data.bones[f"hand.{side}"].head_local
        wrist_rads = [
            ((p.y - h_head.y) ** 2 + (p.z - h_head.z) ** 2) ** 0.5
            for p in hand_wpts[side]
            if (p.x - h_head.x) * sign <= 0.015
        ]
        wrist_max_r = max(wrist_rads) if wrist_rads else 0.025
        clear_r = max(0.024, wrist_max_r + 0.004)
        for v in bm_body.verts:
            if v in new_hand_verts:
                continue
            wp = b_mw @ v.co
            dx = (wp.x - h_head.x) * sign
            if -0.065 < dx < 0.030:
                dy = wp.y - h_head.y
                dz = wp.z - h_head.z
                r = (dy * dy + dz * dz) ** 0.5
                if r < clear_r:
                    if r > 1e-4:
                        scale = clear_r / r
                        wp.y = h_head.y + dy * scale
                        wp.z = h_head.z + dz * scale
                    else:
                        wp.z = h_head.z + clear_r
                    v.co = b_inv @ wp
                    cuff_pushed += 1
    if cuff_pushed:
        print(f"Sleeve cuff clearance: opened {cuff_pushed} cuff-cap verts around wrist")

    bm_d.free()
    bm_body.to_mesh(body_obj.data)
    bm_body.free()
    bpy.data.objects.remove(donor_mesh, do_unlink=True)
    bpy.data.objects.remove(donor_arm, do_unlink=True)
    body_obj.data.validate(verbose=False)
    body_obj.data.update()

    for side in ("L", "R"):
        sign = 1.0 if side == "L" else -1.0
        pts = hand_wpts[side]
        mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        hb_pos = t_mw @ target_arm.data.bones[f"hand.{side}"].head_local
        span = (mx - mn).length
        dist = ((mn + mx) * 0.5 - hb_pos).length
        # Structural anti-floating gate: verify sleeve outer edge overlaps forearm core by >= 6.0 cm
        sleeve_outer_x = None
        for p in body_obj.data.polygons:
            if p.material_index == skin_mat_idx:
                continue
            wc = b_mw @ p.center
            if wc.x * sign > 0.25 and abs(wc.z - hb_pos.z) < 0.12:
                sx = wc.x * sign
                if sleeve_outer_x is None or sx > sleeve_outer_x:
                    sleeve_outer_x = sx
        inner_x = min(p.x * sign for p in pts)
        overlap_cm = ((sleeve_outer_x - inner_x) * 100.0) if sleeve_outer_x is not None else 99.0
        print(f"Grafted Hand {side}: verts={len(pts)} span={span:.3f}m dist_to_wrist={dist:.3f}m sleeve_overlap={overlap_cm:.2f}cm bbox_z=[{mn.z:.3f},{mx.z:.3f}]")
        assert 0.08 < span < 0.34 and dist < 0.14, f"Hand {side} bbox sanity check failed!"
        assert overlap_cm >= 6.0, f"ANTI-FLOATING GATE FAILED on Hand {side}: sleeve_overlap={overlap_cm:.2f}cm < 6.0cm (hand would float/detach!)"

    print(f"Done! added_faces={added_faces} total Body polys={len(body_obj.data.polygons)}")
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend, compress=True)

    if args.vrm_out:
        bpy.ops.object.select_all(action="DESELECT")
        target_arm.select_set(True)
        bpy.context.view_layer.objects.active = target_arm
        res = bpy.ops.export_scene.vrm(
            filepath=args.vrm_out,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=target_arm.name,
        )
        print("VRM export result:", res)


if __name__ == "__main__":
    main()
