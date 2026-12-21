"""Fit new distances with the original Q3 eligibility rule and HDBSCAN settings."""
from multiprocessing import Pool
import pickle
import json
import sys
from pathlib import Path
import numpy as np

from q_features import ROOT, jobs, Q

NAMES = dict(q4="trajectory", q5="slope trajectory", q6="delay onset",
             q7="peak + trajectory", q8="peak + trajectory + slope", q9="marks + peak + trajectory",
             q10="drain rate", q11="duration", q12="area", q13="variance",
             q14="loss timing", q15="peak rise rate")


def corr(x):
    z = x-x.mean(1,keepdims=True)
    z /= np.maximum(np.linalg.norm(z,axis=1,keepdims=True),1e-10)
    return np.clip((1-z@z.T)*.5,0,1)


def rel(x, floor):
    return np.abs(x[:,None]-x)/np.maximum(np.maximum(x[:,None],x),floor)


def distances(x, loss, duration):
    n,w = x.shape
    ticks = np.arange(w)
    weights = np.minimum(Q.TICK,np.maximum(0,duration-ticks*Q.TICK))
    for row in x:
        good = np.flatnonzero(np.isfinite(row))
        if len(good):
            row[:] = np.interp(ticks,good,row[good])
        else:
            row[:] = 0
    slope = np.diff(x,axis=1)/Q.TICK
    high = x >= Q.Q0
    onset = np.where(high.any(1),high.argmax(1)*Q.TICK,duration)
    peak = x.argmax(1)
    fall = np.maximum(0,np.where(ticks[:-1]>=peak[:,None],-slope,0).max(1))
    loss = loss.astype(float)
    count = loss.sum(1)
    shared = loss@loss.T
    union = count[:,None]+count-shared
    return dict(peak=rel(x.max(1),Q.Q0),q4=corr(x),q5=corr(slope),
                q6=np.abs(onset[:,None]-onset)/duration,
                q10=rel(fall,Q.Q0/Q.TICK),q11=rel(high@weights,Q.TICK),
                q12=rel(x@weights,Q.Q0*Q.TICK),q13=rel(x.var(1),Q.Q0**2),
                q14=1-shared/np.maximum(union,1),
                q15=rel(np.maximum(0,slope.max(1)),Q.Q0/Q.TICK))


def fit(job, alarm=False, single=False):
    from sklearn.cluster import HDBSCAN
    kind,it = job
    run = it["run"]
    dest = ROOT/"single" if single else ROOT
    dest.mkdir(exist_ok=True)
    out = dest/(run+("-alarm.pkl" if alarm else ".pkl"))
    if out.exists():
        return run
    d = pickle.loads(Path(it["cache"]).read_bytes())
    clients = d["clients"]
    n = len(clients)
    with np.load(ROOT/(run+".npz")) as a:
        q,loss,widths = a["q"],a["loss"],a["widths"]
    if alarm:
        arrivals = np.load(ROOT/(run+"-alarm.npy"))
    if single and not alarm:
        peak = np.array(json.loads((Q.QD/"feat"/kind/(run+".json")).read_text())["q"]).T
    table = np.zeros(n,bool)
    count = np.zeros((n,n))
    sums = {}
    variants = ["q16"] if alarm else (["hdb_q3", *NAMES] if single else NAMES)
    labels = {k:np.full((len(widths),n),-2,np.int32) for k in variants}
    for e,((ins,outs,_),(t0,t1,_),w) in enumerate(zip(d["marks"],d["events"],widths,strict=True)):
        one = np.array([c in ins for c in clients])
        known = np.array([c in outs for c in clients]) | one
        mask = (known[:,None]&known)&(one[:,None]|one)
        table |= one
        rows = np.flatnonzero(table)
        if alarm:
            x = arrivals[e]
            delta = {"q16":np.abs(x[:,None]-x)}
        else:
            delta = distances(q[e,:,:w].astype(float),loss[e,:,:w],t1-t0)
            delta["marks"] = one[:,None]^one
            if single:
                delta["hdb_q3"] = rel(peak[e],Q.Q0)
        if not sums:
            sums = {k:np.zeros_like(count) for k in delta}
        count += mask
        ix = np.ix_(rows,rows)
        den = count if len(rows)==n else count[ix]
        ds = {}
        for k,x in delta.items():
            if k=="q14":
                has = loss[e,:,:w].any(1)
                used = mask & (has[:,None]|has)
                if not e:
                    loss_count = np.zeros_like(count)
                loss_count += used
                div = loss_count if len(rows)==n else loss_count[ix]
            else:
                used,div = mask,den
            np.add(sums[k],x,out=sums[k],where=used)
            num = sums[k] if len(rows)==n else sums[k][ix]
            ds[k] = np.divide(num,div,out=np.ones_like(div),where=div>0)
        if not alarm:
            ds["q7"] = (ds["peak"]+ds["q4"])/2
            ds["q8"] = (ds["peak"]+ds["q4"]+ds["q5"])/3
            ds["q9"] = (ds["marks"]+ds["peak"]+ds["q4"])/3
        for k,res in labels.items():
            D = ds[k]
            np.fill_diagonal(D,0)
            res[e,rows] = HDBSCAN(metric="precomputed",min_cluster_size=2,allow_single_cluster=single).fit_predict(D) if len(rows)>=2 else -1
    out.write_bytes(pickle.dumps(labels,protocol=4))
    return run


if __name__ == "__main__":
    from functools import partial
    alarm = "--alarm" in sys.argv
    todo = [j for j in jobs() if not alarm or (ROOT/(j[1]["run"]+"-alarm.npy")).exists()]
    single = "--single" in sys.argv
    with Pool(8 if single and not alarm else 4) as pool:
        for i,name in enumerate(pool.imap_unordered(partial(fit,alarm=alarm,single=single),sorted(todo,key=lambda j:("1000 clients" not in j[1]["set"],j[0]!="sim"))),1):
            print(i,name,flush=True)
