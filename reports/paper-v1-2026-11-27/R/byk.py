#!/usr/bin/env python3
"""Grouping by own-event count k and at the end of the run (answer after the restart, item 2). Reading only.

Emulation pooled 184 (lists 77 + 107), n = 6 event lists rebuilt 2026-11-29, own events by the plan rule.
Rows: cache root s2c/rows-emu-end.jsonl and s2f/rows-arr-end.jsonl (S2C_END=1: ownsnap key 0 = the groups after the
run's last event, every true leaf with >= 2 clients).

At k (1, 2, 3, 5, 7, 10): the leaves with >= k own events, each read right after its k-th own event.
At the end: every true leaf, read on the groups after the run's last event (the moment C7's exact count uses).
Columns, pooled over leaves:
  F1      FlowBot measure, P and R pooled weighted by leaf size, F1 = 2PR / (P + R) (fb_report.own_fb's rule);
  ARI a   size-weighted mean of the ARI (not-placed clients each a group of their own) at the same instant;
  exact   leaves whose clients form exactly one reported group / leaves counted (plain counts), and the share
          weighted by leaf size.

    byk.py   -> R/byk.csv, R/byk.md
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2D"), str(P1 / "S2E")]
import s2e as E  # noqa: E402  (cells: pooled at key k)

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
KS = (1, 2, 3, 5, 7, 10, 15, 20, 30, 40, 50)
METHODS = [("v2", "emu", "ours (grouping v2)"), ("unmerged", "emu", "without merge"), ("notol", "emu", "without tolerance"),
           ("v2", "arr", "alarm-time variant"), ("dcw", "emu", "DCW"), ("hayes", "emu", "Hayes et al. (corrected)"),
           ("rfc8382", "emu", "RFC 8382 SBD (corrected)"), ("one", "emu", "all in one group"),
           ("alone", "emu", "every client alone")]
POOLED = ("emulation", "emulation, held-out")


def load(p):
    rs = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    bad = [r.get("run") for r in rs if "error" in r]
    return [r for r in rs if "error" not in r and r["set"] in POOLED], bad


def main():
    rows = {"emu": load(ROOT / "s2c" / "rows-emu-end.jsonl"), "arr": load(ROOT / "s2f" / "rows-arr-end.jsonl")}
    out, L = [], []
    for src, (rs, bad) in rows.items():
        L.append(f"Rows {src}: {len(rs)} runs pooled, {len(bad)} with an error {bad[:3]}.")
    hdr = ["k"] + [lab for _m, _s, lab in METHODS]
    for what in ("F1", "ARI a", "exact"):
        L += ["", f"### {what}" + (" (exact leaves / leaves counted; share weighted by leaf size)" if what == "exact" else ""), "",
              "| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
        for k in KS + (0,):
            cells = []
            for m, src, lab in METHODS:
                c = E.cells(rows[src][0], m, k)
                if c is None:
                    cells.append("-")
                    continue
                if what == "F1":
                    cells.append(f"{c['F1']:.3f}")
                elif what == "ARI a":
                    cells.append(f"{c['ARI']:.3f}")
                else:
                    cells.append(f"{c['exact']} / {c['leaves']} ({c['exact_share']:.3f})")
                if what == "F1":
                    out.append([lab, m, src, "end" if k == 0 else k, c["leaves"], c["exact"], round(c["exact_share"], 4),
                                round(c["exact"] / c["leaves"], 4) if c["leaves"] else None, round(c["F1"], 4), round(c["ARI"], 4)])
            L.append(f"| {'end of run' if k == 0 else k} | " + " | ".join(cells) + " |")
    nl = {r[3]: r[4] for r in out if r[0] == METHODS[0][2]}
    L += ["", "Leaves counted (ours): " + ", ".join(f"k = {k}: {nl[k]}" for k in KS) + f", end of run: {nl['end']}."]
    with open(HERE / "byk.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["method", "key", "rows", "k", "leaves", "exact", "exact_share_weighted", "exact_share_plain", "F1", "ARI_a"])
        w.writerows(out)
    (HERE / "byk.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
