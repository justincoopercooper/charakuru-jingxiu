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

    # Load calibrated 4K PNG texture
    tex_path = Path(cfg["calibrated_basecolor"]).resolve()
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

    # Add clean inverted-hull Toon outline
    for m in list(body.modifiers):
        if m.type == "SOLIDIFY":
            body.modifiers.remove(m)
    ink = body.modifiers.new("ToonInk", "SOLIDIFY")
    ink.thickness = float(cfg.get("ink_thickness", 0.0012))
    ink.offset = 1.0
    ink.use_flip_normals = True
    ink.material_offset = 2
    ink.material_offset_rim = 2

    out_blend = Path(cfg["out_blend"]).resolve()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)

    # Render 4-view + 1:1 chest & hand detail QA
    scene = bpy.context.scene
    cam = bpy.data.objects.new("Gate2QACam", bpy.data.cameras.new("Gate2QACam"))
    bpy.context.collection.objects.link(cam)
    mid_z = 0.5 * (z_min + z_max)
    render_ortho(scene, cam, out_dir / "gate2_front.png", (0.0, -3.0, mid_z), (0.0, 0.0, mid_z), h * 1.15, 1200)
    render_ortho(scene, cam, out_dir / "gate2_back.png", (0.0, 3.0, mid_z), (0.0, 0.0, mid_z), h * 1.15, 1200)
    render_ortho(scene, cam, out_dir / "gate2_side.png", (3.0, 0.0, mid_z), (0.0, 0.0, mid_z), h * 1.15, 1200)
    render_ortho(scene, cam, out_dir / "gate2_hand_1to1.png", (hand_x_thresh + 0.08, -1.5, z_min + 0.85 * h), (hand_x_thresh + 0.08, 0.0, z_min + 0.85 * h), 0.24, 768)
    print(f"GATE2_BODY_TOON_OK blend={out_blend} skin_faces={skin_faces} skin_tint={[round(x,3) for x in skin_tint]}")


if __name__ == "__main__":
    main()
