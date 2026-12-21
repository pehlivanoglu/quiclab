#!/usr/bin/env python3
"""T1 tables from T1 rows (t1.py rows) -> T1/t1-*.csv, T1/tables.md. Also Part A4: plan vs GT1 congested links per event
(C8 rows)."""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import t1  # noqa: E402
import stepb_report as S  # noqa: E402

QS = ("pfifo", "codel", "pie", "fq_codel", "red", "cake")


def F(v, d=3):
    return "-" if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else f"{v:.{d}f}"


def MS(v):
    return "-" if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else f"{1000 * v:.0f}"


def main():
    acc = defaultdict(lambda: {"T": [], "Q": [], "X": Counter(), "D": Counter(), "leads": [], "runs": 0})
    for line in open(t1.ROWS):
        r = json.loads(line)
        gs = ["all", f"AQM {r['aqm']}", f"CC {'Copa' if r['cc'] == 'copa' else 'BBR'}"]
        for d, v in r["det"].items():
            for g in gs:
                a = acc[(d, g)]
                a["T"] += v["T"]
                a["Q"] += v["Q"]
                a["X"].update(v["X"])
                a["D"].update(v["D"])
                a["leads"] += v["leads"]
                a["runs"] += 1
    groups = ["all"] + [f"AQM {q}" for q in QS] + ["CC BBR", "CC Copa"]
    rows, L = [], []
    head = ["detector", "group", "runs",
            "precision GT-Q (current)", "precision GT-L", "precision GT-H 600",
            "onset recall GT-L (current)", "onset recall GT-Q", "alarm-on recall GT-L (current)", "alarm-on recall GT-Q",
            "delay p50 ms from GT-Q t_obs (current L_obs)", "delay p90 ms GT-Q", "delay p50 ms from GT-L onset", "delay p90 ms GT-L",
            "FA per flow-hour of GT-L CLEAR time (current)", "FA per flow-hour outside GT-Q collars and gray",
            "FA per flow-hour outside GT-H collars and gray", "on at harm 600 (current)", "lead >= 0 / 0.25 / 0.5 / 1 s before harm",
            "GT-Q episodes", "GT-L episodes", "alarm starts in flows without a forward GT-Q episode",
            "delay p50 ms from GT-Q t0 (L_0)", "delay p90 ms from GT-Q t0 (L_0)"]
    for d in t1.DETS:
        for g in groups:
            a = acc.get((d, g))
            if not a or not a["T"]:
                continue
            m = S.summarize(a["T"], a["Q"])
            X = a["X"]
            row = [t1.DETS[d], g, a["runs"], m["P_Q"], m["P_L"], X["h_tp"] / X["h_den"] if X["h_den"] else math.nan,
                   m["R"], X["q_det"] / X["q_ep"] if X["q_ep"] else math.nan, m["AON"], X["q_aon"] / X["q_ep"] if X["q_ep"] else math.nan,
                   m["LOBS50"], m["LOBS90"], m["D50"], m["D90"], 60 * m["FA"],
                   X["q_fp"] / (X["q_free_s"] / 3600) if X["q_free_s"] else math.nan,
                   X["h_fp"] / (X["h_free_s"] / 3600) if X["h_free_s"] else math.nan,
                   m["HARM"], "/".join(F(x, 2) for x in m["lead"]), X["q_ep"], m["ep"], X["noq_flow_starts"], m["L050"], m["L090"]]
            rows.append(row)
    with open(HERE / "t1-truth-switch.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)
    # markdown: v3 per group, then all detectors at 'all'
    def mdrow(r):
        return (f"| {r[0]} | {r[1]} | {r[2]} | {F(r[3])} / {F(r[4])} / {F(r[5])} | {F(r[6])} / {F(r[7])} | {F(r[8])} / {F(r[9])} | "
                f"{MS(r[10])} / {MS(r[11])} | {MS(r[22])} / {MS(r[23])} | {MS(r[12])} / {MS(r[13])} | {F(r[14], 2)} / {F(r[15], 2)} / {F(r[16], 2)} | {F(r[17])} | {r[18]} |")
    H = ("| detector | group | runs | precision GT-Q (current) / GT-L / GT-H | onset recall GT-L (current) / GT-Q | alarm-on recall GT-L "
         "(current) / GT-Q | delay p50 / p90 ms from GT-Q t_obs (current) | delay p50 / p90 ms from GT-Q t0 (queue start) | delay p50 / p90 ms from GT-L onset | FA per flow-hour: "
         "GT-L CLEAR (current) / outside GT-Q / outside GT-H | on at harm (current) | lead >= 0 / 0.25 / 0.5 / 1 s |")
    L += ["### B1. Detector v3, per group", "", H, "|" + "---|" * 12]
    L += [mdrow(r) for r in rows if r[0] == "detector v3"]
    L += ["", "### B2. Every detector of B-detector-v3.md, all 546 runs", "", H, "|" + "---|" * 12]
    L += [mdrow(r) for r in rows if r[1] == "all"]
    # disagreement
    dcsv = []
    L += ["", "### B3. Alarm starts by GT-Q class x GT-L class (raw starts after warm-up, flows with a forward GT-Q episode), per detector, all runs", ""]
    for d in t1.DETS:
        a = acc.get((d, "all"))
        if not a:
            continue
        D = a["D"]
        tot = sum(v for k, v in D.items() if k.count("|") == 1)
        L += [f"**{t1.DETS[d]}** ({tot} alarm starts; {int(a['X']['noq_flow_starts'])} more in flows without a forward GT-Q episode)", "",
              "| GT-Q class | GT-L class | starts | share | sub-class (counts) |", "|---|---|---|---|---|"]
        for k, v in sorted(((k, v) for k, v in D.items() if k.count("|") == 1), key=lambda x: -x[1]):
            subs = {kk.split("|", 2)[2]: vv for kk, vv in D.items() if kk.count("|") == 2 and kk.startswith(k + "|")}
            qc, lc = k.split("|")
            L.append(f"| {qc} | {lc} | {v} | {v / tot:.3f} | " + "; ".join(f"{s}: {n}" for s, n in sorted(subs.items(), key=lambda x: -x[1])) + " |")
            dcsv.append([t1.DETS[d], qc, lc, v, v / tot, json.dumps(subs)])
        ld = a["leads"]
        if ld:
            L += ["", f"Alarm before the client-side period (GT-Q collar, GT-L onset later in it): {len(ld)} starts; lead to the GT-L onset "
                  f"p10 / p50 / p90 = {np.percentile(ld, 10):.2f} / {np.percentile(ld, 50):.2f} / {np.percentile(ld, 90):.2f} s", ""]
        else:
            L.append("")
    with open(HERE / "t1-disagreement.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector", "GT-Q class", "GT-L class", "starts", "share", "sub-classes"])
        w.writerows(dcsv)
    # A4: plan vs GT1 congested links per event (C8 rows)
    agr = defaultdict(Counter)
    for x in (HERE.parent / "C8" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if not r.get("has_gt1"):
            continue
        for e in r["ev"]:
            p, g = set(e["plan0.5"]), set(e["gt10.5"] or [])
            k = ("same set" if p == g else "plan only (GT1 none)" if p and not g else "GT1 only (plan none)" if g and not p
                 else "plan ⊂ GT1" if p < g else "GT1 ⊂ plan" if g < p else "different sets")
            agr[r["set"]][k] += 1
    L += ["", "### A4. Congested links of an event: plan windows against GT1 episodes (C8 rows, tol 0.5 s, runs with GT1)", "",
          "| data set | events | same set | plan ⊂ GT1 | GT1 ⊂ plan | different sets | plan only | GT1 only |", "|---|---|---|---|---|---|---|---|"]
    acsv = []
    for s, c in agr.items():
        n = sum(c.values())
        cells = [c[k] for k in ("same set", "plan ⊂ GT1", "GT1 ⊂ plan", "different sets", "plan only (GT1 none)", "GT1 only (plan none)")]
        L.append(f"| {s} | {n} | " + " | ".join(f"{v} ({v / n:.2f})" for v in cells) + " |")
        acsv.append([s, n, *cells])
    with open(HERE / "t1-plan-vs-gt1.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "events", "same", "plan subset of GT1", "GT1 subset of plan", "different", "plan only", "GT1 only"])
        w.writerows(acsv)
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    main()
