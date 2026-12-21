#!/usr/bin/env python3
"""POST-HOC (user 2026-11-20): parts g, h, i and extra column E(b) of the A.4 diagnosis, from a4/valset/rows.jsonl and
a4/dev/rows.jsonl only (no new computation of events or groups). Intervals: a4.Boot unchanged (same generator, seed
20261119, 10,000 replicates, same drawn runs; a column restricted to a subset uses the drawn runs in it, as the a4
breakdown columns). FB-LAG / FB-SCALE / FB-COLD / P-PAR (L3-L6) stay unseen: no score of theirs is shown or used
here; they appear only as run counts where the r3+ composition is described.

    ghi.py   -> ghi-report.md
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import diag  # noqa: E402  (paths)
import a4  # noqa: E402

WITHHELD = diag.WITHHELD
CANDS = ("NPR-B", "NPR-A", "NPR-A10", "SETS-v1.1")
AFFECTED = json.loads((HERE / "summary-d-disconnect.json").read_text()) if (HERE / "summary-d-disconnect.json").exists() else {}
DIS = HERE.parents[1] / "disconnect-2026-11-20" / "rows.jsonl"


def lost_runs():
    out = set()
    for x in DIS.read_text().splitlines():
        r = json.loads(x)
        if r.get("early"):
            out.add(r["run"])
    return out


def f_(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def cell(r):
    return diag.cell_of(r["run"])


def main():
    R = [r for r in a4.rows_of("valset") if r["table"] in ("main", "robustness")] if hasattr(a4, "rows_of") else \
        [json.loads(x) for x in a4.OUT["valset"].joinpath("rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["table"] != "extra"]
    cols = defaultdict(list)
    for r in R:
        cols[f"{r['table']} {a4.seed_col(r['rep'])}"].append(r)
    for c in cols:
        cols[c].sort(key=lambda r: r["run"])        # as a4.cmd_report: the draws index into this order
    boot = a4.Boot(cols)
    lost = lost_runs()
    L = ["# A.4 diagnosis, parts g-i and E(b) (POST-HOC: computed after the validation result was seen; no rule, "
         "candidate or list changed)\n"]
    main_runs = [r for r in R if r["table"] == "main"]
    L.append(f"Client disconnects (standing rule): {len([r for r in main_runs if r['run'] in lost])} of "
             f"{len(main_runs)} main-table runs and {len([r for r in R if r['table'] == 'robustness' and r['run'] in lost])}"
             f" of {len([r for r in R if r['table'] == 'robustness'])} robustness runs had a client whose connection "
             f"ended before the planned end: {sorted(lost & {r['run'] for r in R})} (reports/disconnect-2026-11-20).\n")

    def row(col, name, subset=None):
        Rc = [r for r in cols[col] if subset is None or subset(r)]
        if not Rc:
            return None
        pP, pR, F = a4.point(Rc, name)
        _, _, Fs = a4.point(Rc, a4.SETS_REF)
        b = boot.stats(col, name, subset)
        return {"n": len(Rc), "pP": pP, "pR": pR, "F": F, "dF": None if F is None or Fs is None else F - Fs,
                "ci": b["pP_ci"], "dci": b["dF_ci"], "skip": b["skipped"]}

    def cellstr(x):
        if x is None:
            return "-"
        return (f"{f_(x['pP'])} [{f_(x['ci'][0])}, {f_(x['ci'][1])}] / {f_(x['F'])} ({x['n']})")

    # E(b)
    L.append("## E(b): main table with the runs that lost clients left out, next to the frozen columns\n")
    L.append("pair P [95 %] / leaf F1 (runs); leaf F1 - SETS-v1.1 [95 %] after the semicolon.\n")
    L.append("| candidate | column | frozen (all runs) | without runs that lost clients |")
    L.append("|---|---|---|---|")
    for name in CANDS:
        for sc in ("r1", "r2", "r3+"):
            col = f"main {sc}"
            a, b = row(col, name), row(col, name, lambda r: r["run"] not in lost)
            dd = lambda x: "" if x is None or x["dF"] is None else f"; {x['dF']:+.3f} [{f_(x['dci'][0])}, {f_(x['dci'][1])}]"   # noqa: E731
            L.append(f"| {name} | {sc} | {cellstr(a)}{dd(a)} | {cellstr(b)}{dd(b)} |")
    L.append("")

    # g
    vis = lambda r: r["block"] not in WITHHELD   # noqa: E731
    L.append("## g: per cell, main table, cells other than FB-* (L1 / L2 are in the FB part; L3-L6 unseen)\n")
    L.append("pair P [95 %] / leaf F1 (runs). Interval: a4.Boot restricted to the cell's drawn runs.\n")
    cells = sorted({cell(r) for r in R if r["table"] == "main" and vis(r) and not str(r["type"]).startswith("fb")})
    L.append("| cell | seed | NPR-B | NPR-A | SETS-v1.1 | NPR-B wrong pairs (share of the column's NPR-B wrong pairs) |")
    L.append("|---|---|---|---|---|---|")
    wrong_tot = {sc: sum(a4.run_stats(r, "NPR-B")[0][1] for r in cols[f"main {sc}"] if vis(r)
                         and not str(r["type"]).startswith("fb")) for sc in ("r1", "r2", "r3+")}
    for c in cells:
        for sc in ("r1", "r2", "r3+"):
            col = f"main {sc}"
            sub = lambda r, c=c: cell(r) == c   # noqa: E731
            if not any(sub(r) for r in cols[col]):
                continue
            w = sum(a4.run_stats(r, "NPR-B")[0][1] for r in cols[col] if sub(r))
            L.append(f"| {c} | {sc} | {cellstr(row(col, 'NPR-B', sub))} | {cellstr(row(col, 'NPR-A', sub))} | "
                     f"{cellstr(row(col, 'SETS-v1.1', sub))} | {w:.0f} ({w / wrong_tot[sc]:.3f}) |"
                     if wrong_tot[sc] else "")
    L.append("")
    L.append("Largest NPR-B wrong-pair contributors among the other cells (r1 / r2):\n")
    for sc in ("r1", "r2"):
        cc = Counter()
        for r in cols[f"main {sc}"]:
            if vis(r) and not str(r["type"]).startswith("fb"):
                cc[cell(r)] += a4.run_stats(r, "NPR-B")[0][1]
        L.append(f"- {sc}: total {wrong_tot[sc]:.0f}; " + "; ".join(f"{k} {v:.0f} ({v / wrong_tot[sc]:.2f})"
                                                                  for k, v in cc.most_common(5)))
    L.append("")

    # h
    L.append("## h: composition of the r3+ column against r1 / r2 (main table)\n")
    comp = defaultdict(Counter)
    for r in R:
        if r["table"] == "main":
            comp[cell(r)][a4.seed_col(r["rep"])] += 1
    L.append("| cell | r1 | r2 | r3+ | note |")
    L.append("|---|---|---|---|---|")
    for c in sorted(comp, key=lambda c: (-comp[c]["r3+"], c)):
        blk = c.split("-")[1]
        L.append(f"| {c} | {comp[c]['r1']} | {comp[c]['r2']} | {comp[c]['r3+']} | "
                 f"{'unseen (counts only)' if blk in WITHHELD else ''} |")
    common = sorted(c for c in comp if comp[c]["r3+"] and (comp[c]["r1"] or comp[c]["r2"])
                    and c.split("-")[1] not in WITHHELD)
    only3 = sorted(c for c in comp if comp[c]["r3+"] and not (comp[c]["r1"] or comp[c]["r2"]))
    L.append("")
    L.append(f"Cells in r3+ and in r1 / r2 (visible): {common}. Cells only in r3+: {only3}.\n")
    L.append("Scores on the common visible cells only, and on all visible r3+ cells:\n")
    L.append("| candidate | r1 (common cells) | r2 (common cells) | r3+ (common cells) | r3+ (all visible cells) |"
             " r3+ (only-r3+ visible cells) |")
    L.append("|---|---|---|---|---|---|")
    for name in CANDS:
        cm = lambda r: cell(r) in common   # noqa: E731
        o3 = lambda r: cell(r) in only3 and vis(r)   # noqa: E731
        L.append(f"| {name} | {cellstr(row('main r1', name, cm))} | {cellstr(row('main r2', name, cm))} | "
                 f"{cellstr(row('main r3+', name, cm))} | {cellstr(row('main r3+', name, vis))} | "
                 f"{cellstr(row('main r3+', name, o3))} |")
    L.append("")

    # i
    L.append("## i: development set against validation, by cell type\n")
    D = [json.loads(x) for x in a4.OUT["dev"].joinpath("rows.jsonl").read_text().splitlines() if x.strip()]
    D = [r for r in D if "error" not in r]
    dtypes = Counter((r["type"], a4.seed_col(r["rep"])) for r in D)
    L.append(f"Development set (a4/dev, {len(D)} runs): " + ", ".join(f"{t} {s} x{n}" for (t, s), n in sorted(dtypes.items()))
             + f". FB-type cells in development: {sorted({r['type'] for r in D if str(r['type']).startswith('fb')}) or 'none'}.\n")
    L.append("| set | type | seed | runs | NPR-B pair P / leaf F1 | NPR-A | SETS-v1.1 | NPR-B wrong pairs |")
    L.append("|---|---|---|---|---|---|---|---|")
    for setname, S in (("dev", D), ("val main", [r for r in R if r["table"] == "main" and vis(r)])):
        by = defaultdict(list)
        for r in S:
            by[(r["type"], a4.seed_col(r["rep"]))].append(r)
        for (t, sc), Rs in sorted(by.items()):
            vals = []
            for name in ("NPR-B", "NPR-A", "SETS-v1.1"):
                pP, _, F = a4.point(Rs, name)
                vals.append(f"{f_(pP)} / {f_(F)}")
            w = sum(a4.run_stats(r, "NPR-B")[0][1] for r in Rs)
            L.append(f"| {setname} | {t} | {sc} | {len(Rs)} | " + " | ".join(vals) + f" | {w:.0f} |")
        for sc in ("r1", "r2", "r3+"):
            Rs = [r for r in S if a4.seed_col(r["rep"]) == sc]
            if Rs:
                pP, _, F = a4.point(Rs, "NPR-B")
                pPo, _, Fo = a4.point([r for r in Rs if not str(r["type"]).startswith("fb")], "NPR-B")
                L.append(f"| {setname} | **all** | {sc} | {len(Rs)} | {f_(pP)} / {f_(F)} (non-FB: {f_(pPo)} / "
                         f"{f_(Fo)}) | | | |")
    L.append("")
    # i (2): the NPR development table behind 0.981 / 0.969 (diag3.md 2d, NPR-B a0.05; diag3-rows.jsonl, single-queue
    # development runs, fq_codel / cake left out there), by cell type, next to the validation main table by type
    D3 = [r for r in (json.loads(x) for x in (HERE.parent / "diag3-rows.jsonl").read_text().splitlines() if x.strip()) if "whole" in r]   # calm runs: no pair rows
    L.append("### i (2): NPR development table (diag3.md 2d: NPR-B pair P 0.981 r1 / 0.969 r2) by cell type, next to "
             "the validation main table (visible cells)\n")
    L.append("Pooled pair P = correct / (correct + wrong); wrong pairs and their share of the column's wrong pairs.\n")
    L.append("| set | type | r1 runs | r1 pair P | r1 wrong (share) | r2 runs | r2 pair P | r2 wrong (share) |")
    L.append("|---|---|---|---|---|---|---|---|")

    def pooled(rows, get):
        c = w = 0.0
        for r in rows:
            v = get(r)
            c, w = c + v[0], w + v[1]
        return c, w

    for setname, S, get in (("dev (diag3)", D3, lambda r: r["whole"]["NPR-B a0.05"]["pairs"]),
                            ("val main", [r for r in R if r["table"] == "main" and vis(r)],
                             lambda r: a4.run_stats(r, "NPR-B")[0])):
        tot = {sc: pooled([r for r in S if a4.seed_col(r["rep"]) == sc], get) for sc in ("r1", "r2")}
        for t in sorted({r["type"] for r in S}) + ["**all**"]:
            cells_ = []
            for sc in ("r1", "r2"):
                Rs = [r for r in S if a4.seed_col(r["rep"]) == sc and (t == "**all**" or r["type"] == t)]
                c, w = pooled(Rs, get)
                cells_ += [str(len(Rs)), f_(c / (c + w)) if c + w else "-",
                           f"{w:.0f} ({w / tot[sc][1]:.2f})" if tot[sc][1] else f"{w:.0f}"]
            L.append(f"| {setname} | {t} | " + " | ".join(cells_) + " |")
    L.append("")
    (HERE / "ghi-report.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
