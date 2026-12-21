"""Pre-event reference and preparation of any additional mounted runs."""
from q_features import ROOT, jobs, Q
from pathlib import Path
from multiprocessing import Pool
import json
import pickle
import numpy as np

OUT = ROOT / "scale"
OUT.mkdir(exist_ok=True)
EDGES = [1.05,1.10,1.20,1.50,2.00]


def inventory():
    yield from jobs()
    yield from ((i["kind"],i) for i in Q.jl(OUT/"extra.jsonl"))


def interpolate(x):
    t = np.arange(x.shape[1])
    for row in x:
        ok = np.flatnonzero(np.isfinite(row))
        row[:] = np.interp(t,ok,row[ok]) if len(ok) else 0
    return x


def reference(job):
    import flowmate as F
    import k5_contrib as KC
    kind,it = job
    rd = Path(it["path"])
    name = it["run"]
    output = OUT/(name+".ref.json")
    if output.exists():
        return name
    before = KC.folder_state(rd)
    d = pickle.loads(Path(it["cache"]).read_bytes())
    start = d["events"][0][0] - 1.5
    data,_ = F.load(rd)
    vals = np.full((len(d['clients']),30),np.nan)
    for j,c in enumerate(d["clients"]):
        _,v,t = data[c]
        idx = (t>=start)&(t<start+30*Q.TICK)
        np.fmin.at(vals[j],((t[idx]-start)/Q.TICK).astype(int),v[idx])
    good = np.isfinite(vals).sum(1)>=15
    x = interpolate(vals[good])
    result = {"run":name,"clients":len(x),"sigma":None}
    if len(x)>=2:
        cov = np.cov(x,bias=True)
        s = cov.diagonal()
        sig = np.sqrt(np.maximum(0,s[:,None]+s-2*cov))[np.triu_indices(len(x),1)]
        result["sigma"] = float(np.median(sig))
    assert KC.folder_state(rd)==before
    output.write_text(json.dumps(result))
    return name


if __name__=="__main__":
    with Pool(4) as pool:
        for i,name in enumerate(pool.imap_unordered(reference,inventory()),1):
            print(i,name,flush=True)
