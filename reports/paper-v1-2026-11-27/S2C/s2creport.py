#!/usr/bin/env python3
"""S2-C tables: end F1, ARI (a) / (b), exact, per set and method (scratchpad s2c/rows-*.jsonl).
    s2creport.py  -> S2C/ari.md, S2C/ari.csv
Aggregation of ARI as end F1 (s2c.py doc): per true leaf (>= 2 present clients) its last own event's entry, weighted by
leaf size, pooled over the leaves of all runs of the set. (b): leaves whose snapshot has fewer than 2 placed clients
have no ARI (b) and are left out of that mean (counted); 'left out' = size-weighted mean share of clients not placed.
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "S2B")]
import s2breport as R  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2c")
NAMES = [("v2", "ours: grouping v2"), ("unmerged", "ours without the merge step"), ("notol", "ours without the tolerance"),
         ("rfc8382", "RFC 8382 (corrected)"), ("hayes", "Hayes et al. ToN 2020 (corrected)"), ("dcw", "DCW"),
         ("fb02", "FlowBot, radius 0.2 (published code)"), ("fb04", "FlowBot, radius 0.4 (paper)"),
         ("rmcat_sbd", "side: RFC 8382 as in the FlowBot code"), ("dc_sbd", "side: dcSBD as in the FlowBot code"),
         ("fbnn02", "side: FlowBot nearest neighbour 0.2"), ("fbnn04", "side: FlowBot nearest neighbour 0.4"),
         ("one", "all clients in one group"), ("alone", "every client alone")]


def ari_of(rs, m):
    sa = wa = sb = wb = so = 0.0
    nob = 0
    nleaf = 0
    for r in rs:
        if m not in r["methods"]:
            continue
        for leaf, snap in r["methods"][m]["ownsnap"].items():
            if not snap:
                continue
            e = snap[max(snap, key=int)]
            if len(e) < 9:
                continue
            sz = r["leaves"][leaf]
            nleaf += 1
            sa += sz * e[6]
            wa += sz
            so += sz * e[8]
            if e[7] is None:
                nob += 1
            else:
                sb += sz * e[7]
                wb += sz
    if not wa:
        return None
    return {"a": sa / wa, "b": sb / wb if wb else None, "out": so / wa, "no_b": nob, "leaves": nleaf}


def main():
    rows = []
    for f in ("rows-emu.jsonl", "rows-sim.jsonl"):
        p = SCR / f
        rows += [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    sets = [("emulation pooled 184", lambda r: r["set"] in ("emulation", "emulation, held-out")),
            ("list 77 (v4-K1 44, v3 33)", lambda r: r["set"] == "emulation"),
            ("list 107 (v4-K2 69, v4-K3 28, v4-K1 10)", lambda r: r["set"] == "emulation, held-out"),
            ("K6 E2 (GOP)", lambda r: r["set"].startswith("K6 E2")), ("K6 E3 (CoDel / fq_codel)", lambda r: r["set"].startswith("K6 E3")),
            ("together, 6 remaining", lambda r: r["set"] == "together")]
    for nm, pre in (("simulation 100 clients", "simulation, 100 clients"), ("simulation 300 clients (dense)", "simulation, 300 clients")):
        sets += [(nm, lambda r, pre=pre: r["set"] == pre),
                 (nm + ", pfifo only", lambda r, pre=pre: r["set"] == pre and R.queue(r["run"]) == "pfifo"),
                 (nm + ", CoDel only (MARKED: short queue limit)", lambda r, pre=pre: r["set"] == pre and R.queue(r["run"]) == "codel")]
    sets += [("simulation C5 (1000 clients)", lambda r: r["set"].startswith("simulation, C5")),
             ("simulation 1000 clients (B6 + uneven)", lambda r: "1000 clients" in r["set"])]
    L = [f"Rows {len(rows)}, errors {len(bad)}. Event closes: detector v3 at n = 6 (emulation, 'together'); "
         "frozen detector (simulation, preliminary). Own events by the plan rule.", "",
         "| set | method | runs | end F1 | ARI (a) not placed = own group | ARI (b) not placed left out | share left out in (b) | "
         "leaves without (b) | exact / true leaves |", "|---|---|---|---|---|---|---|---|---|"]
    C = []
    for name, pred in sets:
        rs = [r for r in rows if pred(r)]
        if not rs:
            continue
        sim = name.startswith("simulation")
        for m, lab in NAMES:
            if sim and m not in ("v2", "unmerged", "notol", "fb02", "fb04", "one", "alone"):
                continue
            x = R.metrics(rs, m)
            a = ari_of(rs, m)
            if x is None or a is None:
                continue
            L.append(f"| {name}{R.few(x['runs'])} | {lab} | {x['runs']} | {R.f3(x['F1'])} | {R.f3(a['a'])} | {R.f3(a['b'])} | "
                     f"{a['out']:.3f} | {a['no_b']} / {a['leaves']} | {x['exact']} / {x['leaves']} |")
            C.append([name, m, lab, x["runs"], x["F1"], a["a"], a["b"], a["out"], a["no_b"], a["leaves"], x["exact"], x["leaves"]])
        L.append("| | | | | | | | | |")
    (HERE / "ari.md").write_text("\n".join(L) + "\n")
    with open(HERE / "ari.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "key", "method", "runs", "end F1", "ARI a", "ARI b", "share left out b", "leaves without b",
                    "leaves", "exact", "true leaves"])
        w.writerows(C)
    print("\n".join(L))


if __name__ == "__main__":
    main()
