"""Pick visible triangles in an orthographic portrait, then feather along mesh edges."""
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra


class Surface:
    def __init__(self, points, triangles, locked):
        p, f = np.asarray(points, float), np.asarray(triangles)
        lock = np.asarray(locked)
        if p.ndim != 2 or p.shape[1] != 3 or not np.isfinite(p).all():
            raise ValueError("Expected finite XYZ with larger Z closer to camera")
        if (f.ndim != 2 or f.shape[1] != 3 or not f.size or f.dtype.kind not in 'iu'
                or f.min() < 0 or f.max() >= len(p)):
            raise ValueError("Invalid triangle indices")
        if lock.dtype.kind != 'b' or lock.shape != (len(p),) or not lock.any():
            raise ValueError("Expected explicit boolean protection")
        self.p, self.f, self.lock = p, f, lock
        xy = p[f, :2]
        self.lo, self.hi = xy.min(1), xy.max(1)
        a, b = f.ravel(), np.roll(f, 1, axis=1).ravel()
        keep = ~(lock[a] | lock[b])
        a, b = a[keep], b[keep]
        # Deduplicate shared edges before assigning lengths. Never weld the mesh.
        graph = csr_matrix((np.ones(len(a)), (a,b)), shape=(len(p),len(p)))
        graph = graph.maximum(graph.T).tocsr()
        row = np.repeat(np.arange(len(p)), np.diff(graph.indptr))
        graph.data[:] = np.linalg.norm(p[row]-p[graph.indices], axis=1)
        self.graph = graph

    def layers(self, x, y):
        lo, hi = self.lo, self.hi
        ix = np.flatnonzero((lo[:,0]<=x)&(hi[:,0]>=x)&(lo[:,1]<=y)&(hi[:,1]>=y))
        tri = self.p[self.f[ix]]
        m = np.concatenate((tri[:,:,:2],np.ones((len(ix),3,1))),axis=2).transpose(0,2,1)
        ok = abs(np.linalg.det(m)) > 1e-10
        ix, tri = ix[ok], tri[ok]
        weights = np.linalg.inv(m[ok]) @ [x,y,1.]
        valid = np.flatnonzero(weights.min(1) >= -1e-7)
        if not valid.size:
            raise ValueError(f"No surface at {(x,y)}")
        depth = (weights*tri[:,:,2]).sum(1)
        return [(int(ix[i]), weights[i], float(depth[i]))
                for i in valid[np.argsort(-depth[valid])]]

    def hit(self, x, y):
        return self.layers(x,y)[0]

    def audit(self, seeds, delta, ipd):
        """Flag divergent motion beneath picks, not necessarily a defect (e.g. hair)."""
        result = []
        for x, y in seeds:
            layers = self.layers(x,y)
            front = layers[0][2]
            moves = []
            for face, w, z in layers:
                if front-z > .15*ipd:
                    break
                shift = w @ delta[self.f[face],:2]
                moves.append(dict(face=face,depth=z,shift=shift.tolist()))
            gap = float(np.linalg.norm(np.array([m["shift"] for m in moves])-moves[0]["shift"],axis=1).max())
            if gap > .01*ipd:
                result.append(dict(x=x,y=y,gap_px=gap,layers=moves))
        return result

    def mask(self, seeds, radius):
        if not len(seeds) or not np.isfinite(radius) or radius <= 0:
            raise ValueError("Provide visible seeds and positive surface radius")
        indices, hits = [], []
        for x, y in seeds:
            face, w, z = self.hit(x,y)
            corners = self.f[face]
            if self.lock[corners].any():
                raise ValueError(f"Seed touches protected surface at {(x,y)}")
            idx = int(corners[w.argmax()])
            indices.append(idx)
            hits.append(dict(x=x,y=y,depth=z,face=face,vertex=idx))
        dist = dijkstra(self.graph, indices=np.unique(indices), min_only=True, limit=radius)
        u = np.clip((1-dist/radius)/.8,0,1)
        return u*u*(3-2*u), hits
