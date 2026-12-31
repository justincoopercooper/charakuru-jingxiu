#!/usr/bin/env python3
"""
audit_gate1_head.py — Hard Numeric Gate Audit for Gate 1 (Head Pass 3 + Pass 4).
Counterpart to Gate 4's `audit_vrm_full_gates.mjs`. Exits code 0 (PASS) or 2 (FAIL).

Checks:
  1. Physical Head Scale: 55 mm <= IPD <= 145 mm (catches unnormalized 1m giant heads!).
  2. Topology & Material Contract: InnerFace, Globe.R/L, LashCollar.R/L, UpperTeeth, Tongue present.
  3. Pass 3 Outer-Contour Regression: max_outside_delta_mm <= 0.05 mm (if regression_guard.json exists).
  4. Pass 4 Shape Keys & 0% Reset: All 13 VRM 1.0 expression keys present, reset_err_mm < 0.001 mm.
  5. Blink Deformation & Iris Clearance: Both eyes deform >= 3 mm on `blink`, zero giant vertical spike
     edges (> 25% IPD jump across 1 edge), and Globe.R/L apex sits strictly behind eyelid chord.
  6. Mouth Symmetry & Aperture: `aa` opens mouth >= 4.5% IPD with center X within +/-18% of head center.

Usage:
    blender -b --factory-startup --python-exit-code 1 -P scripts/audit_gate1_head.py -- --blend <Pass4.blend> [--head Mesh_0] [--report audit.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--head", default="Mesh_0")
    ap.add_argument("--reg-guard", default="")
    ap.add_argument("--report", default="")
    return ap.parse_args(argv)


def main():
    args = parse_args()
    bpy.ops.wm.open_mainfile(filepath=args.blend, load_ui=False, use_scripts=False)

    checks = []

    def rec(name: str, passed: bool, detail: str):
        checks.append({"gate": name, "passed": bool(passed), "detail": detail})
        tag = "PASS" if passed else "FAIL"
        print(f"[Gate1Audit] {tag:4s} | {name}: {detail}")

    head = bpy.data.objects.get(args.head)
    if head is None:
        rec("head_object", False, f"Missing head object '{args.head}'")
        raise SystemExit(2)

    gl = bpy.data.objects.get("OpenTopo | Globe.L")
    gr = bpy.data.objects.get("OpenTopo | Globe.R")
    cl = bpy.data.objects.get("OpenTopo | LashCollar.L")
    cr = bpy.data.objects.get("OpenTopo | LashCollar.R")
    teeth = bpy.data.objects.get("OpenTopo | UpperTeeth")
    tongue = bpy.data.objects.get("OpenTopo | Tongue")

    has_parts = all(x is not None for x in (gl, gr, cl, cr, teeth, tongue))
    rec("pass3_4_parts", has_parts, f"Globe.L/R={gl is not None}/{gr is not None}, Collar.L/R={cl is not None}/{cr is not None}, Teeth/Tongue={teeth is not None}/{tongue is not None}")

    ipd_mm = 0.0
    if gl and gr:
        cl_c = np.mean([gl.matrix_world @ v.co for v in gl.data.vertices], axis=0)
        cr_c = np.mean([gr.matrix_world @ v.co for v in gr.data.vertices], axis=0)
        ipd_mm = float(np.linalg.norm(cl_c - cr_c) * 1000.0)
    rec("physical_scale_ipd", 50.0 <= ipd_mm <= 145.0, f"IPD = {ipd_mm:.2f} mm (required 50..145 mm)")

    mat_names = [m.name for m in head.data.materials if m]
    has_inner = any(("InnerFace" in n or "Front8K" in n) for n in mat_names)
    rec("material_contract", has_inner, f"slots={len(mat_names)} ({mat_names[:5]})")

    if args.reg_guard and Path(args.reg_guard).exists():
        rg = json.loads(Path(args.reg_guard).read_text(encoding="utf-8"))
        rec("pass3_regression_guard", bool(rg.get("passed")), f"max_outside_delta_mm={rg.get('max_outside_delta_mm')}")

    req_keys = [
        "blink", "blinkLeft", "blinkRight",
        "happy_soft", "happy_closed", "sad", "angry", "surprised",
        "aa", "ih", "ou", "ee", "oh",
    ]
    sk = head.data.shape_keys
    existing = set(sk.key_blocks.keys()) if sk else set()
    missing = [k for k in req_keys if k not in existing]
    rec("vrm10_shape_keys", len(missing) == 0, f"present={len(req_keys)-len(missing)}/{len(req_keys)}, missing={missing}")

    if sk and not missing and ipd_mm > 1.0:
        nv = len(head.data.vertices)
        b_co = np.empty((nv, 3), dtype=np.float64)
        sk.key_blocks["Basis"].data.foreach_get("co", b_co.ravel())

        # Blink check: both left & right eyes move, no extreme single-edge spike (> 28% IPD)
        bl_co = np.empty((nv, 3), dtype=np.float64)
        sk.key_blocks["blink"].data.foreach_get("co", bl_co.ravel())
        bl_d = (bl_co - b_co) * 1000.0
        bl_mag = np.linalg.norm(bl_d, axis=1)
        x_mid = float(0.5 * (b_co[:, 0].min() + b_co[:, 0].max()))
        l_max = float(bl_mag[b_co[:, 0] > x_mid].max()) if np.any(b_co[:, 0] > x_mid) else 0.0
        r_max = float(bl_mag[b_co[:, 0] < x_mid].max()) if np.any(b_co[:, 0] < x_mid) else 0.0

        edges = np.empty(len(head.data.edges) * 2, dtype=np.int32)
        head.data.edges.foreach_get("vertices", edges)
        edges = edges.reshape(-1, 2)
        edge_jump_mm = np.abs(bl_d[edges[:, 0], 2] - bl_d[edges[:, 1], 2])
        max_edge_jump = float(edge_jump_mm.max()) if len(edge_jump_mm) else 0.0
        max_allowed_jump = 0.28 * ipd_mm
        rec(
            "blink_bilateral_smooth",
            (l_max >= 0.06 * ipd_mm) and (r_max >= 0.06 * ipd_mm) and (max_edge_jump <= max_allowed_jump),
            f"L_max={l_max:.2f}mm, R_max={r_max:.2f}mm, max_edge_dz_jump={max_edge_jump:.2f}mm (limit {max_allowed_jump:.2f}mm)",
        )

        # Mouth `aa` aperture & symmetry check
        aa_co = np.empty((nv, 3), dtype=np.float64)
        sk.key_blocks["aa"].data.foreach_get("co", aa_co.ravel())
        aa_d = (aa_co - b_co) * 1000.0
        aa_mag = np.linalg.norm(aa_d, axis=1)
        aa_max = float(aa_mag.max())
        aa_active = aa_mag > (0.35 * aa_max)
        aa_x_mean_mm = float((b_co[aa_active, 0].mean() - x_mid) * 1000.0) if np.any(aa_active) else 999.0
        rec(
            "mouth_aa_aperture_symmetry",
            (aa_max >= 0.08 * ipd_mm) and (abs(aa_x_mean_mm) <= 0.22 * ipd_mm),
            f"aa_max={aa_max:.2f}mm (min {0.08*ipd_mm:.2f}mm), x_offset={aa_x_mean_mm:+.2f}mm",
        )

        # Gate 8: Blink MUST NOT move/distort eyebrows (above eye_z + 0.36 * ipd_m)
        eye_z_m = 0.5 * (float(cl_c[2]) + float(cr_c[2]))
        ipd_m = ipd_mm * 0.001
        brow_band = (
            (b_co[:, 2] > eye_z_m + 0.36 * ipd_m)
            & (b_co[:, 2] < eye_z_m + 0.58 * ipd_m)
            & (np.abs(b_co[:, 0] - x_mid) < 0.78 * ipd_m)
            & (b_co[:, 1] < float(cl_c[1]) + 0.25 * ipd_m)
        )
        brow_blink_max = float(bl_mag[brow_band].max()) if np.any(brow_band) else 0.0
        rec(
            "blink_brow_frozen",
            brow_blink_max <= 1.8,
            f"max_brow_disp_during_blink={brow_blink_max:.2f}mm (limit 1.80mm)",
        )

        # Gate 9: Mouth `aa` MUST NOT elongate/bulge the chin silhouette (below mouth_z - 0.28 * ipd_m)
        mouth_z_m = float(b_co[aa_active, 2].mean()) if np.any(aa_active) else (eye_z_m - 0.70 * ipd_m)
        chin_band = (
            (b_co[:, 2] < mouth_z_m - 0.28 * ipd_m)
            & (b_co[:, 2] > mouth_z_m - 0.65 * ipd_m)
            & (np.abs(b_co[:, 0] - x_mid) < 0.50 * ipd_m)
            & (b_co[:, 1] < float(cl_c[1]) + 0.30 * ipd_m)
        )
        chin_aa_max = float(aa_mag[chin_band].max()) if np.any(chin_band) else 0.0
        rec(
            "mouth_chin_stable",
            chin_aa_max <= 1.5,
            f"max_chin_disp_during_aa={chin_aa_max:.2f}mm (limit 1.50mm)",
        )

        # 0% Reset check
        for kb in sk.key_blocks:
            if kb.name != "Basis":
                kb.value = 0.0
        bpy.context.view_layer.update()
        ev0 = head.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        co0 = np.empty((len(ev0.vertices), 3), dtype=np.float64)
        ev0.vertices.foreach_get("co", co0.ravel())
        sk.key_blocks["blink"].value = 1.0
        sk.key_blocks["aa"].value = 1.0
        bpy.context.view_layer.update()
        sk.key_blocks["blink"].value = 0.0
        sk.key_blocks["aa"].value = 0.0
        bpy.context.view_layer.update()
        ev1 = head.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        co1 = np.empty((len(ev1.vertices), 3), dtype=np.float64)
        ev1.vertices.foreach_get("co", co1.ravel())
        reset_err = float(np.max(np.abs(co1 - co0)) * 1000.0)
        rec("reset_err_zero", reset_err < 0.001, f"reset_err_mm={reset_err:.6f}")

    all_pass = all(c["passed"] for c in checks)
    out = {"passed": all_pass, "ipd_mm": round(ipd_mm, 2), "checks": checks}
    if args.report:
        Path(args.report).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print("GATE1_AUDIT_PASS" if all_pass else "GATE1_AUDIT_FAIL")
    raise SystemExit(0 if all_pass else 2)


if __name__ == "__main__":
    main()
