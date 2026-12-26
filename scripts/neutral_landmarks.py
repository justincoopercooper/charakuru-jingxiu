"""Fit static identity landmarks in calibrated portrait space, not expressions."""
import json
from pathlib import Path
import sys

import numpy as np
from scipy.spatial.distance import cdist
from neutral_guard import guard


def field(points, weights, pairs, ipd, radius=.14):
    """Pairs: [model x,y, registered artwork x,y]. Units: orthographic pixels."""
    p, w, a = [np.asarray(v, float) for v in (points, weights, pairs)]
    if p.ndim != 2 or p.shape[1] != 3 or w.shape != (len(p),):
        raise ValueError("Expected Nx3 coordinates and per-vertex weights")
    if a.ndim != 2 or a.shape[1] != 4 or not 1 <= len(a) <= 128:
        raise ValueError("Use 1-128 pairs per independent region")
    if not all(np.isfinite(v).all() for v in (p,w,a,ipd,radius)) or ipd <= 0 or not 0 < radius <= .5:
        raise ValueError("Invalid coordinates or scale")
    if np.any((w < 0) | (w > 1)) or not w.any():
        raise ValueError("Use a nonempty, depth-aware [0,1] surface mask")
    src = a[:,:2]
    diff = a[:,2:] - src
    if np.unique(src,axis=0).shape != src.shape or np.linalg.norm(diff,axis=1).max() > .15*ipd:
        raise ValueError("Duplicate or excessive correction: recheck registration")
    def kernel(x):
        return np.exp(cdist(x,src,"sqeuclidean") * (-.5/(radius*ipd)**2))
    # Ridge regularization avoids oscillation at neighbouring landmarks.
    coeff = np.linalg.solve(kernel(src)+.025*np.eye(len(src)),diff)
    result = np.zeros_like(p)
    active = np.flatnonzero(w)
    for start in range(0,len(active),8192):
        ix = active[start:start+8192]
        result[ix,:2] = (kernel(p[ix,:2]) @ coeff)*w[ix,None]
    result[np.linalg.norm(result,axis=1)<1e-4*ipd] = 0
    return result


def candidates(points, triangles, delta, ipd, strengths=(.55,1.)):
    """Guard the combined field once. Always recheck after Blender quantization."""
    p, f = np.asarray(points,float), np.asarray(triangles)
    if not np.isfinite(ipd) or ipd<=0 or not strengths or not all(0 < v <= 1 for v in strengths):
        raise ValueError("Expected positive eye separation and strengths in (0,1]")
    if np.linalg.norm(delta,axis=1).max() > .16*ipd:
        raise ValueError("Combined displacement too large; check overlapping masks")
    d = guard(p,f,delta)
    active = (d!=0).any(1)
    if not active.any() or np.any(d[~np.any(delta,axis=1)]):
        raise ValueError("Empty adjustment or changed lock")
    local = f[active[f].any(1)]
    def normal(q):
        a,b,c=q[local].transpose(1,0,2)
        return np.cross(b-a,c-a)
    n0 = normal(p)
    before = np.linalg.norm(n0,axis=1)
    results = []
    for scale in strengths:
        n = normal(p+scale*d)
        size = np.linalg.norm(n,axis=1)
        ratio = size/before
        cosine = np.sum(n*n0,axis=1)/(before*size)
        if not (cosine.min()>.5 and ratio.min()>.35 and ratio.max()<2.3):
            raise ValueError("Unsafe candidate: inspect before rendering")
        results.append(dict(strength=scale, vertices=int(active.sum()), cosine=float(cosine.min()),
                            min_area_ratio=float(ratio.min()),max_area_ratio=float(ratio.max())))
    return d,results


def run(config):
    job = json.loads(config.read_text(encoding="utf-8-sig"))
    out = config.parent/job["out"]
    if out.exists():
        raise FileExistsError(out)
    ipd = float(job["ipd"])
    with np.load(config.parent/job["mesh"], allow_pickle=False) as mesh:
        p, f = mesh["points"], mesh["triangles"]
        lock = mesh["locked"]
        if lock.dtype.kind != "b" or lock.shape != (len(p),) or not lock.any():
            raise ValueError("Provide a nonempty boolean lock mask")
        delta = np.zeros_like(p, dtype=float)
        surface, picks = None, []
        for region in job["regions"]:
            if "seeds" in region:
                if "mask" in region or not 0 < region["reach"] <= .5:
                    raise ValueError("Use either a mask or seeds with reach in (0,.5]")
                if surface is None:
                    from neutral_surface import Surface
                    surface = Surface(p, f, lock)
                weights, hits = surface.mask(region["seeds"], ipd * region["reach"])
                picks.append(dict(region=len(picks), hits=hits, vertices=int(np.count_nonzero(weights))))
            else:
                weights = mesh[region["mask"]]
                picks.append(dict(mask=region["mask"]))
            if weights[lock].any():
                raise ValueError("Region includes locked vertices: " + region["mask"])
            delta += field(p, weights, region["pairs"], ipd, region.get("radius", .14))
        d, report = candidates(p, f, delta, ipd, job.get("strengths", [.55, 1.]))
        for region, pick in zip(job["regions"], picks):
            if "seeds" in region:
                pick["inspect_layers"] = surface.audit(region["seeds"], d, ipd)
    out.mkdir(parents=True, exist_ok=False)
    np.save(out/"delta.npy", d)
    (out/"report.json").write_text(json.dumps(dict(job=job, candidates=report, selections=picks),
                                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(report)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
