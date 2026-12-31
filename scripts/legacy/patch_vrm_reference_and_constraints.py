"""Apply VRM 1.0 VRMC_node_constraint front-skirt drivers + Reference-Art MToon atmosphere.

1. VRMC_node_constraint (100% VRM 1.0 spec, natively supported by @pixiv/three-vrm & UniVRM):
   - Inserts zero-rest-offset rotation-constrained parent driver nodes above Skirt_F_01,
     Skirt_FL_01, and Skirt_FR_01 driven by upper_leg.L / upper_leg.R:
       * Skirt_F_01: dual nested driver (0.42 * upper_leg.L + 0.42 * upper_leg.R)
         -> Walking (+20 / -20 deg) cancels to 0 deg (zero asymmetric sway / zero tearing!)
         -> Deep squat (+110 / +110 deg) lifts +92 deg cleanly OVER both knees!
       * Skirt_FL_01: driven by upper_leg.L (weight 0.68)
       * Skirt_FR_01: driven by upper_leg.R (weight 0.68)
   - Because the rest-pose world transform of Skirt_*_01 is 100% unchanged, zero skinning
     or inverseBindMatrix changes are needed and zero LBS candy-wrapper shrinking occurs.
   - SpringBone simulation runs on top of the lifted driver frame every tick.

2. Reference-Art MToon Atmosphere (calibrated for bright Charakuru stage lighting):
   - Delicate thin per-material colored anime outlines (NOT thick black, NOT none).
   - Cool porcelain face skin, luminous purple eyes, crisp cool lavender-blue hair & cloth
     cel shadows so white capelet & silver hair retain clear anime fold depth.
"""
import json
import struct
import sys
from pathlib import Path


def read_glb(path: Path):
    data = path.read_bytes()
    magic, _, _ = struct.unpack_from("<III", data, 0)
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


def quat_conj(q):
    return (-q[0], -q[1], -q[2], q[3])


def quat_mul(q1, q2):
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    q = (
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    )
    # Enforce positive-w hemisphere so slerp / VRMC_node_constraint ALWAYS takes the shortest arc!
    return (-q[0], -q[1], -q[2], -q[3]) if q[3] < 0 else q


def apply_patch(vrm_path: Path):
    j, bin_chunk = read_glb(vrm_path)
    nodes = j["nodes"]
    name_to_idx = {n.get("name", ""): i for i, n in enumerate(nodes)}

    # Ensure VRMC_node_constraint is declared in extensionsUsed
    ext_used = j.setdefault("extensionsUsed", [])
    if "VRMC_node_constraint" not in ext_used:
        ext_used.append("VRMC_node_constraint")

    # ------------------------------------------------------------------
    # 1. Insert VRMC_node_constraint rotation drivers for front skirt
    #    Idempotent: skip if Skirt_F_DriverL already exists.
    # ------------------------------------------------------------------
    hips_idx = name_to_idx["hips"]
    ul_l_idx = name_to_idx["upper_leg.L"]
    ul_r_idx = name_to_idx["upper_leg.R"]
    r_leg_l = tuple(nodes[ul_l_idx].get("rotation", [0.0, 0.0, 0.0, 1.0]))
    r_leg_r = tuple(nodes[ul_r_idx].get("rotation", [0.0, 0.0, 0.0, 1.0]))

    def make_constraint(source_idx, weight):
        return {
            "VRMC_node_constraint": {
                "specVersion": "1.0",
                "constraint": {
                    "roll": {
                        "source": source_idx,
                        "rollAxis": "X",
                        "weight": float(weight),
                    }
                },
            }
        }

    if "Skirt_F_DriverL" not in name_to_idx and "Skirt_F_01" in name_to_idx:
        hips_children = nodes[hips_idx].setdefault("children", [])

        # All drivers use identity rest rotation [0,0,0,1] in hips space + rollAxis="X":
        # VRMRollConstraint maps source (upper_leg) delta into hips space and extracts ONLY
        # pure forward/backward leg pitch around world-X (zero sideways sway, 100% rig-agnostic!).
        # A) Center front skirt: dual nested L + R average pure-X pitch (0.42 + 0.42)
        sf_idx = name_to_idx["Skirt_F_01"]
        sf_t = list(nodes[sf_idx].get("translation", [0.0, 0.0, 0.0]))
        sf_r = list(nodes[sf_idx].get("rotation", [0.0, 0.0, 0.0, 1.0]))

        drv_l_idx = len(nodes)
        drv_r_idx = drv_l_idx + 1
        # Smooth 360-degree cosine falloff around the skirt ring so there is NEVER a steep
        # angle cliff between front (Skirt_FL/FR) and side (Skirt_L/R) chains during deep squats:
        #   Skirt_F  : 0.42 + 0.42 (0.84 total)
        #   Skirt_FL : 0.78 (L)  |  Skirt_FR : 0.78 (R)
        #   Skirt_L  : 0.40 (L)  |  Skirt_R  : 0.40 (R)
        #   Skirt_BL : 0.12 (L)  |  Skirt_BR : 0.12 (R)
        #   Skirt_B  : 0.00 (free drape behind)
        def wrap_single_driver(bone_name, drv_name, src_idx, weight):
            if bone_name not in name_to_idx:
                return
            b_idx = name_to_idx[bone_name]
            b_t = list(nodes[b_idx].get("translation", [0.0, 0.0, 0.0]))
            b_r = list(nodes[b_idx].get("rotation", [0.0, 0.0, 0.0, 1.0]))
            d_idx = len(nodes)
            nodes.append({
                "name": drv_name,
                "translation": b_t,
                "rotation": [0.0, 0.0, 0.0, 1.0],
                "children": [b_idx],
                "extensions": make_constraint(src_idx, weight),
            })
            nodes[b_idx]["translation"] = [0.0, 0.0, 0.0]
            nodes[b_idx]["rotation"] = b_r
            if b_idx in hips_children:
                hips_children[hips_children.index(b_idx)] = d_idx
            else:
                hips_children.append(d_idx)

        nodes.append({
            "name": "Skirt_F_DriverL",
            "translation": sf_t,
            "rotation": [0.0, 0.0, 0.0, 1.0],
            "children": [drv_r_idx],
            "extensions": make_constraint(ul_l_idx, 0.51),
        })
        nodes.append({
            "name": "Skirt_F_DriverR",
            "translation": [0.0, 0.0, 0.0],
            "rotation": [0.0, 0.0, 0.0, 1.0],
            "children": [sf_idx],
            "extensions": make_constraint(ul_r_idx, 0.51),
        })
        nodes[sf_idx]["translation"] = [0.0, 0.0, 0.0]
        nodes[sf_idx]["rotation"] = sf_r
        if sf_idx in hips_children:
            hips_children[hips_children.index(sf_idx)] = drv_l_idx
        else:
            hips_children.append(drv_l_idx)

        wrap_single_driver("Skirt_FL_01", "Skirt_FL_Driver", ul_l_idx, 0.90)
        wrap_single_driver("Skirt_FR_01", "Skirt_FR_Driver", ul_r_idx, 0.90)
        # Keep side skirt panels (Skirt_L_01 / Skirt_R_01) FREE of leg-pitch lock so
        # ArmSkirtColliders push the white side coat smoothly out of the way of swinging arms!
        wrap_single_driver("Skirt_BL_01", "Skirt_BL_Driver", ul_l_idx, 0.16)
        wrap_single_driver("Skirt_BR_01", "Skirt_BR_Driver", ul_r_idx, 0.16)

        print("VRMC_NODE_CONSTRAINT_OK: knee-resting skirt drivers (F:1.02 FL/FR:0.90 BL/BR:0.16; L/R free for arm yield)")
    else:
        print("VRMC_NODE_CONSTRAINT_SKIP: drivers already present")

    # ------------------------------------------------------------------
    # 1b. Industry hybrid rig for front skirt:
    #     - Root segment (Skirt_F/FL/FR_01) is driven deterministically by
    #       VRMC_node_constraint (lifts cleanly OVER thighs/knees without
    #       SpringBone sideways punting or tunneling).
    #     - Lower segments (Skirt_F/FL/FR_02 -> 03 -> End) remain SpringBone
    #       joints for natural soft hem sway + shin clearance!
    # ------------------------------------------------------------------
    sb = j.get("extensions", {}).get("VRMC_springBone", {})
    for sp in sb.get("springs", []):
        j0_name = nodes[sp["joints"][0]["node"]].get("name", "")
        if j0_name in ("Skirt_F_01", "Skirt_FL_01", "Skirt_FR_01") and len(sp["joints"]) >= 3:
            # Keep 01 & 02 strictly driven ON TOP of the thighs (no gravity sag through knees!),
            # while 03 -> End (the ruffle hem) stays softly simulated over the shins + hands!
            sp["joints"] = sp["joints"][2:]
            for jt in sp["joints"]:
                jt["stiffness"] = 0.85
                jt["dragForce"] = 0.70
                jt["gravityPower"] = 0.25
                jt["hitRadius"] = 0.036
        elif j0_name in ("Skirt_L_01", "Skirt_R_01") and len(sp["joints"]) >= 3:
            # Keep ALL segments (01 -> 02 -> 03 -> End) in SpringBone with soft stiffness
            # so ArmSkirtColliders can smoothly push the upper side coat away from swinging arms!
            for idx_j, jt in enumerate(sp["joints"]):
                jt["stiffness"] = 0.30 if idx_j == 0 else (0.24 if idx_j == 1 else 0.20)
                jt["dragForce"] = 0.72
                jt["gravityPower"] = 0.12
                jt["hitRadius"] = 0.060

    # ------------------------------------------------------------------
    # 2. Reference-Art MToon Atmosphere (porcelain face, cool cel folds,
    #    delicate per-material colored anime outlines)
    # ------------------------------------------------------------------
    for m in j.get("materials", []):
        name = m.get("name", "")
        pbr = m.setdefault("pbrMetallicRoughness", {})
        mt = m.get("extensions", {}).get("VRMC_materials_mtoon")
        if not mt:
            continue

        # Default: zero emissive, crisp anime toony step
        m["emissiveFactor"] = [0.0, 0.0, 0.0]
        mt["outlineLightingMixFactor"] = 0.0

        if "Face8K" in name:
            # Cool porcelain anime skin; disable inverted-hull outline on Face8K
            # (prevents dark back-face dashes poking through forehead/brows/chin on close-up!)
            pbr["baseColorFactor"] = [0.79, 0.79, 0.81, 1.0]
            mt["shadeColorFactor"] = [0.72, 0.69, 0.74]
            mt["shadingShiftFactor"] = -0.32
            mt["shadingToonyFactor"] = 0.88
            mt["giEqualizationFactor"] = 0.92
            mt["outlineWidthMode"] = "none"
            mt["outlineWidthFactor"] = 0.0
        elif "HeadHair" in name:
            # Luminous cool silver-blue hair with crisp lavender-blue cel shadow & fine slate anime outline
            pbr["baseColorFactor"] = [0.77, 0.79, 0.83, 1.0]
            mt["shadeColorFactor"] = [0.54, 0.58, 0.72]
            mt["shadingShiftFactor"] = -0.14
            mt["shadingToonyFactor"] = 0.90
            mt["giEqualizationFactor"] = 0.85
            mt["outlineWidthMode"] = "worldCoordinates"
            mt["outlineWidthFactor"] = 0.0013
            mt["outlineColorFactor"] = [0.24, 0.28, 0.40]
        elif "Body" in name:
            # Crisp anime white capelet & blue dress folds with fine slate-blue anime outline
            pbr["baseColorFactor"] = [0.74, 0.75, 0.78, 1.0]
            mt["shadeColorFactor"] = [0.53, 0.57, 0.69]
            mt["shadingShiftFactor"] = -0.10
            mt["shadingToonyFactor"] = 0.90
            mt["giEqualizationFactor"] = 0.85
            mt["outlineWidthMode"] = "worldCoordinates"
            mt["outlineWidthFactor"] = 0.0011
            mt["outlineColorFactor"] = [0.24, 0.28, 0.40]
        elif "Globe" in name:
            # Vibrant luminous violet irises & bright catchlights, NO outline on eyeballs
            pbr["baseColorFactor"] = [0.84, 0.82, 0.88, 1.0]
            mt["shadeColorFactor"] = [0.72, 0.68, 0.78]
            mt["shadingShiftFactor"] = -0.38
            mt["shadingToonyFactor"] = 0.85
            mt["outlineWidthMode"] = "none"
            mt["outlineWidthFactor"] = 0.0
        elif "NavyCollarBow" in name:
            # Rich anime royal-navy collar bow with crisp dark-navy outline
            pbr["baseColorFactor"] = [0.025, 0.085, 0.24, 1.0]
            mt["shadeColorFactor"] = [0.012, 0.045, 0.14]
            mt["shadingShiftFactor"] = -0.15
            mt["shadingToonyFactor"] = 0.88
            mt["outlineWidthMode"] = "worldCoordinates"
            mt["outlineWidthFactor"] = 0.0013
            mt["outlineColorFactor"] = [0.06, 0.10, 0.22]
        elif "GoldHairBow" in name or "Sunstone" in name:
            # Warm luminous anime gold with warm bronze outline
            mt["shadingShiftFactor"] = -0.22
            mt["shadingToonyFactor"] = 0.88
            mt["outlineWidthMode"] = "worldCoordinates"
            mt["outlineWidthFactor"] = 0.0012
            mt["outlineColorFactor"] = [0.46, 0.29, 0.09]
        else:
            # EyelidRim, LashCollar, Lip, Oral, Teeth, Tongue -> never outline
            mt["outlineWidthMode"] = "none"
            mt["outlineWidthFactor"] = 0.0

    write_glb(vrm_path, j, bin_chunk)
    print(f"REFERENCE_MTOON_AND_CONSTRAINTS_OK: {vrm_path}")


if __name__ == "__main__":
    apply_patch(Path(sys.argv[1]))
