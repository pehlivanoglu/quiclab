#!/usr/bin/env python3
"""Scope part 5b: grouping weak spots inside the scope. POST-HOC (user 2026-11-20, after the A.4 result). From the A.4
validation rows (a4/valset/rows.jsonl) and scope v2 (runs.jsonl); metric definitions are a4.py's (point, fsplit,
times), unchanged. No threshold of "bad": cells are ranked only.

    grouping_rank.py   -> grouping-rank.md

Cells: visible (not L3-L6) main and robustness validation cells whose runs are all "in" by scope v2. Per cell (and per
seed column side by side), per candidate (NPR-B, NPR-A, SETS-v1.1): pair P (pooled pair counts), leaf F1 (mean of
runs), false-split share (true leaves alone through the reader; NPR only, as in A.4), first correct group (events and
seconds from the leaf's first own stimulus, p50; leaves never correct counted).
Pull: for each in-scope column (table x seed), pair P with the cell left out minus pair P of the column, per
candidate; the cells whose removal raises pair P most are the ones pulling it down.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
A4 = ROOT / "reports" / "npr-2026-11-17" / "a4"
sys.path.insert(0, str(A4))
import a4  # noqa: E402

CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
WITHHELD = ("L3", "L4", "L5", "L6")
DIS = ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl"
FEW = 3
TOP = 10


def f_(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def load(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]


def metrics(Rc, name):
    pP, _, F = a4.point(Rc, name)
    fs = a4.fsplit(Rc, name) if name != "SETS-v1.1" else None
    tm = a4.times(Rc, name)
    return {"pP": pP, "F": F, "fs": fs["share"] if fs else None, "fs_k": f"{fs['k']}/{fs['n']}" if fs else "-",
            "ev": tm["ev"][0], "s": tm["s"][0], "never": tm["never"]}


def main():
    sc = {}
    for r in load(HERE / "runs.jsonl"):
        sc[r["run"]] = r["status"]
        sc[r["run"].replace("ip1p2", "ip1.2")] = r["status"]
    lost = {r["run"] for r in load(DIS) if r.get("early")}
    R = [r for r in load(A4 / "valset" / "rows.jsonl") if "error" not in r and r["table"] in ("main", "robustness")
         and r["block"] not in WITHHELD]
    R_in = [r for r in R if sc.get(r["run"]) == "in"]
    cells = defaultdict(list)
    for r in R_in:
        cells[(r["table"], a4.cell_of(r))].append(r)
    L = ["# Grouping weak spots inside the scope (5b) (POST-HOC: scope rule set by the user after the A.4 result; "
         "frozen A.4 table unchanged)\n"]
    lr = sorted({r["run"] for r in R_in} & lost)
    L.append(f"Client disconnects (standing rule): {len(lr)} of {len(R_in)} in-scope runs had a client whose "
             f"connection ended early{': ' + str(lr) if lr else ''}.\n")
    L.append(f"Few-runs notice: {sum(1 for v in cells.values() if len(v) < FEW)} of {len(cells)} cells have fewer than "
             f"{FEW} runs (marked *); seed columns hold 1-3 runs per cell. Ranking only, no threshold.\n")
    L.append(__doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n")

    M = {(k, n): metrics(v, n) for k, v in cells.items() for n in CANDS}
    seedM = {}
    for k, v in cells.items():
        for s in ("r1", "r2", "r3+"):
            Rs = [r for r in v if a4.seed_col(r["rep"]) == s]
            if Rs:
                for n in CANDS:
                    seedM[(k, s, n)] = (a4.point(Rs, n)[0], a4.point(Rs, n)[2], len(Rs))

    def seeds(k, n, i):
        return " / ".join(f_(seedM[(k, s, n)][i]) if (k, s, n) in seedM else "-" for s in ("r1", "r2", "r3+"))

    # ---- pull per column
    L.append("## Which in-scope cells pull the column down (pair P with the cell left out minus pair P)\n")
    for tab in ("main", "robustness"):
        for s in ("r1", "r2", "r3+"):
            Rc = [r for r in R_in if r["table"] == tab and a4.seed_col(r["rep"]) == s]
            if not Rc:
                continue
            parts = []
            for n in CANDS:
                base = a4.point(Rc, n)[0]
                pulls = []
                for c in sorted({a4.cell_of(r) for r in Rc}):
                    rest = [r for r in Rc if a4.cell_of(r) != c]
                    if rest:
                        pulls.append((a4.point(rest, n)[0] - base, c, sum(a4.cell_of(r) == c for r in Rc),
                                      a4.point([r for r in Rc if a4.cell_of(r) == c], n)[0]))
                pulls.sort(reverse=True)
                parts.append(f"**{n}** {f_(base)} ({len(Rc)} runs): " + "; ".join(
                    f"{c.replace('v4-', '')} {d:+.3f} (cell {f_(p)}, {k} run{'s' if k > 1 else ''})"
                    for d, c, k, p in pulls[:4] if d > 0))
            L.append(f"- {tab} {s}: " + " | ".join(parts))
    L.append("")

    # ---- rankings
    for n in CANDS:
        L.append(f"## {n}: ten weakest in-scope cells per metric\n")
        for key, lab, worst_high in (("pP", "pair P", False), ("F", "leaf F1", False), ("fs", "false-split share", True),
                                     ("ev", "first correct group, events p50", True),
                                     ("s", "first correct group, s p50", True)):
            rows = [(k, M[(k, n)]) for k in cells if M[(k, n)][key] is not None]
            if not rows:
                continue
            rows.sort(key=lambda z: (-z[1][key] if worst_high else z[1][key]))
            L.append(f"### {lab}\n")
            L.append("| rank | table | cell | runs | value | pair P r1 / r2 / r3+ | leaf F1 r1 / r2 / r3+ | seeds disagree "
                     "(pair P range > 0.10) | never correct (leaves) | false splits |")
            L.append("|---" * 10 + "|")
            for i, (k, m) in enumerate(rows[:TOP], 1):
                ps = [seedM[(k, s, n)][0] for s in ("r1", "r2", "r3+") if (k, s, n) in seedM and seedM[(k, s, n)][0]
                      is not None]
                dis = "yes" if ps and max(ps) - min(ps) > 0.10 else "no" if len(ps) > 1 else "one seed"
                v = m[key]
                L.append(f"| {i} | {k[0]} | {k[1].replace('v4-', '')} | {len(cells[k])}{'*' if len(cells[k]) < FEW else ''}"
                         f" | {f_(v, 3 if key in ('pP', 'F', 'fs') else 1)} | {seeds(k, n, 0)} | {seeds(k, n, 1)} | {dis} | "
                         f"{m['never']} | {m['fs_k']} |")
            L.append("")
    # ---- full table
    L.append("## All in-scope cells\n")
    L.append("| table | cell | runs | " + " | ".join(f"{n} pair P / leaf F1 / false split / first ok ev, s (never)"
                                                   for n in CANDS) + " |")
    L.append("|---" * (3 + len(CANDS)) + "|")
    for k in sorted(cells):
        L.append(f"| {k[0]} | {k[1].replace('v4-', '')} | {len(cells[k])} | " + " | ".join(
            f"{f_(M[(k, n)]['pP'])} / {f_(M[(k, n)]['F'])} / {f_(M[(k, n)]['fs'])} / {f_(M[(k, n)]['ev'], 0)}, "
            f"{f_(M[(k, n)]['s'], 1)} ({M[(k, n)]['never']})" for n in CANDS) + " |")
    L.append("")
    (HERE / "grouping-rank.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
