#!/usr/bin/env python3
"""Additions to single-leaf.md (user 2026-11-20; POST-HOC; existing rows, no re-run): (5) the false splits in
single-leaf runs, SETS-v1.1 next to NPR-B / NPR-A, per AQM: which clients are split off, at which read, whether the
split persists; (6) pair recall by events seen in multi-leaf runs; (7) worked single-leaf SETS runs.

    single_leaf_extra.py   -> appends sections 5-7 to single-leaf.md (re-run safe: replaces them)

False split at a read = FN > 0 (two clients of the one truth leaf in different smallest groups, frozen pair rule).
Split-off clients = the leaf clients whose smallest group differs from the smallest group shared by most leaf clients
(e.g. SETS groups [4, 3]: the 3 share the nested group, the remaining client is split off).
Persistence: of the reads from the first false split to the end, the share with FN > 0; "at the last read" = the run's
last read still has FN > 0. Same clients = the split-off set at the first false split is the most frequent split-off
set over the run's false-split reads. Clients without a truth leaf (fq_codel sub-a) are not part of any same-leaf pair
and are not counted as split off. Recall by events seen: TP / same-leaf pairs at the n-th read of each candidate's own
reads, pooled over runs (unclaimed pairs count as missed).
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402
from factor_report import diag  # noqa: E402
from single_leaf import same_pairs  # noqa: E402
from threestate import BINS, bin_of  # noqa: E402

WITHHELD = ("L3", "L4", "L5", "L6")
CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
MARK = "## 5. False splits in single-leaf runs"


def main():
    sc = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()}
    st = lambda run: sc.get(run) or sc.get(run.replace("ip1.2", "ip1p2")) or {}  # noqa: E731
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["table"] in ("main", "robustness") and r["block"] not in WITHHELD
         and st(r["run"]).get("status") == "in"]
    fs = []                                  # per single-leaf run x cand
    worked = {}
    rec = defaultdict(lambda: [0.0, 0.0])    # (cand, bin) -> [TP, same]
    for r in R:
        leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
        if not leaves:
            continue
        leaf_of = {c: n for n, s in leaves.items() for c in s}
        per, eps, _ = F.run_events(r)
        t_first = eps[0]["start"] if eps else 0.0
        same = same_pairs(r["clients"], leaf_of)
        for name in CANDS:
            pe = r["cands"][name]["per_event"]
            if len(leaves) >= 2:
                for i, x in enumerate(pe):
                    a = rec[(name, bin_of(i + 1))]
                    a[0] += x["P"][0]
                    a[1] += same
                continue
            reads = []
            for i, x in enumerate(pe):
                G = [frozenset(g) for g in (x.get("groups") or [])]
                _, _, small, _ = diag.pair_loop(r["clients"], leaves, G, set())
                cls = Counter(g for c, g in small.items() if c in leaf_of)
                big = max(cls, key=lambda g: (cls[g], len(g))) if cls else None
                off = frozenset(c for c, g in small.items() if g != big and c in leaf_of)
                reads.append({"i": i + 1, "t": per[name][i]["t0"] - t_first, "FN": x["P"][2], "off": off,
                              "sizes": sorted((len(g) for g in G), reverse=True), "groups": [sorted(g) for g in G]})
            bad = [z for z in reads if z["FN"] > 0]
            row = {"run": r["run"], "aqm": r["aqm"], "cand": name, "n_clients": len(r["clients"]),
                   "n_reads": len(reads), "bad": len(bad)}
            if bad:
                f0 = bad[0]
                after = [z for z in reads if z["i"] >= f0["i"]]
                common = Counter(z["off"] for z in bad).most_common(1)[0][0]
                row.update(first=f0["i"], first_s=f0["t"], off=sorted(f0["off"]), n_off=len(f0["off"]),
                           persist=sum(1 for z in after if z["FN"] > 0) / len(after), last=reads[-1]["FN"] > 0,
                           same_set=f0["off"] == common, sizes=f0["sizes"])
                if name == "SETS-v1.1":
                    worked[r["run"]] = (row, reads, r)
            fs.append(row)

    L = [MARK + " (SETS-v1.1 next to NPR-B / NPR-A, per AQM; in-scope validation runs)\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n",
         "| candidate | AQM | single-leaf runs | runs with a false split | first false split: read p50 / p90 (s p50) | "
         "clients split off at the first (p50 / max; of n clients) | groups at the first (most common sizes) | reads "
         "with a false split after the first (share, p50) | still split at the last read | same clients throughout |",
         "|---" * 10 + "|"]
    for name in CANDS:
        for aqm in sorted({x["aqm"] for x in fs}) + ["all"]:
            X = [x for x in fs if x["cand"] == name and (aqm == "all" or x["aqm"] == aqm)]
            if not X:
                continue
            B = [x for x in X if x["bad"]]
            if not B:
                L.append(f"| {name} | {aqm} | {len(X)} | 0 | - | - | - | - | - | - |")
                continue
            sz = Counter(tuple(x["sizes"]) for x in B).most_common(2)
            nc = Counter(x["n_clients"] for x in B).most_common(1)[0][0]
            L.append(f"| {name} | {aqm} | {len(X)} | {len(B)} ({len(B) / len(X):.2f}) | "
                     f"{np.percentile([x['first'] for x in B], 50):.0f} / {np.percentile([x['first'] for x in B], 90):.0f}"
                     f" ({np.percentile([x['first_s'] for x in B], 50):.0f} s) | "
                     f"{np.percentile([x['n_off'] for x in B], 50):.0f} / {max(x['n_off'] for x in B)} (of {nc}) | "
                     f"{'; '.join(f'{list(s)} x{n}' for s, n in sz)} | {np.percentile([x['persist'] for x in B], 50):.2f} | "
                     f"{sum(1 for x in B if x['last'])} | {sum(1 for x in B if x['same_set'])} |")
    L.append("")
    L.append("### Every NPR-B / NPR-A false split (single-leaf runs)\n")
    L.append("| run | candidate | AQM | first read (s) | split off | groups (sizes) | share of later reads still split | "
             "last read split |")
    L.append("|---" * 8 + "|")
    for x in sorted((x for x in fs if x["cand"] != "SETS-v1.1" and x["bad"]), key=lambda x: (x["run"], x["cand"])):
        L.append(f"| {x['run']} | {x['cand']} | {x['aqm']} | {x['first']} ({x['first_s']:.0f}) | {', '.join(x['off'])} "
                 f"| {x['sizes']} | {x['persist']:.2f} | {'yes' if x['last'] else 'no'} |")
    L.append("")
    L.append("### Which SETS clients are split off at the first false split (count over runs; per AQM)\n")
    L.append("| AQM | split-off sets (most common) |")
    L.append("|---|---|")
    for aqm in sorted({x["aqm"] for x in fs}):
        B = [x for x in fs if x["cand"] == "SETS-v1.1" and x["aqm"] == aqm and x["bad"]]
        if B:
            L.append(f"| {aqm} | " + "; ".join(f"{{{', '.join(s)}}} x{n}" for s, n in
                                              Counter(tuple(x["off"]) for x in B).most_common(5)) + " |")
    L.append("")

    L.append("## 6. Pair recall by events seen, multi-leaf runs (in-scope validation runs, pooled)\n")
    L.append("| candidate | " + " | ".join(bin_of(a) for a, _ in BINS) + " |")
    L.append("|---" * (1 + len(BINS)) + "|")
    for name in CANDS:
        L.append(f"| {name} | " + " | ".join(
            (f"{rec[(name, bin_of(a))][0] / rec[(name, bin_of(a))][1]:.3f}" if rec[(name, bin_of(a))][1] else "-")
            for a, _ in BINS) + " |")
    L.append("")

    L.append("## 7. Worked single-leaf runs, SETS-v1.1\n")
    pick = sorted(worked.values(), key=lambda w: (-w[0]["persist"], w[0]["run"]))
    chosen = [pick[0]] + ([next((w for w in pick if w[0]["aqm"] != pick[0][0]["aqm"]), pick[-1])] if len(pick) > 1
                          else [])
    for row, reads, r in chosen:
        leaf = next(v for v in r["truth"].values() if v["level"] == "leaf")
        L.append(f"### {row['run']} ({row['aqm']}; truth leaf: {', '.join(sorted(leaf['members']))}; "
                 f"{row['bad']} of {row['n_reads']} reads with a false split)\n")
        L.append("| read | t s (from first stimulus) | SETS groups | split off | FN pairs |")
        L.append("|---|---|---|---|---|")
        for z in reads:
            L.append(f"| {z['i']} | {z['t']:.1f} | {' ; '.join('{' + ', '.join(g) + '}' for g in z['groups']) or '-'} | "
                     f"{', '.join(sorted(z['off'])) or '-'} | {int(z['FN'])} |")
        L.append("")
    p = HERE / "single-leaf.md"
    s = p.read_text()
    if MARK in s:
        s = s[:s.index(MARK)]
    p.write_text(s.rstrip() + "\n\n" + "\n".join(L) + "\n")
    print("\n".join(L[:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
