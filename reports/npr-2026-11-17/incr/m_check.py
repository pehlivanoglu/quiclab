#!/usr/bin/env python3
"""NPR-A's bounds against the data (user 2026-11-22): share of (hot leaf, event) pairs whose realised miss share
exceeds m_max = 0.20, and of (cold leaf, event) pairs whose realised false-inclusion share exceeds f_max = 0.05.

    m_check.py   -> m-check.md

Realised miss share of a hot leaf in an event = members not in the event's 1s / members not NA. Realised
false-inclusion share of a cold leaf = members in the 1s / members not NA. Hot = the event's "hot" list (synthetic:
the leaves the generator turned on, plus every leaf when the root is on; testbed: the E1-0.5 events' hot leaves from
the truth). Synthetic: cost1000's model to 700 events, rho 0.4 and rho 0. Testbed: the 263 NPR development runs
(npr-step0b rows, E1-0.5 events), by leaf size. Whether the false splits come from those events: the events at which
the number of NPR groups output rises (synth-groups-*.jsonl) against the events with a miss share above m_max.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
M_MAX, F_MAX = 0.20, 0.05


def shares(events, leaves):
    miss, fi = defaultdict(list), defaultdict(list)
    per_event = []
    for e in events:
        ones, na = set(e["ones"]), set(e["na"])
        hot = set(e.get("hot", []))
        if "up" in hot:
            hot |= set(leaves)
        worst = 0.0
        for n, mem in leaves.items():
            obs = [c for c in mem if c not in na]
            if not obs:
                continue
            k = sum(c in ones for c in obs)
            if n in hot:
                ms = 1 - k / len(obs)
                miss[len(mem)].append(ms)
                worst = max(worst, ms)
            else:
                fi[len(mem)].append(k / len(obs))
        per_event.append(worst)
    return miss, fi, per_event


def table(L, miss, fi, title):
    L.append(f"### {title}\n")
    L.append("| leaf size | hot (leaf, event) pairs | miss share p50 / p90 / max | share > m_max 0.20 | cold pairs | "
             "false-incl. share p90 / max | share > f_max 0.05 |")
    L.append("|---" * 7 + "|")
    for n in sorted(set(miss) | set(fi)):
        a, b = np.array(miss.get(n, [])), np.array(fi.get(n, []))
        L.append(f"| {n} | {len(a)} | " + (f"{np.median(a):.3f} / {np.percentile(a, 90):.3f} / {a.max():.3f} | "
                                         f"{np.mean(a > M_MAX):.3f}" if len(a) else "- | -") +
                 f" | {len(b)} | " + (f"{np.percentile(b, 90):.3f} / {b.max():.3f} | {np.mean(b > F_MAX):.3f}"
                                      if len(b) else "- | -") + " |")
    L.append("")


def main():
    import synth_groups as S
    L = ["# NPR-A's bounds (m_max 0.20, f_max 0.05) against realised miss / false-inclusion shares (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]
    for rho in (None, 0.0):
        S.RHO = rho
        clients, truth, events = S.synth()
        leaves = {n: set(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
        miss, fi, worst = shares(events, leaves)
        table(L, miss, fi, f"Synthetic, rho {'0.4' if rho is None else rho:g}" if rho is not None else
              "Synthetic, rho 0.4 (cost1000)")
        for w in ("npr-b", "npr-a"):
            f = HERE / f"synth-groups-{w}{S.tag()}.jsonl"
            if not f.exists():
                continue
            R = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
            g = np.array([r["groups"] for r in R])
            up = np.flatnonzero(np.diff(g) > 0) + 1          # index of the event at which the count rose
            viol = np.array(worst[:len(g)]) > M_MAX
            L.append(f"{w.upper()}{S.tag()}: events with a rise in the number of groups: {len(up)} of {len(g)}; share of "
                     f"them with a hot leaf above m_max: {viol[up].mean() if len(up) else float('nan'):.3f}, against "
                     f"{viol.mean():.3f} over all events.\n")
    rows = [json.loads(x) for x in (HERE.parents[1] / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines()
            if x.strip()]
    miss, fi = defaultdict(list), defaultdict(list)
    for r in rows:
        if "error" in r:
            continue
        leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
        if not leaves:
            continue
        a, b, _ = shares(r["cands"]["E1-0.5"], leaves)
        for k, v in a.items():
            miss[k] += v
        for k, v in b.items():
            fi[k] += v
    table(L, miss, fi, f"Testbed, 263 NPR development runs, E1-0.5 events ({len(rows)} rows)")
    (HERE / "m-check.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
