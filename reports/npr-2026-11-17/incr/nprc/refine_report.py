#!/usr/bin/env python3
"""Report of the refinement reader against NPR-A / NPR-B / NPR-C (user 2026-11-22, items A and B).

    refine_report.py   -> refine/refine.md

Inputs: refine/*-rows*.jsonl (refine_eval.py); NPR comparators from the existing rows: emulation dm-readers-rows-f1 +
dm-first-prov-f1 + dm-diag-rows-f1 (the detector's F1 input; K up to 18 and the end), simulation sim-dm/<run>/rows.jsonl.
User target (every table): 1,000-10,000 clients; >= 80 % correct; a group usable after 3-7 events, counted as tree
events and as own events (events in which that leaf itself was congested).
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "refine"
KS = (3, 5, 8, 18, 50, 100)
VERS = ("a", "b", "c-D1", "c-D2", "c-D3")
SIZE_BINS = ((2, 4), (5, 12), (13, 50), (51, 10 ** 6))


def load(name):
    f = OUT / name
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def at(scores, k):
    ks = sorted(int(x) for x in scores)
    if k == "end":
        return scores[str(ks[-1])]
    kk = max([x for x in ks if x <= k] or [ks[0]])
    return scores[str(kk)]


def cell(rows, k, get=lambda r: r["scores"]):
    v = [at(get(r), k) for r in rows]
    v = [x for x in v if x]
    if not v:
        return "-"
    pr = [x["prec"] for x in v if x.get("prec") is not None]
    rc = [x["rec"] for x in v if x.get("rec") is not None]
    lf = [x["lf1"] if x.get("lf1") is not None else 0 for x in v]
    return (f"{np.mean(pr) if pr else 0:.2f} / {np.mean(rc) if rc else 0:.2f} / {np.mean(lf):.2f} / "
            f"{sum(x['groups'] for x in v)}:{sum(x['true'] for x in v)}")


def sim_npr(run):
    f = HERE / "sim-dm" / run / "rows.jsonl"
    if not f.exists():
        return None
    return json.loads(f.read_text().splitlines()[-1])


def main():
    L = ["# Refinement reader against NPR-A / NPR-B / NPR-C (2026-11-22; PROVISIONAL delay-matrix settings)\n",
         (HERE / "refine.py").read_text().split('"""')[1].strip() + "\n",
         (HERE / "refine_eval.py").read_text().split('"""')[1].split("\n\n", 1)[1].strip() + "\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         "Input: delay matrices from the detector's F1 (emulation f1input.py; simulation qdelay-ticks.npz).\n"]
    E = load("emu-rows.jsonl")
    S = load("sim-rows.jsonl")
    sets = {"emulation, 77 multi-leaf runs": E,
            "simulation, 100 clients": [r for r in S if r.get("clients") == 100],
            "simulation, 300 clients": [r for r in S if r.get("clients") == 300],
            "simulation, 1000 clients": [r for r in S if r.get("clients") == 1000]}
    # NPR comparators
    emu_npr = defaultdict(list)
    if (HERE / "dm-readers-rows-f1.jsonl").exists():
        for x in (HERE / "dm-readers-rows-f1.jsonl").read_text().splitlines():
            j = json.loads(x)
            if j.get("kind") == "M":
                emu_npr[j["setting"]].append(j)
    for title, R in sets.items():
        if not R:
            L.append(f"## {title}: no rows yet\n")
            continue
        runs = sorted({r["run"] for r in R})
        L.append(f"## {title} ({len(runs)} runs)\n")
        L.append("### Pair precision / pair recall / leaf F1 / groups : true, by events seen\n")
        L.append("'true' = true leaves for the refinement reader (a flat partition) and true tree nodes for NPR-A / B / C "
                 "(trees); pair precision / recall and leaf F1 are comparable, the group counts are not.\n")
        L.append("| reader | " + " | ".join(f"K {k}" for k in KS) + " | end | target >= 0.80 (recall and F1 at the end) |")
        L.append("|---" * (3 + len(KS)) + "|")
        for v in VERS:
            Rv = [r for r in R if r["ver"] == v]
            s = [at(r["scores"], "end") for r in Rv]
            ok = np.mean([(x["rec"] or 0) >= 0.8 and (x["lf1"] or 0) >= 0.8 for x in s])
            L.append(f"| refinement {v} | " + " | ".join(cell(Rv, k) for k in KS) + f" | {cell(Rv, 'end')} | "
                     f"{ok:.2f} of runs |")
        if title.startswith("emulation"):
            for st in ("alarm", "D1", "D3"):
                for nm in ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C prov"):
                    Rn = [{"scores": {k: x[nm] for k, x in j["score"].items()}} for j in emu_npr.get(st, [])]
                    if Rn:
                        L.append(f"| {nm} ({st}) | " + " | ".join(cell(Rn, k) if k <= 18 else "-" for k in KS)
                                 + f" | {cell(Rn, 'end')} | |")
        else:
            for st in ("alarm", "D1", "D3"):
                for nm in ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C prov"):
                    Rn = []
                    for run in runs:
                        j = sim_npr(run)
                        if j and st in j["settings"]:
                            Rn.append({"scores": {k: x.get(nm) for k, x in j["settings"][st]["scores"].items()}})
                    if Rn:
                        L.append(f"| {nm} ({st}) | " + " | ".join(cell(Rn, k) for k in KS) + f" | {cell(Rn, 'end')} | |")
        L.append("")
        # per-leaf first correct output
        L.append("### Per true leaf: events until it is first output correctly (refinement versions)\n")
        L.append("Cell = share of leaves output within 3 / 5 / 7 own events; p50 tree events; leaves never output. "
                 "Target: 3-7 events.\n")
        L.append("| version | leaf size | leaves | within 3 / 5 / 7 own events | tree events p50 / p90 | never |")
        L.append("|---|---|---|---|---|---|")
        for v in VERS:
            for lo, hi in SIZE_BINS:
                own, tree, never, n = [], [], 0, 0
                for r in R:
                    if r["ver"] != v:
                        continue
                    for leaf, sz in r["leaves"].items():
                        if sz < 2 or not lo <= sz <= hi:
                            continue
                        n += 1
                        f = r["first"].get(leaf)
                        if f:
                            tree.append(f[0])
                            own.append(f[1])
                        else:
                            never += 1
                if not n:
                    continue
                w = lambda k: sum(1 for o in own if o <= k) / n  # noqa: E731
                L.append(f"| {v} | {lo}-{hi if hi < 10 ** 6 else '...'} | {n} | {w(3):.2f} / {w(5):.2f} / {w(7):.2f} | "
                         + (f"{np.percentile(tree, 50):.0f} / {np.percentile(tree, 90):.0f}" if tree else "-")
                         + f" | {never} |")
        L.append("")
        # 0.8-and-stay, unplaced, wrong blocks, cost
        L.append("### Events until pair recall and leaf F1 reach 0.80 and stay; not placed; wrong blocks; cost\n")
        L.append("| version | recall >= 0.80 and stays: runs, events p50 | leaf F1 >= 0.80 and stays: runs, events p50 | "
                 "not placed at K 5 / 18 / end (mean share) | blocks at the end: whole leaf / part of a leaf / union / "
                 "mixed (sums) | contradictions (candidate set emptied) | cost per event ms p50 / max |")
        L.append("|---|---|---|---|---|---|---|")
        for v in VERS:
            Rv = [r for r in R if r["ver"] == v]
            r8 = [r["rec80"] for r in Rv if r["rec80"]]
            f8 = [r["lf80"] for r in Rv if r["lf80"]]
            up = lambda k: np.mean([at(r["scores"], k)["unplaced"] for r in Rv])  # noqa: E731
            kinds = Counter()
            for r in Rv:
                kinds.update(at(r["scores"], "end")["kinds"])
            cost = [c for r in Rv for c in r["cost_ms"]]
            L.append(f"| {v} | {len(r8)} of {len(Rv)}, {np.median(r8) if r8 else '-'} | {len(f8)} of {len(Rv)}, "
                     f"{np.median(f8) if f8 else '-'} | {up(5):.3f} / {up(18):.3f} / {up('end'):.3f} | "
                     f"{kinds['whole leaf']} / {kinds['part of a leaf']} / {kinds['union of whole leaves']} / {kinds['mixed']} | "
                     f"{sum(r['contradictions'] for r in Rv)} | {np.median(cost):.3f} / {max(cost):.2f} |")
        L.append("")
    # false splits, leaf alone
    A = load("alone-rows.jsonl")
    if A:
        L.append("## True leaf taken alone (263 emulation runs, own order + 20 orders): share split after 5 events / at the end\n")
        L.append("Split = the leaf's clients are not all placed in one block.\n")
        L.append("| leaf size | " + " | ".join(("b", "c-D1", "c-D2", "c-D3")) + " |")
        L.append("|---" * 5 + "|")
        agg = defaultdict(list)
        for x in A:
            agg[(x["size"], x["single"], x["ver"])].append(x)
        for sz, single in sorted({(k[0], k[1]) for k in agg}, key=lambda z: (not z[1], z[0])):
            if sz < 4:
                continue
            cells = []
            for v in ("b", "c-D1", "c-D2", "c-D3"):
                xs = agg.get((sz, single, v), [])
                s5 = [x["split5"] for x in xs if x["split5"] is not None]
                cells.append(f"{np.mean(s5) if s5 else float('nan'):.2f} / {np.mean([x['split_end'] for x in xs]):.2f} "
                             f"(n {len(xs)})" if xs else "-")
            L.append(f"| {sz} ({'single' if single else 'multi'}-leaf) | " + " | ".join(cells) + " |")
        L.append("")
    # churn
    for title, base, ch in (("emulation", "emu-rows.jsonl", "emu-rows-churn.jsonl"),
                            ("simulation", "sim-rows.jsonl", "sim-rows-churn.jsonl")):
        C = load(ch)
        if not C:
            continue
        B = {(r["run"], r["ver"]): r for r in load(base)}
        L.append(f"## Churn ({title}; 10 % join at 1/3 of the events, 10 % leave at 2/3)\n")
        L.append("| version | joining clients | placed | placed in their true leaf | tree events to placement p50 / p90 | "
                 "end: recall / leaf F1 with churn vs without (others' groups) |")
        L.append("|---|---|---|---|---|---|")
        for v in VERS:
            Cv = [r for r in C if r["ver"] == v]
            nj = sum(len(r["joined"]) for r in Cv)
            pl = [(r["placed"][c][0] - r["joined"][c], r["placed"][c][1]) for r in Cv for c in r["placed"]]
            e_c = [at(r["scores"], "end") for r in Cv]
            e_b = [at(B[(r["run"], v)]["scores"], "end") for r in Cv if (r["run"], v) in B]
            L.append(f"| {v} | {nj} | {len(pl)} | {sum(1 for _, ok in pl if ok)} | "
                     + (f"{np.percentile([d for d, _ in pl], 50):.0f} / {np.percentile([d for d, _ in pl], 90):.0f}" if pl else "-")
                     + f" | {np.mean([x['rec'] or 0 for x in e_c]):.3f} / {np.mean([x['lf1'] or 0 for x in e_c]):.3f} vs "
                     f"{np.mean([x['rec'] or 0 for x in e_b]):.3f} / {np.mean([x['lf1'] or 0 for x in e_b]):.3f} |")
        L.append("")
    OUT.mkdir(exist_ok=True)
    (OUT / "refine.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:60]))


if __name__ == "__main__":
    main()
