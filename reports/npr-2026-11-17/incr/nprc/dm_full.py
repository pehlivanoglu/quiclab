#!/usr/bin/env python3
"""Full tables of items 2b and 2c on the delay matrix (user 2026-11-22, item 3; PROVISIONAL settings).

    dm_full.py first [--jobs N]   -> dm-first-prov.jsonl (first correct leaf of the provisional outputs, 77 runs x 4)
    dm_full.py report             -> dm-full.md

Readers: frozen NPR-A, frozen NPR-B, NPR-C confirmed (default, fixed), NPR-C provisional (default, fixed); matrices:
the alarm matrix and D1 / D2 / D3 (dm_eval.py). Rows: dm-readers-rows.jsonl (scores at K and the confirmed readers'
first correct leaf, nprc_emu.py (c) rule) and dm-first-prov.jsonl (the same rule for the provisional outputs: the
first read with an output group equal to a true leaf while some client outside it has already alarmed).
"""
import json
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parent)]
import dm_eval as E  # noqa: E402  (FEAT / out: the matrix input, DM_INPUT)
SETS = ("alarm", "D1", "D2", "D3")
OUTS = ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C fixed conf", "NPR-C prov", "NPR-C fixed prov")
FIRST = {"NPR-A": "NPR-A", "NPR-B": "NPR-B", "NPR-C conf": "NPR-C", "NPR-C fixed conf": "NPR-C fixed"}


def first_part(args):
    line, jline = args
    import dm_eval as E
    import nprc
    import step12
    r = json.loads(line)
    j = json.loads(jline)
    clients = list(r["clients"])
    lsets = [frozenset(v["members"]) for v in r["truth"].values() if v["level"] == "leaf" and len(v["members"]) >= 2]
    out = {"run": r["run"], "first": {}}
    for st in SETS:
        ev = r["cands"]["E1-0.5"] if st == "alarm" else E.dm_events(r, j, st)
        t00 = min(r.get("first_stim", {}).values() or [ev[0]["t0"]]) if ev else 0.0
        for nm, rd in (("NPR-C prov", nprc.Reader(clients)), ("NPR-C fixed prov", nprc.Reader(clients, refresh="fixed"))):
            seen, got = set(), None
            for i, e in enumerate(ev, 1):
                seen |= set(e["ones"])
                rd.add(step12.matrix_col(e, clients))
                if any(frozenset(g) in lsets and (frozenset(seen) - frozenset(g)) for g in rd.provisional()):
                    got = (i, e["t0"] - t00)
                    break
            out["first"][f"{st}|{nm}"] = got
    return out


def first(jobs):
    import nprc_emu as NE
    F = {}
    for x in E.FEAT.read_text().splitlines():
        if x.strip():
            F[json.loads(x)["run"]] = x
    todo = [(x, F[json.loads(x)["run"]]) for x in NE.in_scope_multi() if json.loads(x)["run"] in F]
    with Pool(jobs) as p, E.out("dm-first-prov.jsonl").open("w") as fh:
        for res in p.imap_unordered(first_part, todo):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


def report():
    import prov as P
    R = [json.loads(x) for x in E.out("dm-readers-rows.jsonl").read_text().splitlines() if x.strip()]
    M = [r for r in R if r.get("kind") == "M"]
    Lr = [r for r in R if r.get("kind") == "L"]
    FP = {}
    fp = E.out("dm-first-prov.jsonl")
    if fp.exists():
        for x in fp.read_text().splitlines():
            j = json.loads(x)
            FP[j["run"]] = j["first"]
    L = ["# Delay matrix, full tables of 2b and 2c (2026-11-22, PROVISIONAL settings; the user decides the values)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         "Settings (dm-dist.md): D1 = alarm span, baseline 2 GOP ending 0.5 GOP before t0, carry 0.3 / 0.7, z 3; "
         "D2 = D1 with the event-window span; D3 = D1 with the slope metric.\n"]
    L.append("## 2b. 77 multi-leaf development runs\n")
    L.append("Cell = pair precision / pair recall / leaf F1 / groups : true nodes (sums, true = 247).\n")
    for nm in OUTS:
        L.append(f"### {nm}\n")
        L.append("| K events | " + " | ".join(SETS) + " |")
        L.append("|---" * (1 + len(SETS)) + "|")
        for k in P.KS + ("last",):
            cells = []
            for st in SETS:
                v = []
                for r in M:
                    if r["setting"] != st:
                        continue
                    ks = sorted(int(x) for x in r["score"])
                    kk = ks[-1] if k == "last" else max([x for x in ks if x <= k] or [ks[0]])
                    v.append(r["score"][str(kk)][nm])
                if not v:
                    cells.append("-")
                    continue
                pr = [x["prec"] for x in v if x["prec"] is not None]
                rc = [x["rec"] for x in v if x["rec"] is not None]
                cells.append(f"{np.mean(pr):.3f} / {np.mean(rc):.3f} / {np.mean([x['lf1'] or 0 for x in v]):.3f} / "
                             f"{sum(x['groups'] for x in v)}:{sum(x['true'] for x in v)}")
            L.append(f"| {k} | " + " | ".join(cells) + " |")
        # first correct leaf
        cells = []
        for st in SETS:
            if nm in FIRST:
                fv = [r["first"].get(FIRST[nm]) for r in M if r["setting"] == st]
            else:
                fv = [FP.get(r["run"], {}).get(f"{st}|{nm}") for r in M if r["setting"] == st]
            got = [x for x in fv if x and x[0]]
            if not got:
                cells.append("-")
                continue
            ev_ = [x[0] for x in got]
            s_ = [x[1] for x in got]
            cells.append(f"{np.percentile(ev_, 50):.0f} / {np.percentile(ev_, 90):.0f} ev; {np.percentile(s_, 50):.0f} / "
                         f"{np.percentile(s_, 90):.0f} s; none {len(fv) - len(got)}")
        L.append("| first correct leaf (p50 / p90 events; p50 / p90 s from the first stimulus; runs without) | "
                 + " | ".join(cells) + " |")
        L.append("")
    L.append("## 2c. True leaf taken alone: false-split share after K = 5 / 18 events (own order + 20 orders pooled)\n")
    agg = defaultdict(list)
    for r in Lr:
        agg[(r["setting"], r["size"], r["single"])].append(r["split"])
    sizes = sorted({(k[1], k[2]) for k in agg if k[1] >= 4}, key=lambda z: (not z[1], z[0]))
    for nm in ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C fixed conf", "NPR-C prov", "NPR-C fixed prov"):
        L.append(f"### {nm}\n")
        L.append("| leaf size | " + " | ".join(SETS) + " |")
        L.append("|---" * (1 + len(SETS)) + "|")
        for sz, single in sizes:
            cells = []
            for st in SETS:
                v = agg.get((st, sz, single), [])
                a5 = [d["5"][nm] for d in v if "5" in d and nm in d["5"]]
                a18 = [d[str(max(int(k) for k in d))][nm] for d in v if d and nm in d[str(max(int(k) for k in d))]]
                cells.append(f"{np.mean(a5):.2f} / {np.mean(a18):.2f} (n {len(v)})" if a5 else "-")
            L.append(f"| {sz} ({'single' if single else 'multi'}-leaf) | " + " | ".join(cells) + " |")
        L.append("")
    E.out("dm-full.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:8]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["first"]:
        first(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
        report()
    else:
        report()
