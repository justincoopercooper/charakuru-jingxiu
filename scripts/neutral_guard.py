"""Constrain a proposed static displacement, never change the mesh or UVs."""
import numpy as np
from scipy import sparse
import osqp


def guard(points, faces, delta, limit=.27):
    """Use a dense local index and include the fixed one-ring around movable points."""
    p, d = np.asarray(points, float), np.array(delta, dtype=float, copy=True)
    f = np.asarray(faces)
    if p.shape != d.shape or p.ndim != 2 or p.shape[1] != 3 or not 0 < limit <= .32:
        raise ValueError("Expected corresponding Nx3 arrays and a conservative limit")
    if f.ndim != 2 or f.shape[1] != 3 or f.dtype.kind not in "iu" or f.min()<0 or f.max()>=len(p):
        raise ValueError("Expected valid triangles")
    if not np.isfinite(p).all() or not np.isfinite(d).all():
        raise ValueError("Nonfinite input")
    active = np.any(d != 0, axis=1)
    if not active.any():
        return d
    tri = f[active[f].any(1)]
    if not np.isin(np.flatnonzero(active), tri).all():
        raise ValueError("Missing incident faces")
    a,b,c = p[tri].transpose(1,0,2)
    u,v = b-a,c-a
    length = np.linalg.norm(u,axis=1)
    area = np.linalg.norm(np.cross(u,v),axis=1)
    if np.any(area <= np.finfo(float).eps * np.max(length)**2):
        raise ValueError("Degenerate active triangle; inspect before moving")
    # Express each triangle's displacement derivatives in its tangent basis.
    a1 = np.array([-1.,1.,0.])/length[:,None]
    a2 = (np.array([-1.,0.,1.])-a1*((u*v).sum(1)/length)[:,None])*(length/area)[:,None]
    op = sparse.csr_matrix((np.stack([a1,a2],1).ravel(),np.tile(tri,(1,2)).ravel(),
                            np.arange(2*len(tri)+1)*3),shape=(2*len(tri),len(p)))[:,active]
    for i in range(3):
        target = d[active,i]
        # Solve only rows near the limit, then add newly affected neighbours.
        rows = np.abs(op@target) > limit
        for step in range(12):
            if not rows.any():
                break
            if step == 11:
                rows[:] = True
            m = op[rows].tocsc()
            bounds = np.full(m.shape[0],limit)
            solver = osqp.OSQP()
            solver.setup(P=sparse.eye(len(target),format="csc"),q=-target,A=m,
                         l=-bounds,u=bounds,verbose=False,eps_abs=.0002,eps_rel=.00001,max_iter=20000)
            res = solver.solve()
            if res.info.status != "solved":
                raise RuntimeError(res.info.status)
            d[active,i] = res.x
            extra = np.abs(op@res.x)>limit+.001
            if not extra.any():
                break
            rows |= extra
        else:
            raise RuntimeError("Displacement gradient exceeds limit")
    return d
