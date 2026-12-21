#!/usr/bin/env python3
"""C8 (user note 2026-11-27): do overlapping congestion events explain the simulation results?

    c8.py read [--jobs N] [--only run,run]   -> C8/rows.jsonl
    c8.py report                             -> ../C8-overlap.md, C8/*.csv

Re-reading of existing event lists only. Sets: simulation 100 / 300 / 1,000 clients (events from the FROZEN detector) and
emulation held-out 107 (events from detector v3) as the reference; reader R1 (v1, tolerance 0.05, 95 %).

Truth of 'a link is congested' (two sources, side by side):
  plan  - the planned stimulus windows (emulation v3-stimuli.csv, simulation grouping/windows.json), link = the window's hop;
  GT1   - standing-queue episodes (truth/gt1.csv) on hops of the plan's egress list (missing for the 300-client runs).
A link is congested inside an event when one of its windows / episodes overlaps [t0 - tol, close + tol], tol = 0 / 0.5 s.
Links are nested when one's client set contains the other's; 'different subtrees' = two congested links neither of which
contains the other. Clean event (C8 item 3) = >= 1 congested link and all congested links nested (one link plus links
above it), by the plan with tol 0.5 s (main) and by GT1 with tol 0.5 s (side). Clean events are selected WITH the ground
truth: a diagnosis, not a method.
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
C7D = HERE.parent / "C7"
CDIR = HERE.parent / "C"
REP = HERE.parents[1]
sys.path[:0] = [str(C7D), str(CDIR), str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"),
                str(REP.parent / "scripts"), str(REP)]
import c7  # noqa: E402

OUT = HERE / "rows.jsonl"
TOLS = (0.0, 0.5)
MASKS = ("plan", "gt1")


def items():
    return [i for i in c7.items() if i[0].startswith("simulation") or i[0] == "emulation, held-out"]


def windows(path, egress):
    """plan windows [(start, end, hop)] and GT1 episodes {hop: [(start, end, q_max_ms, drops)]}"""
    from runpath import resolve
    import sim_groups as SG
    rd = resolve(path)
    hops = {e["hop"] for e in egress}
    if (rd / "v3-stimuli.csv").exists():
        W = [(float(x["start"]), float(x["end"]), x["hop"]) for x in csv.DictReader(open(rd / "v3-stimuli.csv"))]
    else:
        W = [(float(x["start"]), float(x["end"]), x["hop"]) for x in json.loads(SG.read_text(rd / "grouping" / "windows.json"))]
    W = [w for w in W if w[2] in hops]
    G = {}
    g1 = rd / "truth" / "gt1.csv"
    if g1.exists():
        for r in csv.DictReader(open(g1)):
            if r["hop"] in hops:
                G.setdefault(r["hop"], []).append((float(r["start_s"]), float(r["end_s"]), float(r["q_max_ms"]), int(float(r["drops"]))))
    return W, G


def nested(a, b, cl):
    return cl[a] <= cl[b] or cl[b] <= cl[a]


def _read(item):
    import cread
    sset, det, run, cache, path = item
    d = pickle.loads(Path(cache).read_bytes())
    clients, leaves, marks, own, events = d["clients"], d["leaves"], d["marks"], d["own"], d["events"]
    dur, _rates, hops, _G, egress = cread.run_meta(path)
    W, G = windows(path, egress)
    cl = {e["hop"]: frozenset(e["clients"]) for e in egress}
    leaf_hop = {}
    for n, m in leaves.items():
        cand = [h for h, c in cl.items() if m <= c]
        if cand:
            leaf_hop[n] = min(cand, key=lambda h: len(cl[h]))
    ev = []
    for i, (t0, close, k) in enumerate(events):
        row = {"t0": t0, "close": close, "n": k}
        for tol in TOLS:
            lp = sorted({h for s, e, h in W if s - tol <= close and t0 <= e + tol})
            lg = sorted({h for h, eps in G.items() for s, e, *_ in eps if s - tol <= close and t0 <= e + tol}) if G else None
            row[f"plan{tol}"] = lp
            row[f"gt1{tol}"] = lg
        ev.append(row)

    def clean(ls):
        return bool(ls) and all(nested(a, b, cl) for i, a in enumerate(ls) for b in ls[i + 1:])
    mask = {"plan": [clean(e["plan0.5"]) for e in ev], "gt1": [clean(e["gt10.5"]) for e in ev] if G else None}
    # onset gaps between consecutive true episodes on different links
    gaps = {}
    for src, starts in (("plan", sorted((s, h) for s, e, h in W)),
                        ("gt1", sorted((s, h) for h, eps in G.items() for s, *_ in eps) if G else [])):
        gaps[src] = [b[0] - a[0] for a, b in zip(starts, starts[1:]) if a[1] != b[1]]
    # whole-leaf-alarm events and the leaf hop's queue in each event (for item 5)
    def q_at(h, t0, close, tol=0.5):
        eps = [x for x in G.get(h, []) if x[0] - tol <= close and t0 <= x[1] + tol]
        return (max(x[2] for x in eps), sum(x[3] for x in eps)) if eps else (0.0, 0)
    whole = []
    for i, (ins, outs, na) in enumerate(marks):
        for n, m in leaves.items():
            j = m & (ins | outs)
            if len(j) >= 2 and j <= ins:
                h = leaf_hop.get(n)
                whole.append({"ev": i, "leaf": n, "q": q_at(h, *events[i][:2]) if G and h else None,
                              "links_plan": len(ev[i]["plan0.5"]), "links_gt1": len(ev[i]["gt10.5"]) if G else None})
    res = {"set": sset, "detector": det, "run": run, "clients": len(clients), "events": len(events), "duration_s": dur,
           "leaves": {n: len(m) for n, m in leaves.items()}, "own_events": {n: sum(1 for o in own if n in o) for n in leaves},
           "has_gt1": bool(G), "ev": ev, "gaps": gaps, "egress": egress, "leaf_members": {n: sorted(m) for n, m in leaves.items()},
           "whole": whole, "nested_hops": {h: [g for g in cl if g != h and cl[h] < cl[g]] for h in cl}, "out": {}}
    # re-reads: all events, plan-clean, GT1-clean (R1 only)
    for key, mk in (("all", None), ("plan", mask["plan"]), ("gt1", mask["gt1"])):
        if key != "all" and mk is None:
            continue
        r = c7._read(item, mask=mk, modes=(("R1", "v1"),), with_base=False)
        x = r["readers"]["R1"]
        o = {"ownsnap": x["ownsnap"], "frag": x["frag"], "c6": x["c6"], "c6tol": x["c6tol"],
             "merge": {k: v for k, v in r["merge"].items() if "|a|" in k and "counters" not in k},
             "clean_events": sum(mk) if mk else len(events)}
        if key == "all":
            # item 5: splits whose leaf mates missed
            cases = []
            marked_at = {}
            for i, (ins, _o, _na) in enumerate(marks):
                for c in ins:
                    marked_at.setdefault(c, []).append(i)
            for sp in x["splits"]:
                for g in sp["gt"]:
                    if not g["class"].startswith("mates missed"):
                        continue
                    i = sp["ev"]
                    n = g["leaf"]
                    a_, b_ = sp["sides"][n]
                    mates = set(b_) if g["client"] in a_ else set(a_)
                    ins, outs, na = marks[i]
                    t0, close, _k = events[i]
                    late = {}
                    for m in mates:
                        nx = [j for j in marked_at.get(m, []) if j > i]
                        late[m] = events[nx[0]][0] - close if nx else None
                    h = leaf_hop.get(n)
                    cases.append({"ev": i, "leaf": n, "client": g["client"], "kind": sp["kind"], "mates": len(mates),
                                  "mates_late_s": [late[m] for m in sorted(mates)],
                                  "leaf_na": len(leaves[n] & na), "leaf_size": len(leaves[n]),
                                  "q": q_at(h, t0, close) if G and h else None,
                                  "links_plan": len(ev[i]["plan0.5"]), "links_gt1": len(ev[i]["gt10.5"]) if G else None,
                                  "subtrees_plan": not clean(ev[i]["plan0.5"]) and len(ev[i]["plan0.5"]) >= 2})
            o["mates_missed"] = cases
        res["out"][key] = o
    return res


def read_w(item):
    try:
        return _read(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"set": item[0], "run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "read":
        its = items()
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
        import c8report
        c8report.main()
