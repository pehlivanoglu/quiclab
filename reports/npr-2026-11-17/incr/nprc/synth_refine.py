#!/usr/bin/env python3
"""Overnight synthetic test (user 2026-11-22, item C): refinement reader, NPR-A and NPR-C on 1,000 and 10,000 clients,
360 and 7,000 events, with the measured per-client error rates of the alarm matrix and of the delay matrix (D3).

    synth_refine.py run N T MATRIX READER   -> refine/synth3/N-T-MATRIX-READER.json  (MATRIX alarm | delay;
                                                READER hard | voted | npr-a | npr-b | npr-c)
    synth_refine.py report                  -> vote_report.py (refine/vote3/vote.md)

Model (FLAG, every value):
  leaves: the 19 leaf sizes of the 1000-client simulation run (200, 200, 200, 100, 100, 50, 50, 20, 20, 12, 12, 8, 8,
    5, 5, 3, 3, 2, 2), times 10 for 10,000 clients;
  events: with probability 0.1 every leaf is congested ('up'), else each leaf independently with probability 0.1
    (redrawn if none);
  marks: every client gets the (m, f, na) of one pool client drawn uniformly (seed fixed): in a congested leaf it is NA
    with probability na, else 0 with probability m, else 1; in a calm leaf NA with na, else 1 with probability f, else 0.
    Pools: emulation per-client rates with the detector's F1 input (dm_rates.py, combined-view labels):
    "alarm" = het-rates-alarm-f1.json, "delay" = het-rates-D3-f1.json (m = member -> 0, f = calm non-member -> 1).
    The delay pool's member -> 0 rate includes the several-leaves-hot events of the emulation (structured, not
    client-specific); stated, not corrected.
  readers (2026-11-22 rerun with the paper measures, gscore.py): hard refinement, voted (all levels of vote_eval),
  NPR-A (frozen A-m0.20-f0.05), NPR-B, NPR-C (conf + provisional); marks as inside / outside / NA, NPR columns
  1 / 0 / nan. 'up' events (every leaf congested) are tree events, not own events.
Each reader stops at 1 h of CPU (the curve up to there is kept). Seed: random.Random(f"synth-refine:{N}:{T}:{MATRIX}").
"""
import json
import math
import random
import resource
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
OUT = HERE / "refine" / "synth3"
OUT_NPR = HERE / "refine" / "synth4"
SIZES = (200, 200, 200, 100, 100, 50, 50, 20, 20, 12, 12, 8, 8, 5, 5, 3, 3, 2, 2)
MARKS = (3, 5, 8, 18, 50, 100, 360, 1000, 3000, 7000)
LIMIT = 3600.0


def model(N, T, matrix):
    rng = random.Random(f"synth-refine:{N}:{T}:{matrix}")
    scale = N // 1000
    sizes = [s * scale for s in SIZES]
    clients, leaves, k = [], {}, 0
    for j, s in enumerate(sizes):
        leaves[f"L{j:02d}"] = set(f"c{k + i:05d}" for i in range(s))
        clients += sorted(leaves[f"L{j:02d}"])
        k += s
    pool = json.loads((HERE / ("het-rates-alarm-f1.json" if matrix == "alarm" else "het-rates-D3-f1.json")).read_text())
    rate = {c: pool[rng.randrange(len(pool))] for c in clients}
    return clients, leaves, _events(rng, T, leaves, rate)


def _events(rng, T, leaves, rate):
    """Generated one at a time (10,000 x 7,000 marks do not fit as sets)."""
    for _ in range(T):
        if rng.random() < 0.1:
            hot = set(leaves)
        else:
            hot = set()
            while not hot:
                hot = {n for n in leaves if rng.random() < 0.1}
        ins, out, na = set(), set(), set()
        for n, mem in leaves.items():
            on = n in hot
            for c in mem:
                p = rate[c]
                if rng.random() < p["na"]:
                    na.add(c)
                elif on:
                    (out if rng.random() < p["m"] else ins).add(c)
                else:
                    (ins if rng.random() < p["f"] else out).add(c)
        yield ins, out, na, hot


def run(N, T, matrix, reader):
    """reader: hard | voted (all levels) | npr-a | npr-b | npr-c. Scores per event with gscore.Track."""
    import gscore as GS
    N, T = int(N), int(T)
    clients, leaves, events = model(N, T, matrix)
    OUT.mkdir(parents=True, exist_ok=True)
    idx = {c: i for i, c in enumerate(clients)}
    if reader == "hard":
        import refine as RF
        R = RF.Refine(clients)
        names = ["hard"]
    elif reader == "voted":
        import vote as V
        from vote_eval import LEVELS
        R = V.Voted(clients)
        names = [f"voted s {s} m {m}" for s, m in LEVELS]
    else:
        import npr_b_incr as I
        import npr_var
        import nprc
        R = {"npr-a": lambda: npr_var.make("A-m0.20-f0.05", clients), "npr-b": lambda: I.ReaderBIncr(clients),
             "npr-c": lambda: nprc.Reader(clients)}[reader]()
        names = ["NPR-C conf", "NPR-C prov"] if reader == "npr-c" else [reader.upper()]
    tr = {nm: GS.Track(clients, leaves, T) for nm in names}
    n_own = defaultdict(int)
    tot, stopped, last = 0.0, None, {}
    for i, (ins, outs, na, hot) in enumerate(events):
        if len(hot) < len(leaves):          # 'up' events (every leaf) are tree events, not own events (FLAG)
            for n in hot:
                n_own[n] += 1
        t = time.process_time()
        G = {}
        if reader == "hard":
            R.add(ins, outs, na)
            G["hard"] = ([g for g in R.block.values() if g], set(R.of))
        elif reader == "voted":
            R.add(ins, outs, na)
            for (s_, m_), nm in zip(LEVELS, names):
                G[nm] = R.report(s_, m_)
        else:
            col = np.zeros(N)
            col[[idx[c] for c in ins]] = 1.0
            col[[idx[c] for c in na]] = np.nan
            R.add(col)
            if reader == "npr-c":
                raw = {"NPR-C conf": R.read()["groups"][0.05], "NPR-C prov": R.provisional()}
            else:
                raw = {names[0]: R.read((0.05,))["groups"][0.05]}
            for nm, gg in raw.items():
                G[nm] = GS.smallest([frozenset(x) for x in gg])
        dt = time.process_time() - t
        tot += dt
        for nm, (g, pl) in G.items():
            last[nm] = (g, pl)
            tr[nm].update(i, g, pl, n_own, dt)
        if tot > LIMIT and i < T - 1:
            stopped = i + 1
            for nm in names:
                tr[nm].update(i, *last[nm], n_own, 0.0, force=True)
            break
    out = {"N": N, "T": T, "matrix": matrix, "reader": reader, "leaves": {n: len(m) for n, m in leaves.items()},
           "cpu_total_s": tot, "stopped_at": stopped,
           "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
           "rows": [{"reader": nm, **tr[nm].result(stopped)} for nm in names]}
    od = OUT_NPR if reader.startswith("npr") else OUT   # NPR outputs re-run after the gscore.smallest fix (2026-11-23)
    od.mkdir(parents=True, exist_ok=True)
    (od / f"{N}-{T}-{matrix}-{reader}.json").write_text(json.dumps(out))


def report():
    import vote_report
    vote_report.main()


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "run":
        run(*a[1:5])
    else:
        report()
