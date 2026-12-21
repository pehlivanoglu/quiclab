#!/usr/bin/env python3
"""C1 (note 2026-11-27 12:00): alarm onsets and events rebuilt with detector v3 for the emulation grouping runs (dev 77,
held-out 107, K6 E2 / E3), with the duplicate-record correction (a), by refine/corr's emu_build unchanged except:
  - shadow_v2_frozen.episodes is replaced, in this process only, by scripts/shadow_v3.episodes (same output form:
    (alarm, end, onset) per flow), so every onset of the grouping chain (grouping_adapter.build "v2-owd") is detector v3's;
  - only variant (a) is built; pickles go to the scratchpad corr-v3-cache, rows to C/build-rows.jsonl.
Tick files: the existing tick caches outside the run folders (npr0 rule), else built into the scratchpad tick-cache.
The frozen detector's files are not touched; the frozen rows stay in refine/corr.

    cbuild.py [--jobs N]
    cbuild.py sim [--jobs N] [--only run,run]   simulation runs with detector v3 files (evwin.sim_runs_v3): the
        detector folder (re-scored: simulation/runs/stageC-quic/rescore-v3/<run>/sim/, else <run>/sim/) gives
        episodes-v3-owd.json + events-E0.json; plan, topology, windows, GT1, raw output come from the run folder.
        Pickles <run>-v3-a.pkl in corr-v3-cache, rows (detector "v3") to C/build-rows-sim-v3.jsonl; runs without a v3
        file are written there as {"run", "status": "no v3 file", "reason"} rows (reported, not skipped).
"""
from __future__ import annotations

import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
NPRC = REP / "npr-2026-11-17" / "incr" / "nprc"
sys.path[:0] = [str(NPRC), str(REP.parent / "scripts"), str(REP / "k5-contrib-2026-11-19")]
SCRATCH = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
CACHE = SCRATCH / "corr-v3-cache"
OUT = HERE / "build-rows.jsonl"
OUT_SIM = HERE / "build-rows-sim-v3.jsonl"
K6 = REP.parent / ".runs" / "2026-11-27_0036_v4-K6"


def patch():
    import shadow_v2_frozen as fz
    import shadow_v3 as V
    import corr as X
    if getattr(fz, "_v3_patched", False):
        return X

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        return V.episodes(run)
    fz.episodes = episodes
    fz._v3_patched = True
    X.CACHE = CACHE
    X.VARS = ("a",)
    return X


def _one(item):
    import k5_contrib as K
    X = patch()
    rd = Path(item[0])
    before = K.folder_state(rd)
    try:
        res = X.emu_build(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return [{"run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}]
    if K.folder_state(rd) != before:
        return [{"run": item[2], "error": f"run folder changed: {rd}"}]
    for x in res:
        x["detector"] = "v3"
    return res


def items():
    X = patch()
    import chosen as C
    emu, ho, _sim = C.todo()
    its = [(r, s, d["run"]) for r, s, d in emu + ho]
    for rd in sorted(K6.glob("v4-E2-*")):
        its.append((str(rd), "K6 E2 (GOP)", rd.name))
    for rd in sorted(K6.glob("v4-E3-*")):
        its.append((str(rd), "K6 E3 (CoDel / fq_codel)", rd.name))
    return its


def _sim(item):
    import k5_contrib as K
    X = patch()
    rd, sd = item
    before = K.folder_state(Path(rd))
    try:
        res = X.sim_build(rd, sd, "v3")
    except Exception as ex:  # noqa: BLE001
        import traceback
        return [{"run": Path(rd).name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}]
    if K.folder_state(Path(rd)) != before:
        return [{"run": Path(rd).name, "error": f"run folder changed: {rd}"}]
    for x in res:
        x["run_dir"], x["det_dir"] = rd, sd
    return res


def sim_main(a):
    import evwin as EV
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    CACHE.mkdir(parents=True, exist_ok=True)
    found, missing = EV.sim_runs_v3()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        found = [x for x in found if Path(x[0]).name in keep]
        missing = [x for x in missing if Path(x[0]).name in keep]
    print(len(found), "runs with v3 files,", len(missing), "without (listed in the rows)", flush=True)
    with OUT_SIM.open("w") as fh:
        for rd, why in missing:
            fh.write(json.dumps({"run": Path(rd).name, "run_dir": rd, "status": "no v3 file", "reason": why}) + "\n")
        with Pool(jobs, maxtasksperchild=2) as p:
            for res in p.imap_unordered(_sim, found):
                for x in res:
                    fh.write(json.dumps(x, default=float) + "\n")
                fh.flush()
                print("  built", res[0]["run"], res[0].get("error", ""), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "sim":
        sim_main(a[1:])
        sys.exit(0)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    CACHE.mkdir(parents=True, exist_ok=True)
    done = {json.loads(x)["run"] for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} if OUT.exists() else set()
    its = [i for i in items() if i[2] not in done]
    if "--only" in a:
        its = [i for i in its if i[2] in a[a.index("--only") + 1].split(",")]
    print(len(its), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=2) as p, OUT.open("a") as fh:
        for i, res in enumerate(p.imap_unordered(_one, its), 1):
            for x in res:
                fh.write(json.dumps(x, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {res[0]['run']} {res[0].get('error', '')}", flush=True)
