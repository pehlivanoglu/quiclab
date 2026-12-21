"""Evaluate cumulative Q4-Q16 partitions with the Q3 scorers."""
import json
import pickle
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from q_extended import NAMES
from q_features import Q, ROOT, jobs
import hdb as H
import hayes_score as HY

BASE = {"hdb_q1":"marks + peak", "hdb_q2":"marks + peak, single allowed", "hdb_q3":"peak"}
METHODS = {**BASE, **NAMES, "q16":"alarm time"}


def score(job, single=False):
    kind,it = job
    name = it["run"]
    dest = ROOT/"single" if single else ROOT
    path = dest/(name+".json")
    if path.exists():
        return name
    hayes = "-L7-" in name
    if hayes:
        d = pickle.loads(Path(it["cache"]).read_bytes())
    else:
        d,own = H.own_of(it,kind)
    clients = d["clients"]
    baseline = json.loads((Q.QD/"parts"/kind/(name+".json")).read_text())
    assert list(clients)==baseline["clients"]
    expected = np.array([[c in p for c in clients] for p in baseline["parts"]["q3"]])
    raw = pickle.loads((dest/(name+".pkl")).read_bytes())
    raw.update(pickle.loads((dest/(name+"-alarm.pkl")).read_bytes()))
    assert set(raw) == set(METHODS)-set(BASE) | ({"hdb_q3"} if single else set())
    methods = {}
    for key,arr in raw.items():
        assert np.array_equal(arr!=-2,expected), (name,key)
        parts = [{c:l for c,l in zip(clients,a) if l!=-2} for a in arr.tolist()]
        if hayes:
            groups = [[{c for c,l in p.items() if l==k} for k in set(p.values()) if k>=0] for p in parts]
            methods[key] = HY.score_partitions(it,d,{key:groups})[key]
        else:
            methods.update(H.score_parts(d,own,{key:parts}))
    path.write_text(H.dump(dict(run=name,methods=methods)))
    return name


def table(lines,rows,title):
    import gco_report as G
    keys = ["F1","ARI","exact","ex1","ex3","ungrouped_end"]
    lines.extend([f"## {title} ({len(rows)} runs)", "",
                  "| Method | Feature | F1 | ARI | Exact | Exact 1 | Exact 3 | Unplaced at end |",
                  "|---|---|---|---|---|---|---|---|"])
    for k,label in METHODS.items():
        p = G.grp(rows,k)
        vals = [G.f3(G.mean_of(p,a)[0]) for a in keys]
        lines.append(f"| {k.replace('hdb_','').upper()} | {label} | " + " | ".join(vals)+" |")
    lines.append("")


def report():
    lines = ["# HDBSCAN feature comparison", "",
             "The same Q3 clients are eligible after each event. Every variant uses min_cluster_size=2 and "
             "allow_single_cluster=False except the Q2 reference. Each configuration has equal weight. Scores use each leaf’s last own "
             "event, with exact after one and three own events also shown. The Hayes table uses stimulus events "
             "and averages the six runs. See [feature definitions](q-extended-spec.md).",""]
    for kind,title in (("emu","Emulation G"),("sim","Simulation, frozen detector"),("lit","FlowBot")):
        base = Q.jl(Q.A/"lit/rows-emu.jsonl") if kind=="lit" else Q.rows_all(kind)
        metadata = {r["run"]:r for r in base}
        original = {r["run"]:r["methods"] for r in Q.jl(Q.QD/f"rows-{kind}.jsonl")}
        rows,hayes = [],[]
        for k,it in jobs():
            if k!=kind:
                continue
            name = it["run"]
            r = json.loads((ROOT/(name+".json")).read_text())
            if "-L7-" in name:
                hayes.append(r)
                continue
            r.update({key:metadata[name][key] for key in ("leaves","events")})
            r["methods"].update({k:original[name][k] for k in BASE})
            r["family"] = it["set"]
            rows.append(r)
        table(lines,rows,title)
        if kind=="emu":
            for pattern in ("hconc-f100","sbnsb","hytb","hjoin","churn","fq_codel"):
                group = [r for r in rows if pattern in r["run"]]
                if group:
                    table(lines,group,pattern)
        else:
            if kind=="sim":
                table(lines,[r for r in rows if "1000 clients" in r["family"]],"Simulation, 1000 clients")
            for family in sorted({r["family"] for r in rows}):
                table(lines,[r for r in rows if r["family"]==family],family)
        if hayes:
            old = {r["run"]:r for r in Q.jl(Q.A/"lit/hayes-scores.jsonl")}
            assert len(hayes)==6
            for r in hayes:
                r["methods"].update({k:old[r["run"]][k] for k in BASE})
            lines.extend(["## Hayes overlapping topology (6 runs)","",
                          "| Method | Recall | Specificity | F1 | Exact set |","|---|---|---|---|---|"])
            for key in METHODS:
                ms = [r["methods"][key] for r in hayes]
                values = [np.mean([m["stim"][a] for m in ms]) for a in ("recall","specificity","F1")]
                values.append(np.mean([m["set_held"] for m in ms]))
                lines.append("| "+key.replace("hdb_","").upper()+" | "+" | ".join(f"{x:.3f}" for x in values)+" |")
    (Q.HERE/"q-extended.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    import sys
    ready = [j for j in jobs() if all((ROOT/(j[1]["run"]+s)).exists() for s in (".pkl","-alarm.pkl"))]
    with Pool(4) as pool:
        for i,name in enumerate(pool.imap_unordered(score,ready),1):
            print(i,name,flush=True)
    if len(ready)==328:
        report()
    else:
        print("Partial scoring",len(ready))
