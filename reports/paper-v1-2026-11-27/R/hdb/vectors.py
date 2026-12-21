"""Event-causal feature vector baselines. V8 uses candidate NSTD-9 edges."""
import pickle
from time import perf_counter
import numpy as np
from scale_data import Q,ROOT,inventory,interpolate

OUT=Q.A/"vectors"
NAMES=["mark history","peak history","raw curve","centered curve","unit centered curve",
       "event statistics","mark + peak + centered","candidate NSTD-9",
       "raw curves, last 5","centered curves, last 5","unit centered, last 5",
       "statistics, last 5","mark + peak + centered, last 5","unit mark history",
       "log peak history","mark + log peak history","mark + log peak, last 5",
       "mark + log peak + unit curve, last 5","sparse mark + log peak","sparse V13","sparse peak history"]
KEYS=[f"V{i}" for i in range(1,22)]


def read(it):
    d=pickle.loads(Q.Path(it["cache"]).read_bytes())
    with np.load(ROOT/(it["run"]+".npz")) as a:
        q,widths=a["q"],a["widths"]
    cl=d["clients"]
    marks=np.array([[1 if c in ins else 0 if c in outs else -1 for c in cl] for ins,outs,_ in d["marks"]],dtype=np.int8)
    return q,widths,marks


def unit(x):
    return x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12)


def standard(x):
    sd=x.std(0)
    return (x-x.mean(0))/np.where(sd>1e-9,sd,1.)


class History:
    def __init__(self,n):
        self.n=n
        self.h=[]
        self.table=np.zeros(n,bool)

    def add(self,x,mark):
        self.table |= mark==1
        self.rows=np.flatnonzero(self.table)
        self.h.append((interpolate(x.astype(float)),mark))

    def feature(self,k):
        h=self.h
        if k in (1,2,14,15,16,17,19):
            hh=h[-5:] if k==17 else h
            if k in (1,14,16,17,19):
                m=np.column_stack([np.where(a<0,.5,a) for _,a in hh])
                if k in (1,14):
                    return (unit(m) if k==14 else m)[self.rows]
            p=np.column_stack([x.max(1) for x,_ in hh])
            if k==2:
                return p[self.rows]
            p=np.log1p(p/2)
            if k==15:
                return p[self.rows]
            return np.column_stack([m,p])[self.rows]
        hh=h[-5:] if k in (9,10,11,12,13,18,20) else h[-1:]
        blocks=[]
        for x,a in hh:
            m=np.where(a<0,.5,a)
            peak=x.max(1)
            z=x-x.mean(1,keepdims=True)
            w=x.shape[1]
            if k in (3,9):
                v=x/np.sqrt(w)
            elif k in (4,10):
                v=z/np.sqrt(w)
            elif k in (5,11):
                v=unit(z)
            elif k in (6,12):
                slope=np.diff(x,axis=1)/Q.TICK
                v=standard(np.column_stack([m,peak,x.mean(1),x.std(1),slope.max(1),-slope.min(1),
                                            x.argmax(1)*Q.TICK,(x>=2).sum(1)*Q.TICK,
                                            x.sum(1)*Q.TICK,np.where((x>=2).any(1),(x>=2).argmax(1),w)*Q.TICK]))
            elif k==18:
                v=np.column_stack([m,np.log1p(peak/2),unit(z)])
            else:
                v=np.column_stack([m,standard(peak),standard(z)/np.sqrt(w)])
            blocks.append(v)
        return np.ascontiguousarray(np.column_stack(blocks)[self.rows])


def cluster(X):
    from sklearn.cluster import HDBSCAN
    if len(X)<2:
        return np.full(len(X),-1)
    return HDBSCAN(min_cluster_size=2,metric="euclidean",n_jobs=1).fit_predict(X)


def run(job):
    kind,it=job
    name=it["run"]
    dest=OUT/(name+".dense")
    if dest.exists():
        return name
    q,widths,marks=read(it)
    hist=History(q.shape[1])
    result={k:np.full(marks.shape,-2,np.int32) for k in range(1,19) if k!=8}
    costs=[]
    for e,w in enumerate(widths):
        t=perf_counter()
        hist.add(q[e,:,:w],marks[e])
        prep=perf_counter()-t
        for k,labels in result.items():
            t=perf_counter()
            X=hist.feature(k)
            a=perf_counter()
            labels[e,hist.rows]=cluster(X)
            costs.append((e,k,len(X),X.shape[1],prep+a-t,perf_counter()-a))
    dest.write_bytes(pickle.dumps((result,costs),protocol=4))
    return name


def batch(fn,workers):
    from multiprocessing import Pool
    js=sorted(inventory(),key=lambda j:("1000 clients" not in j[1]["set"],j[0]!="sim"))
    with Pool(workers) as pool:
        for i,name in enumerate(pool.imap_unordered(fn,js),1):
            print(i,name,flush=True)


if __name__=="__main__":
    batch(run,10)
