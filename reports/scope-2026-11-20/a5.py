#!/usr/bin/env python3
"""5a, detector weak spots (user 2026-11-20, POST-HOC): the frozen detector (v2-owd) only, per in-scope run of v3 /
K1 / K2 / K3, with the R2 / K5-contribution code reused unchanged (k5_contrib._worker's scoring path, frozen detector
only, no ablation rows):

    a5.py rows --runs RUN[,RUN] | --scope [--jobs 2]   -> a5/rows.jsonl (re-run safe; appends)

Per run: GT-L = GT3 source B under the 2 s rule (gt_score_v2.score + alarm_on), GT-Q (gtq.score on the farm, default
parameters, then gtq_score.score_run), alarm on at harm (r2.on_at_harm), latencies, calm / stimulus alarm time.
Nothing is written in a run folder: each run is read through k5_contrib's link farm, and the folder's file list,
sizes and mtimes are compared before and after. The farm (tick files, GT-Q truth: ~126 MB per K run) lives OUTSIDE
quiclab under FARM (user 2026-11-20, option a); a run's farm is deleted once its row is written and checked (no error,
run folder unchanged, GT-Q status present). This permission covers these temporary files only; nothing under quiclab
is deleted. (The two timing runs' farm, a5/farm under quiclab, stays.)
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import campaign_dir, resolve, run_dir  # noqa: E402,F401  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402  (sets sys.path for r2 / scripts / v3-detector)

OUT = HERE / "a5"
FARM = Path("/home/ubuntu/a5-farm-tmp")          # outside quiclab (user 2026-11-20)
CAMPS = {"v3": "2026-11-14_1818_v3", "K1": "2026-11-16_0105_v4-K1", "K2": "2026-11-16_0105_v4-K2",
         "K3": "2026-11-16_0105_v4-K3"}
WITHHELD = ("L3", "L4", "L5", "L6")


def _worker(rd: Path) -> dict:
    import det_eval as d
    import gt3
    import gt_score_v2 as v2
    import gtq
    import gtq_score
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    t0 = time.time()
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    sp2, starts = {}, {}
    for s, df in r2.flows(run).items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
        sp2[("v2-owd", s)] = [(a, b) for a, b, _ in s5.on_spans(r, s3.THETA_ON)]
        starts[("v2-owd", s)] = [a for a, _ in sp2[("v2-owd", s)]]
    names = ("v2-owd",)
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    sc = v2.score(run, view, starts, names)["v2-owd"]
    sc.update(v2.alarm_on(view, sp2, "v2-owd"))
    t1 = time.time()
    if not (fd / "truth" / "gtq.csv").exists() and not (fd / "truth" / "gtq-status.csv").exists():
        gtq.score(fd)
    gq = None
    if (fd / "truth" / "gtq.csv").exists():
        gtq_score.DETECTORS = names
        keep = gtq.write
        gtq.write = lambda *a, **k: None
        try:
            res = gtq_score.score_run(fd, starts)
        finally:
            gtq.write = keep
        gq = res[1] if res is not None else None
    harm = r2.on_at_harm(run, fd, sp2, names)
    st = d.rows(fd / "truth" / "gtq-status.csv")[0] if (fd / "truth" / "gtq-status.csv").exists() else None
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": rd.name, "campaign": rd.parent.name, "gtl2": sc, "gtq": gq, "harm": harm, "gtq_status": st,
            "spans": {s: v for (_, s), v in sp2.items()}, "duration_s": run.duration,
            "cpu_s": {"det_gtl": round(t1 - t0, 1), "gtq_harm": round(time.time() - t1, 1)},
            "run_folder_unchanged": True}


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def scope_runs():
    out = []
    for x in (HERE / "runs.jsonl").read_text().splitlines():
        r = json.loads(x)
        if r["campaign"] in CAMPS and r["status"] == "in" and r["block"] not in WITHHELD:
            out.append(run_dir(CAMPS[r["campaign"]], r["run"]))
    return out


def main(argv):
    if argv[:1] != ["rows"]:
        print(__doc__)
        return 2
    if "--runs" in argv:
        names = argv[argv.index("--runs") + 1].split(",")
        rds = [run_dir(c, n) for n in names for c in CAMPS.values() if run_dir(c, n).is_dir()]
    else:
        rds = scope_runs()
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 1
    OUT.mkdir(exist_ok=True)
    f = OUT / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x} \
        if f.exists() else set()
    todo = [rd for rd in rds if rd.name not in done]
    print(f"{len(todo)} runs to score ({len(rds) - len(todo)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            fd = FARM / r.get("campaign", "") / r["run"]
            ok = "error" not in r and r.get("run_folder_unchanged") and r.get("gtq_status") is not None
            if ok and fd.is_dir() and FARM in fd.parents and fd.resolve().is_relative_to(FARM):
                shutil.rmtree(fd)
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
