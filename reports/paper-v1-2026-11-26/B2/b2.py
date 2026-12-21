#!/usr/bin/env python3
"""B2 step 2: DCW, rmcatSBD (RFC 8382) and dcSBD scored with the paper measure, refine/corr layout.

    b2.py read     -> B2/read-rows.jsonl (one line per run and method, as refine/corr/read-rows.jsonl)
    b2.py report   -> B2/summary.md

Runs and events: the chosen method's runs and events with correction (a) (refine/corr/build-rows.jsonl, cfg "a",
sets "emulation" = dev 77 and "emulation, held-out" = 107), so own events, true leaves and k are the same objects as
in the lead row.
Reading rule (P, proposed, waiting for the user): at each event close the method's grouping is the labels of its
latest window that has ended by then (window start + length <= close); clients sharing a label form a group; a client
alone in its label is not placed; before the first ended window nothing is placed. sub-ctrl is dropped.
Scorer: gscore.Track and fb_report / evwin_report unchanged. Window labels: scope-2026-11-20/sbd8/rows.jsonl (101
held-out runs, 2026-11-21) and B2/rows.jsonl (dev 77 + 6 held-out, labels.py, same code).
"""
from __future__ import annotations

import bisect
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
NPRC = REP / "npr-2026-11-17" / "incr" / "nprc"
sys.path[:0] = [str(NPRC)]
import evwin_report as EVR  # noqa: E402
import fb_report as FB  # noqa: E402
from gscore import Track  # noqa: E402

CORR = NPRC / "refine" / "corr"
LABELS = (REP / "scope-2026-11-20" / "sbd8" / "rows.jsonl", HERE / "rows.jsonl")
METHODS = (("rmcat_sbd", "RFC 8382 SBD"), ("dc_sbd", "dcSBD"), ("dcw", "DCW"))
SETS = ("emulation", "emulation, held-out")
LEAD = "v1 t0.05 95"
OUT = HERE / "read-rows.jsonl"
CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))


def bare(run: str) -> str:
    return run.split("-", 2)[2] if run.startswith("HO-") else run


def labels() -> dict:
    out = {}
    for f in LABELS:
        for x in f.read_text().splitlines():
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                out.setdefault(r["run"], r["windows"])
    return out


def read():
    L = labels()
    M = [json.loads(x) for x in (CORR / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    M = [m for m in M if m["cfg"] == "a" and m["set"] in SETS]
    missing = []
    with OUT.open("w") as fh:
        for m in M:
            w = L.get(bare(m["run"]))
            if w is None:
                missing.append(m["run"])
                continue
            d = pickle.loads(Path(m["cache"]).read_bytes())
            clients, leaves, own, events = d["clients"], d["leaves"], d["own"], d["events"]
            cset = set(clients)
            seq, acc = [], {}
            for i in range(len(events)):
                for n in own[i]:
                    acc[n] = acc.get(n, 0) + 1
                seq.append(dict(acc))
            rows = []
            for meth, _ in METHODS:
                wins = sorted(w[meth], key=lambda z: z[0] + z[1])
                ends = [a + b for a, b, _ in wins]
                tr = Track(clients, leaves, len(events))
                for i, (t0, close, _n) in enumerate(events):
                    j = bisect.bisect_right(ends, close + 1e-9) - 1
                    groups, placed = [], set()
                    if j >= 0:
                        by = {}
                        for c, lab in wins[j][2]:
                            if c in cset:
                                by.setdefault(lab, set()).add(c)
                        groups = [g for g in by.values() if len(g) >= 2]
                        placed = set().union(*groups) if groups else set()
                    tr.update(i, groups, placed, seq[i], 0.0)
                rows.append({"reader": meth, **tr.result()})
            fh.write(json.dumps({"run": m["run"], "set": m["set"], "cfg": "a", "clients": len(clients),
                                 "events": len(events), "leaves": {n: len(v) for n, v in leaves.items()},
                                 "rows": rows}, default=float) + "\n")
    print(f"{len(M) - len(missing)} runs read; no labels: {len(missing)} {missing[:8]}")


def cls(i):
    out = []
    for _, lo, hi in CL:
        v, nv = [], 0
        for p, x in i:
            for n, sz in p["leaves"].items():
                if lo <= sz <= hi:
                    f = x["first"].get(n)
                    if f:
                        v.append(f[1])
                    else:
                        nv += 1
        out.append("-" if not v and not nv else (f"{np.median(v):.0f} / {np.percentile(v, 90):.0f}" if v else "- / -")
                   + f"; never {nv}/{len(v) + nv}")
    return out


def report():
    B = [json.loads(x) for x in OUT.read_text().splitlines() if x.strip()]
    C = [json.loads(x) for x in (CORR / "read-rows.jsonl").read_text().splitlines() if x.strip()]
    L = ["# B2: grouping baselines with the paper measure (user note 2026-11-26)\n", __doc__.strip() + "\n",
         "FlowBot P/R/F1 by the leaf's own events (own convention, leaf-size weighted, fb_report.own_fb) at k 1 / 2 / 3 / "
         "5 / 7 / 10 | at the end | mean from the first event | groups : true leaves at the end | not placed at the end; "
         "then the separation event per leaf-size class (median / p90 own events; never / leaves). Cost column left out "
         "(time measurement of the baselines not needed, user note).\n"]
    for s in SETS:
        L += [f"## {s}\n", "| reader | runs | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | "
              "not placed | " + " | ".join(c[0] for c in CL) + " |", "|---|---|---|---|---|---|---|" + "---|" * len(CL)]
        lead = [(p, x) for p in C if p["set"] == s and p["cfg"] == "a" for x in p["rows"] if x["reader"] == LEAD]
        runs_b = {p["run"] for p in B if p["set"] == s}
        lead_same = [(p, x) for p, x in lead if p["run"] in runs_b]
        rows = [("**chosen: v1 0.05, 95 %, (a)**", lead)]
        if len(lead_same) != len(lead):
            rows.append(("chosen, same runs as the baselines", lead_same))
        rows += [(lab, [(p, x) for p in B if p["set"] == s for x in p["rows"] if x["reader"] == m]) for m, lab in METHODS]
        for lab, it in rows:
            if it:
                L.append(f"| {lab} | {len({p['run'] for p, _ in it})} | {EVR.fb_row(it)} | " + " | ".join(cls(it)) + " |")
        L.append("")
    L += ["## Notes\n",
          "- All table values are measured (M). The reading rule at the event close is a proposal (P); it waits for the user.",
          "- Baseline settings as before (sbd8.py, 2026-11-21): DCW window 1.5 s, threshold 0.8; SBD windows 0.35 s; input "
          "oracle receiver OWD (5 ms, sample-and-hold) + sender-declared loss. Labels for 101 held-out runs reused from "
          "scope-2026-11-20/sbd8/rows.jsonl; dev 77 + 6 v4-L6-ppar computed now with the same code (B2/labels.py, 83 runs, 0 "
          "errors, run folders unchanged).",
          "- Under the own convention a group of one and an unplaced client score the same; 'not placed' counts clients in no "
          "group of >= 2 at the end.",
          "- No cell has fewer than 3 runs."]
    (HERE / "summary.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    {"read": read, "report": report}[sys.argv[1]]()
