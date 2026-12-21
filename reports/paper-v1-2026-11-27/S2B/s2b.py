#!/usr/bin/env python3
"""S2 Stage B (B2 grouping table, B3 cost inputs) and note FB-3, at the alarm level n = 6 (code G = 72). Read only.

    s2b.py together [--jobs N]  build the n = 6 event lists of the 6 remaining 'together' runs (C/cbuild chain, as
                                D4/d4build.py, pickles in the scratchpad)       -> S2B/build-n6-together.jsonl
    s2b.py emu6 [--jobs N]      rebuild the n = 6 emulation event lists (D4 chain)  -> cache root s2b/build-n6.jsonl
    s2b.py check                rebuild 5 of D4's n = 6 event lists here and compare them with D4's pickles
                                                                                -> S2B/check5.json
    s2b.py rows [--jobs N]      every method on every set                       -> scratchpad s2b/rows.jsonl
    s2b.py stage1               FB-3 items 2 and 4 (FlowBot stage 1)            -> scratchpad s2b/stage1.json

Event lists. Emulation (77, 107, K6 E2 / E3): D4/build-n6.jsonl, read as they are (not rebuilt). 'together' (6 runs):
built here at G = 72. Simulation: no n = 6 event list exists; the frozen-detector lists (cread.items) are read and the
rows are marked as such.
Own events: the plan rule (t1b_q5.plan_own: a plan window of the leaf's own egress with start <= t0 <= end + 0.5 s) in
emulation and 'together'; the simulation caches already hold the plan rule (corr.py:206).
Methods at the event closes (one reading path for all, c7.baselines = B2's rule: the latest window ended by the close;
clients sharing a label with >= 2 clients form a group; a client alone is not placed):
  ours: grouping v2 (R1 + merge, grouping_v2 setting), without the merge step (reader R1 alone), without the
        tolerance (R1 with p_miss = p_fa = 0, i.e. a client that misses one event of its block is cut, + the same merge);
  RFC 8382 SBD (rmcatSBD), dcSBD (as implemented in the FlowBot code), DCW: existing window labels (B2 / sbd8 /
        C11 b2-labels) and the K6 labels made by S2B/k6sbd.py;
  FlowBot radius 0.2 (FB/out .v9), radius 0.4 (FB/out-r04 .v9, small sets), nearest neighbour 0.2 / 0.4 (FB/out .v1
        and FB/out-r04 .nn04: FB-3 side rows);
  all clients in one group; every client alone.
Own intervals (emulation and 'together'): per native window of a method (SBD 0.35 s, DCW / FlowBot 1.5 s), the pairs of
clients it groups against the true pairs of that moment: pairs of clients of one true leaf whose own-egress plan
window covers the window's end (start <= t_end <= end + 0.5 s, the plan rule's window). Counts tp, method pairs, true
pairs, windows (pooled in the report into pair precision and recall). Definition: [reading], proposed here.
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
import time
from collections import Counter
from itertools import combinations
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
sys.path[:0] = [str(P1 / "T1b"), str(P1 / "FB"), str(P1 / "D4"), str(REP / "paper-v1-2026-11-26" / "B2")]
import t1b_q5 as Q5  # noqa: E402,F401  (sets the C7 / C10 / C / nprc / scripts paths)

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2b")
G6 = 72.0
BUILD6 = SCR / "build-n6.jsonl"   # n = 6 event lists rebuilt after the 2026-11-29 reboot (same chain as D4/d4build.py,
                                   # S2B/check5.json); D4/build-n6.jsonl stays as D4's record, its pickles were lost
REMOVED = P1 / "S2" / "A1-removed-runs.csv"
FBO, FB4 = P1 / "FB" / "out", P1 / "FB" / "out-r04"
SBD = (("rmcat_sbd", "RFC 8382 SBD"), ("dc_sbd", "dcSBD (as implemented in the FlowBot code)"), ("dcw", "DCW"))
FBM = (("fb02", "FlowBot radius 0.2 (published code)"), ("fb04", "FlowBot radius 0.4 (paper)"),
       ("fbnn02", "FlowBot nearest neighbour, radius 0.2 (side row)"), ("fbnn04", "FlowBot nearest neighbour, radius 0.4 (side row)"))
TRIV = (("one", "all clients in one group"), ("alone", "every client alone"))


# ── event lists ───────────────────────────────────────────────────────────

def patch6():
    import shadow_v2_frozen as fz
    import shadow_v3 as V
    import corr as X
    if getattr(fz, "_s2b6", False):
        return X

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        return V.episodes(run, g_ref=G6)
    fz.episodes = episodes
    fz._v3_patched = True          # cbuild.patch() leaves it alone
    fz._s2b6 = True
    X.CACHE = SCR / "cache-n6"
    X.VARS = ("a",)
    return X


def build_one(item):
    patch6()
    import cbuild
    return cbuild._one(item)


def removed():
    return {r["run"] for r in csv.DictReader(open(REMOVED))}


def together_runs():
    rem = removed()
    return [x for x in json.loads((P1 / "C11" / "runs.json").read_text()) if x["name"] not in rem]


def emu_paths():
    import cbuild
    return {name: (p, s) for p, s, name in cbuild.items()}


def items():
    rem = removed()
    paths = emu_paths()
    out = []
    for x in BUILD6.read_text().splitlines():
        m = json.loads(x)
        if "error" in m or m["run"] in rem:
            continue
        p, s = paths[m["run"]]
        out.append(("emu", (s, "v3 n6", m["run"], m["cache"], p)))
    tp = {x["name"]: x["path"] for x in together_runs()}
    f = SCR / "build-n6-together.jsonl"   # pickles lost 2026-11-29; S2B/build-n6-together.jsonl is the old record
    for x in (f.read_text().splitlines() if f.exists() else []):
        m = json.loads(x)
        if "error" not in m and m.get("cfg") == "a":
            out.append(("emu", ("together", "v3 n6", m["run"], m["cache"], tp[m["run"]])))
    import cread
    for s, det, run, cache, path in cread.items():
        if s.startswith("simulation") and path and run not in rem:
            out.append(("sim", (s, det, run, cache, path)))
    return out


# ── labels ────────────────────────────────────────────────────────────────

_SBD = None


def sbd_labels():
    global _SBD
    if _SBD is None:
        import b2
        _SBD = b2.labels()
        for f in (P1 / "C11" / "b2-labels.jsonl", HERE / "k6-sbd-labels.jsonl"):
            for x in (f.read_text().splitlines() if f.exists() else []):
                if x.strip() and '"error"' not in x[:300]:
                    r = json.loads(x)
                    _SBD.setdefault(r["run"], r["windows"])
    return _SBD


_FIX = None


def sbdfix_labels():
    """corrected RFC 8382 and Hayes ToN 2020 window labels (S2B/sbdfix.py)"""
    global _FIX
    if _FIX is None:
        f = HERE / "sbdfix-labels.jsonl"
        _FIX = {}
        for x in (f.read_text().splitlines() if f.exists() else []):
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                _FIX[r["run"]] = r["windows"]
    return _FIX


def fb_windows(f, cl):
    if not f.exists():
        return None
    return [(t, w, [[cl[fl], lab] for fl, lab in labs]) for t, w, labs in json.loads(f.read_text())["windows"]]


def labels_for(run, clients):
    import b2
    lab = {}
    w = sbd_labels().get(b2.bare(run)) or sbd_labels().get(run)
    if w:
        for m, _ in SBD:
            lab[m] = w[m]
    fx = sbdfix_labels().get(run)
    if fx:
        for m in ("rfc8382", "hayes"):
            lab[m] = fx[m]
    if (FBO / f"{run}.clients").exists():
        cl = (FBO / f"{run}.clients").read_text().split()
        for m, f in (("fb02", FBO / f"{run}.v9.json"), ("fb04", FB4 / f"{run}.v9.json"),
                     ("fbnn02", FBO / f"{run}.v1.json"), ("fbnn04", FB4 / f"{run}.nn04.json")):
            x = fb_windows(f, cl)
            if x is not None:
                lab[m] = x
    lab["one"] = [(0.0, 0.0, [[c, 0] for c in clients])]
    lab["alone"] = [(0.0, 0.0, [[c, i] for i, c in enumerate(clients)])]
    return lab


# ── rows ──────────────────────────────────────────────────────────────────

def plan_windows(path, d):
    import c8
    import cread
    leaves = d["leaves"]
    egress = cread.run_meta(path)[4]
    W, _ = c8.windows(path, egress)
    cl = {e["hop"]: frozenset(e["clients"]) for e in egress}
    leaf_hop = {}
    for n, m in leaves.items():
        cand = [h for h, c in cl.items() if m <= c]
        if cand:
            leaf_hop[n] = min(cand, key=lambda h: len(cl[h]))
    return W, leaf_hop


def native(lab, clients, leaves, W, leaf_hop):
    cset = set(clients)
    tl = {n: sorted(set(m) & cset) for n, m in leaves.items()}
    out = {}
    for m, wins in lab.items():
        if m in ("one", "alone"):
            continue
        tp = mp = tq = nw = 0
        for t, w, labs in wins:
            te = t + w
            act = [n for n in tl if n in leaf_hop and len(tl[n]) >= 2
                   and any(h == leaf_hop[n] and s <= te <= e + 0.5 for s, e, h in W)]
            truth = {frozenset(p) for n in act for p in combinations(tl[n], 2)}
            by = {}
            for c, lb in labs:
                if c in cset:
                    by.setdefault(lb, []).append(c)
            mpairs = {frozenset(p) for g in by.values() if len(g) >= 2 for p in combinations(sorted(g), 2)}
            tp += len(mpairs & truth)
            mp += len(mpairs)
            tq += len(truth)
            nw += 1
        out[m] = [tp, mp, tq, nw]
    return out


def one(arg):
    kind, item = arg
    import c7
    import grouping_v2 as V2
    import readers as RD
    sset, det, run, cache, path = item
    t0 = time.time()
    if kind == "emu":
        d, own = Q5.plan_own(item)
    else:
        d = pickle.loads(Path(cache).read_bytes())
        own = d["own"]
    d2 = dict(d)
    d2["own"] = own
    p = SCR / "tmp" / f"{run}.pkl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pickle.dumps(d2))
    try:
        r = c7._read((sset, det, run, str(p), path), with_base=False,
                     readers=[("R1", lambda cl, ev: RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE)),
                              ("R1t0", lambda cl, ev: RD.Reader(cl, 0.0, 0.0, V2.LV, mode=V2.READER_MODE))],
                     mconf={"R1": [(V2.VAR, V2.SCORE, V2.LEVEL)], "R1t0": [(V2.VAR, V2.SCORE, V2.LEVEL)]},
                     rem=True, rem_merge=True)
    finally:
        p.unlink(missing_ok=True)
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    key0 = f"R1t0|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    pick = lambda x, ks: {k: x[k] for k in ks if k in x}  # noqa: E731
    meth = {"v2": pick(r["merge"][key], ("ownsnap", "frag", "wrong_end", "merges_end", "ms_per_event")),
            "unmerged": pick(r["readers"]["R1"], ("ownsnap", "frag", "reader_ms_per_event")),
            "notol": pick(r["merge"][key0], ("ownsnap", "frag", "wrong_end", "ms_per_event"))}
    meth["v2"]["reader_ms_per_event"] = r["readers"]["R1"].get("reader_ms_per_event")
    clients, leaves, events = d["clients"], d["leaves"], d["events"]
    seq, acc = [], {}
    for i in range(len(events)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    lab = labels_for(run, clients)
    c7.METHODS = tuple((m, m) for m in lab)
    import b2
    c7._LAB = {b2.bare(run): lab}
    base = c7.baselines(run, clients, leaves, events, seq) or {}
    meth.update(base)
    out = {"kind": kind, "set": sset, "detector": det, "run": run, "clients": len(clients), "events": len(events),
           "duration": r.get("duration_s"), "leaves": {n: len(m) for n, m in leaves.items()}, "methods": meth,
           "have": sorted(lab), "own_pairs": sum(len(o) for o in own), "wall_s": None}
    if kind == "emu":
        W, leaf_hop = plan_windows(path, d)
        out["native"] = native(lab, clients, leaves, W, leaf_hop)
    out["wall_s"] = round(time.time() - t0, 2)
    return out


def one_w(arg):
    try:
        return one(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[1][2], "set": arg[1][0], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


# ── FB-3 stage 1 ──────────────────────────────────────────────────────────

def stage1():
    """per run: bottlenecked flows per window (stage 1, all flows of the table incl. sub-ctrl as FlowBot sees them),
    and (step-B rows / K6 step-B rows) client windows flagged inside / outside a corrected GT-L episode."""
    import numpy as np
    import gtl_fix
    kind = {x["name"]: (x["set"], x["kind"]) for x in json.loads((P1 / "FB" / "items.json").read_text())}
    rem = removed()
    per = {}
    for f in sorted(FBO.glob("*.v9.json")):
        name = f.name[:-8]
        if name in rem or name not in kind:
            continue
        st = json.loads(f.read_text())["stage1"]
        cl = (FBO / f"{name}.clients").read_text().split()
        n = [sum(b for _, b in fl) for _, fl in st]
        per[name] = {"set": kind[name][0], "kind": kind[name][1], "n": n, "st": st, "cl": cl}
    import b2
    gtl = {}
    for src in (REP / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl", P1 / "B" / "k6-stepb.jsonl"):
        for x in open(src):
            r = json.loads(x)
            nm = r["run"]
            keys = [k for k in per if b2.bare(k) == nm]
            if "error" in r or not keys:
                continue
            gtl[keys[0]] = {s: gtl_fix.merge(f["gtl"])[0] for s, f in r["flows"].items()}
    res = {}
    for name, v in per.items():
        a = np.array(v["n"]) if v["n"] else np.zeros(1)
        row = {"set": v["set"], "kind": v["kind"], "windows": len(v["n"]), "p10": float(np.percentile(a, 10)),
               "p50": float(np.percentile(a, 50)), "p90": float(np.percentile(a, 90)), "max": int(a.max()),
               "ge10": int((a >= 10).sum()), "flows": len(v["cl"])}
        if name in gtl:
            c = Counter()
            for t, fl in v["st"]:
                mid = t + 0.75
                for f, b in fl:
                    s = v["cl"][f]
                    if s.startswith("sub-ctrl") or s not in gtl[name]:
                        continue
                    ins = any(x <= mid < y for x, y in gtl[name][s])
                    c[("in" if ins else "out") + ("_flag" if b else "_no")] += 1
            row["gtl"] = dict(c)
        res[name] = row
    (SCR / "stage1.json").write_text(json.dumps(res))
    print(len(res), "runs;", sum("gtl" in r for r in res.values()), "with GT-L")


# ── main ──────────────────────────────────────────────────────────────────

def pool(fn, its, jobs, out):
    with Pool(jobs, maxtasksperchild=6) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(fn, its), 1):
            rs = r if isinstance(r, list) else [r]
            for x in rs:
                fh.write(json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if k % 25 == 0 or any("error" in x for x in rs):
                print(k, rs[0].get("run"), rs[0].get("error", ""), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    if a[0] == "emu6":            # rebuild D4's n = 6 emulation event lists into BUILD6 (resumes: skips runs done)
        (SCR / "cache-n6").mkdir(parents=True, exist_ok=True)
        done = ({json.loads(x)["run"] for x in BUILD6.read_text().splitlines() if x.strip() and '"error"' not in x[:300]}
                if BUILD6.exists() else set())
        import cbuild
        its = [i for i in cbuild.items() if i[2] not in done]
        if "--only" in a:
            its = [i for i in its if i[2] in a[a.index("--only") + 1].split(",")]
        print(len(its), "runs", flush=True)
        with Pool(jobs, maxtasksperchild=2) as p, BUILD6.open("a") as fh:
            for k, res in enumerate(p.imap_unordered(build_one, its), 1):
                for x in res:
                    x["level"] = "n6"
                    fh.write(json.dumps(x, default=float) + "\n")
                fh.flush()
                print(f"  {k}/{len(its)} {res[0]['run']} {res[0].get('error', '')}", flush=True)
    elif a[0] == "together":
        its = [(x["path"], "together", x["name"]) for x in together_runs()]
        print(len(its), "runs", flush=True)
        pool(build_one, its, jobs, SCR / "build-n6-together.jsonl")
    elif a[0] == "check":
        paths = emu_paths()
        d4 = [json.loads(x) for x in (P1 / "D4" / "build-n6.jsonl").read_text().splitlines()]
        pick = [d4[i] for i in (0, 40, 90, 150, 200)]
        res = []
        for m in pick:
            p, s = paths[m["run"]]
            mine = build_one((p, s, m["run"]))
            mine = [x for x in mine if x.get("cfg") == "a"][0]
            A = pickle.loads(Path(m["cache"]).read_bytes())
            B = pickle.loads(Path(mine["cache"]).read_bytes())
            res.append({"run": m["run"], "events_d4": len(A["events"]), "events_here": len(B["events"]),
                        "same": {k: A[k] == B[k] for k in ("clients", "leaves", "marks", "own", "events")}})
            print(res[-1], flush=True)
        (HERE / "check5.json").write_text(json.dumps(res, indent=1))
    elif a[0] == "rows":
        its = items()
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i[1][2] in keep or i[1][0] in keep]
        if "--kind" in a:
            its = [i for i in its if i[0] == a[a.index("--kind") + 1]]
        print(len(its), Counter(i[1][0] for i in its), flush=True)
        out = SCR / ("rows-test.jsonl" if "--only" in a else f"rows-{a[a.index('--kind') + 1] if '--kind' in a else 'all'}.jsonl")
        pool(one_w, its, jobs, out)
    elif a[0] == "stage1":
        stage1()
