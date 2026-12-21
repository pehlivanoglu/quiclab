#!/usr/bin/env python3
"""D4 Part 4: frozen grouping v2 on the event lists of each alarm level (reference G = 67.7: C/build-rows.jsonl;
n = 5 / 6: D4/build-n5 / n6.jsonl), own events twice: GT1 (the cache's 'own', as today) and the plan rule of the
simulation (T1b Q5: t1b_q5.plan_own). Reader and merge layer as T1b Q5 / C10 (c7._read, R1, the frozen setting,
rem / rem_merge). Read only.

    d4group.py [--jobs N]   -> scratchpad/d4/group-rows.jsonl
"""
from __future__ import annotations

import json
import pickle
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "T1b")]
import t1b_q5 as Q5  # noqa: E402  (sets the C7 / C10 / grouping paths)

SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/17702663-b377-4c54-8472-38043146a953/scratchpad/d4")
BUILDS = {"ref": P1 / "C" / "build-rows.jsonl", "n5": HERE / "build-n5.jsonl", "n6": HERE / "build-n6.jsonl"}


def one(arg):
    lvl, item = arg
    import c7
    import cread
    import grouping_v2 as V2
    import readers as RD
    sset, det, run, cache, path = item
    d, own = Q5.plan_own(item)
    dur = cread.run_meta(path)[0]
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    out = {"level": lvl, "set": sset, "run": run, "events": len(d["events"]), "duration": dur}
    diff = Counter()
    for a, b in zip(d["own"], own):
        diff["same" if a == b else "plan more" if b > a else "GT1 more" if a > b else "different"] += 1
        diff["own GT1"] += len(a)
        diff["own plan"] += len(b)
    out["own_diff"] = dict(diff)
    for arm, o in (("gt1", d["own"]), ("plan", own)):
        d2 = dict(d)
        d2["own"] = o
        p = SCR / "gcache" / f"{run}-{lvl}-{arm}.pkl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(pickle.dumps(d2))
        r = c7._read((sset, det, run, str(p), path), with_base=False,
                     readers=[("R1", lambda cl, ev: RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE))],
                     mconf={"R1": [(V2.VAR, V2.SCORE, V2.LEVEL)]}, rem=True, rem_merge=True)
        out[arm] = r["merge"][key]
        p.unlink()
    out["leaves"] = {n: len(m) for n, m in d["leaves"].items()}
    return out


def one_w(arg):
    try:
        return one(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"level": arg[0], "run": arg[1][2], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def items():
    import cbuild
    paths = {name: (p, s) for p, s, name in cbuild.items()}
    out = []
    for lvl, f in BUILDS.items():
        for x in (f.read_text().splitlines() if f.exists() else []):
            if x.strip() and '"error"' not in x[:300]:
                m = json.loads(x)
                if m["run"] in paths:
                    out.append((lvl, (paths[m["run"]][1], "v3", m["run"], m["cache"], paths[m["run"]][0])))
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    print(len(its), "event lists", Counter(i[0] for i in its), flush=True)
    SCR.mkdir(parents=True, exist_ok=True)
    with Pool(jobs, maxtasksperchild=10) as p, (SCR / "group-rows.jsonl").open("w") as fh:
        for k, r in enumerate(p.imap_unordered(one_w, its), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["level"], r["run"], r.get("error", ""), flush=True)
