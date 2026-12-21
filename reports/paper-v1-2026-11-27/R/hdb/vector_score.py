"""Score dense and sparse replays against existing run plans."""
import pickle
import json
import csv
import numpy as np
from pathlib import Path
from multiprocessing import Pool
import hdb as H
import hayes_score as HY
import gco_report as G
from vectors import OUT,ROOT,inventory,Q,KEYS,NAMES
from scale_data import OUT as SCALE


def score(job):
    kind,it=job
    name=it["run"]
    path=OUT/(name+".scores")
    existing=json.loads(path.read_text()) if path.exists() else None
    if existing and "V21" in existing["methods"]:
        return name
    hayes="-L7-" in name
    if hayes:
        d=pickle.loads(Path(it["cache"]).read_bytes())
    else:
        d,own=H.own_of(it,kind)
    c=d["clients"]
    ref=pickle.loads((SCALE/(name+".fit.pkl")).read_bytes())["NSTD-9"]
    expected=np.logical_or.accumulate([[v in m[0] for v in c] for m in d["marks"]],axis=0)
    assert np.array_equal(expected,ref!=-2)
    result=existing["methods"] if existing else {}
    result.pop("NSTD-9",None)
    for group in (["extra"] if existing else ["dense","sparse","extra"]):
        labels,_=pickle.loads((OUT/(name+"."+group)).read_bytes())
        for k,arr in labels.items():
            assert np.array_equal(expected,arr!=-2),(name,k)
            key=f"V{k}"
            parts=[{v:l for v,l in zip(c,row) if l!=-2} for row in arr.tolist()]
            if hayes:
                gs=[[{v for v,l in p.items() if l==g} for g in set(p.values()) if g>=0] for p in parts]
                result[key]=HY.score_partitions(it,d,{key:gs})[key]
            else:
                result.update(H.score_parts(d,own,{key:parts}))
    assert set(result)==set(KEYS)
    result["NSTD-9"]=json.loads((SCALE/(name+".scores.json")).read_text())["methods"]["NSTD-9"]
    path.write_text(H.dump(dict(run=name,methods=result)))
    return name


def groups():
    for kind,title in (("emu","Emulation"),("sim","Simulation"),("lit","FlowBot")):
        base=Q.jl(Q.A/"lit/rows-emu.jsonl") if kind=="lit" else Q.rows_all(kind)
        meta={r["run"]:r for r in base}
        rows,hayes=[],[]
        for t,it in inventory():
            if t!=kind:
                continue
            name=it["run"]
            r=json.loads((OUT/(name+".scores")).read_text())
            assert r["run"]==name
            if "-L7-" in name:
                hayes.append(r)
                continue
            r.update({key:meta[name][key] for key in ("leaves","events")})
            r["family"]=it["set"]
            rows.append(r)
        yield title,rows
        if hayes:
            yield "Hayes",hayes
        if kind=="emu":
            for key in ("pfifo","codel","fq_codel","pie","red","hconc-f100","hytb"):
                yield key,[r for r in rows if ("-"+key+"-") in r["run"]]
        elif kind=="sim":
            for n in [100,1000]:
                yield f"Simulation {n}",[r for r in rows if f"{n} clients" in r["family"]]
            yield "Simulation excluding C1-L100",[r for r in rows if "C1-L100" not in r["run"]]
        else:
            for family in sorted({r["family"] for r in rows}):
                yield family,[r for r in rows if r["family"]==family]


def report():
    lines=["# Client vectors and candidate graphs","",
           "The reference is full NSTD-9. Each configuration counts once. The partition measures use each leaf’s last own event. "
           "Exact 1 and 3 use its first and third own events. Hayes uses mean pair scores at stimulus events, averaged over runs. "
           "See [methods](vectors-spec.md), [timings](vectors-time.md) and [configuration data](vectors-config.csv).",""]
    with (Q.HERE/"vectors-config.csv").open("w",newline="") as f:
        w=csv.writer(f)
        w.writerow(["dataset","configuration","method","ARI","F1","exact","ex1","ex3","ungrouped_end"])
        for title,rows in groups():
            if not rows:
                continue
            hy=title=="Hayes"
            keys=["recall","specificity","F1","set held"] if hy else ["ARI","F1","exact","ex1","ex3","ungrouped_end"]
            lines += [f"## {title} ({len(rows)} runs)","","| Method | Feature | "+" | ".join(keys)+" |","|---|---|"+"---|"*len(keys)]
            for k,label in zip(["NSTD-9"]+KEYS,["Full pair history"]+NAMES):
                if hy:
                    ms=[r["methods"][k] for r in rows]
                    vals=[np.mean([m["stim"][a] for m in ms]) for a in keys[:-1]]+[np.mean([m["set_held"] for m in ms])]
                else:
                    p=G.grp(rows,k)
                    vals=[G.mean_of(p,a)[0] for a in keys]
                    for cfg,x in p.items():
                        w.writerow([title,cfg,k,*[x[a] for a in keys]])
                lines.append(f"| {k} | {label} | "+" | ".join(G.f3(v) for v in vals)+" |")
            lines.append("")
    (Q.HERE/"vectors-results.md").write_text("\n".join(lines))


if __name__=="__main__":
    todo=list(inventory())
    ready=[j for j in todo if all((OUT/(j[1]["run"]+"."+ext)).exists() for ext in ("dense","sparse"))]
    with Pool(5) as pool:
        for i,name in enumerate(pool.imap_unordered(score,ready),1):
            print(i,name,flush=True)
    if len(todo)==len(ready):
        report()
