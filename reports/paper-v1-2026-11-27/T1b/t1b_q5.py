#!/usr/bin/env python3
"""T1b question 5: grouping v2 on the emulation grouping runs with the event truth from GT1 (as today) and from the
plan rule of the simulation (a plan window of the leaf's own egress with start <= t0 <= end + 0.5 s). Read only.

    t1b_q5.py [--jobs N] [--only a,b]   -> scratchpad/t1b/q5-rows.jsonl, then t1b_q5.py report -> T1b/q5-*.csv, q5.md

Only the 'own' field of the event-list cache changes (corr.py:137 GT1 hot list against corr.py:206's rule applied to
the emulation plan windows, c8.windows); clients, leaves, marks and events are the cached ones, the reader and the
merge layer are grouping v2 (c7._read with R1 and the frozen setting, rem / rem_merge as c10.py). The GT1 arm is
rerun the same way and checked against C10/rows.jsonl.
Reach (FLAG, defined here): per true leaf (>= 2 clients), the smallest own-event count k from which the leaf is an
exact group at every later own event (ownsnap), and the run's event index of that own event; 'never' otherwise.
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
REP = HERE.parents[1]
sys.path[:0] = [str(P1), str(P1 / "C10"), str(P1 / "C7"), str(P1 / "C8"), str(P1 / "C"), str(REP / "npr-2026-11-17" / "incr" / "nprc"),
                str(REP / "npr-2026-11-17" / "incr"), str(REP.parent / "scripts"), str(REP)]
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/t1b")
OUT = SCR / "q5-rows.jsonl"


def plan_own(item):
    import c8
    import cread
    _s, _d, run, cache, path = item
    d = pickle.loads(Path(cache).read_bytes())
    leaves, events = d["leaves"], d["events"]
    _dur, _r, _h, _G, egress = cread.run_meta(path)
    W, _ = c8.windows(path, egress)
    cl = {e["hop"]: frozenset(e["clients"]) for e in egress}
    leaf_hop = {}
    for n, m in leaves.items():
        cand = [h for h, c in cl.items() if m <= c]
        if cand:
            leaf_hop[n] = min(cand, key=lambda h: len(cl[h]))
    own = [{n for n in leaves if n in leaf_hop and any(h == leaf_hop[n] and s <= t0 <= e + 0.5 for s, e, h in W)}
           for t0, _c, _k in events]
    return d, own


def one(item):
    import c7
    import grouping_v2 as V2
    sset, det, run, cache, path = item
    d, own = plan_own(item)
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    import readers as RD
    out = {"set": sset, "run": run, "events": len(d["events"])}
    diff = Counter()
    for i, (a, b) in enumerate(zip(d["own"], own)):
        diff["same" if a == b else "plan more" if b > a else "GT1 more" if a > b else "different"] += 1
        diff["own GT1"] += len(a)
        diff["own plan"] += len(b)
    out["own_diff"] = dict(diff)
    for arm, o in (("gt1", d["own"]), ("plan", own)):
        d2 = dict(d)
        d2["own"] = o
        p = SCR / "q5cache" / f"{run}-{arm}.pkl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(pickle.dumps(d2))
        r = c7._read((sset, det, run, str(p), path), with_base=False,
                     readers=[("R1", lambda cl, ev: RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE))],
                     mconf={"R1": [(V2.VAR, V2.SCORE, V2.LEVEL)]}, rem=True, rem_merge=True)
        out[arm] = r["merge"][key]
        p.unlink()
    out["leaves"] = {n: len(m) for n, m in d["leaves"].items()}
    return out


def one_w(item):
    try:
        return one(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def items():
    import c7
    return [list(i) for i in c7.items() if i[0] in ("emulation", "emulation, held-out") or i[0].startswith("K6")]


def reach(snap):
    """per leaf: (k, event index) from which the leaf stays exact, or None"""
    out = {}
    for n, ks in snap.items():
        kk = sorted(ks, key=int)
        first = None
        for k in kk:
            if ks[k][0]:
                if first is None:
                    first = k
            else:
                first = None
        out[n] = (int(first), int(ks[first][3]) + 1) if first is not None else None
    return out


def report():
    import c7report as R7
    rows = [json.loads(x) for x in OUT.read_text().splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    c10 = {json.loads(x)["run"]: json.loads(x) for x in (P1 / "C10" / "rows.jsonl").read_text().splitlines() if x.strip()}
    import grouping_v2 as V2
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    chk = Counter()
    for r in rows:
        c = c10.get(r["run"])
        if c:
            chk["same" if c["merge"][key]["scores_end"] == r["gt1"]["scores_end"] and c["merge"][key]["ownsnap"] == r["gt1"]["ownsnap"] else "differs"] += 1
    sets = [("emulation dev 77", lambda r: r["set"] == "emulation"), ("second development set (A.4 held-out 107)", lambda r: r["set"] == "emulation, held-out"),
            ("K6 E2 / E3", lambda r: r["set"].startswith("K6"))]
    L = [f"Rows {len(rows)}, errors {len(bad)}. GT1 arm against C10/rows.jsonl (end scores and own snapshots): {dict(chk)}.", "",
         "| data set | runs | events: own sets equal / plan more / GT1 more / different | own (leaf, event) pairs GT1 / plan | arm | end F1 | mean F1 | exact / true leaves | leaves reaching exact-and-stays | own events to reach p50 / p90 | run events to reach p50 / p90 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    csvrows = []
    for name, pred in sets:
        rs = [r for r in rows if pred(r)]
        if not rs:
            continue
        dsum = Counter()
        for r in rs:
            dsum.update(r["own_diff"])
        for arm in ("gt1", "plan"):
            it = [({"events": r["events"], "leaves": r["leaves"]}, r[arm]) for r in rs]
            e, m = R7.fb_end_mean(it)
            fs = R7.frag_sum([y["frag"] for _, y in it])
            rk = [v for r in rs for n, v in reach(r[arm]["ownsnap"]).items() if r["leaves"].get(n, 0) >= 2]
            got = [v for v in rk if v]
            k = [v[0] for v in got]
            ev = [v[1] for v in got]
            q = lambda v: f"{np.percentile(v, 50):.0f} / {np.percentile(v, 90):.0f}" if v else "-"  # noqa: E731
            L.append(f"| {name} | {len(rs)} | {dsum['same']} / {dsum['plan more']} / {dsum['GT1 more']} / {dsum['different']} | "
                     f"{dsum['own GT1']} / {dsum['own plan']} | {arm} | {e:.3f} | {m:.3f} | {fs['exact']} / {fs['leaves']} | {len(got)} / {len(rk)} | {q(k)} | {q(ev)} |")
            csvrows.append([name, len(rs), arm, e, m, fs["exact"], fs["leaves"], len(got), len(rk),
                            np.percentile(k, 50) if k else None, np.percentile(k, 90) if k else None,
                            np.percentile(ev, 50) if ev else None, np.percentile(ev, 90) if ev else None])
    with open(HERE / "q5-grouping.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "runs", "event truth", "end F1", "mean F1", "exact", "true leaves", "leaves reaching", "leaves",
                    "own events p50", "own events p90", "run events p50", "run events p90"])
        w.writerows(csvrows)
    (HERE / "q5.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "report":
        report()
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i[2] in keep]
    SCR.mkdir(parents=True, exist_ok=True)
    with Pool(jobs, maxtasksperchild=10) as p, OUT.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(one_w, its), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)
