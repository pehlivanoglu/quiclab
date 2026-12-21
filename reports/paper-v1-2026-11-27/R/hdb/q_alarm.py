"""Prepare sender alarm times for the Q16 comparison."""
from q_features import ROOT, jobs, Q
from pathlib import Path
from multiprocessing import Pool
import json
import pickle
import numpy as np


def times(it,spans):
    d = pickle.loads(Path(it["cache"]).read_bytes())
    t0,t1,_ = np.asarray(d["events"]).T
    values = np.ones((len(t0),len(d["clients"])))
    for i,c in enumerate(d["clients"]):
        t = np.sort([a for a,_,_ in spans[c]])
        idx = t.searchsorted(t0)
        first = np.r_[t,np.inf][idx]
        values[:,i] = np.minimum(1,(first-t0)/(t1-t0))
    np.save(ROOT/(it["run"]+"-alarm.npy"),values)


def rebuild(it):
    import rescore as R
    R.ROOT = R.C.ROOT = ROOT / "alarm"
    rd = Path(it["path"])
    row = R._spans(dict(run=it["run"],rel=str(rd),campaign=rd.parent.name))
    times(it,row["spans"]["n6"])
    return it["run"]


if __name__=="__main__":
    import hdb
    import simgv
    import s2b
    import sim_groups as SG
    saved = {(r["campaign"],r["run"]):r["spans"]["n6"]
             for r in Q.jl(Q.A.parent/"rescore/spans.jsonl") if "n6" in r.get("spans",{})}
    todo = []
    for kind,it in jobs():
        if (ROOT/(it["run"]+"-alarm.npy")).exists():
            continue
        rd = Path(it["path"])
        if kind=="sim":
            data = json.loads(SG.read_text(rd/"sim"/"episodes-v2-owd.json"))
        elif (rd.parent.name,it["run"]) in saved:
            data = saved[rd.parent.name,it["run"]]
        else:
            todo.append(it)
            continue
        times(it,data)
    with Pool(8,maxtasksperchild=1) as pool:
        for i,name in enumerate(pool.imap_unordered(rebuild,todo),1):
            print(i,name,flush=True)
