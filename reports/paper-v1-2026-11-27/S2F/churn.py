#!/usr/bin/env python3
"""Joining / leaving clients and clients left pending by a cut, in the frozen grouping v2 path, n = 6, 184 emulation
grouping runs. Reading only: sessions from the scenario (grouping_adapter.sessions_of, scenario.yaml events), the
n = 6 event lists (D4 caches), and a replay of reader R1 (C/readers.Reader, grouping_v2 setting) over the cached marks.

Pending client = a client not judged (NA) in the event that cut its block (readers.py:111-113): it waits with the two
parts as candidates until an event in which it is judged leaves one candidate (readers.py:197-216).
Per pending episode: events in which the client is judged until it is placed, time from the close of the cutting event
to the close of the placing event, whether the placing block's other members are mostly of the client's true leaf,
never placed (still pending at the last event).

    churn.py  -> S2F/churn.md + printed
"""
import json
import pickle
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B")]
import s2b  # noqa: E402
import grouping_v2 as V2  # noqa: E402
import readers as RD  # noqa: E402
import det_eval as d  # noqa: E402
import grouping_adapter as ga  # noqa: E402
from runpath import resolve  # noqa: E402


def replay(dd, join=None):
    join = join or {}
    clients = dd["clients"]
    leaf_of = {c: n for n, m in dd["leaves"].items() for c in m}
    closes = [c for _t0, c, _n in dd["events"]]
    R = RD.Reader(clients, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE)
    open_ = {}   # client -> [start event, judged count]
    done = []
    for i, (ins, outs, na) in enumerate(dd["marks"]):
        before = set(R.pending)
        for c in before:
            if c in ins or c in outs:
                open_[c][1] += 1
        R.add(set(ins), set(outs), set(na))
        for c in set(R.pending) - before:
            open_[c] = [i, 0]
        for c in before - set(R.pending):
            s, k = open_.pop(c)
            b = R.of.get(c)
            others = [x for x in R.block.get(b, set()) if x != c]
            lv = Counter(leaf_of.get(x) for x in others).most_common(1)
            true = bool(lv) and lv[0][0] is not None and lv[0][0] == leaf_of.get(c)
            jt = join.get(c)
            jn = jt is not None and closes[s] < jt
            done.append({"judged": k, "secs": closes[i] - (jt if jn else closes[s]), "true_leaf": true, "placed": True, "joiner": jn})
    for c, (s, k) in open_.items():
        jt = join.get(c)
        done.append({"judged": k, "secs": None, "true_leaf": False, "placed": False, "joiner": jt is not None and closes[s] < jt})
    return done


def main():
    rem = s2b.removed()
    paths = s2b.emu_paths()
    runs_join, runs_leave, n_join, n_leave, later = set(), set(), 0, 0, 0
    pend = []
    joiners = []
    nruns = 0
    for x in open(P1 / "D4" / "build-n6.jsonl"):
        m = json.loads(x)
        p, sset = paths[m["run"]]
        if m["run"] in rem or sset not in ("emulation", "emulation, held-out"):
            continue
        nruns += 1
        dd = pickle.loads(Path(m["cache"]).read_bytes())
        run = d.Run(resolve(p))
        sess = ga.sessions_of(run)
        for c in dd["clients"]:
            j, lv = sess.get(c, (0.0, None))
            if "_" in c:
                later += 1
            if j > 0:
                n_join += 1
                runs_join.add(m["run"])
                joiners.append((m["run"], c, j))
            if lv is not None:
                n_leave += 1
                runs_leave.add(m["run"])
        pend += replay(dd, {c: sess[c][0] for c in dd["clients"] if sess.get(c, (0.0, None))[0] > 0})
    q = lambda v: f"{np.percentile(v, 50):.1f} / {np.percentile(v, 90):.1f}" if v else "-"  # noqa: E731
    L = [f"Runs {nruns}. Runs with joining clients: {len(runs_join)} ({n_join} clients, of which later sessions '<sid>_<n>': "
         f"{later}); runs with leaving clients: {len(runs_leave)} ({n_leave} clients).",
         f"Joining clients: {sorted({(r.split('-', 2)[2] if r.startswith('HO-') else r) for r, c, j in joiners})}, join times "
         f"{sorted({j for _r, _c, j in joiners})} s."]
    for name, sel in (("joining clients (pending from a cut while not yet joined; time from the join)", True),
                      ("other pending clients (not judged in the event that cut their block; time from that event)", False)):
        pp = [x for x in pend if x["joiner"] == sel]
        placed = [x for x in pp if x["placed"]]
        L.append(f"{name}: {len(pp)} episodes; placed {len(placed)}, never placed {len(pp) - len(placed)}; judged events until "
                 f"placed p50 / p90 {q([x['judged'] for x in placed])}; seconds until placed p50 / p90 {q([x['secs'] for x in placed])}; "
                 f"placed in a block mostly of its true leaf {sum(x['true_leaf'] for x in placed)} / {len(placed)}.")
    (HERE / "churn.md").write_text("\n\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
