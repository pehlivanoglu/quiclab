#!/usr/bin/env python3
"""C11 Part 1 (user note 2026-11-27): the emulation runs the scope rule left out as "always congested together"
(reports/scope-2026-11-20/runs.jsonl, status "together"), read with detector v3 and the frozen grouping v2.
Re-reading of existing runs only; run folders read only (checked before / after).

    c11.py list                  -> C11/runs.json (every excluded run, where it is stored, what scored it so far)
    c11.py build [--jobs N]      -> C11/build-rows.jsonl (v3 event lists: C/cbuild = corr.emu_build, pickles in the
                                    scratchpad corr-v3-cache)
    c11.py extra [--jobs N]      -> C11/stepb-extra.jsonl, C11/v3-extra.jsonl (truth rows and v3 spans for the runs
                                    that B4 / B did not cover; B4's and B's workers unchanged, on copies outside quiclab)
    c11.py read [--jobs N]       -> C11/rows.jsonl (C10's read + the 'together' measures + the second truth)
    c11.py report                -> ../C11-together-flowbot.md, C11/*.csv

Second truth (labelled "merged-leaf truth"): leaves whose planned congestion always comes together (C10 Part 5.2
rule: every window on an egress of one leaf's path overlaps a window on the other's, both ways, +-0.5 s) are joined
into one true group (connected components of such pairs); every other leaf stays as it is. Own events of a joined
group = events that are own events of any of its leaves.
"""
from __future__ import annotations

import glob
import json
import os
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
ROOT = REP.parent
sys.path[:0] = [str(HERE), str(P1), str(P1 / "C10"), str(P1 / "C7"), str(P1 / "C8"), str(P1 / "C"), str(P1 / "B"),
                str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"), str(ROOT / "scripts"), str(REP)]

SCOPE = REP / "scope-2026-11-20" / "runs.jsonl"
SET = "scope-excluded: always congested together"
CAMP = {"K3": "v4-K3", "K2": "v4-K2", "rerun": "v4-rerun"}


def runs():
    """every 'together' run: name (unique), folder, campaign, block, cell, aqm, valset; quiclab first, then external."""
    out = []
    for r in map(json.loads, SCOPE.read_text().splitlines()):
        if r["status"] != "together":
            continue
        path = None
        for root in (ROOT, Path("/mnt/sbddisk/quiclab")):
            hit = sorted(glob.glob(str(root / ".runs" / f"*_{CAMP[r['campaign']]}" / r["run"])))
            if hit:
                path = hit[0]
                break
        plan = json.loads((Path(path) / "v3-plan.json").read_text()) if path else {}
        out.append({"run": r["run"], "name": r["run"], "campaign": r["campaign"], "block": r["block"], "cell": r["cell"],
                    "valset": r["valset"], "aqm": plan.get("aqm"), "path": path, "n_leaves": r["n_leaves"],
                    "n_episodes": r["n_episodes"], "stored": "quiclab" if path and not path.startswith("/mnt/") else "external" if path else None})
    names = [x["run"] for x in out]
    for x in out:      # the one name that exists twice (K3 original, replaced by the re-run): the K3 copy gets a suffix
        if names.count(x["run"]) > 1 and x["campaign"] != "rerun":
            x["name"] = x["run"] + "@K3"
    return out


def scored_before(rs):
    """which earlier files hold each run (detector or grouping), by run name (M: grep of the files listed)"""
    srcs = {"detector v3 spans (B/rows.jsonl)": P1 / "B" / "rows.jsonl",
            "frozen detector + step-B truth (B4/rows.jsonl, 2026-11-26)": REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl",
            "frozen grouping NPR, A.4 valset (npr-2026-11-17/a4/valset)": REP / "npr-2026-11-17" / "a4" / "valset" / "rows.jsonl",
            "frozen grouping FlowBot measure (npr a4-diag/fb)": REP / "npr-2026-11-17" / "a4-diag" / "fb" / "rows.jsonl",
            "scope factor episodes (scope-2026-11-20)": REP / "scope-2026-11-20" / "factor-episodes.jsonl"}
    have = {}
    for lab, f in srcs.items():
        txt = f.read_text() if f.exists() else ""
        have[lab] = {x["run"] for x in rs if f'"{x["run"]}"' in txt}
    for x in rs:
        x["scored_before"] = [lab for lab, s in have.items() if x["run"] in s]
    return rs


# ------------------------------------------------------------------------------ build / extra
def _build(x):
    import cbuild
    return cbuild._one((x["path"], SET, x["name"]))


def _extra(x):
    """truth row (B4 worker: step-B rows on a copy) and v3 spans (B worker) for one run"""
    sys.path.insert(0, str(REP / "paper-v1-2026-11-26" / "B4"))
    import b4
    import bpass
    t = b4.worker({"path": x["path"], "run": x["run"], "family": "C11 together"})
    gtl = {s: f["gtl"] for s, f in t.get("flows", {}).items()} if "error" not in t else {}
    v = bpass.worker((Path(x["path"]), gtl, {"v3-x1": ("v3", 1.0)}, False))
    return t, v


# ------------------------------------------------------------------------------ read
def merged_truth(leaves, together):
    par = {n: n for n in leaves}

    def f(a):
        while par[a] != a:
            a = par[a]
        return a
    for a, b, *_ in together:
        par[f(a)] = f(b)
    comp = {}
    for n in leaves:
        comp.setdefault(f(n), []).append(n)
    return {"+".join(sorted(v)): set().union(*[leaves[n] for n in v]) for v in comp.values()}, \
        {n: "+".join(sorted(v)) for v in comp.values() for n in v}


def pair_state(groups, A, B):
    """'one' = the placed members of A and B all in one group; 'two' = A's in one group, B's in another, neither group
    holding the other leaf; else 'other' (a leaf itself split, or mixed with a third)."""
    gof = {c: i for i, g in enumerate(groups) for c in g}
    ga, gb = {gof[c] for c in A if c in gof}, {gof[c] for c in B if c in gof}
    if not ga or not gb:
        return None
    if ga == gb and len(ga) == 1:
        return "one"
    if len(ga) == 1 and len(gb) == 1 and not ga & gb:
        return "two"
    return "other"


def use_labels():
    """the C11 baseline labels (b2labels.py) next to B2's label files, in this process only"""
    import c7          # puts B2's folder on sys.path
    import b2
    f = HERE / "b2-labels.jsonl"
    if f.exists() and f not in b2.LABELS:
        b2.LABELS = list(b2.LABELS) + [f]
        c7._LAB = None


def base_second(run, clients, ML, events, seq):
    """baselines scored against the merged-leaf truth: c7.baselines' reading rule (latest ended window at each event
    close; clients sharing a label with >= 2 clients form a group), Track with the merged leaves"""
    import bisect
    import c7
    import b2
    from gscore import Track
    w = b2.labels().get(b2.bare(run))
    if w is None:
        return None
    cset, out = set(clients), {}
    for meth, _ in c7.METHODS:
        wins = sorted(w[meth], key=lambda z: z[0] + z[1])
        ends = [a + b for a, b, _ in wins]
        tr = Track(clients, ML, len(events))
        groups, placed = [], set()
        for i, (t0, close, _n) in enumerate(events):
            j = bisect.bisect_right(ends, close + 1e-9) - 1
            groups, placed = [], set()
            if j >= 0:
                by = {}
                for c, lab in wins[j][2]:
                    if c in cset:
                        by.setdefault(lab, set()).add(c)
                groups = [g for g in by.values() if len(g) >= 2]
                placed = set().union(*groups) if groups else set()
            tr.update(i, groups, placed, seq[i], 0.0)
        out[meth] = {"ownsnap": tr.result()["ownsnap"], "frag": c7.frag_cols(groups, placed, clients, ML)}
    return out


def _read(x):
    use_labels()
    import c10
    import grouping_v2 as V2
    from gscore import Track
    import c7
    b = json.loads(x["build"])
    item = (SET, "v3", x["name"], b["cache"], x["path"])
    r = c10._read(item)
    d = pickle.loads(Path(b["cache"]).read_bytes())
    clients, leaves, marks, own, events = d["clients"], d["leaves"], d["marks"], d["own"], d["events"]
    tg = r["meta"]["together"]["plan"]
    ML, mof = merged_truth(leaves, tg)
    seq, acc = [], {}
    for i in range(len(marks)):
        for n in {mof[n] for n in own[i] if n in mof}:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    G = V2.GroupingV2(clients)
    tv, tr = Track(clients, ML, len(events)), Track(clients, ML, len(events))
    states = {f"{a}|{b_}": {"v2": [], "R1": []} for a, b_, *_ in tg}
    for i, m in enumerate(marks):
        groups, placed = G.add(*m)
        live = [g for g in G.R.block.values() if g]
        tv.update(i, groups, placed, seq[i], 0.0)
        tr.update(i, live, set(G.R.of), seq[i], 0.0)
        for a, b_, *_ in tg:
            A, B = leaves[a] & placed, leaves[b_] & placed
            s = pair_state([g for g in groups if len(g) >= 2] + [{c} for g in groups if len(g) == 1 for c in g], A, B)
            if s:
                states[f"{a}|{b_}"]["v2"].append(s)
            s = pair_state(live, leaves[a] & set(G.R.of), leaves[b_] & set(G.R.of))
            if s:
                states[f"{a}|{b_}"]["R1"].append(s)
    final_v2, final_r1 = groups, live
    r["second_truth"] = {"leaves": {k: sorted(v) for k, v in ML.items()},
                         "v2": {"ownsnap": tv.result()["ownsnap"], "frag": c7.frag_cols(final_v2, placed, clients, ML)},
                         "R1": {"ownsnap": tr.result()["ownsnap"], "frag": c7.frag_cols(final_r1, set(G.R.of), clients, ML)}}
    r["pair_states"] = states
    r["second_truth"]["baselines"] = base_second(x["name"], clients, ML, events, seq)
    r["info"] = {k: x[k] for k in ("run", "name", "campaign", "block", "cell", "valset", "aqm", "stored")}
    return r


def _read_w(x):
    try:
        return _read(x)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": x["name"], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def pool(fn, its, jobs, out, key):
    with Pool(jobs, maxtasksperchild=2) as p, out.open("w") as fh:
        for k, res in enumerate(p.imap_unordered(fn, its), 1):
            for y in (res if isinstance(res, (list, tuple)) else [res]):
                fh.write(json.dumps(y, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            print(f"  {k}/{len(its)} {key(res)}", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "list":
        rs = scored_before(runs())
        (HERE / "runs.json").write_text(json.dumps(rs, indent=1))
        print(len(rs), "runs")
    elif a[0] == "build":
        rs = json.loads((HERE / "runs.json").read_text())
        pool(_build, rs, jobs, HERE / "build-rows.jsonl", lambda res: f"{res[0]['run']} {res[0].get('error', '')}")
    elif a[0] == "extra":
        rs = [x for x in json.loads((HERE / "runs.json").read_text())
              if not any(s.startswith("frozen detector + step-B") for s in x["scored_before"])]
        out_t, out_v = (HERE / "stepb-extra.jsonl").open("w"), (HERE / "v3-extra.jsonl").open("w")
        with Pool(min(jobs, len(rs)) or 1, maxtasksperchild=1) as p:
            for t, v in p.imap_unordered(_extra, rs):
                out_t.write(json.dumps(t, default=float) + "\n")
                out_v.write(json.dumps(v, default=float) + "\n")
                out_t.flush()
                out_v.flush()
                print("  extra", t.get("run"), t.get("error", ""), v.get("error", ""), flush=True)
    elif a[0] == "read":
        rs = {x["name"]: x for x in json.loads((HERE / "runs.json").read_text())}
        its = []
        for ln in (HERE / "build-rows.jsonl").read_text().splitlines():
            b = json.loads(ln)
            if "error" in b or b.get("cfg") != "a":
                continue
            its.append({**rs[b["run"]], "build": ln})
        pool(_read_w, its, jobs, HERE / "rows.jsonl", lambda res: f"{res['run']} {res.get('error', '')}")
    elif a[0] == "report":
        import c11report
        c11report.main()
