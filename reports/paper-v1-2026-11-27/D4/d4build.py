#!/usr/bin/env python3
"""D4 Part 4: grouping event lists rebuilt at alarm level n (G = 12 n, code scale) for the emulation grouping runs
(77 + 107 + K6 E2 / E3), by C/cbuild.py's chain unchanged except that shadow_v3.episodes is called with g_ref = G.
Read only on run folders; pickles in the scratchpad d4-cache-<lvl>, rows in D4/build-<lvl>.jsonl.

    d4build.py n5|n6 [--jobs N] [--only run,run]
"""
from __future__ import annotations

import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "C")]
import cbuild as CB  # noqa: E402

SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/17702663-b377-4c54-8472-38043146a953/scratchpad")
LEVELS = {"n5": 60.0, "n6": 72.0, "ref": 67.7}   # ref: reproduction check against C/build-rows.jsonl
LVL = None


def patch():
    import shadow_v2_frozen as fz
    import shadow_v3 as V
    import corr as X
    if getattr(fz, "_d4_patched", None) == LVL:
        return X
    G = LEVELS[LVL]

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        return V.episodes(run, g_ref=G)
    fz.episodes = episodes
    fz._v3_patched = True          # cbuild.patch() leaves it alone
    fz._d4_patched = LVL
    X.CACHE = SCR / f"d4-cache-{LVL}"
    X.VARS = ("a",)
    return X


def init(lvl):
    global LVL
    LVL = lvl
    patch()


def one(item):
    res = CB._one(item)
    for x in res:
        x["level"] = LVL
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    init(a[0])
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    out = HERE / f"build-{LVL}.jsonl"
    (SCR / f"d4-cache-{LVL}").mkdir(parents=True, exist_ok=True)
    done = {json.loads(x)["run"] for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} if out.exists() else set()
    its = [i for i in CB.items() if i[2] not in done]
    if "--only" in a:
        its = [i for i in its if i[2] in a[a.index("--only") + 1].split(",")]
    print(len(its), "runs", flush=True)
    with Pool(jobs, initializer=init, initargs=(LVL,), maxtasksperchild=2) as p, out.open("a") as fh:
        for i, res in enumerate(p.imap_unordered(one, its), 1):
            for x in res:
                fh.write(json.dumps(x, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {res[0]['run']} {res[0].get('error', '')}", flush=True)
