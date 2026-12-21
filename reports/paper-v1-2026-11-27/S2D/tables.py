#!/usr/bin/env python3
"""S2-D Task 1: the grouping tables in the user's form (end F1, ARI (a), exact groups), side table ARI (b) with the share
left out. Reads the S2-C rows (scratchpad s2c/rows-*.jsonl; same event closes, own events and aggregation as S2-C).

    tables.py  -> S2D/grouping.md, S2D/grouping.csv, S2D/grouping-ari-b.md
"""
import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "S2C"), str(HERE.parent / "S2B")]
import s2creport as C  # noqa: E402
import s2breport as R  # noqa: E402
import json  # noqa: E402

NAMES = [("v2", "ours: grouping v2"), ("unmerged", "ours without the merge step"), ("notol", "ours without the tolerance"),
         ("rfc8382", "RFC 8382 (corrected)"), ("rmcat_sbd", "RFC 8382 as in the FlowBot code (side)"),
         ("hayes", "Hayes et al. ToN 2020 (corrected)"), ("dc_sbd", "dcSBD as in the FlowBot code (side)"),
         ("dcw", "DCW"),
         ("fb02", "FlowBot, published (radius 0.2)"), ("fb04", "FlowBot, radius 0.4 (paper value)"),
         ("fbnn02", "FlowBot nearest neighbour, radius 0.2 (side)"), ("fbnn04", "FlowBot nearest neighbour, radius 0.4 (side)"),
         ("one", "all clients in one group"), ("alone", "every client alone")]
SIM_KEYS = {"v2", "unmerged", "notol", "fb02", "fb04", "fbnn02", "fbnn04", "one", "alone"}


def main():
    rows = []
    for f in ("rows-emu.jsonl", "rows-sim.jsonl"):
        p = C.SCR / f
        rows += [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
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
    head = ("Event closes: detector v3 at n = 6 (emulation, 'together'); frozen detector (simulation, preliminary until the "
            "simulation session's n = 6 lists). Own events by the plan rule. ARI (a): a client in no group is a group of its "
            "own (main). Aggregation of both columns: each true leaf's last own event, weighted by leaf size (S2-C). "
            "Simulation: ours and FlowBot only (user, S2-C).")
    A = [head, "", "| set | method | runs | end F1 | ARI (a) | exact / true leaves |", "|---|---|---|---|---|---|"]
    B = ["Side table, ARI (b): clients in no group left out of both partitions; always read with the share left out.", "",
         "| set | method | runs | ARI (b) | share of clients left out | leaves without a value (< 2 placed) |", "|---|---|---|---|---|---|"]
    out = []
    for name, pred in sets:
        rs = [r for r in rows if pred(r)]
        if not rs:
            continue
        sim = name.startswith("simulation")
        for m, lab in NAMES:
            if sim and m not in SIM_KEYS:
                continue
            x = R.metrics(rs, m)
            a = C.ari_of(rs, m)
            if x is None or a is None:
                continue
            few = R.few(x["runs"])
            A.append(f"| {name}{few} | {lab} | {x['runs']} | {R.f3(x['F1'])} | {R.f3(a['a'])} | {x['exact']} / {x['leaves']} |")
            B.append(f"| {name}{few} | {lab} | {x['runs']} | {R.f3(a['b'])} | {a['out']:.3f} | {a['no_b']} / {a['leaves']} |")
            out.append([name, m, lab, x["runs"], x["F1"], a["a"], x["exact"], x["leaves"], a["b"], a["out"], a["no_b"]])
        A.append("| | | | | | |")
        B.append("| | | | | | |")
    (HERE / "grouping.md").write_text("\n".join(A) + "\n")
    (HERE / "grouping-ari-b.md").write_text("\n".join(B) + "\n")
    with open(HERE / "grouping.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "key", "method", "runs", "end F1", "ARI a", "exact", "true leaves", "ARI b", "share left out b",
                    "leaves without b"])
        w.writerows(out)
    print("\n".join(A[:22]))


if __name__ == "__main__":
    main()
