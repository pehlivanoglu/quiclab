"""Bounded Pearson lag selection, with V8 distance on the selected overlap."""
import csv
import json
from multiprocessing import Pool
import numpy as np
import vector_sparse as V
from vector_score import H, G, inventory, groups, OUT
import pickle

def replay(job):
    kind,it=job
    name=it["run"]
    q,widths,marks=V.read(it)
    n=q.shape[1]
    assert n<=51
    a,b=np.triu_indices(n,1)
    sums=np.zeros((2,len(a)))
    counts=np.zeros(len(a))
    hist=V.History(n)
    baseline=pickle.loads((OUT/(name+".sparse")).read_bytes())[0][8]
    labs=np.full_like(baseline,-2)
    for e,w in enumerate(widths):
        hist.add(q[e,:,:w],marks[e])
        m,z,s,p=V.edgehistory(hist)
        valid=(m[a]>=0)&(m[b]>=0)&((m[a]+m[b])>0)
        counts+=valid
        shared=(m[a]!=m[b]).astype(float)+abs(p[a]-p[b])/np.maximum(2,np.maximum(p[a],p[b]))
        original=np.zeros(len(a))
        seen=np.zeros(len(a),np.int32)
        ptr=[np.ascontiguousarray(a,np.int32),np.ascontiguousarray(b,np.int32),m,z,s,p,original,seen]
        V.edge(n,w,len(a),*[u.ctypes.data for u in ptr])
        sums[0]+=original
        best=np.full(len(a),-np.inf)
        delta=np.zeros(len(a))
        for lag in [0,-1,1,-2,2,-3,3]:
            k=abs(lag)
            if w-k<max(4,int(np.ceil(w*.75))): continue
            x=z[:,max(lag,0):w-max(-lag,0)]
            y=z[:,max(-lag,0):w-max(lag,0)]
            x=x-x.mean(1,keepdims=True)
            y=y-y.mean(1,keepdims=True)
            sx=x.std(1)[a]; sy=y.std(1)[b]
            cov=(x@y.T)[a,b]/(w-k)
            corr=np.divide(cov,sx*sy,out=np.full_like(cov,-np.inf),where=(sx>1e-10)&(sy>1e-10))
            use=corr>best+1e-10
            best[use]=corr[use]
            if lag:
                dist=np.sqrt(np.maximum(0,sx*sx+sy*sy-2*cov))/np.maximum(1e-12,sx+sy)
                delta[use]=dist[use]+shared[use]-original[use]
        sums[1]+=original+np.where(valid,delta,0)
        rows=hist.rows
        if len(rows)<2: 
            labs[e,rows]=-1
            continue
        for j in range(2):
            D=np.zeros((n,n))
            D[a,b]=D[b,a]=np.divide(sums[j],3*counts,out=np.ones(len(a)),where=counts>0)
            labels=V.HDBSCAN(metric="precomputed",min_cluster_size=2,n_jobs=1).fit_predict(D[np.ix_(rows,rows)])
            if j==0: assert np.array_equal(labels,baseline[e,rows]),(name,e)
            else: labs[e,rows]=labels
    assert np.array_equal(labs!=-2,baseline!=-2)
    d,own=H.own_of(it,kind)
    parts=[{c:l for c,l in zip(d["clients"],row) if l!=-2} for row in labs.tolist()]
    return name,json.loads(H.dump(H.score_parts(d,own,{"lag":parts})))["lag"]

if __name__=="__main__":
    jobs=[j for j in inventory() if (j[0]=="lit" and "-L7-" not in j[1]["run"]) or "hconc-f100-pfifo" in j[1]["run"]]
    with Pool(4) as pool: scores=dict(pool.map(replay,jobs))
    with open("v8-lag-results.csv","w") as f:
        w=csv.writer(f);w.writerow(["scenario","runs","method","ARI","F1","exact"])
        for title,rows in groups():
            if title!="hconc-f100" and not title.startswith("FlowBot"):continue
            for r in rows:r["methods"]["lag"]=scores[r["run"]]
            for method in ["V8","lag"]:
                p=G.grp(rows,method)
                w.writerow([title,len(rows),method,*[G.mean_of(p,k)[0] for k in ("ARI","F1","exact")]])
