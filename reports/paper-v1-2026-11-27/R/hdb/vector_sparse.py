"""Sparse neighbor graphs with a connecting path. Avoid dense per-pair storage."""
from vectors import *
from sklearn.cluster import HDBSCAN
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree
import ctypes as ct

edge=ct.CDLL(str(OUT/"edges.so")).edges
edge.argtypes=[ct.c_int]*3+[ct.c_void_p]*8
edge.restype=None


def candidates(X):
    n=len(X)
    if n<=51:
        return np.triu_indices(n,1)
    # Stable random projection for a spanning path and approximate neighbors.
    rng=np.random.default_rng(42)
    key=X@rng.normal(size=X.shape[1])
    order=key.argsort(kind="stable")
    _,idx=cKDTree(X).query(X,k=51,eps=.2,workers=1)
    i=np.arange(n)[:,None]
    idx=np.where(idx==i,n,idx)
    # Move sentinel to the end without sorting the neighbors by index.
    pos=np.argmax(idx==n,axis=1)
    use=idx[i[:,0],pos]==n
    idx[i[use,0],pos[use]]=idx[use,-1]
    b=idx[:,:50].ravel()
    a=np.repeat(i[:,0],50)
    a=np.concatenate([a,order[:-1]])
    b=np.concatenate([b,order[1:]])
    hashes=np.unique(np.minimum(a,b)*n+np.maximum(a,b))
    return hashes//n,hashes%n


def edgehistory(hist):
    x,m=hist.h[-1]
    z=np.ascontiguousarray(x-x.mean(1,keepdims=True))
    return (np.ascontiguousarray(m,np.int8),z,x.std(1),x.max(1))


def pair(history,i,j):
    a,b=np.ascontiguousarray(i,np.int32),np.ascontiguousarray(j,np.int32)
    sums=np.zeros(len(i))
    seen=np.zeros(len(i),np.int32)
    for m,x,s,p in history:
        edge(*x.shape,len(a),*[v.ctypes.data for v in (a,b,m,x,s,p,sums,seen)])
    return np.divide(sums,3*seen,out=np.ones_like(sums),where=seen>0)


def sparsefit(hist,k,history):
    t=perf_counter()
    rows=hist.rows
    n=len(rows)
    if n<2:
        return np.full(n,-1),0,0.,0.,0.
    X=hist.feature({8:17,19:16,20:13,21:2}[k])
    # V8 searches in last-five mark/log-peak space. V19/20 use a projection for search only.
    key=X if k==8 or X.shape[1]<=6 else X@np.random.default_rng(42).normal(size=(X.shape[1],6))
    i,j=candidates(key)
    a=perf_counter()
    if k==8:
        dist=pair(history,rows[i],rows[j])
    else:
        dist=np.empty(len(i))
        for r in range(0,len(i),8192):
            sl=slice(r,r+8192)
            dist[sl]=np.linalg.norm(X[i[sl]]-X[j[sl]],axis=1)
    b=perf_counter()
    model=HDBSCAN(metric="precomputed",min_cluster_size=2,n_jobs=1)
    if n<=51:
        D=np.zeros((n,n))
        D[i,j]=D[j,i]=dist
    else:
        # Explicit self edge for min_samples=2. Preserve off-diagonal zeros in sparse MST.
        D=csr_matrix((np.maximum(dist,1e-12),(i,j)),shape=(n,n))
        D=D+D.T
        D.setdiag(1e-15)
        D.sort_indices()
    lab=model.fit_predict(D)
    return lab,len(i),a-t,b-a,perf_counter()-b


def process(job,extra=False):
    _,it=job
    name=it["run"]
    path=OUT/(name+(".extra" if extra else ".sparse"))
    if path.exists():
        return name
    q,widths,marks=read(it)
    hist=History(q.shape[1])
    result={k:np.full(marks.shape,-2,np.int32) for k in ([21] if extra else (8,19,20))}
    history=[]
    costs=[]
    for e,w in enumerate(widths):
        t=perf_counter()
        hist.add(q[e,:,:w],marks[e])
        prep=perf_counter()-t
        t=perf_counter()
        history.append(edgehistory(hist))
        extra=perf_counter()-t
        for k in result:
            lab,edges,search,pairs,fit=sparsefit(hist,k,history)
            result[k][e,hist.rows]=lab
            costs.append((e,k,len(lab),edges,prep+(extra if k==8 else 0),search,pairs,fit))
    path.write_bytes(pickle.dumps((result,costs),protocol=4))
    return name


if __name__=="__main__":
    import sys
    from functools import partial
    batch(partial(process,extra="--extra" in sys.argv),6)
