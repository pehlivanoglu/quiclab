#!/usr/bin/env python3
"""T-ACCESS paired cell: private (access) and shared (main) congestion together (user 2026-11-22; NOT RUN — the user
decides when). New file; v3_suite.py is not changed: this module adds the scenario type "apaired" by wrapping
v3_suite.plan_type (the same pattern rerun_v4.py uses for K5) and plans it with v3_suite's own plan_run.

    v3_access_pairs.py --plan-only --gen DIR   -> writes the run plans (scenario, topology, windows) into DIR, prints
                                                 runs / emulated time; starts nothing
    v3_access_pairs.py --run --campaign DIR    -> runs them with v3_suite.run_one (only when the user says so)

Topology: v3 kind "access" (4 clients on the shared egress "main", each behind a private 25 Mb/s access egress), as C12.
Sequence (FLAG, from reports/qdelay-2026-11-22/hard/hard.md c), shuffled, consecutive blocks separated by
v3_suite.GAP_S = U(10, 15) s, first block after WARMUP_S; the joining client (JOIN_SUB, joins at JOIN_T) gets no private
event before JOIN_T + 10 s (as amixed):
  paired, once per client and shape (4 x 3 = 12):
    P1 private inside shared: main surge u 1.15 d 10 s at t; access capdrop u 1.3 d 5 s on the client at t + 2.5 s
    P2 shared inside private: access capdrop u 1.3 d 10 s at t; main surge u 1.15 d 5 s at t + 2.5 s
    P3 staggered: access capdrop u 1.3 d 5 s at t; main surge u 1.15 d 5 s at t + 2 s
  references: 9 surge-only cells (main, u in U3 x d in D3) and 12 access-only cells (capdrop u 1.3, d in D3, per client),
    as C12.
AQMs pfifo, codel (main results) and fq_codel (reported apart); reps 1-3.
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v3_suite as v  # noqa: E402

CELL = v.Cell("T-AP", "apaired", "access", "access", ("pfifo", "codel", "fq_codel"), reps=(1, 2, 3),
              note="private + shared congestion together (paired shapes)")
_orig_plan_type = v.plan_type


def plan_type_ext(rtype, t, rep, smoke=False, stim="surge"):
    if rtype != "apaired":
        return _orig_plan_type(rtype, t, rep, smoke=smoke, stim=stim)
    rng = random.Random(f"v3-{rtype}-{rep}")
    st = v.Stim(t, rep)
    clients = sorted(t.access)
    blocks = [("P1", c) for c in clients] + [("P2", c) for c in clients] + [("P3", c) for c in clients]
    blocks += [("S", (u, d)) for u in v.U3 for d in v.D3]
    blocks += [("A", (c, d)) for c in clients for d in v.D3]
    rng.shuffle(blocks)

    def private(b):
        k, x = b
        return x if k in ("P1", "P2", "P3") else (x[0] if k == "A" else None)

    tt, pending = v.WARMUP_S, list(blocks)
    while pending:
        pick = next(b for b in pending if tt > v.JOIN_T + 10 or private(b) != v.JOIN_SUB)
        pending.remove(pick)
        k, x = pick
        if k == "P1":
            st.surge("main", tt, 1.15, 10.0, "shared")
            st.capdrop(x, tt + 2.5, 1.3, 5.0, "private")
            length = 10.0
        elif k == "P2":
            st.capdrop(x, tt, 1.3, 10.0, "private")
            st.surge("main", tt + 2.5, 1.15, 5.0, "shared")
            length = 10.0
        elif k == "P3":
            st.capdrop(x, tt, 1.3, 5.0, "private")
            st.surge("main", tt + 2.0, 1.15, 5.0, "shared")
            length = 7.0
        elif k == "S":
            st.surge("main", tt, x[0], x[1], "shared")
            length = x[1]
        else:
            st.capdrop(x[0], tt, 1.3, x[1], "private")
            length = x[1]
        tt += length + rng.uniform(*v.GAP_S)
    st.events.append({"at_s": v.JOIN_T, "type": "join", "subscriber": v.JOIN_SUB})
    duration = round(tt - v.GAP_S[0] + v.TAIL_S)
    return st.events, v.flag_concurrent(st.windows) if hasattr(v, "flag_concurrent") else st.windows, duration


v.plan_type = plan_type_ext


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--plan-only", action="store_true")
    m.add_argument("--run", action="store_true")
    ap.add_argument("--gen", type=Path, help="plan output folder (--plan-only)")
    ap.add_argument("--campaign", type=Path, help="campaign folder (--run)")
    a = ap.parse_args(argv)
    gen = a.gen if a.plan_only else a.campaign / "_gen"
    plans = v.plan_all(gen, [CELL])
    for p in plans:
        v.validate(p)
    tot = sum(p.duration for p in plans)
    print(f"{len(plans)} runs, emulated {tot / 60:.1f} min ({tot / len(plans):.0f} s per run), plans in {gen}")
    if a.run:
        for p in plans:
            v.run_one(p, a.campaign)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
