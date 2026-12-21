#!/usr/bin/env python3
"""Stage C, user note 2026-11-22 items B1, B3, B4 (PROVISIONAL settings). Input of the delay matrices: the frozen
detector's F1 from sim/qdelay-ticks.npz, re-indexed by send tick (dm_sim.py). Reads sim-dm/<run>/rows.jsonl.

    sim_b.py   -> sim-b.md

B1 readers x matrices after K = 3, 5, 8, 18, 50, 100 events and at the last read; first correct leaf (events, s from
   the first stimulus).
B3 NPR-B's final groups on the delay matrices in L10 and uneven: each group that is a part of one true leaf (leaf,
   sizes); for the clients of those parts against the rest of their leaf: (i) in the matrix, the share of the leaf's
   hot events in which the client is marked 1 / 0 / NA; (ii) in the delay itself, the slope of the client's F1 on the
   median F1 of the rest of its leaf over the ticks of the leaf's plan windows (least squares, >= 30 ticks with both;
   FLAG).
B4 NPR-A on D1: CPU per event against events seen (p50 per block of 25 events), and the first read at which each true
   leaf is output, by leaf size.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parent)]
KS = (3, 5, 8, 18, 50, 100)
NAMES = ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C fixed conf", "NPR-C prov", "NPR-C fixed prov")


def runs():
    for f in sorted(HERE.glob("sim-dm/*/rows.jsonl")):
        yield json.loads(f.read_text().splitlines()[-1])


def cell(sc, k, nm):
    x = sc.get(str(k), {}).get(nm) if sc.get(str(k)) else None
    return "-" if not x else f"{x['prec'] or 0:.2f}/{x['rec'] or 0:.2f}/{x['lf1']:.2f}/{x['groups']}:{x['true']}"


def b1(L):
    L.append("## B1. By events seen: pair precision / recall / leaf F1 / groups:true\n")
    for r in runs():
        sets = list(r["settings"])
        L.append(f"### {r['run']} ({r['clients']} clients; leaves {sorted(r['leaves'].values(), reverse=True)}; "
                 f"{r['events']} events)\n")
        L.append("| reader | matrix | " + " | ".join(f"K {k}" for k in KS) + " | last | first correct leaf |")
        L.append("|---" * (4 + len(KS)) + "|")
        for nm in NAMES:
            for s in sets:
                d = r["settings"][s]
                sc = d["scores"]
                ks = sorted(int(k) for k in sc)
                fl = d["first"].get(nm)
                L.append(f"| {nm} | {s} | " + " | ".join(cell(sc, k, nm) if k <= ks[-1] else "-" for k in KS)
                         + f" | {cell(sc, ks[-1], nm)} | " + (f"{fl[0]} ev, {fl[1]:.0f} s" if fl else "none") + " |")
        L.append("")


def b3(L):
    import dm_sim as DS
    import sim_groups as SG
    L.append("## B3. NPR-B's extra groups on the delay matrices (L10, uneven)\n")
    L.append("| run | matrix | groups (true) | parts of one leaf: leaf (size) -> part sizes | part clients vs rest of "
             "the leaf: marked 1 / 0 / NA in the leaf's hot events | slope of own F1 on the rest of the leaf, part / "
             "rest (p50) |")
    L.append("|---|---|---|---|---|---|")
    for r in runs():
        if not ("L10" in r["run"] or "uneven" in r["run"]):
            continue
        rd = next(p for p in (ROOT / "simulation" / "runs").rglob(r["run"]) if (p / "sim").is_dir())
        clients, events, leaves = SG.setup(rd)
        names, T, Q, spans = DS.load(rd)
        idx = {c: i for i, c in enumerate(names)}
        gop = DS.gop_of(rd)
        mats, _ = DS.build_matrix(names, T, Q, spans, events, clients, gop, ("D1", "D2", "D3"))
        w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
        for s in ("D1", "D2", "D3"):
            fg = r["settings"][s].get("final_groups", {}).get("NPR-B")
            if not fg:
                continue
            G = [frozenset(g) for g in fg]
            parts = []
            for n, mem in leaves.items():
                inner = [g for g in G if g < mem and len(g) >= 2]
                if inner:
                    small = sorted(inner, key=len)
                    parts.append((n, mem, [len(g) for g in small], set().union(*small) if len(small) < 2 else
                                  set(min(small, key=len))))
            desc, mk, sl = [], [], []
            for n, mem, sizes, part in parts[:6]:
                desc.append(f"{n} ({len(mem)}) -> {sizes[:6]}")
                rest = mem - part
                wins = [(x["start"], x["end"]) for x in w if x.get("target") == n]   # sim events carry no 'hot'
                hot = [i for i, e in enumerate(events) if any(a_ <= e["t0"] <= b_ + 0.5 for a_, b_ in wins)]

                def marks(cs):
                    c1 = c0 = cn = 0
                    for i in hot:
                        e = mats[s][i]
                        for c in cs:
                            if c in e["ones"]:
                                c1 += 1
                            elif c in e["na"]:
                                cn += 1
                            else:
                                c0 += 1
                    t = max(c1 + c0 + cn, 1)
                    return f"{c1 / t:.2f}/{c0 / t:.2f}/{cn / t:.2f}"
                mk.append(f"{n}: {marks(part)} vs {marks(rest)}")
                ticks = np.zeros(Q.shape[1], bool)
                for x in w:
                    if x.get("target") == n:
                        ticks[int(x["start"] / T):int(x["end"] / T) + 1] = True

                def slopes(cs):
                    out = []
                    for c in cs:
                        others = [o for o in mem if o != c and o in rest]
                        if not others or c not in idx:
                            continue
                        with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
                            __import__("warnings").simplefilter("ignore")
                            R = np.nanmedian(Q[[idx[o] for o in others]], axis=0)
                        y = Q[idx[c]]
                        ok = ticks & ~np.isnan(R) & ~np.isnan(y)
                        if ok.sum() >= 30 and np.var(R[ok]) > 0:
                            out.append(np.polyfit(R[ok], y[ok], 1)[0])
                    return np.median(out) if out else float("nan")
                sl.append(f"{n}: {slopes(part):.2f} / {slopes(list(rest)[:10]):.2f}")
            L.append(f"| {r['run']} | {s} | {len(G)} ({r['settings'][s]['scores'][max(r['settings'][s]['scores'], key=int)]['NPR-B']['true']}) | "
                     + "; ".join(desc) + " | " + "; ".join(mk) + " | " + "; ".join(sl) + " |")
    L.append("")


def b4(L):
    L.append("## B4. NPR-A on D1: CPU per event against events seen; first output by leaf size\n")
    L.append("| run | clients | events | CPU ms per event, p50 per block of 25 events (1-25, 26-50, ...) | last block | "
             "first read outputting each leaf (size: event) |")
    L.append("|---|---|---|---|---|---|")
    for r in runs():
        d = r["settings"].get("D1", {})
        ce = d.get("cpu_ms_events", {}).get("A", [])
        blocks = [np.median(ce[i:i + 25]) for i in range(0, len(ce), 25)]
        lf = d.get("leaf_first", {}).get("NPR-A", {})
        import sim_groups as SG
        rd = next(p for p in (ROOT / "simulation" / "runs").rglob(r["run"]) if (p / "sim").is_dir())
        _, _, leaves = SG.setup(rd)
        size_of = {sorted(m)[0]: len(m) for m in leaves.values()}       # leaf_first is keyed by the smallest client
        never = [len(m) for m in leaves.values() if len(m) >= 2 and sorted(m)[0] not in lf]
        per = ", ".join(f"{size_of.get(k, '?')}: {v}" for k, v in sorted(lf.items(), key=lambda z: (size_of.get(z[0], 0), z[1])))
        per += f"; never output: {sorted(never)}" if never else ""
        L.append(f"| {r['run']} | {r['clients']} | {r['events']} | " + ", ".join(f"{b:.1f}" for b in blocks) +
                 f" | {blocks[-1]:.1f} | {per or 'none'} |" if blocks else f"| {r['run']} | - | - | - | - | - |")
    L.append("")


def main():
    L = ["# Stage C: by events seen, NPR-B's extra groups, NPR-A cost (2026-11-22, PROVISIONAL)\n",
         "Input: the detector's F1 from sim/qdelay-ticks.npz (delay matrices); the alarm matrix from sim/events-E1-0.5.\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]
    b1(L)
    b3(L)
    b4(L)
    (HERE / "sim-b.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
