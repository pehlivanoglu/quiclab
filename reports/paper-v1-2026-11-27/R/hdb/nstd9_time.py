"""Single-core NSTD-9 replay. Run in the hdb environment pinned to a P-core."""
import csv
import os
import pickle
from time import perf_counter_ns as wall, process_time_ns as cpu

import numpy as np
from sklearn.cluster import HDBSCAN
from threadpoolctl import threadpool_limits, threadpool_info
from scale_data import ROOT, OUT, Q, inventory, interpolate


def replay(it,n,warm=False):
    name=it["run"]
    d=pickle.loads(Q.Path(it["cache"]).read_bytes())
    size=len(d["clients"])
    idx=np.arange(size) if n==size else np.sort(np.random.default_rng(42).choice(size,n,replace=False))
    clients=[d["clients"][i] for i in idx]
    with np.load(ROOT/(name+".npz")) as f:
        q=np.ascontiguousarray(f["q"][:,idx,:])
        widths=f["widths"]
    expected=pickle.loads((OUT/(name+".fit.pkl")).read_bytes())["NSTD-9"] if n==size else None
    table=np.zeros(n,bool)
    count=np.zeros((n,n))
    sums=[np.zeros_like(count) for _ in range(3)]
    for e,((ins,outs,_),w) in enumerate(zip(d["marks"],widths,strict=True)):
        c0=cpu()
        t0=wall()
        x=interpolate(q[e,:,:w].astype(float))
        t1=wall()
        one=np.array([c in ins for c in clients])
        known=one|np.array([c in outs for c in clients])
        mask=(known[:,None]&known)&(one[:,None]|one)
        table |= one
        rows=np.flatnonzero(table)
        z=x-x.mean(1,keepdims=True)
        cov=z@z.T/w
        v=np.maximum(0,cov.diagonal())
        sd=np.sqrt(v)
        diff=np.sqrt(np.maximum(0,v[:,None]+v-2*cov))
        dist=diff/np.maximum(sd[:,None]+sd,1e-12)
        dist[(sd[:,None]<1e-12)&(sd<1e-12)]=.5
        np.clip(dist,0,1,out=dist)
        p=x.max(1)
        peak=np.abs(p[:,None]-p)/np.maximum(Q.Q0,np.maximum(p[:,None],p))
        count+=mask
        ix=np.ix_(rows,rows)
        den=count if len(rows)==n else count[ix]
        ds=[]
        for s,a in zip(sums,(dist,peak,one[:,None]^one)):
            np.add(s,a,out=s,where=mask)
            num=s if len(rows)==n else s[ix]
            ds.append(np.divide(num,den,out=np.ones_like(den),where=den>0))
        D=(ds[0]+ds[1]+ds[2])/3
        np.fill_diagonal(D,0)
        t2=wall()
        lab=HDBSCAN(metric="precomputed",min_cluster_size=2,allow_single_cluster=False).fit_predict(D) if len(rows)>=2 else np.full(len(rows),-1)
        t3=wall()
        c1=cpu()
        if expected is not None:
            assert np.array_equal(expected[e,rows],lab) and np.array_equal(expected[e]!=-2,table),(name,e)
        if warm and e==9:
            return
        yield (name,n,size,e,len(rows),w,(t1-t0)/1e6,(t2-t1)/1e6,(t3-t2)/1e6,(t3-t0)/1e6,(c1-c0)/1e6)


if __name__=="__main__":
    assert len(os.sched_getaffinity(0))==1
    with threadpool_limits(limits=1):
        assert all(t["num_threads"]==1 for t in threadpool_info())
        with (OUT/"nstd9-time.csv").open("w") as f:
            writer=csv.writer(f)
            writer.writerow("run n source event eligible ticks prep pair fit total cpu".split())
            for n in (10,100,300,1000):
                its=[i for k,i in inventory() if k=="sim" and len(pickle.loads(Q.Path(i["cache"]).read_bytes())["clients"])==(100 if n<=100 else 1000)]
                list(replay(its[0],n,True))
                for it in its:
                    writer.writerows(replay(it,n))
                    f.flush()
                    print(n,it["run"],flush=True)
