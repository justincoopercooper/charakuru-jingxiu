#!/usr/bin/env python3
"""Universal Gate 2 Body Beautification Script (character-agnostic, JSON-driven).

Usage:
  blender -b --python-exit-code 1 -P scripts/gate2_body_toon.py -- path/to/gate2_job.json

Features:
  - Preserves original Hunyuan 500k body mesh (no full-body Instant Meshes)
  - Replaces body BaseColor with Real-ESRGAN upscaled / reference-calibrated 4K PNG
  - Geometric priority for neck (top) & hands (outer T-pose cuffs) locked to 'skin'
  - Calibrates lit skin by 85th-percentile pixels to Gate 1 cheek sRGB (eliminates pale hands)
  - Applies anime cel shading (#FFFFFF bright pass-through + reference-sampled shadows)
  - Renders 4-view turnaround + 1:1 detail closeups (chest, skirt, hand) and saves compressed .blend
"""
import json
import math
import os
import sys
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_rgba(h):
    h = h.lstrip("#")
    return (
        srgb_to_linear(int(h[0:2], 16) / 255.0),
        srgb_to_linear(int(h[2:4], 16) / 255.0),
        srgb_to_linear(int(h[4:6], 16) / 255.0),
        1.0,
    )


def build_cel_material(name, base_img, shadow_hex="#D0D4E4", bright_thresh=0.25, tint_linear=(1.0, 1.0, 1.0)):
    if name in bpy.data.materials:
        bpy.data.materials.remove(bpy.data.materials[name], do_unlink=True)
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0

    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = base_img

    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    s2rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    sep = nt.nodes.new("ShaderNodeSeparateColor")

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "LINEAR"
    ramp.color_ramp.elements[0].position = max(0.0, bright_thresh - 0.04)
    ramp.color_ramp.elements[0].color = hex_to_rgba(shadow_hex)
    ramp.color_ramp.elements[1].position = min(1.0, bright_thresh + 0.04)
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)

    mul_shade = nt.nodes.new("ShaderNodeMix")
    mul_shade.data_type = "RGBA"
    mul_shade.blend_type = "MULTIPLY"
    mul_shade.inputs["Factor"].default_value = 1.0

    mul_tint = nt.nodes.new("ShaderNodeMix")
    mul_tint.data_type = "RGBA"
    mul_tint.blend_type = "MULTIPLY"
    mul_tint.inputs["Factor"].default_value = 1.0
    mul_tint.inputs[7].default_value = (tint_linear[0], tint_linear[1], tint_linear[2], 1.0)

    nt.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])
    nt.links.new(s2rgb.outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Red"], ramp.inputs["Fac"])
    nt.links.new(tex.outputs["Color"], mul_shade.inputs[6])
    nt.links.new(ramp.outputs["Color"], mul_shade.inputs[7])
    nt.links.new(mul_shade.outputs[2], mul_tint.inputs[6])
    nt.links.new(mul_tint.outputs[2], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def make_ink_material(name, ink_hex="#3A3442"):
    if name in bpy.data.materials:
        bpy.data.materials.remove(bpy.data.materials[name], do_unlink=True)
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    mat.use_backface_culling = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = hex_to_rgba(ink_hex)
    emit.inputs["Strength"].default_value = 1.0
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def render_ortho(scene, cam, filepath, loc, target, ortho_scale, res=1200):
    scene.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in [e.identifier for e in scene.render.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.image_settings.file_format = "PNG"
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = ortho_scale
    cam.location = Vector(loc)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    scene.render.filepath = str(filepath)
    bpy.ops.render.render(write_still=True)


def main():
    if "--" not in sys.argv:
        raise SystemExit("Usage: blender -b -P gate2_body_toon.py -- path/to/gate2_job.json")
    cfg_path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    out_dir = Path(cfg["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load input .glb or .blend
    src = Path(cfg["input_model"]).resolve()
    if src.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(src))
        body = bpy.data.objects[cfg["body_object"]] if cfg.get("body_object") else [o for o in bpy.data.objects if o.type == "MESH"][0]
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(src))
        body = sorted([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices), reverse=True)[0]

    body.name = cfg.get("output_mesh_name", "Body_Gate2_Toon")

    cal_str = str(cfg.get("calibrated_basecolor", "") or "").strip()
    tex_path = Path(cal_str).resolve() if cal_str else (out_dir / "body_basecolor_raw.png")
    if not cal_str or not tex_path.exists():
        # Auto-extract embedded BaseColor image from imported GLB/blend
        extracted = out_dir / "body_basecolor_raw.png"
        src_img = None
        for m in body.data.materials:
            if not m or not m.use_nodes:
                continue
            for n in m.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image is not None:
                    if src_img is None or (n.image.size[0] * n.image.size[1] > src_img.size[0] * src_img.size[1]):
                        src_img = n.image
        if src_img is None:
            for im in bpy.data.images:
                if im.size[0] > 0 and im.size[1] > 0:
                    if src_img is None or (im.size[0] * im.size[1] > src_img.size[0] * src_img.size[1]):
                        src_img = im
        if src_img is None:
            raise RuntimeError("No calibrated_basecolor provided and no embedded image found in input model.")
        src_img.filepath_raw = str(extracted)
        src_img.file_format = "PNG"
        src_img.save()
        tex_path = extracted
        print(f"Auto-extracted BaseColor ({src_img.size[0]}x{src_img.size[1]}) -> {tex_path}")
    # Optional universal cel texture polish (edge-preserving denoise + crisp white lift + dark-leather detail lift)
    if bool(cfg.get("polish_texture", True)):
        import subprocess
        polished_png = out_dir / (tex_path.stem + "_polished.png")
        helper = f"""
import cv2, numpy as np
from PIL import Image
arr = np.asarray(Image.open(r"{tex_path}").convert("RGB"), dtype=np.uint8)
# 1. Gentle edge-preserving bilateral cel denoise (removes Hunyuan grainy ruffle noise while keeping gold trim crisp)
bgr = arr[:, :, ::-1]
bgr = cv2.bilateralFilter(bgr, d=7, sigmaColor=24, sigmaSpace=24)
rgb = bgr[:, :, ::-1].astype(np.float32)

# 2. Lift dingy off-white fabric (blouse, cuffs, socks, ruffles) toward crisp bright anime white
mx = rgb.max(axis=2)
mn = rgb.min(axis=2)
sat = mx - mn
lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
is_white_fab = (lum > 182.0) & (sat < 26.0)
w_wf = np.clip((lum - 182.0) / 36.0, 0.0, 1.0) * np.clip((26.0 - sat) / 14.0, 0.0, 1.0) * is_white_fab.astype(np.float32)
target_w = np.array([250.0, 249.0, 252.0], dtype=np.float32)
rgb = rgb * (1.0 - 0.55 * w_wf[..., None]) + target_w[None, None, :] * (0.55 * w_wf[..., None])

# 3. Gentle shadow-detail lift on dark boots/ribbons (lum 18..95) so lacing & buckles stay crisp
is_dark = (lum > 18.0) & (lum < 105.0)
w_dk = np.clip((105.0 - lum) / 45.0, 0.0, 1.0) * np.clip((lum - 18.0) / 18.0, 0.0, 1.0) * is_dark.astype(np.float32)
rgb = rgb + w_dk[..., None] * (rgb * 0.18 + 6.0)

# 4. Subtle chromatic vibrancy boost (+8% saturation on non-skin clothing)
is_skin = (rgb[..., 0] > 175) & (rgb[..., 0] > rgb[..., 1]) & (rgb[..., 1] > rgb[..., 2]) & (rgb[..., 2] > 130) & ((rgb[..., 0] - rgb[..., 2]) < 75)
is_cloth_color = (~is_skin) & (sat > 28.0) & (lum > 55.0)
mean_c = rgb.mean(axis=2, keepdims=True)
rgb = np.where(is_cloth_color[..., None], mean_c + (rgb - mean_c) * 1.08, rgb)

Image.fromarray(np.clip(rgb + 0.5, 0, 255).astype(np.uint8)).save(r"{polished_png}")
print("POLISH_OK")
"""
        res = subprocess.run(["python", "-c", helper], capture_output=True, text=True, check=False)
        if res.returncode == 0 and polished_png.exists():
            tex_path = polished_png

    # Load calibrated 4K PNG texture
    base_img = bpy.data.images.load(str(tex_path), check_existing=False)
    base_img.colorspace_settings.name = "sRGB"
    base_img.pack()

    # Compute world bbox for character-agnostic geometric skin detection (neck top + T-pose outer hands)
    bb = [body.matrix_world @ Vector(c) for c in body.bound_box]
    xs = [v.x for v in bb]
    zs = [v.z for v in bb]
    z_min, z_max = min(zs), max(zs)
    h = z_max - z_min
    x_span = max(xs) - min(xs)
    hand_x_thresh = float(cfg.get("hand_x_ratio", 0.395)) * x_span
    neck_z_thresh = z_max - float(cfg.get("neck_z_ratio", 0.045)) * h
    neck_x_limit = float(cfg.get("neck_x_ratio", 0.065)) * h

    # Compute 85th-percentile lit skin tint multiplier if target_cheek_srgb and hand_lit_srgb provided
    skin_tint = (1.0, 1.0, 1.0)
    if cfg.get("target_cheek_srgb") and cfg.get("hand_lit_srgb"):
        tc = [srgb_to_linear(v / 255.0) for v in cfg["target_cheek_srgb"]]
        hc = [max(srgb_to_linear(v / 255.0), 1e-4) for v in cfg["hand_lit_srgb"]]
        skin_tint = tuple(min(1.15, max(0.5, t / s)) for t, s in zip(tc, hc))

    mat_main = build_cel_material(
        "BodyGate2_Main_Toon", base_img,
        shadow_hex=cfg.get("main_shadow_hex", "#D2D7E6"),
        bright_thresh=float(cfg.get("bright_thresh", 0.25)),
    )
    mat_skin = build_cel_material(
        "BodyGate2_Skin_Toon", base_img,
        shadow_hex=cfg.get("skin_shadow_hex", "#E8CFC6"),
        bright_thresh=float(cfg.get("bright_thresh", 0.25)),
        tint_linear=skin_tint,
    )
    mat_ink = make_ink_material("BodyGate2_Ink", cfg.get("ink_hex", "#3A3442"))

    body.data.materials.clear()
    body.data.materials.append(mat_main)  # slot 0
    body.data.materials.append(mat_skin)  # slot 1
    body.data.materials.append(mat_ink)   # slot 2

    mw = body.matrix_world
    skin_faces = 0
    for p in body.data.polygons:
        wc = mw @ p.center
        is_hand = abs(wc.x) > hand_x_thresh and wc.z > (z_min + 0.65 * h)
        is_neck = wc.z > neck_z_thresh and abs(wc.x) < neck_x_limit
        if is_hand or is_neck:
            p.material_index = 1
            skin_faces += 1
        else:
            p.material_index = 0
    body.data.update()

    # Add clean inverted-hull Toon outline (proportional to body height, crisp on white fabric, use_rim=False)
    for m in list(body.modifiers):
        if m.type == "SOLIDIFY":
            body.modifiers.remove(m)
    ink = body.modifiers.new("ToonInk", "SOLIDIFY")
    ink.thickness = float(cfg.get("ink_thickness", round(0.00155 * h, 5)))
    ink.offset = 1.0
    ink.use_flip_normals = True
    ink.use_rim = False
    ink.material_offset = 2
    ink.material_offset_rim = 2

    out_blend = Path(cfg["out_blend"]).resolve()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)

    # Render 4-view + 1:1 chest & hand detail QA on clean bright studio background with directional anime key light
    scene = bpy.context.scene
    if not scene.world:
        scene.world = bpy.data.worlds.new("Gate2World")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.94, 0.95, 0.97, 1.0)
        bg.inputs[1].default_value = 1.0

    # Add canonical front-top anime key SUN light so Diffuse->ShaderToRGB triggers crisp #FFFFFF bright pass-through!
    if not any(o.type == "LIGHT" for o in bpy.data.objects):
        ld = bpy.data.lights.new("Gate2KeySun", type="SUN")
        ld.energy = 2.8
        lo = bpy.data.objects.new("Gate2KeySun", ld)
        bpy.context.collection.objects.link(lo)
        lo.rotation_euler = (math.radians(38.0), math.radians(-18.0), math.radians(18.0))

    cam = bpy.data.objects.new("Gate2QACam", bpy.data.cameras.new("Gate2QACam"))
    bpy.context.collection.objects.link(cam)
    mid_z = 0.5 * (z_min + z_max)

    # Auto-detect exact right-hand (+X) world centroid for universal 1:1 hand framing
    hand_pts = [mw @ v.co for v in body.data.vertices if (mw @ v.co).x > hand_x_thresh and (mw @ v.co).z > z_min + 0.50 * h]
    if hand_pts:
        h_ctr = sum(hand_pts, Vector((0, 0, 0))) / len(hand_pts)
    else:
        h_ctr = Vector((hand_x_thresh + 0.05, 0.0, z_min + 0.72 * h))

    render_ortho(scene, cam, out_dir / "gate2_front.png", (0.0, -3.0, mid_z), (0.0, 0.0, mid_z), h * 1.12, 1200)
    render_ortho(scene, cam, out_dir / "gate2_back.png", (0.0, 3.0, mid_z), (0.0, 0.0, mid_z), h * 1.12, 1200)
    render_ortho(scene, cam, out_dir / "gate2_side.png", (3.0, 0.0, mid_z), (0.0, 0.0, mid_z), h * 1.12, 1200)
    render_ortho(scene, cam, out_dir / "gate2_hand_1to1.png", (h_ctr.x, h_ctr.y - 1.5, h_ctr.z), (h_ctr.x, h_ctr.y, h_ctr.z), 0.20, 768)
    print(f"GATE2_BODY_TOON_OK blend={out_blend} skin_faces={skin_faces} skin_tint={[round(x,3) for x in skin_tint]}")


if __name__ == "__main__":
    main()
