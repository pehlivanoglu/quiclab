#!/usr/bin/env python3
"""Grouping with the current detector (2026-12-01) and grouping variant S on the final list G including K7 (status
report 2026-12-01). Reading only: rows analysis-cache/.../rescore/rows-emu.jsonl (R/rescore.py grows), list
R/lists-final.csv (G == True). Measures as R/cfg.py (entries / measure, unchanged):
  reading instant = each leaf's last own event; F1 from size-weighted P and R; ARI size-weighted; exact = exact leaves /
  leaves; outside = size-weighted share of a leaf's clients in no group; exact after k = the same reading after the
  k-th own event of the leaf (leaves with at least k own events); strict outside = clients of the run in no group of
  >= 2 at the end of the run (frag).
Summary: mean over configurations (a configuration pools the leaves of its runs, cfg.py form A), pooled beside; by
queue type the mean over the configurations of that queue type.

    grp-now.py   -> R/grp-now.md
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402

ROWS = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/rescore/rows-emu.jsonl")
METHODS = [("v2", "ours (variant S)"), ("rfc8382", "RFC 8382 (corrected)"), ("hayes", "Hayes et al. (corrected)"),
           ("dcw", "DCW"), ("dc_sbd", "dcSBD (FlowBot code)"), ("rmcat_sbd", "RFC 8382 SBD (FlowBot code, side)"),
           ("fb02", "FlowBot r 0.2"), ("fb04", "FlowBot r 0.4"), ("fbnn02", "FlowBot NN r 0.2 (side)"),
           ("fbnn04", "FlowBot NN r 0.4 (side)"), ("one", "all in one group (trivial)"), ("alone", "every client alone (trivial)")]
KS = (1, 3, 5, 10)
COLS = ["F1", "ARI", "exact", "outside"] + [f"exact@{k}" for k in KS]


def cfg_values(rs, m):
    A = CF.measure([x for r in rs for x in CF.entries(r, m, None)])
    if A is None:
        return None
    v = {k: A[k] for k in ("F1", "ARI", "exact", "outside")}
    for k in KS:
        a = CF.measure([x for r in rs for x in CF.entries(r, m, k)])
        v[f"exact@{k}"] = None if a is None else a["exact"]
    return v


def mean_over(vals, col):
    x = [v[col] for v in vals if v is not None and v[col] is not None]
    return (float(np.mean(x)), len(x)) if x else (None, 0)


def main():
    G = {r["run"]: r for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["G"] == "True"}
    rows = [json.loads(x) for x in ROWS.read_text().splitlines() if x.strip()]
    bad = [r.get("run") for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r and r["run"] in G]
    missing = sorted(set(G) - {r["run"] for r in rows})
    by = defaultdict(list)
    for r in rows:
        by[CF.cfg_of(r["run"])].append(r)
    q = {c: G[rs[0]["run"]]["queue"] for c, rs in by.items()}
    k7 = sum(1 for r in rows if "K7" in G[r["run"]]["campaign"])
    L = ["# Grouping with the current detector, variant S, final list G including K7", "",
         "R/grp-now.py (reading only). Rows: analysis-cache/paper-v1-2026-11-27/rescore/rows-emu.jsonl (rescore.py grows, "
         "detector of 2026-12-01: loss window 2, loss gate 2, floors 1 ms / 0.001, packets counted; G 72, 33 ms; grouping "
         "variant S). Event lists: min-RTT alignment causal (adapter default), as the frozen chain.", "",
         f"**List G: {len(by)} configurations, {len(rows)} runs** ({k7} of them K7); runs of G without a row: {len(missing)} "
         f"{missing[:5]}; rows with an error: {len(bad)}. All of G is multi-leaf (single-leaf runs are out of G by rule).", "",
         "Reading instant: each leaf's last own event (cfg.py form A: a configuration pools its runs' leaves). "
         "exact@k = after the leaf's k-th own event (leaves with >= k own events). outside = size-weighted share of a "
         "leaf's clients in no group. Strict outside (end of run, clients in no group of >= 2) in the last column of the "
         "pooled table.", "",
         "## Mean over configurations", "",
         "| method | " + " | ".join(COLS) + " | configurations |", "|---|" + "---|" * (len(COLS) + 1)]
    res = {}
    for m, lab in METHODS:
        per = {c: cfg_values(rs, m) for c, rs in by.items() if all(m in r["methods"] for r in rs)}
        res[m] = per
        cells = [mean_over(per.values(), col) for col in COLS]
        L.append(f"| {lab} | " + " | ".join("-" if v is None else f"{v:.3f}" for v, _n in cells) + f" | {len(per)} |")
    L += ["", "## Pooled over all leaves (beside)", "", "| method | F1 | ARI | exact | outside | " +
          " | ".join(f"exact@{k}" for k in KS) + " | strict outside (end) |", "|---|" + "---|" * (5 + len(KS))]
    for m, lab in METHODS:
        rs = [r for r in rows if m in r["methods"]]
        A = CF.measure([x for r in rs for x in CF.entries(r, m, None)])
        ek = [CF.measure([x for r in rs for x in CF.entries(r, m, k)]) for k in KS]
        so = CF.byk_strict(rs, m)
        L.append(f"| {lab} | " + " | ".join(f"{A[k]:.3f}" for k in ("F1", "ARI", "exact", "outside")) + " | " +
                 " | ".join("-" if e is None else f"{e['exact']:.3f} ({e['leaves']})" for e in ek) + f" | {so:.3f} |")
    for col in ("F1", "ARI", "exact", "outside", "exact@1", "exact@3", "exact@5", "exact@10"):
        qs = sorted(set(q.values()))
        L += ["", f"## By queue type: {col} (mean over the configurations of the queue type)", "",
              "| method | " + " | ".join(f"{x} ({sum(1 for c in by if q[c] == x)})" for x in qs) + " |", "|---|" + "---|" * len(qs)]
        for m, lab in METHODS:
            L.append(f"| {lab} | " + " | ".join(
                (lambda v: "-" if v[0] is None else f"{v[0]:.3f}")(mean_over([res[m][c] for c in res[m] if q[c] == x], col)) for x in qs) + " |")
    (HERE / "grp-now.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:30]))


if __name__ == "__main__":
    main()
