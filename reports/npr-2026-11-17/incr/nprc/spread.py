#!/usr/bin/env python3
"""Alarm-start spread within one leaf and one planned congestion (user note 2026-11-23, item 2; paper fact).

Planned congestion = plan windows of the leaf itself (target = the leaf; FLAG: upper-node windows left out) whose
starts lie within 0.5 s of each other (as evwin.planned_groups). Alarm starts = the frozen onsets as E1 uses them
(aligned onset times; simulation: sim/events-E0.json + episodes; emulation: npr0b._worker's onsets via
evwin.emu_events at W 0.5, checked equal to the stored events). Per (leaf, planned congestion): each member's first
alarm start from 0.5 s before the window start to 0.5 s after its end; spread = last - first of these, over
members with an alarm start there; pairs with fewer than 2 such members are counted, not used.

    spread.py [--jobs N]   -> refine/evwin/spread.md
"""
import csv
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import evwin as EV  # noqa: E402


def spreads(onsets, wins, leaves):
    """onsets: [(client, t)]; wins: [(start, end, target)]."""
    out, few = [], 0
    for g in EV.planned_groups([w for w in wins if w[2] in leaves]):
        for n in {w[2] for w in g}:
            mem = leaves[n]
            first = {}
            for c, t in onsets:
                if c in mem and any(s - 0.5 <= t <= e + 0.5 for s, e, tg in g if tg == n):
                    if c not in first or t < first[c]:
                        first[c] = t
            if len(first) >= 2:
                v = sorted(first.values())
                out.append((v[-1] - v[0], len(first), len(mem)))
            else:
                few += 1
    return out, few


def emu_one(line):
    from runpath import run_dir
    r = json.loads(line)
    rd = run_dir(r["campaign"], r["run"])
    clients = set(r["clients"])
    leaves = {n: set(v["members"]) & clients for n, v in r["truth"].items() if v["level"] == "leaf"}
    _, raw = EV.emu_events(rd, 0.5)
    ons = [(c, t) for e in raw for c, t in e["m"].items() if c in clients]
    wins = [(float(x["start"]), float(x["end"]), x["target"]) for x in csv.DictReader(open(rd / "v3-stimuli.csv"))]
    return "emulation", spreads(ons, wins, leaves)


def sim_one(rd):
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    cs = set(clients)
    ons = [(o["flow"], o["t"]) for o in EV.EL.sim_onsets(rd) if o["flow"] in cs]
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    return EV.sim_set(rd.name, len(clients)), spreads(ons, [(x["start"], x["end"], x["target"]) for x in w], leaves)


def run(x):
    return emu_one(x) if x.startswith("{") else sim_one(x)


def main(jobs):
    import nprc_emu as NE
    items = list(NE.in_scope_multi()) + [r for r in EV.sim_runs() if EV.sim_set(Path(r).name, 1000 if "n1000" in r else 300 if "n300" in r else 100 if "n100" in r else 0)]
    acc = {}
    with Pool(jobs) as p:
        for s, (v, few) in p.imap_unordered(run, items):
            a = acc.setdefault(s, {"v": [], "few": 0, "runs": 0})
            a["v"] += v
            a["few"] += few
            a["runs"] += 1
    L = [__doc__.split("\n\n")[0] + "\n", __doc__.split("\n\n")[1] + "\n",
         "| data set | runs | (leaf, planned congestion) pairs used | pairs with < 2 members alarming | spread s p50 / p90 / p99 | max | members alarming per pair p50 |",
         "|---|---|---|---|---|---|---|"]
    import evwin_report as EVR
    for s in list(EVR.SETS) + sorted(x for x in acc if x not in EVR.SETS):
        if s not in acc:
            continue
        a = acc[s]
        d = np.array([x[0] for x in a["v"]])
        m = np.array([x[1] for x in a["v"]])
        if len(d):
            L.append(f"| {s} | {a['runs']} | {len(d)} | {a['few']} | " + " / ".join(f"{np.percentile(d, q):.3f}" for q in (50, 90, 99))
                     + f" | {d.max():.3f} | {np.median(m):.0f} |")
    (HERE / "refine" / "evwin" / "spread.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
