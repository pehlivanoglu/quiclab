#!/usr/bin/env python3
"""Item 4 (user note 2026-11-26, G): the frozen detector on the 546 step-B runs with its reference level G at
0.5 / 0.75 / 1 / 1.5 / 2 x the frozen 67.7 (everything else frozen; the cap 2G and the loss cap G/4 follow G as in
the code). Read only.

    sens.py rows [--jobs N]  -> G/sens-rows.jsonl
    sens.py score            -> G/sens.md, G/sens.csv

Ticks, copies and checks as B3/b3.py (its patch_ticks reused). Scoring: reports/dettab.py unchanged.
FA per flow-hour = dettab FA per minute of GT-L CLEAR time x 60.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "B3")]
import b3  # noqa: E402  (sets sys.path: reports, k5-contrib, detpass)
from runpath import run_dir  # noqa: E402

MULTS = (0.5, 0.75, 1.0, 1.5, 2.0)
OUT = HERE / "sens-rows.jsonl"


def _worker(rd: Path) -> dict:
    import det_eval as d
    import detpass as DP
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    t0 = time.time()
    before = b3.K.folder_state(rd)
    b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=b3.TMP_ROOT))
    try:
        b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        g = fz.FROZEN["OWD"]["g_ref"]["v2"]
        spans = {f"x{m:g}": {} for m in MULTS}
        for s, df in r2.flows(run).items():
            for m in MULTS:
                spans[f"x{m:g}"][s] = DP.spans_of(s3.run_cusum(df, r2.FROZEN_LABEL, m * g, False), run.duration)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if b3.K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": rd.name, "campaign": rd.parent.name, "spans": spans, "cpu_s": round(time.time() - t0, 1)}


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def cmd_rows(jobs):
    done = set()
    if OUT.exists():
        good = [x for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {json.loads(x)["run"] for x in good}
        OUT.write_text("".join(x + "\n" for x in good))
    todo = [run_dir(r["campaign"], r["run"]) for r in b3.stepb_rows() if r["run"] not in done]
    print(f"{len(todo)} runs to do", flush=True)
    with OUT.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)


def cmd_score():
    import dettab as T
    rows = {json.loads(x)["run"]: json.loads(x) for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]}
    dets = [f"x{m:g}" for m in MULTS]
    acc = {}
    for r in b3.stepb_rows():
        x = rows.get(r["run"])
        if x is None:
            continue
        sp = x["spans"]
        T.merge(acc, T.score_run(r, lambda det, s: None if sp.get(det, {}).get(s) is None else [tuple(v) for v in sp[det][s]],
                                 dets, ["all"]))
    L = [f"Runs: {len(rows)} of 546.", "",
         "| G (x frozen 67.7) | G | precision (GT-Q) | GT-L onset R | alarm-on R | stimulus R | on at harm 600 | L_obs p50 / p90 ms | "
         "GT-L delay p50 / p90 ms | FA per flow-hour (CLEAR) |", "|---|---|---|---|---|---|---|---|---|---|"]
    C = []
    for m, det in zip(MULTS, dets):
        s = T.summary(acc[(det, "all")])
        L.append(f"| {m:g} | {m * 67.7:.1f} | {s['P_Q']:.3f} | {s['R']:.3f} | {s['AON']:.3f} | {s['stimR']:.3f} | {s['HARM']:.3f} | "
                 f"{1000 * s['LOBS50']:.0f} / {1000 * s['LOBS90']:.0f} | {1000 * s['D50']:.0f} / {1000 * s['D90']:.0f} | {60 * s['FA']:.2f} |")
        C.append({"mult": m, "G": round(m * 67.7, 3), "precision_gtq": s["P_Q"], "recall_gtl_onset": s["R"], "recall_alarm_on": s["AON"],
                  "recall_stimulus": s["stimR"], "on_at_harm_600": s["HARM"], "lobs_p50_ms": 1000 * s["LOBS50"],
                  "lobs_p90_ms": 1000 * s["LOBS90"], "gtl_delay_p50_ms": 1000 * s["D50"], "gtl_delay_p90_ms": 1000 * s["D90"],
                  "fa_per_flow_hour_clear": 60 * s["FA"], "runs": s["runs"]})
    (HERE / "sens.md").write_text("\n".join(L) + "\n")
    with (HERE / "sens.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(C[0]))
        w.writeheader()
        w.writerows(C)
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        cmd_rows(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1)
    elif a[:1] == ["score"]:
        cmd_score()
