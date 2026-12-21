"""Amplitude-sensitive distances on original Q3 event windows."""
import pickle
import json
import numpy as np
from multiprocessing import Pool
from scale_data import Q,ROOT,OUT,inventory,interpolate

BOUNDED = ("CCC","NSTD","G2","Gref","SMA")
METHODS = ["STD"]+[f"{m}-{k}" for m in BOUNDED for k in (4,7,9)]


def moments(x):
    z = x-x.mean(1,keepdims=True)
    cov = z@z.T / x.shape[1]
    v = np.maximum(0,cov.diagonal())
    sd = np.sqrt(v)
    diff = np.sqrt(np.maximum(0,v[:,None]+v-2*cov))
    rho = np.clip(cov/np.maximum(1e-24,sd[:,None]*sd),-1,1)
    return sd,diff,rho


def distances(x,sigma):
    sd,diff,rho = moments(x)
    lo,hi = np.minimum(sd[:,None],sd),np.maximum(sd[:,None],sd)
    ratio = lo/np.maximum(hi,1e-12)
    # Reduced major axis slope and normalized residual of the signed fit.
    # A negative association cannot represent agreement with slope +1.
    sma = 1-ratio*np.maximum(0,rho)
    ds = dict(STD=diff,CCC=.5-rho*ratio/(1+ratio**2),
              NSTD=diff/np.maximum(sd[:,None]+sd,1e-12),
              G2=-np.expm1(-.5*(diff/2)**2),
              Gref=-np.expm1(-.5*(diff/sigma)**2),SMA=sma)
    flat = hi<1e-12
    for m in BOUNDED:
        ds[m][flat] = .5
        np.clip(ds[m],0,1,out=ds[m])
    peak = x.max(1)
    ds["peak"] = np.abs(peak[:,None]-peak)/np.maximum(Q.Q0,np.maximum(peak[:,None],peak))
    return ds


def fit(job):
    from sklearn.cluster import HDBSCAN
    kind,it = job
    name = it["run"]
    output = OUT/(name+".fit.pkl")
    if output.exists():
        return name
    d = pickle.loads(open(it["cache"],"rb").read())
    clients = d["clients"]
    n = len(clients)
    ref = json.loads((OUT/(name+".ref.json")).read_text())["sigma"]
    sigma = ref if ref and ref>1e-8 else 2.
    with np.load(ROOT/(name+".npz")) as a:
        q,widths = a["q"],a["widths"]
    table = np.zeros(n,bool)
    count = np.zeros((n,n))
    sums = {}
    labels = {m:np.full((len(widths),n),-2,np.int32) for m in METHODS}
    for e,((ins,outs,_),w) in enumerate(zip(d["marks"],widths,strict=True)):
        one = np.array([c in ins for c in clients])
        known = one|np.array([c in outs for c in clients])
        mask = (known[:,None]&known)&(one[:,None]|one)
        table |= one
        rows = np.flatnonzero(table)
        x = interpolate(q[e,:,:w].astype(float))
        delta = distances(x,sigma)
        delta["marks"] = one[:,None]^one
        count += mask
        ix = np.ix_(rows,rows)
        den = count if len(rows)==n else count[ix]
        ds = {}
        for k,v in delta.items():
            if k not in sums:
                sums[k] = np.zeros_like(count)
            np.add(sums[k],v,out=sums[k],where=mask)
            num = sums[k] if len(rows)==n else sums[k][ix]
            ds[k] = np.divide(num,den,out=np.full_like(num,np.inf if k=="STD" else 1),where=den>0)
        for key in METHODS:
            if len(rows)<2:
                labels[key][e,rows] = -1
                continue
            if key=="STD":
                D = ds[key]
                invalid = ~np.isfinite(D)
                if invalid.any():
                    D[invalid] = max(1.,D[~invalid].max(initial=0.)+1)
            else:
                method,base = key.split("-")
                D = ds[method]
                if base=="7":
                    D = (D+ds["peak"])/2
                elif base=="9":
                    D = (D+ds["peak"]+ds["marks"])/3
            np.fill_diagonal(D,0)
            labels[key][e,rows] = HDBSCAN(metric="precomputed",min_cluster_size=2,
                                          allow_single_cluster=False).fit_predict(D)
    output.write_bytes(pickle.dumps(labels,protocol=4))
    return name


if __name__=="__main__":
    js = sorted(inventory(),key=lambda j:("1000 clients" not in j[1]["set"], j[0]!="sim"))
    with Pool(8) as pool:
        for i,name in enumerate(pool.imap_unordered(fit,js),1):
            print(i,name,flush=True)
