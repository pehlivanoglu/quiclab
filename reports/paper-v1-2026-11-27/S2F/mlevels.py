#!/usr/bin/env python3
"""Merge-level sensitivity at n = 6 (question 4e): frozen grouping v2 (reader R1, merge variant 'a', score 'jac',
rem_merge) on the 184 emulation grouping runs' n = 6 event lists with own events by the plan rule, merge level 0.3, 0.4,
0.5 (frozen), 0.6, 0.7. Reading only (the S2-B path, c7._read; the S2-C ARI hook).

    mlevels.py [--jobs N]   -> S2F/mlevels.md + printed table
"""
import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C")]
import s2b  # noqa: E402
import s2c  # noqa: E402,F401  (ARI hook)
import s2breport as R  # noqa: E402
import s2creport as C  # noqa: E402

LEVELS = (0.3, 0.4, 0.5, 0.6, 0.7)
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2f/mlv")


def one(item):
    import c7
    import grouping_v2 as V2
    import readers as RD
    import t1b_q5 as Q5
    sset, det, run, cache, path = item
    d, own = Q5.plan_own(item)
    d2 = dict(d)
    d2["own"] = own
    p = SCR / f"{run}.pkl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pickle.dumps(d2))
    try:
        r = c7._read((sset, det, run, str(p), path), with_base=False,
                     readers=[("R1", lambda cl, ev: RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE))],
                     mconf={"R1": [(V2.VAR, V2.SCORE, lv) for lv in LEVELS]}, rem=True, rem_merge=True)
    finally:
        p.unlink(missing_ok=True)
    meth = {str(lv): {k: r["merge"][f"R1|{V2.VAR}|{V2.SCORE}|{lv}"][k] for k in ("ownsnap", "frag", "wrong_end")} for lv in LEVELS}
    return {"set": sset, "run": run, "events": len(d["events"]), "leaves": {n: len(m) for n, m in d["leaves"].items()}, "methods": meth}


def main():
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = [it for k, it in s2b.items() if k == "emu" and it[0] in ("emulation", "emulation, held-out")]
    with Pool(jobs, maxtasksperchild=10) as pl:
        rows = pl.map(one, its)
    L = [f"Runs {len(rows)} (emulation pooled 184), n = 6 event closes, own events by the plan rule, reader R1, merge variant a, "
         "score Jaccard lower bound, rem_merge. Frozen level 0.5.", "",
         "| merge level | end F1 | ARI (a) | exact / true leaves | split leaves | mixed groups | clients outside (share) | wrong merges at the end |",
         "|---|---|---|---|---|---|---|---|"]
    for lv in LEVELS:
        x = R.metrics(rows, str(lv))
        ar = C.ari_of(rows, str(lv))
        L.append(f"| {lv}{' (frozen)' if lv == 0.5 else ''} | {x['F1']:.3f} | {ar['a']:.3f} | {x['exact']} / {x['leaves']} | {x['split']} | "
                 f"{x['mixed']} | {x['outside']} ({x['outside'] / max(1, x['clients']):.3f}) | {x['wrong_end']} |")
    (HERE / "mlevels.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
