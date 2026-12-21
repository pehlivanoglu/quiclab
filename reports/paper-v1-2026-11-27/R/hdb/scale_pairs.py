"""Observations on client pairs. No truth enters scale_fit."""
from collections import Counter
from pathlib import Path
import json
import pickle
from multiprocessing import Pool
import numpy as np
from scale_data import OUT, ROOT, EDGES, inventory, interpolate
from scale_fit import moments


def jackknife(x):
    # Delete contiguous fifths. Return centered log standard deviations.
    out = []
    for block in np.array_split(np.arange(x.shape[1]),5):
        v = np.delete(x,block,axis=1).std(axis=1)
        out.append(np.log(np.maximum(v,1e-12)))
    v = np.array(out).T
    return v-v.mean(1,keepdims=True)


def observe(job):
    kind,it = job
    run = it["run"]
    path = OUT/(run+".pairs.json")
    if path.exists():
        return run
    d = pickle.loads(Path(it["cache"]).read_bytes())
    clients = d["clients"]
    leaf = {c:l for l,group in d["leaves"].items() for c in group}
    if "-L7-" in run:
        from hayes_score import truth
        plan,_ = truth(Path(it["path"]),d["events"])
    else:
        plan = None
    with np.load(ROOT/(run+".npz")) as f:
        q,widths = f["q"],f["widths"]
    a,b = np.triu_indices(len(clients),1)
    groups = np.array([leaf.get(c,"") for c in clients])
    same = groups[a]==groups[b]
    stats = [Counter(),Counter()]
    ref = json.loads((OUT/(run+".ref.json")).read_text())["sigma"] or 2
    for e,((ins,outs,_),w) in enumerate(zip(d["marks"],widths,strict=True)):
        x = q[e,:,:w].astype(float)
        good = (np.isfinite(x).sum(1)*2>=w)&(groups!="")
        x = interpolate(x)
        sd,diff,corr = moments(x)
        peak = x.max(1)
        one = np.array([c in ins for c in clients])
        ok = good & (sd>1e-8) & (one|np.array([c in outs for c in clients]))
        use = ok[a]&ok[b]&(one[a]|one[b])
        if plan is not None:
            if not plan[e][0]:
                continue
            inside = np.array([c in plan[e][1] for c in clients])
            same = inside[a]&inside[b]
            use &= inside[a]|inside[b]
        jk = jackknife(x)
        for typ,r in enumerate(stats):
            idx = use & (same==typ)
            i,j = a[idx],b[idx]
            if not len(i):
                continue
            rho = corr[i,j]
            lo,hi = np.minimum(sd[i],sd[j]),np.maximum(sd[i],sd[j])
            ratio = hi/lo
            z = diff[i,j]
            p = np.maximum(peak[i],peak[j])/np.minimum(peak[i],peak[j])
            h = rho>.90
            r.update(n=len(i),high=int(h.sum()),peak2=int((p>=2).sum()),rho=float(rho.sum()),
                     std=float(z.sum()),ccc=float((2*rho*lo*hi/(lo**2+hi**2)).sum()),
                     norm=float((z/(lo+hi)).sum()),highpeak=int((p[h]>=2).sum()))
            if not h.any():
                continue
            err = np.sqrt(.8*((jk[i[h]]-jk[j[h]])**2).sum(1))
            r["unit_out"] += int((np.log(ratio[h])>2.77645*err).sum())
            r["resid"] += float(np.sqrt(np.maximum(0,2*(1-rho[h]))).sum())
            for prefix,sel in (("all",h),("strong",h&(lo>ref)),("both",h&one[i]&one[j])):
                hist = np.bincount(np.searchsorted(EDGES,ratio[sel],side="right"),minlength=6)
                for k,v in enumerate(hist):
                    r[prefix+str(k)] += int(v)
    path.write_text(json.dumps(stats))
    return run


if __name__=="__main__":
    with Pool(4) as pool:
        for i,name in enumerate(pool.imap_unordered(observe,inventory()),1):
            print(i,name,flush=True)
