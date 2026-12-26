"""Cache unique texel-to-triangle hits, independent of character and paint style."""
from pathlib import Path
import hashlib
import numpy as np


def lookup(cache, uv, size, selected):
    """uv: all triangles sharing an atlas, per corner, top-origin. size: (W,H)."""
    uv = np.ascontiguousarray(uv, dtype=np.float64)
    selected = np.ascontiguousarray(selected, dtype=bool)
    w,h = map(int,size)
    if uv.shape != (len(selected),3,2) or selected.ndim!=1 or not selected.any():
        raise ValueError("Expected all Tx3x2 UVs and a nonempty triangle mask")
    if not np.isfinite(uv).all() or uv.min()<0 or uv.max()>1 or not (0<w<=16384 and 0<h<=16384):
        raise ValueError("Use a single normalized atlas, no tiling")
    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update(np.array([w,h,len(uv)],dtype='<i8').tobytes())
    digest.update(uv)
    digest.update(selected)
    file = Path(cache)/('uv-'+digest.hexdigest()+'.npz')
    if not file.exists():
        file.parent.mkdir(parents=True,exist_ok=True)
        hits = _build(uv*[w,h]-.5,w,h,selected)
        with file.open('xb') as out:
            np.savez(out, **hits)
    with np.load(file,allow_pickle=False) as src:
        return dict(src)


def _build(uv,w,h,selected):
    lo = np.ceil(uv.min(1)).astype('i')
    span = np.maximum(0,np.floor(uv.max(1)).astype('i')-lo+1)
    count = span.prod(1,dtype=np.int64)
    ends = count.cumsum()
    # Include unselected faces when detecting reused atlas pixels.
    coverage = np.zeros(w*h,np.uint32)
    chunks = []
    def cross(a,b):
        return a[:,0]*b[:,1]-a[:,1]*b[:,0]
    for start in range(0,int(ends[-1]),262144):
        pixels = np.arange(start,min(start+262144,ends[-1]),dtype=np.int64)
        j = np.searchsorted(ends,pixels,side='right')
        offset = pixels-(ends[j]-count[j])
        x,y = lo[j,0]+offset%span[j,0],lo[j,1]+offset//span[j,0]
        a,u,v = uv[j].transpose(1,0,2)
        u,v,t = u-a,v-a,np.column_stack((x,y))-a
        det = cross(u,v)
        with np.errstate(divide='ignore',invalid='ignore'):
            b,c = cross(t,v)/det,cross(u,t)/det
            ok = (det!=0)&(b>=0)&(c>=0)&(b+c<=1)
        ids = y*w+x
        np.add.at(coverage,ids[ok],1)
        ok &= selected[j]
        if ok.any():
            chunks.append((ids[ok],j[ok],b[ok],c[ok]))
    if not chunks:
        raise ValueError("No selected texels")
    ids,j,b,c = (np.concatenate(parts) for parts in zip(*chunks))
    keep = coverage[ids]==1
    if not keep.any():
        raise ValueError("No uniquely mapped texels")
    return dict(ids=ids[keep],j=j[keep],b=b[keep],c=c[keep])
