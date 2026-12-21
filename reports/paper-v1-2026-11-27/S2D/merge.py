#!/usr/bin/env python3
"""S2-D Task 3: what the merge layer's time per event grows with. Read only.

The frozen grouping v2 (grouping_v2.GroupingV2.add, unchanged) is replayed on every S2-B event list (emulation at n = 6,
simulation frozen-detector lists), with timers around c7.Merge.update and c7.Merge.scores and, per event: live reader
blocks, marked blocks, non-zero block pairs (self.nz: pairs ever marked together; scores() computes the Clopper-Pearson
bound LB twice per such pair, c7.py:155-164).

    merge.py [--jobs N]  -> scratchpad s2d/merge-rows.jsonl ; merge.py report -> S2D/merge.md, S2D/merge-runs.csv
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1)]
import s2b  # noqa: E402
import c7  # noqa: E402
import grouping_v2 as V2  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2d")
REC = []
_u, _s = c7.Merge.update, c7.Merge.scores


def upd(self, R, inside, outside):
    t = time.perf_counter()
    m = _u(self, R, inside, outside)
    REC.append({"upd": time.perf_counter() - t, "marked_blocks": len(m), "live": sum(1 for g in R.block.values() if g)})
    return m


def sco(self, R):
    t = time.perf_counter()
    o = _s(self, R)
    REC[-1].update({"sco": time.perf_counter() - t, "nz": len(self.nz), "scored": len(o)})
    return o


c7.Merge.update, c7.Merge.scores = upd, sco


def one(it):
    kind, (sset, det, run, cache, path) = it
    d = pickle.loads(Path(cache).read_bytes())
    REC.clear()
    g = V2.GroupingV2(d["clients"])
    t0 = time.perf_counter()
    for ins, outs, na in d["marks"]:
        g.add(set(ins), set(outs), set(na))
    wall = time.perf_counter() - t0
    ev = REC[:]
    ms = lambda k: [1000 * e[k] for e in ev if k in e]  # noqa: E731
    return {"kind": kind, "set": sset, "run": run, "clients": len(d["clients"]), "leaves": len(d["leaves"]),
            "events": len(ev), "wall_ms": 1000 * wall, "upd_ms": float(np.mean(ms("upd"))), "sco_ms": float(np.mean(ms("sco"))),
            "nz_mean": float(np.mean([e["nz"] for e in ev])), "nz_end": ev[-1]["nz"] if ev else 0,
            "scored_mean": float(np.mean([e["scored"] for e in ev])), "live_mean": float(np.mean([e["live"] for e in ev])),
            "marked_blocks_mean": float(np.mean([e["marked_blocks"] for e in ev])),
            "marked_clients_mean": float(np.mean([len(m[0]) for m in d["marks"]])),
            "per_event": [[round(1000 * (e["upd"] + e["sco"]), 4), e["nz"], e["scored"], e["live"], e["marked_blocks"]] for e in ev]}


def one_w(it):
    try:
        return one(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it[1][2], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def report():
    rows = [json.loads(x) for x in (SCR / "merge-rows.jsonl").read_text().splitlines() if x.strip()]
    rows = [r for r in rows if "error" not in r]
    keys = ["set", "run", "clients", "leaves", "events", "live_mean", "marked_blocks_mean", "marked_clients_mean", "nz_mean",
            "nz_end", "scored_mean", "upd_ms", "sco_ms"]
    with open(HERE / "merge-runs.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(keys)
        for r in rows:
            w.writerow([r[k] for k in keys])

    def grp(r):
        if r["kind"] == "emu":
            return "emulation (8-20 clients)"
        return {"simulation, 100 clients": "simulation 100", "simulation, 300 clients": "simulation 300 (dense)"}.get(
            r["set"], "simulation C5 (1000)" if "C5" in r["set"] else "simulation 1000 (B6 + uneven)")
    L = ["| set | runs | clients | true leaves | events | live blocks | marked blocks / event | non-zero block pairs (mean / end) | "
         "pairs scored / event | update ms | scores ms | merge ms per event | ms per scored pair (us) |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    by = {}
    for r in rows:
        by.setdefault(grp(r), []).append(r)
    med = lambda v, k: float(np.median([x[k] for x in v]))  # noqa: E731
    for g, v in by.items():
        L.append(f"| {g}{' (few runs)' if len(v) < 3 else ''} | {len(v)} | {med(v, 'clients'):.0f} | {med(v, 'leaves'):.0f} | "
                 f"{med(v, 'events'):.0f} | {med(v, 'live_mean'):.1f} | {med(v, 'marked_blocks_mean'):.1f} | "
                 f"{med(v, 'nz_mean'):.0f} / {med(v, 'nz_end'):.0f} | {med(v, 'scored_mean'):.0f} | {med(v, 'upd_ms'):.3f} | "
                 f"{med(v, 'sco_ms'):.3f} | {med(v, 'upd_ms') + med(v, 'sco_ms'):.3f} | "
                 f"{1000 * np.median([x['sco_ms'] / x['scored_mean'] for x in v if x['scored_mean']]):.1f} |")
    L += ["", "Merge ms per event against the number of true leaves (median over runs per leaf count):", "",
          "| true leaves | runs | sets | merge ms per event | non-zero pairs (mean) | live blocks |", "|---|---|---|---|---|---|"]
    lv = {}
    for r in rows:
        lv.setdefault(r["leaves"], []).append(r)
    for n in sorted(lv):
        v = lv[n]
        L.append(f"| {n} | {len(v)} | {', '.join(sorted({grp(x) for x in v}))} | {np.median([x['upd_ms'] + x['sco_ms'] for x in v]):.3f} | "
                 f"{med(v, 'nz_mean'):.0f} | {med(v, 'live_mean'):.1f} |")
    # fits over all events of all runs
    pe = np.array([e for r in rows for e in r["per_event"]], dtype=float)
    ok = (pe[:, 0] > 0) & (pe[:, 2] > 0)
    A = np.vstack([np.ones(ok.sum()), pe[ok, 2]]).T
    coef, *_ = np.linalg.lstsq(A, pe[ok, 0], rcond=None)
    pred = A @ coef
    r2 = 1 - ((pe[ok, 0] - pred) ** 2).sum() / ((pe[ok, 0] - pe[ok, 0].mean()) ** 2).sum()
    lr = np.vstack([np.log(np.maximum(1, pe[ok, 3])), np.ones(ok.sum())]).T
    cl, *_ = np.linalg.lstsq(lr, np.log(pe[ok, 0]), rcond=None)
    L += ["", f"Per-event fit over {ok.sum()} events of {len(rows)} runs: merge ms = {coef[0]:.4f} + {1000 * coef[1]:.2f} us x "
          f"(pairs scored in the event), R^2 = {r2:.3f}. Log-log slope of merge ms against live blocks: {cl[0]:.2f}."]
    (HERE / "merge.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    SCR.mkdir(parents=True, exist_ok=True)
    if a and a[0] == "report":
        report()
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = s2b.items()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i[1][2] in keep]
    with Pool(jobs, maxtasksperchild=10) as p, (SCR / ("merge-test.jsonl" if "--only" in a else "merge-rows.jsonl")).open("w") as fh:
        for k, r in enumerate(p.imap_unordered(one_w, its), 1):
            fh.write(json.dumps(r) + "\n")
            if "error" in r:
                print(r["run"], r["error"], flush=True)
    print("done", len(its))
