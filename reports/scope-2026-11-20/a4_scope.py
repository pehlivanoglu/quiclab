#!/usr/bin/env python3
"""Part 3 of the scope work (user 2026-11-20, decided after the A.4 result): the A.4 main / robustness tables with
in-scope / out-of-scope / mixed / flagged-or-none columns next to the frozen totals. From a4/valset/rows.jsonl and
runs.jsonl (scope.py, plan only). Intervals: a4.Boot unchanged (same draws; a column restricted to a subset uses the
drawn runs in it, as the a4 breakdown columns). The frozen decision table and its outcome are not touched.
L3-L6 (unseen): their runs stay in the frozen totals as before and are left out of every split column (L6 would be
"in", L3-L5 "out" by the rule); no score of theirs alone is shown.

    a4_scope.py   -> a4-scope.md
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
A4 = ROOT / "reports" / "npr-2026-11-17" / "a4"
sys.path.insert(0, str(A4))
import a4  # noqa: E402

CANDS = ("NPR-B", "NPR-A", "NPR-A10", "SETS-v1.1")
WITHHELD = ("L3", "L4", "L5", "L6")
DIS = ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl"


def f_(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def main():
    sc = {}
    for x in (HERE / "runs.jsonl").read_text().splitlines():
        r = json.loads(x)
        if r["campaign"] in ("K1", "K2", "K3", "rerun"):
            sc[r["run"].replace("ip1p2", "ip1.2") if r["campaign"] == "rerun" else r["run"]] = r
    R = [json.loads(x) for x in (A4 / "valset" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["table"] != "extra"]
    cols = defaultdict(list)
    for r in R:
        cols[f"{r['table']} {a4.seed_col(r['rep'])}"].append(r)
    for c in cols:
        cols[c].sort(key=lambda r: r["run"])        # as a4.cmd_report
    boot = a4.Boot(cols)
    lost = {json.loads(x)["run"] for x in DIS.read_text().splitlines() if json.loads(x).get("early")}

    def status(r):
        if r["block"] in WITHHELD:
            return "unseen"                          # in the frozen totals only
        return sc[r["run"]]["status"]           # scope.py v3: in / together / over / mixed / impairment / calm

    groups = tuple((lab, lambda r, k=k: status(r) == k) for k, lab in (
        ("in", "in scope"), ("together", "always congested together"), ("over", "over level"), ("mixed", "mixed"),
        ("impairment", "impairment"), ("calm", "calm")))
    L = ["# A.4 tables split by scope v3 (POST-HOC: the rule was set by the user after the A.4 result and the factor "
         "table, its stated reason; the frozen decision table and its \"not reliable\" outcome are unchanged)\n"]
    used = [r for r in R]
    L.append(f"Client disconnects (standing rule): {len([r for r in used if r['run'] in lost])} of {len(used)} runs "
             f"in these tables had a client whose connection ended early: {sorted({r['run'] for r in used} & lost)}.\n")
    L.append("Scope v3 from the plan only (scope.py docstring): duration free; u <= 1.3 in scope; \"always congested "
             "together\" = >= 2 leaves, no shaped upstream link, every planned episode hits every leaf (stated "
             "limitation, not in the main tests); over level = every stimulus u > 1.3; mixed = in-level and "
             "over-level stimuli in one run; impairment = loss; calm = no stimulus. L3-L6 (unseen) are in the frozen "
             "column only. SETS-v1.1 is the comparison row. Cell lists: cells.md.\n")
    L.append(f"Few-runs notice: split columns can rest on few runs (run counts in brackets); 1-run columns have no "
             "interval spread.\n")
    for tab in ("main", "robustness"):
        L.append(f"## {tab} table\n")
        L.append("pair P [95 %] / leaf F1 (runs); leaf F1 - SETS-v1.1 [95 %].\n")
        L.append("| candidate | seed | frozen (all) | " + " | ".join(g[0] for g in groups) + " |")
        L.append("|---" * (3 + len(groups)) + "|")
        for name in CANDS:
            for s in ("r1", "r2", "r3+"):
                col = f"{tab} {s}"
                if not cols.get(col):
                    continue
                cells = []
                for lab, sub in ((None, None),) + groups:
                    Rc = [r for r in cols[col] if sub is None or sub(r)]
                    if not Rc:
                        cells.append("-")
                        continue
                    pP, _, F = a4.point(Rc, name)
                    _, _, Fs = a4.point(Rc, a4.SETS_REF)
                    b = boot.stats(col, name, sub)
                    dF = "" if F is None or Fs is None or name == a4.SETS_REF else \
                        f"; {F - Fs:+.3f} [{f_(b['dF_ci'][0])}, {f_(b['dF_ci'][1])}]"
                    cells.append(f"{f_(pP)} [{f_(b['pP_ci'][0])}, {f_(b['pP_ci'][1])}] / {f_(F)} ({len(Rc)}){dF}")
                L.append(f"| {name} | {s} | " + " | ".join(cells) + " |")
        L.append("")
        comp = Counter((status(r), r["block"] in WITHHELD) for r in R if r["table"] == tab)
        L.append(f"Runs per column ({tab}): " + ", ".join(f"{k[0]}{' (L3-L6, unseen)' if k[1] else ''} {v}"
                                                      for k, v in sorted(comp.items())) + ".\n")
    par_in = sorted({a4.cell_of(r) for r in R if status(r) == "in" and r.get("topology", sc[r["run"]].get("topology"))
                     == "par" and r["block"] not in WITHHELD})
    topo = {}
    V = json.load(open(ROOT / "reports" / "npr-2026-11-17" / "valset.json"))
    for v in V:
        topo[v["run"]] = v.get("topology")
    par_in = sorted({a4.cell_of(r) for r in R if status(r) == "in" and topo.get(r["run"]) == "par"
                     and r["block"] not in WITHHELD})
    par_all_in = sorted({a4.cell_of(r) for r in R if status(r) == "in" and topo.get(r["run"]) == "par"})
    L.append(f"Parallel-leaf (topology \"par\", T-PAR) cells in the in-scope column outside L3-L6: "
             f"{par_in or 'none'}. Including L3-L6: {par_all_in or 'none'}.\n")
    (HERE / "a4-scope.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
