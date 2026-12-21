#!/usr/bin/env python3
"""B3 (user note 2026-11-26): slope-removal replay on the 546 step-B runs, same alarm level.

    b3.py rows [--jobs N] [--only RUN,...]   -> B3/rows.jsonl (resume-safe)
    b3.py score                              -> B3/scores.json, B3/summary.md

Detectors per flow (frozen code, variants registered in this process only, as detpass.py):
  v2-owd      the frozen detector (G_ref frozen 67.7); its spans are compared with detpass rows
  abl:ref@G   R2's reference structure (F1+F2+F3, loss gate level+cap, hold, masks) at the FROZEN G_ref
  no-F2@G     the same without the slope signal F2 (R2 abl:no-F2), at the FROZEN G_ref
Scoring: reports/dettab.py unchanged (step-B truth rows). False alarms per flow-hour = dettab's FA per minute of
GT-L CLEAR time x 60 (stated). Tick files: the run folder's, else an existing cache outside the run folder
(npr-step0 cache, frozen-2026-11-18 cache, the scratchpad tick-cache); else built into a temporary folder outside
quiclab that is deleted when the run's row is written. No symlink, nothing written into a run folder (file list /
sizes / mtimes compared before and after).
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REP = ROOT / "reports"
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19"), str(REP / "detpass-2026-11-21")]
from runpath import run_dir  # noqa: E402
import k5_contrib as K  # noqa: E402  (sets sys.path for r2 / scripts)

STEPB = REP / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
DETPASS = REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"
SCRATCH = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad")
CACHES = (REP / "npr-step0-2026-11-17" / "cache", REP / "npr-2026-11-17" / "frozen-2026-11-18" / "cache",
          SCRATCH / "tick-cache")
TMP_ROOT = SCRATCH / "b3-ticks"
OUT = HERE / "rows.jsonl"
DETS = ("v2-owd", "abl:ref@G", "no-F2@G")


def patch_ticks(tmp: Path) -> None:
    """shadow_v2_frozen.tick_files reading existing tick files, building missing ones under `tmp` only."""
    import det_eval as d
    import owd_mode
    import shadow_v2_frozen as fz
    import shadow_v2_step1 as s1

    def tick_files(run, mode):
        assert mode == "OWD"
        name = ("ticks-frozen-owd", "v1-samples-owd")
        cands = [run.path / "shadow-v2"] + [c / run.path.parent.name / run.path.name / "shadow-v2" for c in CACHES]
        for base in cands:
            files = {s: base / name[0] / f"{s}.csv" for s in run.subs}
            if all(f.exists() for f in files.values()):
                return files
        base = tmp / "shadow-v2"
        out, dump = base / name[0], base / name[1]
        with tempfile.TemporaryDirectory(dir=tmp) as t:
            acks = {s: owd_mode.owd_acks(run, s, Path(t)) for s in run.subs}
            d.replay(run, d.TUNED, samples_to=dump, acks=acks, grouping="none")
        out.mkdir(parents=True, exist_ok=True)
        files = {s: out / f"{s}.csv" for s in run.subs}
        for s, f in files.items():
            rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
            s1.ticks_for(run, s, dump, np.zeros(1, dtype=int), rate, s1.tick_s(run)).to_csv(f, index=False)
        return files
    fz.tick_files = tick_files


def _worker(rd: Path) -> dict:
    import det_eval as d
    import detpass as DP
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    t0 = time.time()
    before = K.folder_state(rd)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=TMP_ROOT))
    try:
        patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        dur = run.duration
        g = fz.FROZEN["OWD"]["g_ref"]["v2"]
        fl = r2.flows(run)
        built = any(tmp.iterdir())
        spans = {k: {} for k in DETS}
        for s, df in fl.items():
            spans["v2-owd"][s] = DP.spans_of(s3.run_cusum(df, r2.FROZEN_LABEL, g, False), dur)
            spans["abl:ref@G"][s] = DP.spans_of(r2.cusum(df, "abl:ref", g, r2.ABL["abl:ref"][4]), dur)
            spans["no-F2@G"][s] = DP.spans_of(r2.cusum(df, "abl:no-F2", g, r2.ABL["abl:no-F2"][4]), dur)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": rd.name, "campaign": rd.parent.name, "duration": dur, "spans": spans, "ticks_built": built,
            "cpu_s": round(time.time() - t0, 1), "run_folder_unchanged": True}


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def stepb_rows():
    with STEPB.open() as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                if "error" not in r:
                    yield r


def cmd_rows(argv):
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 1
    done = set()
    if OUT.exists():
        good = [x for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {json.loads(x)["run"] for x in good}
        OUT.write_text("".join(x + "\n" for x in good))
    todo = [run_dir(r["campaign"], r["run"]) for r in stepb_rows()
            if r["run"] not in done and (not only or r["run"] in only)]
    print(f"{len(todo)} runs to do ({len(done)} done)", flush=True)
    with OUT.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)


def cmd_score():
    import dettab as T
    from det_score import groups
    rows = {}
    for x in OUT.read_text().splitlines():
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            rows[r["run"]] = r
    ref = {}
    with DETPASS.open() as fh:   # frozen spans of the detector pass, for the identity check
        for line in fh:
            if line.strip() and '"error"' not in line[:300]:
                r = json.loads(line)
                if r["run"] in rows:
                    ref[r["run"]] = r["spans"]["v2-owd"]
    acc, same, diff = {}, 0, []
    for r in stepb_rows():
        x = rows.get(r["run"])
        if x is None:
            continue
        sp = x["spans"]
        if r["run"] in ref:
            ok = all([list(v) for v in sp["v2-owd"].get(s, [])] == [list(v) for v in ref[r["run"]].get(s, [])]
                     for s in set(sp["v2-owd"]) | set(ref[r["run"]]))
            same += ok
            if not ok:
                diff.append(r["run"])
        T.merge(acc, T.score_run(r, lambda det, s: None if sp.get(det, {}).get(s) is None else [tuple(v) for v in sp[det][s]],
                                 DETS, groups(r)))
    out = {f"{d}|{g}": T.summary(a) for (d, g), a in acc.items()}
    (HERE / "scores.json").write_text(json.dumps(out, default=lambda v: None if v != v else float(v), indent=0))
    gs = sorted({g for _, g in acc}, key=lambda g: (g != "all", g))
    L = [f"Runs scored: {len({r for r in rows})}; frozen spans identical to the detector pass: {same} of {len(ref)} runs"
         + (f" (differ: {', '.join(diff[:10])})" if diff else ""), ""]
    for g in gs:
        if g == "all" or g.startswith("AQM ") and not g.startswith("AQM x") or g.startswith("CC "):
            L += [f"### {g}", ""] + T.table(acc, DETS, g) + [""]
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        cmd_rows(a)
    elif a[:1] == ["score"]:
        cmd_score()
    else:
        print(__doc__)
