"""Run q_extended.py --single and q_extended.py --single --alarm in the HDBSCAN
environment, then run this script in the quiclab environment. Reuse Q1/Q2."""
import csv
import json
from functools import partial
from multiprocessing import Pool
import numpy as np
from q_ext_score import Q, ROOT, jobs, score, NAMES
import gco_report as G

DEST = ROOT / "single"
PAIRS = [("Q1 → Q2", "hdb_q1", "hdb_q2"), ("Q3", "hdb_q3", "hdb_q3")]
PAIRS.extend((k.upper(),k,k) for k in [*NAMES,"q16"])


def load(kind):
    base = Q.jl(Q.A/"lit/rows-emu.jsonl") if kind=="lit" else Q.rows_all(kind)
    metadata = {r["run"]:r for r in base}
    old = {r["run"]:r["methods"] for r in Q.jl(Q.QD/f"rows-{kind}.jsonl")}
    old.update({r["run"]:r for r in Q.jl(Q.A/"lit/hayes-scores.jsonl")})
    rows = []
    for k,it in jobs():
        if k!=kind:
            continue
        name = it["run"]
        before,after = [json.loads((root/(name+".json")).read_text()) for root in (ROOT,DEST)]
        assert before["run"]==after["run"]==name
        row = dict(run=name,family=it["set"],methods={})
        if "-L7-" not in name:
            row.update({x:metadata[name][x] for x in ("leaves","events")})
        for label,a,b in PAIRS:
            row["methods"][label+"-"] = old[name][a] if a.startswith("hdb_") else before["methods"][a]
            row["methods"][label+"+"] = old[name][b] if b=="hdb_q2" else after["methods"][b]
        rows.append(row)
    return rows


def report():
    lines = ["# Allowing a single cluster in HDBSCAN", "",
             "The left value uses False and the right value uses True. Q2 is the existing single-cluster version of Q1. "
             "Q3 through Q16 use new True fits. Eligibility is cumulative from the first positive mark. "
             "Distances, event lists, minimum cluster size of two and the [original feature definitions](q-extended-spec.md) are unchanged. "
             "A single cluster is permitted, not required. Noise is retained.", "",
             "Each configuration contributes equally. Exact and ARI use each leaf’s last own event. "
             "Exact 1 and 3 use the first and third own events. Hayes uses stimulus-event pair scores averaged across runs. "
             "The [CSV](q-single.csv) also includes unrounded differences.", ""]
    records = []

    def table(title,rows,hayes=False):
        if not rows:
            return
        keys = ["recall","specificity","F1","set_held"] if hayes else ["F1","ARI","exact","ex1","ex3","ungrouped_end"]
        headers = ["Recall","Specificity","F1","Exact set"] if hayes else ["F1","ARI","Exact","Exact 1","Exact 3","Unplaced at end"]
        lines.extend([f"## {title} ({len(rows)} runs)", "", "| Method | "+" | ".join(headers)+" |",
                      "|---|"+"---|"*len(keys)])
        for label,_,_ in PAIRS:
            vals = []
            for suffix in ("-","+"):
                method = label+suffix
                if hayes:
                    ms = [r["methods"][method] for r in rows]
                    vals.append([np.mean([m["set_held"] if k=="set_held" else m["stim"][k] for m in ms]) for k in keys])
                else:
                    p = G.grp(rows,method)
                    vals.append([G.mean_of(p,k)[0] for k in keys])
            cells = []
            for k,a,b in zip(keys,*vals):
                cells.append(f"{G.f3(a)} → {G.f3(b)}")
                records.append([title,len(rows),label,k,a,b,b-a if None not in (a,b) else None])
            lines.append(f"| {label} | "+" | ".join(cells)+" |")
        lines.append("")

    emu,sim,lit = map(load,("emu","sim","lit"))
    flow = [r for r in lit if "-L7-" not in r["run"]]
    hayes = [r for r in lit if "-L7-" in r["run"]]
    assert list(map(len,[emu,sim,flow,hayes])) == [246,24,52,6]
    table("Emulation G",emu)
    table("Simulation, frozen detector",sim)
    table("FlowBot",flow)
    table("Hayes",hayes,True)
    for pattern in ("hconc-f100","sbnsb","hytb","hjoin","churn","fq_codel"):
        table(pattern,[r for r in emu if pattern in r["run"]])
    for n in (100,1000):
        table(f"Simulation, {n} clients",[r for r in sim if f"{n} clients" in r["family"]])
    for family in sorted({r["family"] for r in flow}):
        table(family,[r for r in flow if r["family"]==family])
    with (Q.HERE/"q-single.csv").open("w",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["dataset","runs","method","metric","false","true","delta"])
        writer.writerows(records)
    (Q.HERE/"q-single.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    todo = list(jobs())
    ready = [j for j in todo if all((DEST/(j[1]["run"]+s)).exists() for s in (".pkl","-alarm.pkl"))]
    with Pool(6) as pool:
        for i,name in enumerate(pool.imap_unordered(partial(score,single=True),ready),1):
            print(i,name,flush=True)
    if len(ready)==len(todo):
        report()
    else:
        print("Partial scoring",len(ready))
