#!/usr/bin/env python3
"""Runs for the merge-step variants (R/gvar.py): frozen, S, Ma, Mb. Read only; outputs under ROOT/gvar.

    gvrun.py check [--jobs J]          S and M-with-joins-off against frozen, after every event, on the 202 recorded
                                       event lists (184 emulation grouping runs, 14 x 1000 clients, dense 300)
                                       -> ROOT/gvar/check.jsonl
    gvrun.py replay KIND [--jobs J]    per event: B, stored pairs, pairs with n_AB > 0, time per event (GroupingV2.add's
                                       four steps), reported groups compared with frozen (client pairs the frozen method
                                       separates that were together one event before, and whether KIND keeps them);
                                       joins / cycles; peak RSS -> ROOT/gvar/replay-KIND.jsonl
    gvrun.py rows KIND [--jobs J]      measures (F1, ARI, exact, outside; own events): emulation via S2B/s2b.one, the
                                       simulation lists via c7._read, both with KIND's merge step -> ROOT/gvar/rows-KIND.jsonl
    gvrun.py synth KIND N B [--events E]   one cell of the synthetic grid (L 10, q 0.9, 500 events)
                                       -> ROOT/gvar/synth-KIND-N-B.json
"""
from __future__ import annotations

import json
import os
import pickle
import resource
import sys
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "S2B"), str(P1 / "S2C"), str(P1)]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
ROOT = CR / "gvar"
KINDS = ("frozen", "S", "Ma", "Mb")
L_LINKS, Q, EVENTS = 10, 0.9, 500


def items():
    import mcost
    return mcost.items()


def canon(res):
    groups, placed = res
    return sorted(sorted(g) for g in groups), sorted(placed)


# ---------------------------------------------------------------------------------------------- check
def check_one(it):
    import gvar
    d = pickle.loads(Path(it["cache"]).read_bytes())
    G0 = gvar.GV(d["clients"], "frozen")
    GS = gvar.GV(d["clients"], "S")
    GM = gvar.GV(d["clients"], "Ma", join=False)
    diff = {"S": [], "Moff": []}
    for e, (ins, outs, na) in enumerate(d["marks"]):
        a = canon(G0.add(ins, outs, na))
        s = canon(GS.add(ins, outs, na))
        m = canon(GM.add(ins, outs, na))
        if s != a:
            diff["S"].append(e + 1)
        if m != a:
            diff["Moff"].append(e + 1)
    S0, SS = G0.M.scores(G0.R), GS.M.scores(GS.R)
    dscore = max([abs(S0[k][JACI] - SS[k][JACI]) for k in S0 if k in SS] + [0.0])
    return {"run": it["run"], "src": it["src"], "events": len(d["marks"]),
            "S_events_differ": len(diff["S"]), "S_first": diff["S"][0] if diff["S"] else None,
            "S_max_score_change_end": dscore, "S_pairs_end": sum(len(v) for v in GS.M.adj.values()) // 2,
            "frozen_pairs_end": sum(len(v) for v in G0.M.adj.values()) // 2,
            "Moff_events_differ": len(diff["Moff"]), "Moff_first": diff["Moff"][0] if diff["Moff"] else None}


JACI = 1


# ---------------------------------------------------------------------------------------------- replay
def together(groups):
    gid = {}
    for i, g in enumerate(groups):
        if len(g) >= 2:
            for c in g:
                gid[c] = i
    return gid


def replay_one(arg):
    kind, it = arg
    import gvar
    import mcost
    d = pickle.loads(Path(it["cache"]).read_bytes())
    G = gvar.GV(d["clients"], kind)
    F = gvar.GV(d["clients"], "frozen") if kind != "frozen" else None
    B, P, Z, T = [], [], [], []
    wd = kept = 0
    prevF = None
    for ins, outs, na in d["marks"]:
        res = mcost.timed_add(G, ins, outs, na, T)
        live = {b for b, g in G.R.block.items() if g}
        B.append(len(live))
        P.append(sum(len(v) for v in G.M.adj.values()) // 2)
        Z.append(sum(1 for x, y in G.M.nz if x in live and y in live))
        if F is not None:
            rf = F.add(ins, outs, na)
            gf, gv = together(rf[0]), together(res[0])
            if prevF is not None:
                byg = defaultdict(list)
                for c, i in prevF.items():
                    if c in rf[1]:
                        byg[i].append(c)
                for cs in byg.values():
                    for i, x in enumerate(cs):
                        for y in cs[i + 1:]:
                            if gf.get(x) is None or gf.get(x) != gf.get(y):
                                wd += 1
                                if gv.get(x) is not None and gv.get(x) == gv.get(y):
                                    kept += 1
            prevF = gf
    T = np.array(T) * 1000 if T else np.zeros((1, 4))
    tot = T.sum(axis=1)
    sizes = sorted(len(g) for g in G.R.block.values() if g)
    return {"kind": kind, **{k: it[k] for k in ("src", "set", "run")}, "clients": len(d["clients"]),
            "events": len(d["marks"]), "B": B, "pairs": P, "nz_live": Z, "end_sizes": sizes,
            "ms_p50": float(np.percentile(tot, 50)), "ms_p99": float(np.percentile(tot, 99)),
            "frozen_withdrawn_client_pairs": wd if F is not None else None, "kept_by_variant": kept if F is not None else None,
            "joins": getattr(G.M, "joins", None), "cycles": getattr(G.M, "cycles", None),
            "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}


def guarded(fn, arg):
    try:
        return fn(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        it = arg[1] if isinstance(arg, tuple) else arg
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def check_w(arg):
    return guarded(check_one, arg)


def replay_w(arg):
    return guarded(replay_one, arg)


# ---------------------------------------------------------------------------------------------- rows
def rows_one(arg):
    kind, it = arg
    os.environ["S2C_END"] = "1"
    import s2c  # noqa: F401  (ARI hook into gscore.Track, as the paper's rows)
    import gvar
    gvar.patch_c7(kind)
    import c7
    import s2b
    import grouping_v2 as V2
    import readers as RD
    if it["src"] == "emulation":
        paths = s2b.emu_paths()
        r = s2b.one(("emu", (it["set"], f"gvar {kind}", it["run"], it["cache"], paths[it["run"]][0])))
        r["src"] = "emulation"
        return r
    d = pickle.loads(Path(it["cache"]).read_bytes())
    res = c7._read((it["set"], f"gvar {kind}", it["run"], it["cache"], None), with_base=False,
                   readers=[("R1", lambda cl, ev: RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE))],
                   mconf={"R1": [(V2.VAR, V2.SCORE, V2.LEVEL)]}, rem=True, rem_merge=True)
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    m = res["merge"][key]
    return {"kind": "sim", "src": "simulation", "set": it["set"], "detector": f"gvar {kind}", "run": it["run"],
            "clients": len(d["clients"]), "events": len(d["events"]), "leaves": {n: len(v) for n, v in d["leaves"].items()},
            "methods": {"v2": {k: m[k] for k in ("ownsnap", "frag", "merges_end", "ms_per_event") if k in m}}}


def rows_w(arg):
    return guarded(rows_one, arg)


# ---------------------------------------------------------------------------------------------- synth
def synth(kind, n, b, events):
    import gvar
    import mcost
    import random
    rng = random.Random(1)
    clients = [f"c{i}" for i in range(n)]
    G = gvar.GV(clients, kind)
    per = n // b
    parts = [set(clients[i * per:(i + 1) * per]) for i in range(b)]
    parts[-1] |= set(clients[b * per:])
    root = next(iter(G.R.block))
    ids = G.R._new_blocks(root, parts)
    link = {x: i * L_LINKS // b for i, x in enumerate(ids)}
    part_of = {x: parts[i] for i, x in enumerate(ids)}
    by_link = defaultdict(list)
    for x in ids:
        by_link[link[x]].append(x)
    t = time.perf_counter()
    G.M.sync(G.R)
    t_sync = time.perf_counter() - t
    allc = set(clients)
    T, trace = [], []
    for e in range(events):
        lk = rng.randrange(L_LINKS)
        # each block of the link (blocks as at the start; under M a joined block is marked by its members' marks)
        hit = [x for x in by_link[lk] if rng.random() < Q]
        ins = set().union(*[part_of[x] for x in hit]) if hit else set()
        mcost.timed_add(G, ins, allc - ins, set(), T)
        if e in (0, events - 1) or (e + 1) % 25 == 0:
            live = sum(1 for g in G.R.block.values() if g)
            trace.append((e + 1, live, sum(len(v) for v in G.M.adj.values()) // 2, len(G.M.nz)))
    T = np.array(T) * 1000
    tot = T.sum(axis=1)
    k = min(100, events // 2)
    return {"kind": kind, "N": n, "B": b, "L": L_LINKS, "q": Q, "events": events, "sync_s": t_sync,
            "ms_p50": float(np.percentile(tot, 50)), "ms_p99": float(np.percentile(tot, 99)),
            "parts_p50": dict(zip(("refine", "update", "bound", "groups"), map(float, np.percentile(T, 50, axis=0)))),
            "parts_p99": dict(zip(("refine", "update", "bound", "groups"), map(float, np.percentile(T, 99, axis=0)))),
            "first_ms_p50": float(np.median(tot[:k])), "last_ms_p50": float(np.median(tot[-k:])),
            "trace": trace, "joins": getattr(G.M, "joins", None), "cycles": getattr(G.M, "cycles", None),
            "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}


def pool(fn, its, jobs, out):
    with Pool(jobs, maxtasksperchild=1) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(fn, its), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(time.strftime("%T"), k, len(its), r["run"], r.get("error", ""), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "check":
        pool(check_w, items(), jobs, ROOT / "check.jsonl")
    elif a[0] in ("replay", "rows"):
        kind = a[1]
        assert kind in KINDS
        its = [(kind, it) for it in items()]
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [x for x in its if x[1]["run"] in keep]
        out = ROOT / (f"{a[0]}-{kind}.jsonl" if "--only" not in a else f"{a[0]}-{kind}-test.jsonl")
        pool(replay_w if a[0] == "replay" else rows_w, its, jobs, out)
    elif a[0] == "synth":
        kind, n, b = a[1], int(a[2]), int(a[3])
        ev = int(a[a.index("--events") + 1]) if "--events" in a else EVENTS
        r = synth(kind, n, b, ev)
        name = f"test-synth-{kind}-{n}-{b}-{ev}.json" if "--test" in a else f"synth-{kind}-{n}-{b}.json"
        (ROOT / name).write_text(json.dumps(r, indent=1))
        print(json.dumps({k: v for k, v in r.items() if k not in ("trace",)}))
