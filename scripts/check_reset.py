"""Read-only Blender shape-key probe. Run on a trusted working copy, never saves."""
import argparse
import json
import sys
from pathlib import Path
import bpy
import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument("--object", required=True)
parser.add_argument("--hold", action="append", default=[], help="Static key expected at 1")
parser.add_argument("--keys", nargs="+", required=True)
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
obj = bpy.context.scene.objects[args.object]
keys = obj.data.shape_keys
if not keys.use_relative or set(args.keys) & set(args.hold):
    raise ValueError("Need relative, non-overlapping controls")
controls = {key.name: key for key in keys.key_blocks[1:]}
initial = {name: key.value for name, key in controls.items()}
for name in args.keys + args.hold:
    if name not in controls:
        raise KeyError(name)
if any(abs(value - float(name in args.hold)) > 1e-6 for name, value in initial.items()):
    raise ValueError(f"Unexpected startup values: {initial}")

def sample():
    bpy.context.view_layer.update()
    mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    p = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get("co", p.ravel())
    if not np.isfinite(p).all():
        raise ValueError("Nonfinite geometry")
    return p

rest = sample()
report = {"object": obj.name, "initial": initial, "evaluated_vertices": len(rest),
          "units": "local Blender units", "samples": {}}
try:
    for name in args.keys:
        samples = []
        for weight in (0, .25, .5, .75, 1, .75, .5, .25, 0):
            controls[name].value = weight
            p = sample()
            if p.shape != rest.shape:
                raise ValueError("Evaluated topology size changed")
            peak = float(np.linalg.norm(p - rest, axis=1).max())
            if (weight == 0 and peak > 1e-6) or (weight > 0 and peak < 1e-7):
                raise ValueError((name, weight, peak))
            if any(abs(controls[h].value-1) > 1e-6 for h in args.hold):
                raise ValueError("Static correction changed")
            samples.append([weight, peak])
        report["samples"][name] = samples
finally:
    for name, value in initial.items():
        controls[name].value = value
    bpy.context.view_layer.update()
with args.report.open("x", encoding="utf-8") as stream:
    json.dump(report, stream, ensure_ascii=False, indent=2)
print("Checked isolated motion and reset:", len(report["samples"]))
