"""Lightweight 3-second geometry regression guard (zero extra renders, zero audit bloat).

Compares a candidate .blend against an accepted base .blend and fails ONLY if vertices
OUTSIDE the authorized edit box moved by more than --max-outside-mm (default 0.5 mm).
Supports both same-topology edits (exact vertex delta) and local-retopo edits (KDTree surface check).

Usage:
    blender -b --factory-startup --python-exit-code 1 -P scripts/regression_guard.py -- \
        --base outputs/V5.blend --cand motion/New.blend --object "Head" \
        --allow-world-box xmin,ymin,zmin,xmax,ymax,zmax --max-outside-mm 0.5
"""
import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.kdtree import KDTree


def load_eval_world_verts(blend_path: Path, obj_name: str) -> np.ndarray:
    bpy.ops.wm.open_mainfile(filepath=str(blend_path), load_ui=False, use_scripts=False)
    obj = bpy.data.objects.get(obj_name)
    if obj is None or obj.type != "MESH":
        raise ValueError(f"Mesh object '{obj_name}' not found in {blend_path}")
    topo_mods = []
    for m in obj.modifiers:
        if m.type in {"SOLIDIFY", "SUBSURF", "MIRROR", "BEVEL", "DECIMATE", "REMESH", "TRIANGULATE", "WELD"}:
            topo_mods.append((m, m.show_viewport))
            m.show_viewport = False
    try:
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        ev = obj.evaluated_get(deps)
        me = ev.to_mesh()
        try:
            co = np.empty(len(me.vertices) * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            pts = co.reshape(-1, 3)
            mat = np.array(ev.matrix_world, dtype=np.float64)
            return pts @ mat[:3, :3].T + mat[:3, 3]
        finally:
            ev.to_mesh_clear()
    finally:
        for m, prev in topo_mods:
            m.show_viewport = prev


def parse_box(spec: str):
    if not spec:
        return None
    vals = [float(x.strip()) for x in spec.split(",")]
    if len(vals) != 6:
        raise ValueError("--allow-world-box must be 6 comma-separated floats: xmin,ymin,zmin,xmax,ymax,zmax")
    return vals


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--cand", required=True)
    ap.add_argument("--object", required=True)
    ap.add_argument("--allow-world-box", default="", help="Optional xmin,ymin,zmin,xmax,ymax,zmax allowed edit box")
    ap.add_argument("--max-outside-mm", type=float, default=0.5)
    ap.add_argument("--report", default="")
    args = ap.parse_args(argv)

    base_pts = load_eval_world_verts(Path(args.base).resolve(), args.object)
    cand_pts = load_eval_world_verts(Path(args.cand).resolve(), args.object)
    box = parse_box(args.allow_world_box)

    if box:
        x0, y0, z0, x1, y1, z1 = box
        outside = ~(
            (base_pts[:, 0] >= x0) & (base_pts[:, 0] <= x1)
            & (base_pts[:, 1] >= y0) & (base_pts[:, 1] <= y1)
            & (base_pts[:, 2] >= z0) & (base_pts[:, 2] <= z1)
        )
    else:
        outside = np.ones(len(base_pts), dtype=bool)

    if len(base_pts) == len(cand_pts):
        mode = "same_topology_exact"
        deltas_mm = np.linalg.norm(cand_pts[outside] - base_pts[outside], axis=1) * 1000.0
    else:
        mode = "changed_topology_kdtree"
        kd = KDTree(len(cand_pts))
        for i, p in enumerate(cand_pts):
            kd.insert(tuple(p), i)
        kd.balance()
        # Sample up to 40,000 outside vertices deterministically so check stays under ~3 seconds
        out_pts = base_pts[outside]
        step = max(1, len(out_pts) // 40000)
        sub = out_pts[::step]
        deltas_mm = np.array([kd.find(tuple(p))[2] * 1000.0 for p in sub], dtype=np.float64)

    max_mm = float(deltas_mm.max()) if len(deltas_mm) else 0.0
    p99_mm = float(np.percentile(deltas_mm, 99)) if len(deltas_mm) else 0.0
    moved_pct = float((deltas_mm > args.max_outside_mm).mean() * 100.0) if len(deltas_mm) else 0.0
    passed = max_mm <= args.max_outside_mm

    res = {
        "passed": passed,
        "mode": mode,
        "checked_outside_vertices": int(len(deltas_mm)),
        "max_outside_delta_mm": round(max_mm, 4),
        "p99_outside_delta_mm": round(p99_mm, 4),
        "pct_over_threshold": round(moved_pct, 3),
        "threshold_mm": args.max_outside_mm,
        "allow_world_box": box,
    }
    if args.report:
        rp = Path(args.report).resolve()
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    tag = "REGRESSION_GUARD_OK" if passed else "REGRESSION_GUARD_FAIL"
    print(f"{tag}: {json.dumps(res, ensure_ascii=False)}")
    if not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
