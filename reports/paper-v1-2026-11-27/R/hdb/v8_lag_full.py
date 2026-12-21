"""Bounded Pearson lag selection, with V8 distance on the selected overlap."""
import csv
import json
from functools import partial
from multiprocessing import Pool
from pathlib import Path
from unittest.mock import patch
from vector_score import HY
import numpy as np
import vector_sparse as V
from vector_score import H, G, inventory, groups, OUT
import pickle

def slope_distance(sx, sy, correlation):
    largest = np.maximum(sx, sy)
    ratio = np.minimum(sx, sy) / np.maximum(largest, 1e-12)
    return np.where(largest < 1e-12, 0.5, 1 - ratio * np.clip(correlation, 0, 1))


def replay(job, allow_single_cluster=False, slope=False):
    kind,it=job
    name=it["run"]
    cache=OUT/("v8-lag-single" if allow_single_cluster else "v8-lag-full")
    if slope:
        cache=cache.with_name(cache.name+"-sma")
    cache.mkdir(exist_ok=True)
    path=cache/(name+".json")
    if path.exists(): return name,json.loads(path.read_text())
    q,widths,marks=V.read(it)
    n=q.shape[1]
    left,right=np.triu_indices(n,1)
    sums=np.zeros((2,n,n))
    counts=np.zeros((n,n))
    hist=V.History(n)
    baseline=pickle.loads((OUT/(name+".sparse")).read_bytes())[0][8]
    labs=np.full_like(baseline,-2)
    for e,w in enumerate(widths):
        hist.add(q[e,:,:w],marks[e])
        m,z,s,p=V.edgehistory(hist)
        valid=(m[left]>=0)&(m[right]>=0)&((m[left]+m[right])>0)
        a,b=left[valid],right[valid]
        counts[a,b]+=1
        shared=(m[a]!=m[b]).astype(float)+abs(p[a]-p[b])/np.maximum(2,np.maximum(p[a],p[b]))
        original=np.zeros(len(a))
        seen=np.zeros(len(a),np.int32)
        ptr=[np.ascontiguousarray(a,np.int32),np.ascontiguousarray(b,np.int32),m,z,s,p,original,seen]
        V.edge(n,w,len(a),*[u.ctypes.data for u in ptr])
        sums[0,a,b]+=original
        best=np.full(len(a),-np.inf)
        delta=np.zeros(len(a))
        for lag in [0,-1,1,-2,2,-3,3]:
            k=abs(lag)
            if w-k<max(4,int(np.ceil(w*.75))) and not (slope and lag==0): continue
            x=z[:,max(lag,0):w-max(-lag,0)]
            y=z[:,max(-lag,0):w-max(lag,0)]
            x=x-x.mean(1,keepdims=True)
            y=y-y.mean(1,keepdims=True)
            sx=x.std(1)[a]; sy=y.std(1)[b]
            cov=(x@y.T)[a,b]/(w-k)
            corr=np.divide(cov,sx*sy,out=np.full_like(cov,-np.inf),where=(sx>1e-10)&(sy>1e-10))
            use=corr>best+1e-10
            best[use]=corr[use]
            if slope:
                # Zero lag supplies the fallback for short or constant curves.
                similarity = np.divide(cov,sx*sy,out=np.zeros_like(cov),where=sx*sy>1e-24)
                dist = slope_distance(sx,sy,similarity)
                if lag == 0:
                    delta = dist + shared - original
                else:
                    delta[use] = dist[use] + shared[use] - original[use]
            elif lag:
                dist=np.sqrt(np.maximum(0,sx*sx+sy*sy-2*cov))/np.maximum(1e-12,sx+sy)
                delta[use]=dist[use]+shared[use]-original[use]
        sums[1,a,b]+=original+delta
        rows=hist.rows
        if len(rows)<2: 
            labs[e,rows]=-1
            continue
        for j in range(2):
            def lookup(history,i,k):
                cnt=counts[i,k]
                return np.divide(sums[j,i,k],3*cnt,out=np.ones(len(i)),where=cnt>0)
            with patch.object(V,"pair",lookup), patch.object(
                V,"HDBSCAN",partial(V.HDBSCAN,allow_single_cluster=bool(j and allow_single_cluster))
            ):
                labels=V.sparsefit(hist,8,None)[0]
            if j==0: assert np.array_equal(labels,baseline[e,rows]),(name,e)
            else: labs[e,rows]=labels
    assert np.array_equal(labs!=-2,baseline!=-2)
    hayes="-L7-" in name
    if hayes: d=pickle.loads(Path(it["cache"]).read_bytes())
    else: d,own=H.own_of(it,kind)
    parts=[{c:l for c,l in zip(d["clients"],row) if l!=-2} for row in labs.tolist()]
    if hayes:
        gs=[[{c for c,l in part.items() if l==g} for g in set(part.values()) if g>=0] for part in parts]
        score=HY.score_partitions(it,d,{"lag":gs})["lag"]
    else: score=H.score_parts(d,own,{"lag":parts})["lag"]
    tmp=path.with_suffix(".tmp")
    tmp.write_text(H.dump(score))
    tmp.replace(path)
    return name,json.loads(path.read_text())

if __name__=="__main__":
    jobs=sorted(inventory(),key=lambda j:"n1000" not in j[1]["run"])
    with Pool(8) as pool: scores=dict(pool.imap_unordered(replay,jobs))
    assert len(scores)==328
    with open("v8-lag-full.csv","w") as f:
        w=csv.writer(f);w.writerow(["scenario","runs","method","ARI","F1","exact","set_held"])
        for title,rows in groups():
            for r in rows:r["methods"]["lag"]=scores[r["run"]]
            for method in ["V8","lag"]:
                if title=="Hayes":
                    ms=[r["methods"][method] for r in rows]
                    vals=["",np.mean([m["stim"]["F1"] for m in ms]),"",np.mean([m["set_held"] for m in ms])]
                else:
                    p=G.grp(rows,method)
                    vals=[G.mean_of(p,k)[0] for k in ("ARI","F1","exact")]+[""]
                w.writerow([title,len(rows),method,*vals])
