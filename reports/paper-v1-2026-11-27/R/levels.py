#!/usr/bin/env python3
"""Grouping against the level of the detector (task 2026-11-30, item 7). The 184 emulation grouping runs, event lists
rebuilt at alarm level n (code G = 12 n) by the same chain as the n = 6 lists (C/cbuild via S2B/s2b.build_one, i.e.
D4/d4build.py with shadow_v3.episodes(g_ref = G)); rows by S2B/s2b.one with the S2C ARI hook (S2C_END=1). Nothing
frozen changes: only the level the frozen detector is read at. n = 6 is read from the existing rows.

    levels.py build N [--jobs J] [--only run,run]   -> ROOT/levels/build-nN.jsonl, cache-nN/
    levels.py rows N [--jobs J]                     -> ROOT/levels/rows-nN.jsonl
    levels.py report                                -> R/levels.md, R/levels.csv (way A, last own event, ours)
"""
import csv
import json
import os
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2F"), str(P1 / "C")]
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = ROOT / "levels"
LEVELS = (3, 4, 5, 6, 7, 8, 10, 12)
LVL = None


def patch():
    import shadow_v2_frozen as fz
    import shadow_v3 as V
    import corr as X
    if getattr(fz, "_lv_patched", None) == LVL:
        return X
    G = 12.0 * LVL

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        return V.episodes(run, g_ref=G)
    fz.episodes = episodes
    fz._v3_patched = True          # cbuild.patch() leaves it alone
    fz._lv_patched = LVL
    X.CACHE = OUT / f"cache-n{LVL}"
    X.VARS = ("a",)
    return X


def init(n):
    global LVL
    LVL = n
    patch()


def build_one(item):
    import cbuild
    res = cbuild._one(item)
    for x in res:
        x["level"] = f"n{LVL}"
    return res


def items184():
    import s2f
    return s2f.items()                     # (path, set, run): the 184 runs of lists 77 and 107


def pool_write(fn, its, jobs, out, init_args=None):
    with Pool(jobs, initializer=init if init_args else None, initargs=init_args or (), maxtasksperchild=4) as p, \
            out.open("w") as fh:
        for k, res in enumerate(p.imap_unordered(fn, its), 1):
            for x in (res if isinstance(res, list) else [res]):
                fh.write(json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if k % 25 == 0:
                print(f"  {k}/{len(its)}", flush=True)


def report():
    import cfg as CF
    import byk
    rows = {6: byk.load(ROOT / "s2c" / "rows-emu-end.jsonl")[0]}
    for n in LEVELS:
        f = OUT / f"rows-n{n}.jsonl"
        if n != 6 and f.exists():
            rows[n] = byk.load(f)[0]
    L = ["Ours (grouping v2), way A (configurations: repetitions' leaves pooled), each leaf's last own event; mean / median / "
         "p10 / p90 over configurations. Events per run: median over runs.", "",
         "| level n (G = 12 n) | runs | configurations | events per run (median) | F1 | ARI a | exact share |",
         "|---|---|---|---|---|---|---|"]
    out = []
    for n in sorted(rows):
        rs = rows[n]
        by = {}
        for r in rs:
            by.setdefault(CF.cfg_of(r["run"]), []).append(r)
        A = [CF.measure([e for r in v for e in CF.entries(r, "v2", None)]) for v in by.values()]
        A = [a for a in A if a]
        s = {m: CF.summ(a[m] for a in A) for m in ("F1", "ARI", "exact")}
        ev = float(np.median([r["events"] for r in rs]))
        L.append(f"| {n} | {len(rs)} | {len(A)} | {ev:.0f} | {CF.fs(s['F1'])} | {CF.fs(s['ARI'])} | {CF.fs(s['exact'])} |")
        out.append([n, len(rs), len(A), ev] + [round(s[m][k], 4) for m in ("F1", "ARI", "exact") for k in ("mean", "median", "p10", "p90")])
    with open(HERE / "levels.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["n", "runs", "configurations", "events_per_run_median"] +
                   [f"{m}_{k}" for m in ("F1", "ARI", "exact") for k in ("mean", "median", "p10", "p90")])
        w.writerows(out)
    (HERE / "levels.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    OUT.mkdir(parents=True, exist_ok=True)
    if a[0] == "build":
        n = int(a[1])
        its = items184()
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i[2] in keep]
        (OUT / f"cache-n{n}").mkdir(exist_ok=True)
        print(f"level n = {n}: {len(its)} runs", flush=True)
        pool_write(build_one, its, jobs, OUT / (f"build-n{n}-test.jsonl" if "--only" in a else f"build-n{n}.jsonl"), (n,))
    elif a[0] == "rows":
        os.environ["S2C_END"] = "1"
        import s2c  # noqa: F401  (ARI hook)
        import s2b
        n = int(a[1])
        paths = s2b.emu_paths()
        its = []
        for x in open(OUT / f"build-n{n}.jsonl"):
            m = json.loads(x)
            if "error" not in m and m.get("cfg") == "a":
                its.append(("emu", (m["set"], f"v3 n{n}", m["run"], m["cache"], paths[m["run"]][0])))
        print(f"level n = {n}: {len(its)} event lists", flush=True)
        pool_write(s2b.one_w, its, jobs, OUT / f"rows-n{n}.jsonl")
    elif a[0] == "report":
        report()
