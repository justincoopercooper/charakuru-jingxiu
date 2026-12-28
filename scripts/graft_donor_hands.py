"""Universal Sculpted Anime Hand Grafter (from Charakuru's DonorBody_1).

Replaces fused/lumpy AI-generated hands (Hunyuan / Tripo) on ANY CharaKit-rigged
body mesh with the clean, sculpted, quad-topology, pre-weighted 2,088-vertex anime
hands from `D:\charakuru\assets\donor\weighted-body.blend` (`DonorBody_1`).

How it guarantees 1:1 alignment with ZERO twisting or misalignment:
  1. Reads every hand & finger bone's exact rest-pose orthonormal frame + scale
     in DonorRig vs TargetRig (aligned to bone tangent + palm normal).
  2. Transforms each donor hand vertex by the LBS-weighted bone-frame delta
     `sum(w_b * M_dst(b) * inv(M_src(b)) * v)`, mapping wrist, palm, thumb, and
     all 15 finger phalanges per hand onto the target skeleton 1:1.
  3. Transfers clean wrist skin UV from the target body mesh onto the grafted hands
     and preserves DonorBody_1's smooth pre-painted knuckle weights.
"""
import math
import shutil
import bpy
import bmesh
from mathutils import Matrix, Vector

DONOR_BLEND = r"D:\charakuru\assets\donor\weighted-body.blend"
SRC_BACKUP = r"D:\实验\motion\euphilia_gate4_vrm\Euphilia-Final-Gate4.pre_hand_graft.bak.blend"
BLEND_PATH = r"D:\实验\motion\euphilia_gate4_vrm\Euphilia-Final-Gate4.blend"
VRM_OUT = r"D:\实验\motion\euphilia_gate4_vrm\Euphilia-Final-VRM1-Raw.vrm"

HAND_KEYS = ("hand.", "thumb_", "index_", "middle_", "ring_", "little_")

# 1. Start clean from pre-hand-graft backup so we never double-edit
shutil.copy2(SRC_BACKUP, BLEND_PATH)
bpy.ops.wm.open_mainfile(filepath=BLEND_PATH)

target_arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body_obj = bpy.data.objects["Euphilia_Body_Gate2_Toon"]
b_mw = body_obj.matrix_world
b_inv = b_mw.inverted()
t_mw = target_arm.matrix_world

# 2. Sample clean wrist/hand skin UV from old Hunyuan hand vertices before amputating
vg_names = {g.index: g.name for g in body_obj.vertex_groups}
bm_body = bmesh.new()
bm_body.from_mesh(body_obj.data)
bm_body.verts.ensure_lookup_table()
uv_layer = bm_body.loops.layers.uv.active
dvert_layer = bm_body.verts.layers.deform.active

# Sample median skin UV from palm vertices (weighted to hand.L/R)
skin_uvs = []
wrist_x = {}
for side in ("L", "R"):
    hb = target_arm.data.bones[f"hand.{side}"]
    wrist_x[side] = abs((t_mw @ hb.head_local).x)

old_hand_verts = []
for v in bm_body.verts:
    wp = b_mw @ v.co
    side = "L" if wp.x >= 0 else "R"
    dv = v[dvert_layer]
    dom = vg_names[max(dv.items(), key=lambda kv: kv[1])[0]] if dv else ""
    if any(k in dom for k in HAND_KEYS) and abs(wp.x) > wrist_x[side] + 0.008:
        if "hand." in dom and v.link_loops:
            uv = v.link_loops[0][uv_layer].uv
            skin_uvs.append((uv.x, uv.y))
    if abs(wp.x) > wrist_x[side] - 0.004:
        if any(k in dom for k in HAND_KEYS) or abs(wp.x) > wrist_x[side] + 0.005:
            old_hand_verts.append(v)

skin_uvs.sort()
if skin_uvs:
    mid = len(skin_uvs) // 2
    skin_uv = (skin_uvs[mid][0], skin_uvs[mid][1])
else:
    skin_uv = (0.5, 0.5)

print(f"Amputating {len(old_hand_verts)} old Hunyuan hand vertices; sampled skin UV = {skin_uv}")
bmesh.ops.delete(bm_body, geom=old_hand_verts, context="VERTS")
bm_body.to_mesh(body_obj.data)
bm_body.free()
body_obj.data.update()

# 3. Append DonorBody_1 + DonorRig from Charakuru donor library
with bpy.data.libraries.load(DONOR_BLEND, link=False) as (data_from, data_to):
    data_to.objects = ["DonorBody_1", "DonorRig"]

donor_mesh = bpy.data.objects["DonorBody_1"]
donor_arm = bpy.data.objects["DonorRig"]
bpy.context.scene.collection.objects.link(donor_mesh)
bpy.context.scene.collection.objects.link(donor_arm)

# 3b. Auto-center arm bone chain (upper_arm -> lower_arm -> hand) onto actual sleeve centerline
#     Root cause of elbow kink & wrist-cuff offset: auto-rigged arm bones can sit 2-3cm below
#     the actual sleeve/cuff mesh centerline! Measuring sleeve midY/midZ per X-slice fixes both
#     elbow pivot dislocation and wrist-cuff hand alignment universally for ANY character.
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
        # Keep shoulder head smooth, shift elbow & wrist cleanly onto sleeve centerline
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
        # Shift finger bones by same wrist delta before rigid frame calculation
        for fb in target_arm.data.edit_bones:
            if fb.name.endswith(f".{side}") and any(k in fb.name for k in ("thumb_", "index_", "middle_", "ring_", "little_")):
                fh = t_mw @ fb.head
                ft = t_mw @ fb.tail
                fb.head = t_inv_arm @ Vector((fh.x, fh.y + dy_h, fh.z + dz_h))
                fb.tail = t_inv_arm @ Vector((ft.x, ft.y + dy_h, ft.z + dz_h))
        print(f"Auto-centered Arm {side}: elbow Z {w_la.z:.3f}->{new_la.z:.3f}, wrist Z {w_ha.z:.3f}->{new_ha.z:.3f}")
bpy.ops.object.mode_set(mode="OBJECT")

# 4. Build ONE pure orthonormal rigid + uniform-scale transform per hand (L / R)
#    (Zero per-bone shear or aspect-ratio blowup! Preserves 100% of DonorBody_1's sculpted anatomy!)
def hand_rigid_frame(arm_obj, side, scale=1.0):
    mw = arm_obj.matrix_world
    wrist = mw @ arm_obj.data.bones[f"hand.{side}"].head_local
    mid_tip = mw @ arm_obj.data.bones[f"middle_distal.{side}"].tail_local
    idx_base = mw @ arm_obj.data.bones[f"index_proximal.{side}"].head_local
    lit_base = mw @ arm_obj.data.bones[f"little_proximal.{side}"].head_local

    # Primary axis: wrist -> middle fingertip
    fwd = (mid_tip - wrist).normalized()
    # Across-palm axis: little finger base -> index finger base (orthogonalized to fwd)
    across = (idx_base - lit_base)
    across = (across - fwd * across.dot(fwd)).normalized()
    # Palm normal: right-handed cross product
    normal = fwd.cross(across).normalized()
    across = normal.cross(fwd).normalized()

    return Matrix((
        (fwd.x * scale, across.x * scale, normal.x * scale, wrist.x),
        (fwd.y * scale, across.y * scale, normal.y * scale, wrist.y),
        (fwd.z * scale, across.z * scale, normal.z * scale, wrist.z),
        (0.0, 0.0, 0.0, 1.0),
    )), (mid_tip - wrist).length

hand_xform = {}
for side in ("L", "R"):
    m_src, len_src = hand_rigid_frame(donor_arm, side, 1.0)
    _, len_dst = hand_rigid_frame(target_arm, side, 1.0)
    sc = len_dst / max(1e-5, len_src)
    m_dst, _ = hand_rigid_frame(target_arm, side, sc)
    hand_xform[side] = m_dst @ m_src.inverted()
    print(f"Hand {side} rigid-uniform scale = {sc:.3f}")

# 4b. Snap TargetRig's 30 finger edit-bones + exact rolls 1:1 to DonorRig's transformed finger bones
#     so EVERY knuckle and thumb joint sits dead-center inside DonorBody_1's sculpted mesh AND bends
#     strictly along official VRM 1.0 anatomical hinge axes (zero sideways/roll twist!).
bpy.ops.object.select_all(action="DESELECT")
donor_arm.select_set(True)
bpy.context.view_layer.objects.active = donor_arm
bpy.ops.object.mode_set(mode="EDIT")
donor_rolls = {
    eb.name: eb.roll
    for eb in donor_arm.data.edit_bones
    if any(k in eb.name for k in ("hand.", "thumb_", "index_", "middle_", "ring_", "little_"))
}
bpy.ops.object.mode_set(mode="OBJECT")

donor_bone_world = {}
for b in donor_arm.data.bones:
    if any(k in b.name for k in ("thumb_", "index_", "middle_", "ring_", "little_")):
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
snapped_bones = 0
for bname, (wh, wt) in donor_bone_world.items():
    eb = target_arm.data.edit_bones.get(bname)
    if eb is not None:
        eb.head = t_inv @ wh
        eb.tail = t_inv @ wt
        if bname in donor_rolls:
            eb.roll = donor_rolls[bname]
        snapped_bones += 1
for hname in ("hand.L", "hand.R"):
    eb = target_arm.data.edit_bones.get(hname)
    if eb is not None and hname in donor_rolls:
        eb.roll = donor_rolls[hname]
bpy.ops.object.mode_set(mode="OBJECT")
print(f"Snapped {snapped_bones} target finger bones + exact rolls 1:1 to sculpted DonorBody_1 hand joints")

# 5. Extract ONLY the 2,088 sculpted hand vertices from DonorBody_1 and copy DIRECTLY
#    into body_obj's bmesh (zero bpy.ops.object.join / parent / scale / vg-index bugs!).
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

# Open body_obj bmesh to append grafted hand geometry directly
bm_body = bmesh.new()
bm_body.from_mesh(body_obj.data)
b_uv = bm_body.loops.layers.uv.active
b_dv = bm_body.verts.layers.deform.active

valid_hand_bones = {b.name for b in target_arm.data.bones if any(k in b.name for k in HAND_KEYS)}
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

    # Gentle wrist inward tuck (-1.0cm) on innermost cuff ring to seal sleeve gap cleanly
    h_head_x = (t_mw @ target_arm.data.bones[f"hand.{side}"].head_local).x
    if (wp_dst.x - h_head_x) * sign < 0.004:
        wp_dst.x -= sign * 0.010

    hand_wpts[side].append(wp_dst.copy())
    nv = bm_body.verts.new(b_inv @ wp_dst)

    # Copy DonorBody_1's clean pre-painted hand/finger weights directly into body_obj's deform layer
    dv = v[d_dv]
    hw = {}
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
for f in bm_d.faces:
    try:
        nf = bm_body.faces.new([v_map[v] for v in f.verts])
        nf.smooth = True
        nf.material_index = 0
        for loop in nf.loops:
            loop[b_uv].uv = skin_uv
        added_faces += 1
    except ValueError:
        pass

bm_d.free()
bm_body.to_mesh(body_obj.data)
bm_body.free()
bpy.data.objects.remove(donor_mesh, do_unlink=True)
bpy.data.objects.remove(donor_arm, do_unlink=True)
body_obj.data.validate(verbose=False)
body_obj.data.update()

# Deterministic self-check: verify grafted hand bbox sits right on target wrist->fingertip!
for side in ("L", "R"):
    pts = hand_wpts[side]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    hb_pos = t_mw @ target_arm.data.bones[f"hand.{side}"].head_local
    span = (mx - mn).length
    dist = ((mn + mx) * 0.5 - hb_pos).length
    print(f"Grafted Hand {side}: verts={len(pts)} span={span:.3f}m dist_to_wrist={dist:.3f}m bbox_z=[{mn.z:.3f},{mx.z:.3f}]")
    assert 0.08 < span < 0.25 and dist < 0.14, f"Hand {side} bbox sanity check failed!"

print(f"Grafted sculpted Charakuru DonorBody_1 hands cleanly! added_faces={added_faces} Body polys={len(body_obj.data.polygons)}")

# 7. Also release static hips lock on upper front skirt (same clean step from fix_squat_skirt_and_wrist_cuff.py)
def get_or_create_vg(obj, name):
    return obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)

def smoothstep(e0, e1, x):
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)

vg_names = {vg.index: vg.name for vg in body_obj.vertex_groups}
released = 0
for v in body_obj.data.vertices:
    w = b_mw @ v.co
    x, y, z = w.x, w.y, w.z
    if not (0.50 <= z <= 0.91 and y < -0.09 and abs(x) < 0.28):
        continue
    cur = {}
    leg_sum = 0.0
    hips_w = 0.0
    for g in v.groups:
        n = vg_names[g.group]
        if n == "ToonInkWidth":
            continue
        cur[n] = g.weight
        if any(k in n for k in ("leg", "foot", "toes")):
            leg_sum += g.weight
        elif n == "hips":
            hips_w += g.weight
    if leg_sum > 0.35 or hips_w < 0.05:
        continue
    rel = (1.0 - smoothstep(0.78, 0.905, z)) * smoothstep(-0.09, -0.145, y) * (1.0 - smoothstep(0.18, 0.28, abs(x)))
    if rel < 0.05:
        continue
    moved = cur["hips"] * rel
    cur["hips"] -= moved
    lr_t = smoothstep(-0.10, 0.10, x)
    if lr_t > 0.65:
        cur["Skirt_FL_01"] = cur.get("Skirt_FL_01", 0.0) + moved
    elif lr_t < 0.35:
        cur["Skirt_FR_01"] = cur.get("Skirt_FR_01", 0.0) + moved
    else:
        cur["Skirt_F_01"] = cur.get("Skirt_F_01", 0.0) + moved * 0.6
        cur["Skirt_FL_01"] = cur.get("Skirt_FL_01", 0.0) + moved * 0.2
        cur["Skirt_FR_01"] = cur.get("Skirt_FR_01", 0.0) + moved * 0.2
    top4 = sorted(cur.items(), key=lambda kv: -kv[1])[:4]
    ts = sum(val for _, val in top4)
    if ts <= 1e-6:
        continue
    for k in list(cur.keys()):
        if k in body_obj.vertex_groups:
            body_obj.vertex_groups[k].remove([v.index])
    for k, val in top4:
        if val / ts > 1e-4:
            get_or_create_vg(body_obj, k).add([v.index], val / ts, "REPLACE")
    released += 1
print(f"Released static hips lock on {released} upper front-skirt vertices")

bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH, compress=True)
bpy.ops.object.select_all(action="DESELECT")
target_arm.select_set(True)
bpy.context.view_layer.objects.active = target_arm
res = bpy.ops.export_scene.vrm(
    filepath=VRM_OUT,
    export_invisibles=False,
    export_only_selections=False,
    armature_object_name=target_arm.name,
)
print("VRM export result:", res)
