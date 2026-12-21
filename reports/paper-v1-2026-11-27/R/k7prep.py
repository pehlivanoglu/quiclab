#!/usr/bin/env python3
"""K7 campaign: the core cells against the final lists (R/lists-final.csv), the missing runs, and the cell list for
scripts/k7_suite.py (user 2026-12-01: full target with RED, every core cell at two repetitions, existing runs used,
at most 3 repetitions per cell, queue order rep 1 in block order then rep 2). Reading only.

Core cells (all at DEF, on each type's DEF topology, names in the existing scheme with the sibling cell's block):
  detection  calm, sburst, sramp, stcp, smild (u105 / u110 / u115) x {pfifo, codel, pie, red, fq_codel} with BBR;
             the same types x {pfifo, codel} with Copa
  grouping   hhier, hindep, huneven, hshift, hconc (f050) x the five queues with BBR; hhier, hindep x {pfifo, codel}
             with Copa
A cell's existing runs = healthy runs of its configuration in the final lists; a K6 configuration that is the same
cell under another block name (v4-E3-...) counts for it.

    k7prep.py   -> R/k7-plan-final.md, analysis-cache/.../k7/cells.json
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402

OUT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/k7")
Q5 = ("pfifo", "codel", "pie", "red", "fq_codel")
Q2 = ("pfifo", "codel")
# type -> (topology kind, opts, block BBR, variants BBR, block Copa, variants Copa, seconds per run, GB per run)
T = {
    "calm":    ("base", {}, "A1", ["base"], "C1", ["copa-def"], 120, 0.08),
    "sburst":  ("base", {}, "A2", ["def"], "C1", ["copa"], 344, 0.36),
    "sramp":   ("base", {}, "A3", ["def"], "C1", ["copa"], 223, 0.25),
    "stcp":    ("base", {}, "A3", ["def"], "C1", ["copa"], 337, 0.36),
    "smild":   ("base", {}, "T3", ["u105", "u110", "u115"], "C1", ["copa-u105", "copa-u110", "copa-u115"], 330, 0.35),
    "hhier":   ("split4l", {}, "A4", ["def"], "C1", ["copa"], 956, 1.20),
    "hindep":  ("split4l", {}, "A5", ["def"], "C1", ["copa"], 600, 0.75),
    "huneven": ("unevenl", {}, "A6", ["def"], None, None, 600, 1.03),
    "hshift":  ("split4l", {}, "N1", ["def"], None, None, 625, 0.80),
    "hconc":   ("par", {"k": 2}, "N4", ["f050"], None, None, 815, 0.78),
}
COPA = {"calm", "sburst", "sramp", "stcp", "smild", "hhier", "hindep"}
K6_SAME = {"v4-A6-huneven-def-fq_codel": "v4-E3-huneven-def-fq_codel", "v4-N4-hconc-f050-codel": "v4-E3-hconc-f050-codel",
           "v4-N4-hconc-f050-fq_codel": "v4-E3-hconc-f050-fq_codel"}
NEVER = {("red", "split4l"), ("red", "unevenl"), ("red", "par"), ("pie", "unevenl"), ("pie", "par")}


def s1_attrs(cell, S):
    """S1 attributes (S1/s1-cells.csv row) of a cell. A K7 cell without an S1 row takes its sibling's row (the same
    type and variant on another queue; for a Copa cell without a Copa sibling, the BBR cell of the same type and level),
    with the queue and controller of the K7 cell. None when neither exists."""
    if cell in S:
        return S[cell]
    m = re.match(r"v4-([A-Z0-9]+)-([a-z]+)-(.+)-(pfifo|codel|pie|red|fq_codel)$", cell)
    if not m or m.group(2) not in T:
        return None
    blk, t, v, q = m.groups()
    _kind, _opts, bblk, bvs, cblk, cvs = T[t][:6]
    copa = blk == cblk and bool(cvs) and v in cvs
    bases = [f"v4-{blk}-{t}-{v}-"] + ([f"v4-{bblk}-{t}-{bvs[cvs.index(v)]}-"] if copa else [])
    for b in bases:
        for qq in Q5:
            x = S.get(b + qq)
            if x:
                return {**x, "cell": cell, "queues": q, "cc": "copa" if copa else x["cc"],
                        "status": f"K7, attributes from {b + qq}"}
    return None


def main():
    rows = [r for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["D"] == "True"]
    runs = Counter(CF.cfg_of(r["run"]).replace("HO-K2-", "").replace("HO-K3-", "").replace("HO-K1-", "") for r in rows)
    cells = []
    for t, (kind, opts, blk, vs, cblk, cvs, sec, gb) in T.items():
        for cc, block, variants, qs in (("BBR", blk, vs, Q5), ("Copa", cblk, cvs, Q2)):
            if cc == "Copa" and t not in COPA:
                continue
            for v in variants:
                for q in qs:
                    name = f"v4-{block}-{t}-{v}-{q}"
                    have = runs[name] + runs[K6_SAME.get(name, "-")]
                    need = max(0, 2 - have)
                    cells.append({"type": t, "cc": cc, "queue": q, "config": name, "block": block, "variant": v, "kind": kind,
                                  "opts": {**opts, **({"cc": "copa"} if cc == "Copa" else {})}, "have": have, "need": need,
                                  "seeds": list(range(have + 1, have + need + 1)), "sec": sec, "gb": gb,
                                  "first_time": (q, kind) in NEVER, "k6": K6_SAME.get(name, "")})
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [c for c in cells if c["need"]]
    (OUT / "cells.json").write_text(json.dumps(todo, indent=1))
    n = sum(c["need"] for c in todo)
    h = sum(c["need"] * c["sec"] for c in todo) / 3600
    gb = sum(c["need"] * c["gb"] for c in todo)
    L = ["# K7: core cells against the final lists, missing runs (prepared, nothing run)", "",
         "R/k7prep.py; cell list analysis-cache/paper-v1-2026-11-27/k7/cells.json; campaign definition scripts/k7_suite.py.", "",
         f"Core cells: {len(cells)}; at two or more runs already: {len(cells) - len(todo)}; to fill: {len(todo)} cells, "
         f"**{n} runs, {h:.1f} h emulated, about {gb:.0f} GB** (disk per run from K6 / K1 folder sizes).", "",
         "| type | controller | queue | configuration | runs in the final lists | new runs (rep / seed) | s per run | note |",
         "|---|---|---|---|---|---|---|---|"]
    for c in todo:
        note = []
        if c["first_time"]:
            note.append("this queue runs on this topology for the first time")
        if c["k6"]:
            note.append(f"K6 {c['k6']} counted")
        L.append(f"| {c['type']} | {c['cc']} | {c['queue']} | {c['config']} | {c['have']} | "
                 f"{', '.join('r%d' % s for s in c['seeds'])} | {c['sec']} | {'; '.join(note)} |")
    L += ["", "## Cells already at two or more runs", "", ", ".join(f"{c['config']} ({c['have']})" for c in cells if not c["need"])]
    (HERE / "k7-plan-final.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:8]))


if __name__ == "__main__":
    main()
