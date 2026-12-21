"""Read ACK records once, keeping event-local 33 ms minima and loss reports."""
import sys
import json
import pickle
from pathlib import Path
from multiprocessing import Pool
import hdbq as Q
import numpy as np

ROOT = Q.A / "extended"
sys.path[:0] = [str(Q.HERE.parent), str(Q.HERE.parents[2] / "k5-contrib-2026-11-19")]


def jobs():
    for kind in ("emu", "lit", "sim"):
        for it in Q.jl(Q.A / f"items-{kind}.jsonl"):
            yield kind, it


def extract(job):
    import flowmate as F
    import k5_contrib as KC
    kind, it = job
    run = it["run"]
    path = ROOT / (run + ".npz")
    if path.exists():
        return run
    rd = Path(it["path"])
    before = KC.folder_state(rd)
    d = pickle.loads(Path(it["cache"]).read_bytes())
    ref = json.loads((Q.QD / "feat" / kind / (run + ".json")).read_text())
    assert ref["clients"] == list(d["clients"])
    ev = F._csv(next(rd.glob("events.csv*")), ["event","applied_mono_ns","applied_s"])
    assert ev.event[0] == "epoch"
    epoch = int(ev.applied_mono_ns[0]) - round(float(ev.applied_s[0])*1e9)
    pubs, = [p for p in (rd/"publishers").iterdir() if p.is_dir()]
    start, end, _ = np.array(d["events"]).T
    widths = np.floor((end-start)/Q.TICK).astype(int)+1
    q = np.full((len(start),len(d["clients"]),max(widths)), np.nan, dtype=np.float32)
    loss = np.zeros_like(q, dtype=bool)
    for i,c in enumerate(d["clients"]):
        a = F._csv(next(pubs.glob(c+"-acks.csv*")), ["mono_us","sent_mono_us","owd_us","newly_lost"])
        lost = np.sort((a.loc[a.newly_lost>0,"mono_us"].to_numpy(float)*1000-epoch)/1e9)
        a = a[(a.owd_us>0)&(a.sent_mono_us>0)].drop_duplicates("sent_mono_us").sort_values("mono_us",kind="stable")
        t = (a.mono_us.to_numpy(float)*1000-epoch)/1e9
        delay = a.owd_us.to_numpy(float)/1000
        base = np.minimum.accumulate(delay)
        for e,(l,r,u,v) in enumerate(zip(t.searchsorted(start),t.searchsorted(end,"right"),
                                         lost.searchsorted(start),lost.searchsorted(end,"right"))):
            if v>u:
                loss[e,i,((lost[u:v]-start[e])/Q.TICK).astype(int)] = True
            if l and r>l:
                idx = ((t[l:r]-start[e])/Q.TICK).astype(int)
                np.fmin.at(q[e,i],idx,np.maximum(0,delay[l:r]-base[l-1]))
    np.testing.assert_allclose(np.fmax.reduce(q,axis=2,initial=0).T,ref["q"],atol=1e-5,rtol=1e-6)
    assert before == KC.folder_state(rd)
    np.savez(path,q=q,loss=loss,widths=widths)
    return run


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    with Pool(4) as pool:
        for i,run in enumerate(pool.imap_unordered(extract,jobs()),1):
            print(i,run,flush=True)
