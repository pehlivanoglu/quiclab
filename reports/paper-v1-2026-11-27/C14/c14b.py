#!/usr/bin/env python3
"""C14 part B: the same trial rule (c14.py, unchanged) on the 'together' set (C11/runs.json): the 6 runs of the paper
tables (S2-B n = 6 lists) and the 54 fb* runs (out of the paper; used here only), with leaf truth and merged-leaf truth
(C11 second_truth) side by side. Read only on run folders.

    c14b.py build [--jobs N] [--only a,b]   n = 6 event lists of the fb* runs (C/cbuild chain as S2-B / D4, G = 72),
                                            pickles in this session's scratchpad    -> C14/build-n6-fb.jsonl
    c14b.py rows [--jobs N] [--only a,b]    -> scratchpad c14/rows-b.jsonl
    c14b.py report                          -> appended tables C14/c14b-table.md / .csv
Merged-leaf truth: the leaves of C11's second truth (leaves congested together merged); own events of a merged leaf =
events with an own event of any of its member leaves (as FB/fb_score.py / c11.base_second).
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
sys.path[:0] = [str(HERE)]
import c14 as X  # noqa: E402  (the rule, signals, hooks; unchanged)

SCR = X.SCR
CACHE = SCR / "cache-n6-fb"
BUILD = HERE / "build-n6-fb.jsonl"
SET = "together"
FAM = ("hconc", "sbnsb", "fbload", "fbcross", "fblag", "fbscale", "fbcold")


def runs():
    return json.loads((P1 / "C11" / "runs.json").read_text())


def fam(n):
    return next((f for f in FAM if f in n), "?")


def patch6():
    import shadow_v2_frozen as fz
    import shadow_v3 as V
    import corr as C
    if getattr(fz, "_c14b6", False):
        return

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        return V.episodes(run, g_ref=X.G6)
    fz.episodes = episodes
    fz._v3_patched = True
    fz._c14b6 = True
    C.CACHE = CACHE
    C.VARS = ("a",)


def build_one(item):
    patch6()
    import cbuild
    t = time.time()
    res = cbuild._one(item)
    for r in res:
        r["wall_s"] = round(time.time() - t, 1)
    return res


def items():
    rs = {x["name"]: x for x in runs()}
    out = []
    for x in (P1 / "S2B" / "build-n6-together.jsonl").read_text().splitlines():
        m = json.loads(x)
        if "error" not in m and m.get("cfg") == "a":
            out.append((m["run"], m["cache"], rs[m["run"]]["path"]))
    for x in (BUILD.read_text().splitlines() if BUILD.exists() else []):
        m = json.loads(x)
        if "error" not in m and m.get("cfg") == "a":
            out.append((m["run"], m["cache"], rs[m["run"]]["path"]))
    return out


def second_truth():
    out = {}
    for x in (P1 / "C11" / "rows.jsonl").read_text().splitlines():
        r = json.loads(x)
        out[r["run"]] = {k: set(v) for k, v in r["second_truth"]["leaves"].items()}
    return out


def one(arg):
    run, cache, path = arg
    t0w = time.time()
    item = (SET, "v3 n6", run, cache, path)
    d, own = X.s2b.Q5.plan_own(item)
    clients, events = d["clients"], d["events"]
    M = X.emu_signals(path, clients)
    V = [X.values(M, clients, t0, close) for t0, close, _n in events]
    ML = second_truth()[run]
    mof = {n: k for k, v in ML.items() for n in d["leaves"] if d["leaves"][n] <= v}
    truths = {"leaf": (d["leaves"], own),
              "merged": (ML, [{mof[n] for n in o if n in mof} for o in own])}
    out = {"run": run, "family": fam(run), "clients": len(clients), "events": len(events), "T": M["T"], "truth": {}}
    for tname, (leaves, ow) in truths.items():
        d2 = dict(d)
        d2["leaves"], d2["own"] = leaves, ow
        p = SCR / "tmp" / f"{run}-{tname}.pkl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(pickle.dumps(d2))
        rows = {}
        base_splits = []
        leaf_of = {c: n for n, m in leaves.items() for c in m}
        try:
            for name, use, q in X.VARIANTS:
                for k in ([None] if use is None else X.KS):
                    holder = {}

                    def fac(cl, ev, use=use, q=q, k=k):
                        w = X.Variant(X.RD.Reader(cl, X.V2.TOL, X.V2.TOL, X.V2.LV, mode=X.V2.READER_MODE), clients, events, V,
                                      use, q, k, [s for s in base_splits if s["correct"]], leaves)
                        holder["w"] = w
                        return w
                    r = X.c7._read((SET, "v3 n6", run, str(p), path), with_base=False, readers=[("R1", fac)],
                                   mconf={"R1": [(X.V2.VAR, X.V2.SCORE, X.V2.LEVEL)]}, rem=True, rem_merge=True)
                    w = holder["w"]
                    if use is None:
                        base_splits = w.base
                    m = r["merge"][f"R1|{X.V2.VAR}|{X.V2.SCORE}|{X.V2.LEVEL}"]
                    res = {"ownsnap": m["ownsnap"], "frag": m["frag"], "wrong_end": m.get("wrong_end"),
                           "wrong_events": m.get("wrong_events"), "merge_ms": m.get("ms_per_event"),
                           "reader_ms": r["readers"]["R1"].get("reader_ms_per_event"), "stats": w.stats}
                    u1 = [(set(e[2]), set(e[5]["rest"])) for e in w.R.cutlog if e[1] == "u1"]
                    res["u1_between"] = sum(1 for a, b in u1 if not ({leaf_of.get(c) for c in a} - {None}) & ({leaf_of.get(c) for c in b} - {None}))
                    res["u1_within"] = len(u1) - res["u1_between"]
                    if use is not None:
                        sep = [(s.get("sep"), s["ev"]) for s in w.pend]
                        res["base_correct"] = len(sep)
                        res["delayed"] = sum(1 for x, e in sep if x is not None and x > e)
                        res["prevented"] = sum(1 for x, e in sep if x is None)
                    else:
                        res["correct_splits"] = sum(s["correct"] for s in w.base)
                    rows[name if k is None else f"{name}|k{k:g}"] = res
        finally:
            p.unlink(missing_ok=True)
        out["truth"][tname] = {"leaves": {n: len(m) for n, m in leaves.items()}, "rows": rows}
    out["wall_s"] = round(time.time() - t0w, 1)
    return out


def one_w(arg):
    try:
        return one(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[0], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def pool(fn, its, jobs, out):
    with Pool(jobs, maxtasksperchild=1) as p, out.open("w") as fh:
        for r in p.imap_unordered(fn, its):
            for x in (r if isinstance(r, list) else [r]):
                fh.write(json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                fh.flush()
                print(x.get("run"), x.get("wall_s"), x.get("error", "")[:200], flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    SCR.mkdir(parents=True, exist_ok=True)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    keep = set(a[a.index("--only") + 1].split(",")) if "--only" in a else None
    if a[0] == "build":
        its = [(x["path"], SET, x["name"]) for x in runs() if x["name"].split("-")[2].startswith("fb") or "-fb" in x["name"]]
        its = [i for i in its if fam(i[2]).startswith("fb")]
        if keep:
            its = [i for i in its if i[2] in keep]
        print(len(its), "fb* runs to build", flush=True)
        pool(build_one, its, jobs, HERE / ("build-n6-fb-test.jsonl" if keep else "build-n6-fb.jsonl"))
    elif a[0] == "rows":
        its = items()
        if keep:
            its = [i for i in its if i[0] in keep]
        print(len(its), "runs", flush=True)
        pool(one_w, its, jobs, SCR / ("rows-b-test.jsonl" if keep else "rows-b.jsonl"))
    elif a[0] == "report":
        import c14breport
        c14breport.main()
