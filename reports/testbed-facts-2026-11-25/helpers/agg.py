import json, sys
from collections import Counter, defaultdict
D = sys.argv[1]
R = json.load(open(f"{D}/scen-rows.json"))
det = {(json.loads(l)["campaign"], json.loads(l)["run"]) for l in open("reports/detpass-2026-11-21/rows/rows.jsonl")}
def gate(r): return "smoke" in r["campaign"] or r["block"] == "GATE" or ("_v3" in r["campaign"] and str(r["block"]) in ("G1", "G2", "G3"))
short = lambda c: c.split("_", 2)[-1]
def fmt(v): return ", ".join(f"{k} {n}" for k, n in sorted(v.items(), key=lambda x: -x[1]))
def table(rows, key):
    G = defaultdict(list)
    for r in rows: G[key(r)].append(r)
    out = []
    for k, rs in sorted(G.items(), key=lambda x: -len(x[1])):
        kinds, tg, aqm, cc, camp, blocks, topo, us, ds, pts, bg = (Counter() for _ in range(11))
        gaps = []
        for r in rs:
            kinds.update(r["kinds"]); tg.update(r["targets"]); aqm[r["aqm"]] += 1; camp[short(r["campaign"])] += 1
            blocks[str(r["block"])] += 1; topo[r["topology"]] += 1; cc.update(r["cc"]); us.update(r["u"]); ds.update(r["d"])
            pts[f"{r['s']}/{r['U']}"] += 1; bg[str(r["bg"])] += 1
            if r["gap_med"] is not None: gaps.append(r["gap_med"])
        nc = [r["n_clients"] for r in rs]; sh = Counter(n for r in rs for n in r["shaped"])
        out.append({"type": k, "blocks": fmt(blocks), "topology": fmt(topo), "clients": f"{min(nc)}-{max(nc)}", "shaped links": fmt(sh),
                    "stimulus kinds (windows)": fmt(kinds) or "none", "targets": fmt(tg) or "-", "u": ", ".join(sorted(us)), "d (s)": ", ".join(sorted(ds, key=float)),
                    "median gap between starts (s)": f"{sorted(gaps)[len(gaps)//2]:.1f}" if gaps else "-", "s/U": fmt(pts), "background": fmt(bg),
                    "queues": fmt(aqm), "CC": fmt(cc), "runs": len(rs), "hours": round(sum(r["dur"] for r in rs) / 3600, 2), "campaigns": fmt(camp),
                    "in 546-run detector list": sum((r["campaign"], r["run"]) in det for r in rs)})
    return out
A = [r for r in R if not gate(r) and r["n_shaped"] == 1]
dev = [r for r in R if r["run"] in {x.strip().split("/")[-1] for x in open(f"{D}/dev-runs.txt")} and not gate(r) and "rerun" not in r["campaign"]]
ho = [r for r in R if r["run"] in {x.strip().split("/")[-1] for x in open(f"{D}/heldout-runs.txt")} and not gate(r) and "rerun" not in r["campaign"]]
res = {"a": table(A, lambda r: r["type"]), "b_dev": table(dev, lambda r: r["type"]), "b_ho": table(ho, lambda r: r["type"])}
json.dump(res, open(f"{D}/scenarios.json", "w"), indent=1)
print("A runs", len(A), "dev", len(dev), "ho", len(ho), "A in546", sum((r["campaign"], r["run"]) in det for r in A))
print("546 by n_shaped", Counter(r["n_shaped"] for r in R if (r["campaign"], r["run"]) in det))
cols = ["type", "blocks", "topology", "clients", "shaped links", "stimulus kinds (windows)", "targets", "u", "d (s)", "median gap between starts (s)", "s/U", "background", "queues", "CC", "runs", "hours", "campaigns", "in 546-run detector list"]
md = []
for name, rows in (("(a) detector-only runs: one shaped bottleneck (topologies base, access, rev), all campaigns, gate and smoke runs excluded", res["a"]),
                   ("(b) grouping runs, development list (77)", res["b_dev"]), ("(b) grouping runs, held-out list (107)", res["b_ho"])):
    md += [f"## {name}", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    md += ["| " + " | ".join(str(x[c]) for c in cols) + " |" for x in rows] + [""]
open(f"{D}/scenarios-tables.md", "w").write("\n".join(md))
