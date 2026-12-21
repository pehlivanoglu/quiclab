"""Pooled pair-event counts, with a separate run-weighted sensitivity check."""
from collections import Counter
import csv
import json
import numpy as np
from scale_data import OUT,Q,inventory


def pct(x,n):
    return f"{100*x/n:.3f}%" if n else "—"


def hist(r,key):
    return [r[key+str(j)] for j in range(6)]


def main():
    batches={}
    with (Q.HERE/"scale-pairs.csv").open("w",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["dataset","run","reference_ms","same","subset","eligible","pearson_gt_090",
                         "ratio_1_105","ratio_105_110","ratio_110_120","ratio_120_150","ratio_150_200","ratio_ge_200",
                         "peak_ge_2_all","peak_ge_2_high","slope_interval_excludes_one_high"])
        for kind,it in inventory():
            name=it["run"]
            data=[Counter(x) for x in json.loads((OUT/(name+".pairs.json")).read_text())]
            ref=json.loads((OUT/(name+".ref.json")).read_text())["sigma"]
            title="Hayes" if "-L7-" in name else {"emu":"Emulation","sim":"Simulation","lit":"FlowBot"}[kind]
            tags=[title]
            if kind=="emu":
                tags.append("Emulation "+name.split("-")[-2])
            if kind=="sim":
                tags.append("Simulation "+("1000" if "1000 clients" in it["set"] else "100"))
            for tag in tags:
                batches.setdefault(tag,[]).append((ref,data))
            for same,r in enumerate(data):
                for key in ("all","strong","both"):
                    writer.writerow([title,name,ref,same,key,r["n"],r["high"],*hist(r,key),r["peak2"],r["highpeak"],r["unit_out"]])
    lines=["# Scaling in highly correlated client pairs","",
           "The ratio is larger SD divided by smaller SD, the absolute standardized major axis slope with the lower-SD trace as predictor. "
           "Only Pearson r > 0.90 enters the bins. Bin starts are inclusive. A pair observed at multiple events contributes multiple observations. "
           "Same and other refer to scored leaf membership. Hayes instead compares pairs inside the stimulated link with pairs crossing its boundary. "
           "See [methods](scale-spec.md) and [per-run counts](scale-pairs.csv).",""]
    for tag,runs in batches.items():
        lines.extend([f"## {tag} ({len(runs)} runs)","",
                      f"Median pre-event reference across runs {np.median([x[0] for x in runs]):.3f} ms.","",
                      "| Pairs | Eligible | r > .90 | Share high | Peak ratio ≥ 2 (all) | Mean r | Mean centered CCC | Mean STD (ms) | Mean NSTD |",
                      "|---|---|---|---|---|---|---|---|---|"])
        stats=[]
        for j,label in ((1,"Same"),(0,"Other")):
            rs=[v[j] for _,v in runs]
            r=Counter()
            for a in rs:
                r.update(a)
            stats.append((label,r,rs))
            n=r["n"]
            avg=" | ".join(f"{r[k]/n:.4f}" if n else "—" for k in ("rho","ccc","std","norm"))
            lines.append(f"| {label} | {n} | {r['high']} | {pct(r['high'],n)} | {pct(r['peak2'],n)} | {avg} |")
        lines.extend(["","| Pairs | High r subset | Count | 1–1.05 | 1.05–1.10 | 1.10–1.20 | 1.20–1.50 | 1.50–2 | ≥ 2 | ≥ 1.50 |",
                      "|---|---|---|---|---|---|---|---|---|---|"])
        for label,r,rs in stats:
            for key in ("all","both","strong"):
                h=hist(r,key)
                n=sum(h)
                assert n==r["high"] if key=="all" else n<=r["high"]
                lines.append(f"| {label} | {key} | {n} | "+" | ".join(pct(v,n) for v in h+[sum(h[4:])])+" |")
        lines.extend(["","| High r pairs | Ratio ≥ 1.5, equal run weights | Runs with high r | Peak ratio ≥ 2 | Slope interval excludes 1 | Mean normalized regression residual |",
                      "|---|---|---|---|---|---|"])
        for label,r,rs in stats:
            ns=[sum(hist(a,"all")[4:])/a["high"] for a in rs if a["high"]]
            n=r["high"]
            resid=f"{r['resid']/n:.4f}" if n else "—"
            lines.append(f"| {label} | {pct(sum(ns),len(ns))} | {len(ns)} | {pct(r['highpeak'],n)} | {pct(r['unit_out'],n)} | {resid} |")
        lines.append("")
    (Q.HERE/"scale-pairs.md").write_text("\n".join(lines))


if __name__=="__main__":
    main()
