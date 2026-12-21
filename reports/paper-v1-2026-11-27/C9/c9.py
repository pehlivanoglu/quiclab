#!/usr/bin/env python3
"""C9 (user note 2026-11-27): deferred split against late alarms (Part 1), merge score per data set (Part 2), both
together (Part 3), remainder as outside and chaining (Part 4). Re-reading of existing event lists only (C7's lists:
emulation with detector v3, simulation with the frozen detector); run folders are read only.

    c9.py read [--jobs N] [--only run,run] [--out F]   -> C9/rows.jsonl
    c9.py report                                       -> ../C9-deferred-split.md, C9/*.csv

Readers per event list:
  R1, R2                 unchanged (C/readers.py), merge layer var a / b x score min / jac x levels 0.5 .. 0.9,
                         and scored a second time with the never-marked remainder reported as outside (Part 4.1);
  R1|T|policy, R2|T|..   deferred hard cut (C9/defer.py), T = 1 / 2 / 5 s / next, policy absorb (P) / count (alt.),
                         merge layer var a with (min, 0.7) and (jac, 0.5) only (Part 3; no decision implied).
"""
from __future__ import annotations

import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
C7D = HERE.parent / "C7"
C8D = HERE.parent / "C8"
REP = HERE.parents[1]
sys.path[:0] = [str(HERE), str(C7D), str(C8D), str(HERE.parent / "C"), str(REP / "npr-2026-11-17" / "incr" / "nprc"),
                str(REP / "npr-2026-11-17" / "incr"), str(REP.parent / "scripts"), str(REP)]
import c7  # noqa: E402

OUT = HERE / "rows.jsonl"
LEVELS = (0.5, 0.6, 0.7, 0.8, 0.9)
WAITS = (1.0, 2.0, 5.0, "next")
POLICIES = ("absorb", "count")
BASE = (("R1", "v1"), ("R2", "r2"))
PART3 = (("a", "min", 0.7), ("a", "jac", 0.5))


def dname(r, w, pol):
    return f"{r}|T{w if w == 'next' else int(w)}|{pol}"


def readers():
    import defer
    import readers as RD
    out = [(n, (lambda cl, ev, m=m: RD.Reader(cl, c7.TOL, c7.TOL, c7.LV, mode=m))) for n, m in BASE]
    for n, m in BASE:
        for w in WAITS:
            for pol in POLICIES:
                out.append((dname(n, w, pol), (lambda cl, ev, m=m, w=w, pol=pol:
                                                defer.DeferReader(cl, c7.TOL, c7.TOL, c7.LV, m, ev, w, pol))))
    return out


def mconf():
    m = {n: [(v, s, x) for v in c7.VARS for s in c7.SYMS for x in LEVELS] for n, _ in BASE}
    for n, _ in BASE:
        for w in WAITS:
            for pol in POLICIES:
                m[dname(n, w, pol)] = list(PART3)
    return m


def late_plan(path, latelog, events):
    """per late mark (origin event i, client, later event j), plan windows on the client's hops, +-0.5 s:
    'same episode' = one window overlaps both events; 'same link, new episode' = no such window, but a hop with a window
    at j also had a window at i; 'other link' = the hops with a window at j had none at i; 'no window' = none at j."""
    import cread
    import c8
    _dur, _rates, hops, _G, egress = cread.run_meta(path)
    W, _ = c8.windows(path, egress)
    byhop = {}
    for s, e, h in W:
        byhop.setdefault(h, []).append((s, e))

    def ov(h, a, b):
        return [(s, e) for s, e in byhop.get(h, []) if s - 0.5 <= b and a <= e + 0.5]
    cnt = {"same episode": 0, "same link, new episode": 0, "other link": 0, "no window": 0}
    for oi, c, j in latelog:
        a0, a1 = events[oi][0], events[oi][1]
        b0, b1 = events[j][0], events[j][1]
        hj = [h for h in hops.get(c, []) if ov(h, b0, b1)]
        if any(s - 0.5 <= a1 and a0 <= e + 0.5 for h in hj for s, e in ov(h, b0, b1)):
            cnt["same episode"] += 1
        elif any(ov(h, a0, a1) for h in hj):
            cnt["same link, new episode"] += 1
        elif hj:
            cnt["other link"] += 1
        else:
            cnt["no window"] += 1
    return cnt


def _read(item):
    import pickle
    r = c7._read(item, with_base=False, readers=readers(), mconf=mconf(), rem=True)
    events = pickle.loads(Path(item[3]).read_bytes())["events"]
    for name, x in r["readers"].items():
        x.pop("units", None)
        for sp in x["splits"]:
            sp.pop("sides", None)
        d = x.get("defer")
        if d:
            d["late_plan"] = late_plan(item[4], d["latelog"], events) if item[4] else None
            d["late_n"] = len(d.pop("latelog"))
            d["resolved"] = [list(t) for t in d["resolved"]]
    r["event_times"] = [[t0, close] for t0, close, _n in events]
    for k in list(r["merge"]):
        if k.endswith("counters"):
            r["merge"][k].pop("pairs", None)
            r["merge"][k].pop("zero_pairs_by_class", None)
    return r


def read_w(item):
    try:
        return _read(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"set": item[0], "detector": item[1], "run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "read":
        its = c7.items()
        if "--only" in a:
            its = [i for i in its if i[2] in a[a.index("--only") + 1].split(",")]
        out = Path(a[a.index("--out") + 1]) if "--out" in a else OUT
        print(len(its), "event lists", flush=True)
        t = time.time()
        with Pool(jobs, maxtasksperchild=4) as p, out.open("w") as fh:
            for i, r in enumerate(p.imap_unordered(read_w, its), 1):
                fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                fh.flush()
                if i % 20 == 0 or "error" in r:
                    print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')} {time.time() - t:.0f}s", flush=True)
    elif a[0] == "report":
        import c9report
        c9report.main()
