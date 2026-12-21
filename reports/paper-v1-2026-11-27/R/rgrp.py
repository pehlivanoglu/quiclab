#!/usr/bin/env python3
"""Note R-GRP: grouping readings for the Results section (n = 6 event lists, 184 emulation grouping runs, own events by
the plan rule). Nothing frozen changes. Reading of existing outputs and light replays of the frozen reader / merge on the
cached marks (seconds per run).

    rgrp.py [--jobs N]  -> R/*.csv, R/rgrp-out.json (consumed by R/rgrp_report.py)

Sources: D4/build-n6.jsonl (event lists, counts), scratchpad s2c/rows-emu.jsonl (every method with the ARI hook),
S2B/s2b.items (run paths), C8/c8.windows (plan windows), C/readers.Reader + grouping_v2.GroupingV2 (frozen).
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2E"), str(P1 / "C8"), str(P1)]
import s2b  # noqa: E402
import s2c  # noqa: E402  (ARI hook on gscore.Track; ari / aris)
import s2breport as R  # noqa: E402
import s2creport as C  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/rgrp")
S2C_ROWS = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2c/rows-emu.jsonl")
EPS = (0.01, 0.02, 0.05, 0.10, 0.15)
KS = (1, 3, 10)


def items():
    rem = s2b.removed()
    paths = s2b.emu_paths()
    out = []
    for x in open(s2b.BUILD6):
        m = json.loads(x)
        p, s = paths[m["run"]]
        if m["run"] not in rem and s in ("emulation", "emulation, held-out"):
            out.append((s, "v3 n6", m["run"], m["cache"], p, m["counts"]))
    return out


def topo(path, leaves):
    import cread
    import c8
    egress = cread.run_meta(path)[4]
    W, _ = c8.windows(path, egress)
    hc = {e["hop"]: frozenset(e["clients"]) for e in egress}
    leaf_hop = {n: min((h for h, c in hc.items() if m <= c), key=lambda h: len(hc[h])) for n, m in leaves.items()
                if any(m <= c for c in hc.values())}
    upper = {h for h, c in hc.items() if sum(1 for m in leaves.values() if m and m <= c) >= 2}
    # nesting depth: longest chain of hops each holding the next (leaf hops included)
    hs = sorted(hc, key=lambda h: len(hc[h]))
    depth = {}
    for h in hs:
        depth[h] = 1 + max((depth[g] for g in hs if hc[g] < hc[h]), default=0)
    return W, hc, leaf_hop, upper, max(depth.values()) if depth else 1


def eps_rows(item):
    import c7
    import grouping_v2 as V2
    import readers as RD
    import t1b_q5 as Q5
    sset, det, run, cache, path, _cnt = item
    d, own = Q5.plan_own(item[:5])
    d2 = dict(d)
    d2["own"] = own
    p = SCR / "tmp" / f"{run}.pkl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pickle.dumps(d2))
    try:
        rd = [(f"E{e}", (lambda cl, ev, e=e: RD.Reader(cl, e, e, V2.LV, mode=V2.READER_MODE))) for e in EPS]
        r = c7._read((sset, det, run, str(p), path), with_base=False, readers=rd,
                     mconf={f"E{e}": [(V2.VAR, V2.SCORE, V2.LEVEL)] for e in EPS}, rem=True, rem_merge=True)
    finally:
        p.unlink(missing_ok=True)
    meth = {}
    for e in EPS:
        mm = r["merge"][f"E{e}|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"]
        meth[f"v2 eps {e}"] = {k: mm[k] for k in ("ownsnap", "frag", "wrong_end")}
        rr = r["readers"][f"E{e}"]
        meth[f"R1 eps {e}"] = {k: rr[k] for k in ("ownsnap", "frag")}
        if "rem_out" in rr:
            meth[f"R1+rem eps {e}"] = rr["rem_out"]
    return {"set": sset, "run": run, "events": len(d["events"]), "leaves": {n: len(m) for n, m in d["leaves"].items()},
            "methods": meth}


def replay(item):
    """items 3 (causes), 4 (merges over time), 5 (upper-link events). Frozen GroupingV2 on the cached marks."""
    import grouping_v2 as V2
    import t1b_q5 as Q5
    sset, det, run, cache, path, _cnt = item
    d, own = Q5.plan_own(item[:5])
    clients, leaves, marks, events = d["clients"], {n: set(m) for n, m in d["leaves"].items()}, d["marks"], d["events"]
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    W, hc, leaf_hop, upper, depth = topo(path, leaves)
    G = V2.GroupingV2(clients)
    Rd = G.R
    prev_pairs = set()
    made = withdrawn = 0
    seen_k = Counter()
    per_leaf_k = defaultdict(dict)
    up_events = []
    marked_ever = defaultdict(int)
    late = Counter()
    cut_before = 0
    for i, (ins, outs, na) in enumerate(marks):
        groups, placed = G.add(set(ins), set(outs), set(na))
        for c in ins:
            marked_ever[c] += 1
        # blocks per group -> merged pairs of blocks (unordered) present now
        blk_of = Rd.of
        pairs = set()
        for g in groups:
            bs = sorted({blk_of[c] for c in g if c in blk_of})
            for a_ in range(len(bs)):
                for b_ in range(a_ + 1, len(bs)):
                    pairs.add((bs[a_], bs[b_]))
        made += len(pairs - prev_pairs)
        withdrawn += len({p for p in prev_pairs - pairs if p[0] in Rd.block and p[1] in Rd.block and Rd.block[p[0]] and Rd.block[p[1]]})
        prev_pairs = pairs

        def plur(b):
            cnt = Counter(leaf_of.get(c) for c in Rd.block.get(b, ()))
            return cnt.most_common(1)[0][0] if cnt else None
        wrong_groups = [g for g in groups if len({plur(b) for b in {blk_of[c] for c in g if c in blk_of}}) > 1]
        # ARI (a) at this event for three settings: reader alone, reader + never-marked remainder outside, v2
        pres = set(clients)
        reader_groups = [set(m) for m in Rd.block.values() if m]
        marked = G.marked
        rem_groups = [g for g in reader_groups if g & marked]
        a_v2 = s2c.aris(groups, placed, pres, leaf_of)[0]
        a_r1 = s2c.aris(reader_groups, set().union(*reader_groups) if reader_groups else set(), pres, leaf_of)[0]
        a_rem = s2c.aris(rem_groups, set().union(*rem_groups) if rem_groups else set(), pres, leaf_of)[0]
        for n in own[i]:
            if n not in leaves or len(leaves[n]) < 2:
                continue
            seen_k[n] += 1
            k = seen_k[n]
            if k in KS:
                lg = [g for g in groups if g & leaves[n]]
                per_leaf_k[n][k] = {"wrong_standing": len(wrong_groups), "leaf_in_wrong": any(g in wrong_groups for g in lg),
                                    "ari_v2": a_v2, "ari_r1": a_r1, "ari_rem": a_rem, "size": len(leaves[n])}
        # item 5: events on an upper link (plan window on a hop holding >= 2 leaves covers t0)
        t0 = events[i][0]
        ups = {h for s_, e_, h in W if h in upper and s_ <= t0 <= e_ + 0.5}
        if ups:
            cut_leaf = False
            for ev, kind, side, _n, _k, extra in Rd.cutlog[cut_before:]:
                other = (extra or {}).get("o") if kind == "hard" else (extra or {}).get("rest")
                if other is None:
                    continue
                for m in leaves.values():
                    if (side & m) and (set(other) & m):
                        cut_leaf = True
            up_events.append({"root": any(len(hc[h]) == max(len(v) for v in hc.values()) for h in ups), "cut_leaf": cut_leaf,
                              "n_leaves_below": max(sum(1 for m in leaves.values() if m and m <= hc[h]) for h in ups)})
        cut_before = len(Rd.cutlog)
        # late alarms: a member judged unmarked in an own event of its leaf and marked in the next event within 1.5 s
        if i + 1 < len(marks) and events[i + 1][0] - events[i][1] <= 1.5:
            nxt = marks[i + 1][0]
            for n in own[i]:
                for c in leaves.get(n, ()):
                    if c in outs and c in nxt:
                        late[n] += 1
    # item 3 features per leaf
    own_counts = Counter(n for o in own for n in o)
    co = defaultdict(Counter)
    for o in own:
        for n in o:
            for m in o:
                if m != n:
                    co[n][m] += 1
    feats = {}
    for n, m in leaves.items():
        if len(m) < 2:
            continue
        k = own_counts[n]
        feats[n] = {"size": len(m), "own_events": k, "never_alarm": sorted(c for c in m if marked_ever[c] == 0),
                    "late": late[n], "together_max": (max(co[n].values()) / k) if k and co[n] else 0.0,
                    "together_with": co[n].most_common(1)[0][0] if co[n] else None}
    return {"set": sset, "run": run, "depth": depth, "made": made, "withdrawn": withdrawn, "per_leaf_k": per_leaf_k,
            "up_events": up_events, "feats": feats}


def w(fn):
    def g(it):
        try:
            return fn(it)
        except Exception as ex:  # noqa: BLE001
            import traceback
            return {"run": it[2], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}
    return g


def _eps(it):
    return w(eps_rows)(it)


def _rep(it):
    return w(replay)(it)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    its = items()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i[2] in keep]
    with Pool(jobs, maxtasksperchild=10) as p:
        E = p.map(_eps, its)
        Rp = p.map(_rep, its)
    out = {"counts": {i[2]: i[5] for i in its}, "eps": E, "replay": Rp}
    (SCR / ("rgrp-test.json" if "--only" in a else "rgrp-out.json")).write_text(
        json.dumps(out, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)))
    print(len(its), "runs;", sum("error" in x for x in E), "eps errors;", sum("error" in x for x in Rp), "replay errors",
          [x.get("tb") for x in E + Rp if "error" in x][:1])
