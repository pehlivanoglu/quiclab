#!/usr/bin/env python3
"""Figure-ready data for paper section 7.5 (scalability and computational cost), user request 2026-12-01. Reading
only; no run. Every value comes from an existing file named below; definitions as R/cfg.py (entries / measure).

DETECTOR VERSION: every simulation grouping row here uses the OLD frozen shadow-v2 OWD detector (event lists of
simgv, 2026-11-30). The 2026-12-01 detector has not been run on simulation (d1201 pass pending), so these are not
final paper numbers for the current detector; re-run this script after the d1201 pass and the rows rebuild.

Inputs
  analysis-cache/.../fbr/rows-simbase.jsonl   ours (v2 = grouping v2; variant S gives identical output, R/s_check.py),
                                              trivial one / alone (34 sim runs)
  analysis-cache/.../fbr/rows-fi02.jsonl      FlowBot, the paper's 2-input model from the authors' data (fi02)
  analysis-cache/.../fbr/rows-fbr.jsonl       FlowBot retrained on our data (fbr_owdslr; 100 and 300 clients only)
  analysis-cache/.../scost/runs.jsonl         grouping cost per event (refinement, merge), frozen and S, 34 runs
  analysis-cache/.../rq4-cost.json            detector per-update cost (R/rq4.py cost)
Outputs (R/sec75/)
  sim-grouping-perrun.csv, sim-grouping-percfg.csv, grouping-cost-perrun.csv, grouping-cost-summary.csv,
  detector-cost.csv
"""
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = HERE / "sec75"
KS = (1, 3, 5, 10)
SRC = (("rows-simbase.jsonl", (("v2", "ours (grouping v2)"), ("one", "all in one group"), ("alone", "every client alone"))),
       ("rows-fi02.jsonl", (("fi02", "FlowBot paper model (fi02)"),)),
       ("rows-fbr.jsonl", (("fbr", "FlowBot retrained (fbr_owdslr)"),)))


def group(r):
    s = r["set"]
    return {"simulation, 100 clients": "100", "simulation, 300 clients": "300 dense (C2 L10)"}.get(
        s, "1000 C5" if s.startswith("simulation, C5") else "1000 C3/C4")


def seed(run):
    m = re.search(r"-r(\d+)(\.a\d+)?$", run)
    return int(m.group(1)) if m else None


def method_key(r, m):
    """the method key inside a row file (fi02 / fbr files hold FlowBot under their own key)"""
    if m in r["methods"]:
        return m
    ks = [k for k in r["methods"] if k not in ("v2", "unmerged", "notol", "one", "alone")]
    return ks[0] if len(ks) == 1 else None


def vals(rs, m):
    a = CF.measure([x for r in rs for x in CF.entries(r, method_key(r, m), None)])
    if a is None:
        return None
    v = {"F1": a["F1"], "ARI": a["ARI"], "exact_n": a["exact_n"], "leaves": a["leaves"], "exact": a["exact"],
         "outside_last_own": a["outside"]}
    fr = [r["methods"][method_key(r, m)]["frag"] for r in rs]
    v["ungrouped_end_n"] = sum(f["outside"] for f in fr)
    v["clients_end"] = sum(f["clients"] for f in fr)
    for k in KS:
        e = CF.measure([x for r in rs for x in CF.entries(r, method_key(r, m), k)])
        v[f"exact_after_{k}_n"] = 0 if e is None else e["exact_n"]
        v[f"exact_after_{k}_eligible"] = 0 if e is None else e["leaves"]
    return v


def main():
    OUT.mkdir(exist_ok=True)
    per_run, per_cfg = [], []
    for f, methods in SRC:
        rows = [json.loads(x) for x in (CR / "fbr" / f).read_text().splitlines() if x.strip()]
        rows = [r for r in rows if r.get("methods") and r["run"].startswith("sim") and "error" not in r]
        for m, lab in methods:
            by = defaultdict(list)
            for r in rows:
                if method_key(r, m) is None:
                    continue
                v = vals([r], m)
                if v is None:
                    continue
                sizes = sorted(r["leaves"].values())
                per_run.append({"method": lab, "set": group(r), "config": CF.cfg_of(r["run"]), "run": r["run"],
                                "seed": seed(r["run"]), "clients": r["clients"], "true_leaves": len(sizes),
                                "leaf_sizes": " ".join(map(str, sizes)), "events": r["events"], "duration_s": r.get("duration"),
                                "detector": r.get("detector"), **{k: (round(x, 4) if isinstance(x, float) else x) for k, x in v.items()}})
                by[(group(r), CF.cfg_of(r["run"]))].append(r)
            for (g, c), rs in sorted(by.items()):
                v = vals(rs, m)
                per_cfg.append({"method": lab, "set": g, "config": c, "runs": len(rs), "seeds": " ".join(str(seed(r["run"])) for r in rs),
                                "clients": rs[0]["clients"], "true_leaves": sum(len(r["leaves"]) for r in rs),
                                "events": sum(r["events"] for r in rs),
                                **{k: (round(x, 4) if isinstance(x, float) else x) for k, x in v.items()}})
    for name, rows in (("sim-grouping-perrun.csv", per_run), ("sim-grouping-percfg.csv", per_cfg)):
        with open(OUT / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    # grouping cost
    cost = [json.loads(x) for x in (CR / "scost" / "runs.jsonl").read_text().splitlines() if x.strip()]
    cr, cs = [], []
    pct = lambda a, q: float(np.percentile(a, q)) if len(a) else None  # noqa: E731
    for r in cost:
        ref, mer = np.array(r["refine_ms"], float), np.array(r["merge_ms"], float)
        tot = ref + mer
        cr.append({"variant": r["variant"], "set": r["group"], "run": r["run"], "clients": r["clients"], "events": r["events"],
                   "blocks_end": r["blocks_end"], "peak_rss_mb": round(r["peak_rss_mb"], 1),
                   **{f"{n}_{s}": round(f(a), 4) for n, a in (("refine_ms", ref), ("merge_ms", mer), ("total_ms", tot))
                      for s, f in (("p50", lambda a: pct(a, 50)), ("p90", lambda a: pct(a, 90)), ("p99", lambda a: pct(a, 99)),
                                   ("max", lambda a: float(a.max())), ("mean", lambda a: float(a.mean())))}})
    by = defaultdict(list)
    for r in cost:
        by[(r["variant"], r["group"])].append(r)
    for (v, g), rs in sorted(by.items()):
        ref = np.concatenate([np.array(r["refine_ms"], float) for r in rs])
        mer = np.concatenate([np.array(r["merge_ms"], float) for r in rs])
        tot = np.concatenate([np.array(r["refine_ms"], float) + np.array(r["merge_ms"], float) for r in rs])
        be = np.array([r["blocks_end"] for r in rs], float)
        cs.append({"variant": v, "set": g, "runs": len(rs), "events": len(tot),
                   "blocks_end_p50": pct(be, 50), "blocks_end_p90": round(pct(be, 90), 1), "blocks_end_max": float(be.max()),
                   **{f"{n}_{s}": round(f(a), 4) for n, a in (("refine_ms", ref), ("merge_ms", mer), ("total_ms", tot))
                      for s, f in (("p50", lambda a: pct(a, 50)), ("p90", lambda a: pct(a, 90)), ("p99", lambda a: pct(a, 99)),
                                   ("max", lambda a: float(a.max())))},
                   "per_run_mean_median_refine_ms": round(float(np.median([np.mean(r["refine_ms"]) for r in rs])), 4),
                   "per_run_mean_median_merge_ms": round(float(np.median([np.mean(r["merge_ms"]) for r in rs])), 4)})
    for name, rows in (("grouping-cost-perrun.csv", cr), ("grouping-cost-summary.csv", cs)):
        with open(OUT / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    d = json.loads((CR / "rq4-cost.json").read_text())
    with open(OUT / "detector-cost.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["clients", "flows", "runs", "updates", "mean_us", "p50_us", "p99_us", "max_us", "core_share_30hz_computed"])
        for n in ("100", "300", "1000"):
            x = d[n]
            w.writerow([n, x["flows"], x["runs"], x["updates"], round(x["mean_us"], 3), x["p50_us"], round(x["p99_us"], 3),
                        x["max_us"], round(x["core_share_30hz"], 4)])
    print(f"per-run rows {len(per_run)}, per-config rows {len(per_cfg)}, cost runs {len(cr)}")
    for r in per_cfg:
        if r["method"].startswith("ours"):
            pass
    agg = defaultdict(list)
    for r in per_cfg:
        agg[(r["method"], r["set"])].append(r)
    for (m, s), rs in sorted(agg.items()):
        print(f"{m:34s} {s:20s} cfgs {len(rs):2d} F1 {np.mean([r['F1'] for r in rs]):.3f} ARI {np.mean([r['ARI'] for r in rs]):.3f} "
              f"exact {np.mean([r['exact'] for r in rs]):.3f} ({sum(r['exact_n'] for r in rs)}/{sum(r['leaves'] for r in rs)}) "
              f"ungrouped {sum(r['ungrouped_end_n'] for r in rs)}/{sum(r['clients_end'] for r in rs)}")
    for r in cs:
        print(r["variant"], r["set"], r["events"], "refine p50", r["refine_ms_p50"], "merge p50", r["merge_ms_p50"],
              "total p50/p90/p99/max", r["total_ms_p50"], r["total_ms_p90"], r["total_ms_p99"], r["total_ms_max"],
              "blocks p50/p90/max", r["blocks_end_p50"], r["blocks_end_p90"], r["blocks_end_max"])


if __name__ == "__main__":
    main()
