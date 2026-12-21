#!/usr/bin/env python3
"""Carried onsets in the emulation v3 alarm lists (simulation-session question, 2026-11-27). Read-only on run folders.

    carried.py [--jobs N] OUT.jsonl

Per run of C1's emulation sets (dev 77, held-out 107): scripts/shadow_v3.episodes with the tick files C1 used (npr0
cache rule, as corr.emu_build), then per flow the episodes whose onset lies before the previous episode's end (the
simulation rule, simulation/simlab/frozen.drop_carried_onsets). Also counted: those with alarm >= warm-up (the ones the
grouping chain reads, grouping_adapter.build) and those removed by C1's duplicate-record correction (same flow and
onset as an earlier record).
"""
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cbuild  # noqa: E402  (sys.path for scripts/, nprc, k5_contrib)


def one(item):
    import det_eval as d
    import k5_contrib as K
    import npr0
    import shadow_v3 as V
    import corr as X
    rd, dset, name = Path(item[0]), item[1], item[2]
    olds = [X.C.ROOT / "reports" / "npr-step0-2026-11-17" / "cache", X.C.ROOT / "reports" / "npr-2026-11-17" / "frozen-2026-11-18" / "cache"]
    npr0.CACHE = next((o for o in olds if (o / rd.parent.name / rd.name).exists()), X.C.TICK_CACHE)
    npr0._patch_tick_files()
    before = K.folder_state(rd)
    eps = V.episodes(d.Run(rd))
    if K.folder_state(rd) != before:
        return {"run": name, "error": "run folder changed"}
    rows = []
    for f, v in eps.items():
        if f == "sub-ctrl":
            continue
        seen = set()
        for i, (a, b, o) in enumerate(v):
            dup = (round(o, 9)) in seen
            seen.add(round(o, 9))
            if i and o < v[i - 1][1]:
                rows.append({"flow": f, "i": i, "alarm": a, "end": b, "onset": o, "prev_end": v[i - 1][1],
                             "prev_onset": v[i - 1][2], "in_chain": a >= d.WARMUP_S, "dup_removed": dup})
    return {"run": name, "set": dset, "path": str(rd), "episodes": sum(len(v) for f, v in eps.items() if f != "sub-ctrl"),
            "carried": rows, "spans": {f: v for f, v in eps.items()}}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = [i for i in cbuild.items() if i[1] in ("emulation", "emulation, held-out")]
    print(len(its), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=4) as p, open(a[-1], "w") as fh:
        for k, r in enumerate(p.imap_unordered(one, its), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if k % 20 == 0 or "error" in r:
                print(k, r["run"], r.get("error", ""), flush=True)
