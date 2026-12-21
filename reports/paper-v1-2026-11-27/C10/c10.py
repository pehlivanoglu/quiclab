#!/usr/bin/env python3
"""C10 (user note 2026-11-27): grouping v2 check, freeze, tables. Re-reading of existing event lists only.

    c10.py read [--jobs N] [--only run,run] [--out F]   -> C10/rows.jsonl
    c10.py report                                       -> ../C10-grouping-v2.md, C10/*.csv

Per event list (C7's lists: emulation with detector v3, simulation with the frozen detector):
  - c7._read with reader R1 only, merge settings var a x (jac 0.4 / 0.5 / 0.6 / 0.7, min 0.7), the never-marked
    groups reported as outside in every merge setting (rem_merge) and for the unmerged reader as a side row (rem);
    baselines (B2 labels) where they exist;
  - grouping_v2.GroupingV2 run on its own: per-event Track of its output, compared with c7's jac 0.5 row (must be
    identical), and its cost per event (splitting and merge layer timed apart);
  - run meta: queue type (plan 'aqm'), congestion controller (topology 'cc_algo'), pairs of leaves whose plan
    windows always come together (C10 Part 5).
"""
from __future__ import annotations

import json
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
sys.path[:0] = [str(P1), str(P1 / "C7"), str(P1 / "C8"), str(P1 / "C"), str(REP / "npr-2026-11-17" / "incr" / "nprc"),
                str(REP / "npr-2026-11-17" / "incr"), str(REP.parent / "scripts"), str(REP)]
import c7  # noqa: E402
import grouping_v2 as V2  # noqa: E402

OUT = HERE / "rows.jsonl"
SETTINGS = [("a", "jac", x) for x in (0.4, 0.5, 0.6, 0.7)] + [("a", "min", 0.7)]
V2KEY = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"


def _find(d, key):
    if isinstance(d, dict):
        for k, v in d.items():
            if k == key:
                return v
            x = _find(v, key)
            if x is not None:
                return x
    elif isinstance(d, list):
        for v in d:
            x = _find(v, key)
            if x is not None:
                return x
    return None


def meta(path, leaves):
    import yaml
    import cread
    import c8
    import sim_groups as SG
    from runpath import resolve
    rd = resolve(path)
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = yaml.safe_load(SG.read_text(rd / "topology.yaml"))
    _d, _r, _h, _G, egress = cread.run_meta(path)
    W, _ = c8.windows(path, egress)
    # a leaf is congested by a window on any egress of its path (its own leaf egress or an egress above it);
    # two truths: plan windows and GT1 standing-queue episodes
    path_hops = {n: {e["hop"] for e in egress if set(e["clients"]) >= m} for n, m in leaves.items()}
    srcs = {"plan": {n: [(s, e) for s, e, h in W if h in path_hops[n]] for n in leaves}}
    if _G:
        srcs["gt1"] = {n: [(s, e) for h in path_hops[n] for s, e, *_ in _G.get(h, [])] for n in leaves}
    names = sorted(n for n in leaves if len(leaves[n]) >= 2)
    together, best = {}, {}
    for src, wins in srcs.items():
        def share(a, b):
            return sum(1 for s, e in wins[a] if any(s - 0.5 <= e2 and s2 <= e + 0.5 for s2, e2 in wins[b])) / len(wins[a])
        tg, bs = [], 0.0
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if not wins[a] or not wins[b]:
                    continue
                x = min(share(a, b), share(b, a))
                bs = max(bs, x)
                if x == 1.0:
                    tg.append([a, b, len(wins[a]), len(wins[b])])
        together[src], best[src] = tg, bs
    return {"aqm": plan.get("aqm"), "cc": _find(topo, "cc_algo") or ("bbr" if (rd / "v3-stimuli.csv").exists() else None), "together": together, "best_share": best}


def _read(item):
    from gscore import Track
    import readers as RD
    sset, det, run, cache, path = item
    with_base = not sset.startswith("simulation") and not sset.startswith("K6")
    r = c7._read(item, with_base=with_base,
                 readers=[("R1", lambda cl, ev: RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE))],
                 mconf={"R1": SETTINGS}, rem=True, rem_merge=True)
    d = pickle.loads(Path(cache).read_bytes())
    clients, leaves, marks, own, events = d["clients"], d["leaves"], d["marks"], d["own"], d["events"]
    seq, acc = [], {}
    for i in range(len(marks)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    # grouping v2 on its own (the frozen entry point)
    tr = Track(clients, leaves, len(events))
    G = V2.GroupingV2(clients)
    last = None
    for i, m in enumerate(marks):
        groups, placed = G.add(*m)
        tr.update(i, groups, placed, seq[i], 0.0)
        last = groups
    mine = tr.result()["ownsnap"]
    ref = r["merge"][V2KEY]
    r["v2_check"] = {"ownsnap_equal": json.loads(json.dumps(mine, default=float)) == json.loads(json.dumps(ref["ownsnap"], default=float)),
                     "final_equal": sorted(sorted(g) for g in last) == ref["final"] if last is not None else ref["final"] in (None, []),
                     "split_ms_per_event": 1000 * G.t_split / max(1, len(events)),
                     "merge_ms_per_event": 1000 * G.t_merge / max(1, len(events)),
                     "blocks_end": sum(1 for g in G.R.block.values() if g),
                     "pairs_end": sum(len(a) for a in G.M.adj.values()) // 2, "pairs_max": G.M.max_pairs}
    r["meta"] = meta(path, leaves) if path else None
    x = r["readers"]["R1"]
    x.pop("units", None)
    for sp in x["splits"]:
        sp.pop("sides", None)
    ct = r["merge"].get("R1|a|counters")
    if ct:
        ct["pairs"] = [p for p in ct.get("pairs", []) if p[5] == p[6]]     # same-leaf pairs only (Part 5)
        ct.pop("zero_pairs_by_class", None)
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
        import c10report
        c10report.main()
