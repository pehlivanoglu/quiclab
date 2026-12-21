#!/usr/bin/env python3
"""Loss term removed (V2 of L/lossv.py = detector-pass "no-loss@G", identical spans checked on the 5 runs) against the
frozen detector (user note 2026-11-26 21:50). Read only; no replay on the 546 list (existing rows reused).

    noloss.py score546            -> L/noloss546.json  (dettab, groups all / AQM / CC; v2-owd, no-F2@G, no-F3@G, no-loss@G)
    noloss.py calm [--jobs N]     -> L/noloss-calm.jsonl (calm runs: V0 and V2 alarm counts per flow)
    noloss.py report              -> L/NOLOSS.md

Rows: detector pass (reports/detpass-2026-11-21/rows/rows.jsonl) for v2-owd, no-loss@G, no-F3@G; B3 (B3/rows.jsonl)
for no-F2@G. Scorer reports/dettab.py unchanged. Calm runs: G/calm.py items and copies (no symlink), tick files from
the G scratch cache, V2 = lossv module "v2".
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "G"), str(P1 / "B3")]
import b3  # noqa: E402

REP = P1.parent
DETPASS = REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"
DETS = ("v2-owd", "no-F2@G", "no-F3@G", "no-loss@G")
LAB = {"v2-owd": "frozen (all signals)", "no-F2@G": "without slope F2 (B3)", "no-F3@G": "without backlog growth F3",
       "no-loss@G": "without loss (V2)"}


def groups(r):
    cc = "Copa" if "copa" in r["run"] else "BBR"
    return ["all", f"AQM {r['aqm']}", f"CC {cc}"]


def spans_546():
    B3 = {json.loads(x)["run"]: json.loads(x)["spans"]["no-F2@G"] for x in (P1 / "B3" / "rows.jsonl").read_text().splitlines() if x.strip()}
    out = {}
    with DETPASS.open() as fh:
        for line in fh:
            if line.strip() and '"error"' not in line[:300]:
                r = json.loads(line)
                out[r["run"]] = {"v2-owd": r["spans"]["v2-owd"], "no-F3@G": r["spans"]["no-F3@G"],
                                 "no-loss@G": r["spans"]["no-loss@G"], "no-F2@G": B3.get(r["run"])}
    return out


def compare(a0, a1):
    """alarm matching as L/report.py: identical start / shifted (start inside an overlapping alarm) / gone / new."""
    same, shifts, gone, new = 0, [], [], 0
    used = set()
    for st, en in a0:
        hit = [i for i, b in enumerate(a1) if abs(b[0] - st) < 1e-9]
        if hit:
            same += 1
            used.add(hit[0])
            continue
        ov = [i for i, b in enumerate(a1) if i not in used and b[0] < en and b[1] > st]
        if ov:
            i = min(ov, key=lambda i: abs(a1[i][0] - st))
            used.add(i)
            shifts.append(a1[i][0] - st)
        else:
            gone.append(st)
    new = len(a1) - len(used)
    return same, shifts, gone, new


def cmd_score546():
    import dettab as T
    S = spans_546()
    acc = {}
    cmp_ = defaultdict(lambda: {"same": 0, "shifts": [], "gone": 0, "new": 0, "lost_only_gtl": 0, "lost_only_gtq": 0})
    for r in b3.stepb_rows():
        sp = S.get(r["run"])
        if sp is None:
            continue
        T.merge(acc, T.score_run(r, lambda d, s: None if (sp.get(d) or {}).get(s) is None else [tuple(v) for v in sp[d][s]],
                                 DETS, groups(r)))
        T.S.prep(r)
        for g in groups(r):
            c = cmp_[g]
            for s, f in r["flows"].items():
                a0, a1 = sp["v2-owd"].get(s, []), sp["no-loss@G"].get(s, [])
                same, sh, gone, new = compare(a0, a1)
                c["same"] += same
                c["shifts"] += sh
                c["gone"] += len(gone)
                c["new"] += new
                if not gone:
                    continue
                st0 = [a for a, _ in a0 if a >= T.S.WARM]
                st1 = [a for a, _ in a1 if a >= T.S.WARM]
                for a, b in f["gtl"]:          # GT-L detection window of dettab (onset - PRE .. min(end, onset + POST))
                    w = lambda z: a - T.S.PRE <= z <= min(b, a + T.S.POST)  # noqa: E731
                    if a >= T.S.WARM and any(w(z) for z in st0) and not any(w(z) for z in st1) and any(w(z) for z in gone):
                        c["lost_only_gtl"] += 1
                for q in f["gtq"]:             # GT-Q collar
                    if q["dir"] != "forward":
                        continue
                    lo, hi = q["t0"] - q["W"], q["t1"] + (q["d_obs"] or 0.0) + q["W"]
                    w = lambda z: lo <= z <= hi  # noqa: E731
                    if any(w(z) for z in st0) and not any(w(z) for z in st1) and any(w(z) for z in gone):
                        c["lost_only_gtq"] += 1
        for f in r["flows"].values():
            for k in ("_code", "_inep"):
                f.pop(k, None)
    out = {"scores": {f"{d}|{g}": T.summary(a) for (d, g), a in acc.items()},
           "compare": {g: {**{k: v for k, v in c.items() if k != "shifts"}, "n_shift": len(c["shifts"]),
                           "earlier": int(sum(1 for x in c["shifts"] if x < 0)), "later": int(sum(1 for x in c["shifts"] if x > 0)),
                           "shift_ms": [float(np.percentile(np.abs(c["shifts"]), q) * 1000) for q in (50, 90, 100)] if c["shifts"] else []}
                       for g, c in cmp_.items()}}
    (HERE / "noloss546.json").write_text(json.dumps(out, default=lambda v: None if v != v else float(v), indent=0))
    print("546 scored", len(S))


# ------------------------------------------------------------------------------------------------ calm runs
def _calm(it):
    import calm as C
    import det_eval as d
    import gt_score
    import lossv
    r2, s3 = C._setup()
    rd0 = C.resolve(it["path"])
    before = C.K.folder_state(rd0)
    rd, run, fl, view, tmp = C._prep(it, True)
    try:
        g = C.FROZEN_G
        out = {}
        for s, df in fl.items():
            if s not in view:
                continue
            row = {"rate": run.topology["subscribers"][s]["rate_kbps"], "ctrl": s == "sub-ctrl",
                   "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S)}
            for v, M in (("v0", s3), ("v2", lossv.module("v2"))):
                st = M.episodes(M.run_cusum(df, r2.FROZEN_LABEL, g, False), M.THETA_ON)[0]
                tl = gt_score.score(run, {s: view[s]}, {("x", s): st}, ("x",))["x"]
                row[v] = {"all": sum(1 for x in st if x >= d.WARMUP_S), "fa_clear": tl["fp"]}
            row["clear_s"] = tl["clear_s"]
            out[s] = row
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if C.K.folder_state(rd0) != before:
        raise RuntimeError(f"run folder changed: {rd0}")
    return {**{k: it[k] for k in ("run", "campaign", "src", "aqm", "cc")}, "flows": out}


def calm_w(it):
    try:
        return _calm(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def cmd_calm(jobs):
    import calm as C
    its = C.items()
    with Pool(jobs, maxtasksperchild=4) as p, (HERE / "noloss-calm.jsonl").open("w") as fh:
        for i, r in enumerate(p.imap_unordered(calm_w, its), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "score546":
        cmd_score546()
    elif a[0] == "calm":
        cmd_calm(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1)
