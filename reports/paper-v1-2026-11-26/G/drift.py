#!/usr/bin/env python3
"""Item 5 b (user note 2026-11-26, G): growth of g during true congestion, frozen detector, 546 step-B runs. Read only.

    drift.py rows [--jobs N]  -> G/drift-rows.jsonl
    drift.py score            -> G/drift.md, G/drift.csv

True congestion = the step-B GT-L episodes of each flow (GT3 source B, 10 / 5 ms), after the warm-up, of at least 0.3 s.
Per episode: the growth of g (frozen detector, after clip and cap) over the first 100 / 200 / 300 ms after the episode
onset, g at onset + 100 / 200 / 300 ms, and the growth per 100 ms from the onset to the first peak of g in the episode
(run_cusum does not return its increments; the frozen code is not changed). Ticks as B3/b3.py (patch_ticks).
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "B3")]
import b3  # noqa: E402
from runpath import run_dir  # noqa: E402

OUT = HERE / "drift-rows.jsonl"
WINS = (0.1, 0.2, 0.3)


def _worker(args):
    rd, gtl, aqm = args
    import det_eval as d
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    before = b3.K.folder_state(rd)
    b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=b3.TMP_ROOT))
    out = []
    try:
        b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        g = fz.FROZEN["OWD"]["g_ref"]["v2"]
        for s, df in r2.flows(run).items():
            r = s3.run_cusum(df, r2.FROZEN_LABEL, g, False)
            t, G = r["t"], r["G"]
            ends = {}
            for a, b in gtl.get(s, []):   # one episode per onset (the list repeats an onset per hop): the longest end
                ends[a] = max(b, ends.get(a, b))
            for a, b in sorted(ends.items()):
                if a < d.WARMUP_S or b - a < 0.3:
                    continue
                i0 = int(np.searchsorted(t, a))
                if i0 >= len(t):
                    continue
                g0 = float(G[max(0, i0 - 1)])
                row = {"flow": s, "dur": b - a, "g0": g0}
                for w in WINS:
                    i1 = min(len(t) - 1, max(i0, int(np.searchsorted(t, a + w)) - 1))
                    row[f"sum{int(w * 1000)}"] = float(G[i1] - g0)
                    row[f"g{int(w * 1000)}"] = float(G[i1])
                i1 = int(np.searchsorted(t, b))
                seg = G[i0:max(i0 + 1, i1)]
                k = int(np.argmax(seg))
                row["per100"] = float((seg[k] - g0) / max(t[i0 + k] - t[max(0, i0 - 1)], 1e-9) * 0.1)
                out.append(row)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if b3.K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": rd.name, "aqm": aqm, "episodes": out}


def worker(args):
    try:
        return _worker(args)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": args[0].name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def cmd_rows(jobs):
    done = {json.loads(x)["run"] for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} if OUT.exists() else set()
    todo = [(run_dir(r["campaign"], r["run"]), {s: f["gtl"] for s, f in r["flows"].items()}, r["aqm"])
            for r in b3.stepb_rows() if r["run"] not in done]
    print(len(todo), "runs", flush=True)
    with OUT.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


def cmd_score():
    R = [json.loads(x) for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
    groups = {"all": R}
    for q in sorted({r["aqm"] for r in R}):
        groups[f"AQM {q}"] = [r for r in R if r["aqm"] == q]
    L = ["| group | runs | GT-L episodes | g at onset p50 | growth of g over the first 100 / 200 / 300 ms: p25 / p50 / p75 | "
         "growth per 100 ms from onset to the first peak of g p25 / p50 / p75 | share of episodes with g >= the frozen level 33.85 "
         "at 100 / 200 / 300 ms |", "|---|---|---|---|---|---|---|"]
    C = []
    for name, rs in groups.items():
        E = [e for r in rs for e in r["episodes"]]
        if not E:
            continue
        q = lambda k: np.percentile([e[k] for e in E], [25, 50, 75])  # noqa: E731
        sums = {w: q(f"sum{w}") for w in (100, 200, 300)}
        per = q("per100")
        reach = {w: float(np.mean([e[f"g{w}"] >= 33.85 for e in E])) for w in (100, 200, 300)}
        L.append(f"| {name} | {len(rs)} | {len(E)} | {np.median([e['g0'] for e in E]):.1f} | "
                 + "; ".join(f"{w} ms {a:.1f} / {b:.1f} / {c:.1f}" for w, (a, b, c) in sums.items())
                 + f" | {per[0]:.1f} / {per[1]:.1f} / {per[2]:.1f} | " + " / ".join(f"{reach[w]:.2f}" for w in (100, 200, 300)) + " |")
        C.append({"group": name, "runs": len(rs), "episodes": len(E), **{f"sum{w}_p{p}": v for w, a in sums.items()
                                                                       for p, v in zip((25, 50, 75), a)},
                  **{f"per100_p{p}": v for p, v in zip((25, 50, 75), per)}, **{f"reach{w}": reach[w] for w in (100, 200, 300)}})
    (HERE / "drift.md").write_text("\n".join(L) + "\n")
    with (HERE / "drift.csv").open("w", newline="") as fh:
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
