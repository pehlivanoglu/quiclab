"""Score amplitude comparisons and reproduce per-configuration metrics."""
import csv
import json
import pickle
from pathlib import Path
from multiprocessing import Pool
import numpy as np
from scale_fit import METHODS
from scale_data import OUT,ROOT,Q,inventory
import hdb as H
import hayes_score as HY
import gco_report as G

BASE = ["hdb_q3","q4","q7","q9"]


def score(job):
    kind,it = job
    name = it["run"]
    out = OUT/(name+".scores.json")
    if out.exists():
        return name
    hayes = "-L7-" in name
    if hayes:
        d = pickle.loads(Path(it["cache"]).read_bytes())
    else:
        d,own = H.own_of(it,kind)
    cl = d["clients"]
    raw = pickle.loads((OUT/(name+".fit.pkl")).read_bytes())
    assert set(raw)==set(METHODS)
    expected = np.logical_or.accumulate([[c in m[0] for c in cl] for m in d["marks"]],axis=0)
    baseline = pickle.loads((ROOT/(name+".pkl")).read_bytes())
    assert np.array_equal(expected,baseline['q4']!=-2)
    methods = {}
    for key,arr in raw.items():
        assert np.array_equal(arr!=-2,expected), (name,key)
        parts = [{c:l for c,l in zip(cl,a) if l!=-2} for a in arr.tolist()]
        if hayes:
            groups = [[{c for c,l in p.items() if l==k} for k in set(p.values()) if k>=0] for p in parts]
            methods[key] = HY.score_partitions(it,d,{key:groups})[key]
        else:
            methods.update(H.score_parts(d,own,{key:parts}))
    out.write_text(H.dump(dict(run=name,methods=methods)))
    return name


def groups():
    for kind,title in (("emu","Emulation"),("sim","Simulation"),("lit","FlowBot")):
        base = Q.jl(Q.A/"lit/rows-emu.jsonl") if kind=="lit" else Q.rows_all(kind)
        metadata = {r["run"]:r for r in base}
        original = {r["run"]:r["methods"] for r in Q.jl(Q.QD/f"rows-{kind}.jsonl")}
        old = {r["run"]:r for r in Q.jl(Q.A/"lit/hayes-scores.jsonl")}
        rows,hayes = [],[]
        for t,it in inventory():
            if t!=kind:
                continue
            name=it["run"]
            r=json.loads((OUT/(name+".scores.json")).read_text())
            ref=json.loads((ROOT/(name+".json")).read_text())
            r["methods"].update({m:ref["methods"][m] for m in BASE[1:]})
            if "-L7-" in name:
                r["methods"]["hdb_q3"]=old[name]["hdb_q3"]
                hayes.append(r)
                continue
            r.update({key:metadata[name][key] for key in ("leaves","events")})
            r["methods"]["hdb_q3"]=original[name]["hdb_q3"]
            r["family"]=it["set"]
            rows.append(r)
        yield title,rows
        if hayes:
            yield "Hayes",hayes
        if kind=="emu":
            for key in ("pfifo","codel","fq_codel","pie","red","hconc-f100"):
                yield key,[r for r in rows if ("-"+key+"-") in r["run"]]
        else:
            for g in sorted({r["family"] for r in rows}):
                yield g,[r for r in rows if r["family"]==g]
            if kind=="sim":
                yield "Simulation 1000",[r for r in rows if "1000 clients" in r["family"]]
                yield "Simulation excluding C1-L100",[r for r in rows if "C1-L100" not in r["run"]]


def report():
    lines=["# Scale sensitivity in bottleneck grouping","",
           "All distances use the original cumulative client set and HDBSCAN defaults with min_cluster_size=2, precomputed distances and allow_single_cluster=False. "
           "Compare suffixes 4, 7 and 9 against Q4, Q7 and Q9 respectively. STD uses raw milliseconds. "
           "Scores are configuration means at each leaf’s last own event. Hayes uses per-run stimulus-event means. "
           "See [definitions](scale-spec.md), [pair statistics](scale-pairs.md) and [per-configuration scores](scale-config.csv).",""]
    with (Q.HERE/"scale-config.csv").open("w",newline="") as f:
        w=csv.writer(f)
        w.writerow(["dataset","configuration","method","ARI","F1","exact","ex1","ex3","ungrouped_end"])
        for title,rows in groups():
            if not rows:
                continue
            hy=title=="Hayes"
            keys=["recall","specificity","F1","set held"] if hy else ["ARI","F1","exact","ex1","ex3","ungrouped_end"]
            lines += [f"## {title} ({len(rows)} runs)","","| Method | "+" | ".join(keys)+" |","|---|"+"---|"*len(keys)]
            for k in BASE+METHODS:
                label=k.replace("hdb_","").upper()
                if hy:
                    ms=[r["methods"][k] for r in rows]
                    vals=[np.mean([m["stim"][a] for m in ms]) for a in keys[:-1]]+[np.mean([m["set_held"] for m in ms])]
                else:
                    p=G.grp(rows,k)
                    vals=[G.mean_of(p,a)[0] for a in keys]
                    for cfg,x in p.items():
                        w.writerow([title,cfg,label,*[x[a] for a in keys]])
                lines.append("| "+label+" | "+" | ".join(G.f3(v) for v in vals)+" |")
            lines.append("")
    (Q.HERE/"scale-results.md").write_text("\n".join(lines))


if __name__=="__main__":
    todo=list(inventory())
    ready=[j for j in todo if (OUT/(j[1]["run"]+".fit.pkl")).exists()]
    with Pool(6) as pool:
        for i,name in enumerate(pool.imap_unordered(score,ready),1):
            print(i,name,flush=True)
    if len(todo)==len(ready):
        report()
