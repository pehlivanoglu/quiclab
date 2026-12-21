#!/usr/bin/env python3
"""S2-F: variant "alarm time". The n = 6 event lists rebuilt with each alarm's own start (t_alarm, 'arr') in place of
its onset; everything else is the frozen chain (C/cbuild -> corr.emu_build -> npr0b._worker, unchanged): the shift by
half the minimum RTT, gap 0.5 s, cap 1.5 s, the rule for a second entry of the same client (form_gapx), the marks,
variant 'a' (duplicate (client, t_onset) records dropped: with t_onset = t_alarm no alarm is a duplicate any more, so
the carried-onset alarms are kept), frozen grouping v2, own events by the plan rule, detector v3 at G = 72.
Read only on run folders (cbuild._one checks the folder state); pickles in the scratchpad.

    s2f.py build [--jobs N] [--only a,b]   -> S2F/build-arr.jsonl, scratchpad s2f/cache-arr/<run>-a.pkl (+ -raw.pkl:
                                              per-event member times) and s2f/spans/<run>.json (real (alarm, end, onset)
                                              triples at G = 72 of every client, for the frozen-side spread)
    s2f.py rows [--jobs N]                  -> scratchpad s2f/rows-arr.jsonl (s2b.one with the S2-C ARI hook)
    s2f.py report                           -> S2F/s2f.md, S2F/s2f.csv
The implementation: shadow_v3.episodes(run, g_ref = 72) is called as in D4/d4build.py and its triples
(t_alarm, t_end, t_onset) are passed on as (t_alarm, t_end, t_alarm).
"""
from __future__ import annotations

import json
import os
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2E"), str(P1 / "C")]
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2f")
G6 = 72.0


def patch():
    import shadow_v2_frozen as fz
    import shadow_v3 as V
    import corr as X
    if getattr(fz, "_s2f", False):
        return X

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        sp = V.episodes(run, g_ref=G6)
        (SCR / "spans").mkdir(parents=True, exist_ok=True)
        (SCR / "spans" / f"{Path(run.path).name}.json").write_text(json.dumps({f: [list(map(float, x)) for x in v] for f, v in sp.items()}))
        return {f: [(a, b, a) for a, b, _o in v] for f, v in sp.items()}
    fz.episodes = episodes
    fz._v3_patched = True          # cbuild.patch() leaves it alone
    fz._s2f = True
    X.CACHE = SCR / "cache-arr"
    X.VARS = ("a",)
    orig_save = X.save

    def save(run, dset, var, clients, leaves, marks, own, raw, members, extra, det="frozen"):
        row = orig_save(run, dset, var, clients, leaves, marks, own, raw, members, extra, det)
        (X.CACHE / f"{run}-{var}-raw.pkl").write_bytes(pickle.dumps([(e["t0"], e["close"], e["m"]) for e in raw]))
        return row
    X.save = save
    return X


def build_one(item):
    patch()
    import cbuild
    res = cbuild._one(item)
    for x in res:
        x["level"] = "n6-alarm"
    return res


def items():
    import s2b
    rem = s2b.removed()
    paths = s2b.emu_paths()
    out = []
    for x in open(P1 / "D4" / "build-n6.jsonl"):
        m = json.loads(x)
        p, s = paths[m["run"]]
        if m["run"] not in rem and s in ("emulation", "emulation, held-out"):
            out.append((p, s, m["run"]))
    return out


def rows():
    import s2c  # noqa: F401  (ARI hook on gscore.Track)
    import s2b
    its = []
    for x in open(SCR / ("build-arr-test.jsonl" if "--test" in sys.argv else "build-arr.jsonl")):
        m = json.loads(x)
        if "error" not in m and m.get("cfg") == "a":
            its.append(("emu", (m["set"], "v3 n6 alarm", m["run"], m["cache"], s2b.emu_paths()[m["run"]][0])))
    return its, s2b.one_w


def pool(fn, its, jobs, out):
    with Pool(jobs, maxtasksperchild=6) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(fn, its), 1):
            for x in (r if isinstance(r, list) else [r]):
                fh.write(json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                if "error" in x:
                    print("  error", x.get("run"), x["error"][:200], flush=True)
            fh.flush()
            if k % 20 == 0:
                print(k, len(its), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    if a[0] == "build":
        its = items()
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i[2] in keep]
        print(len(its), "runs", flush=True)
        pool(build_one, its, jobs, SCR / ("build-arr-test.jsonl" if "--only" in a else "build-arr.jsonl"))
    elif a[0] == "rows":
        its, fn = rows()
        print(len(its), "event lists", flush=True)
        pool(fn, its, jobs, SCR / (("rows-arr-test" if "--test" in a else "rows-arr") + ("-end" if os.environ.get("S2C_END") == "1" else "") + ".jsonl"))
    elif a[0] == "report":
        import s2freport
        s2freport.main()   # --test: reads build-arr-test / rows-arr-test, writes nothing
