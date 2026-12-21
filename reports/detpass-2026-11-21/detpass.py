#!/usr/bin/env python3
"""Detector pass (user 2026-11-21, items 4, 5 B, 6 and the detector part of 9): ONE replay per in-scope run (the 546
runs of scoring audit step B: v3 "in", K1, K2, K3, re-runs), every detector's alarm spans per flow, so the tables of
items 4, 5, 6 and 9 are computed by reports from these rows and the step-B truth rows (no second pass).

    detpass.py rows [--only RUN[,RUN]] [--jobs N]   -> rows/rows.jsonl (re-run safe: appends, skips done runs)

Detectors (frozen code reused unchanged; variants are registered in this process only, nothing in scripts/ changes):
  v2-owd                  frozen (G_ref frozen); its spans are checked against the 5a spans in the step-B rows
  item 4 (R2 code, reports/detector-r2-2026-11-16/r2.py, unchanged): D1-bw / D1-pacing / D1-cwnd (BBR's own state,
      v1 rule), D2-gcc (packets), D2-gcc-frame, D3-X-Y (9 cells X 5 / 10 / 20 ms, Y 100 / 200 / 500 ms), D4-rfc8382
      (+ -noloss), D5-v1 (Shadow v1 replay), D2-v1-gcc-floorX (v1 replay GCC variant, X 500 / 350 / 200 / 0)
  item 5 B / 6 (R2 ablation rows): abl:ref, abl:no-F3, abl:no-loss, abl:no-masks with R2's refitted G_ref (gref.json),
      and the same three structures at the FROZEN G_ref ("no-F3@G", "no-loss@G", "no-masks@G")
  item 6: "mask-off:M" = frozen detector with mask M removed (ticks masked only by the other masks), M in
      relay_saturated / startup / probe_rtt / post_probe_rtt; "no-masks@G" = all off. The per-ACK dump carries ONE mask
      label per ACK (Detector.cpp updateMask priority relay_saturated > startup > probe_rtt > post_probe_rtt), so an
      ACK hidden by a higher-priority label is not seen under the lower one (stated; per-mask rows approximate there).
      The union of the four per-tick masks is checked against the tick file's masked column.
  item 9: "sym-cap" = shadow_v2_step3 with the one cap line changed (cap = 0.75 G_ref, as symcap_timing.py); alarm
      start ticks that differ from the frozen detector are listed per flow.
Per flow also: the frozen detector's signed per-alarm contribution (k5_contrib.signed_contribution, R2 definitions);
per-tick signal-score sums for correlations (s_f of F1, F2, F3 and the raw loss score L; calm ticks = outside every
GT-L episode after warm-up; episode ticks split into the first 1 s after the GT-L onset (P) and the rest); mask
activity: ticks per (mask label, BBR phase at the tick) and the label / phase at each GT-L onset tick.
Nothing is written in a run folder (link farm outside quiclab, /home/ubuntu/a5-farm-tmp/detpass, deleted per run once
its row is written without error; folder file list / sizes / mtimes compared before and after).
"""
from __future__ import annotations

import importlib.util
import json
import math
import shutil
import sys
import tempfile
import time
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports"))
from runpath import run_dir  # noqa: E402  (quiclab first, then the external disk)
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402  (sets sys.path for r2 / scripts / v3-detector)

FARM = Path("/home/ubuntu/a5-farm-tmp/detpass")
OUT = HERE / "rows"
STEPB = ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
MASKS = ("relay_saturated", "startup", "probe_rtt", "post_probe_rtt")
ABL_ROWS = ("abl:ref", "abl:no-F3", "abl:no-loss", "abl:no-masks")
AT_G = {"no-F3@G": "abl:no-F3", "no-loss@G": "abl:no-loss", "no-masks@G": "abl:no-masks"}
FIRST_S = 1.0     # (P) "first W after onset" for the correlation split: 1 s (= the F3 window, 30 ticks)
SIG = ("F1", "F2", "F3", "L")
OLD, NEW = "    cap = 2 * g_ref if g_ref else math.inf\n", "    cap = 0.75 * g_ref if g_ref else math.inf   # sym-cap\n"
_SV = None


def symcap():
    global _SV
    if _SV is None:
        src = (ROOT / "scripts" / "shadow_v2_step3.py").read_text()
        assert src.count(OLD) == 1
        spec = importlib.util.spec_from_loader("shadow_v2_symcap", loader=None)
        mod = importlib.util.module_from_spec(spec)
        mod.__file__ = str(ROOT / "scripts" / "shadow_v2_step3.py")
        exec(compile(src.replace(OLD, NEW), "shadow_v2_symcap", "exec"), mod.__dict__)
        _SV = mod
    import shadow_v2_step3 as s3        # same frozen fit tables as the frozen module (r2._setup filled them)
    for name in ("FLOORS", "FIXED_STATS"):
        getattr(_SV, name).clear()
        getattr(_SV, name).update(getattr(s3, name))
    return _SV


def fin(x, dur):
    return round(float(dur if x == math.inf else x), 4)


def spans_of(r, dur):
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    return [(fin(a, dur), fin(b, dur)) for a, b, _ in s5.on_spans(r, s3.THETA_ON)]


def mask_ticks(run, s, df):
    """Per-tick mask label sets and BBR phase from the per-ACK dump, binned as shadow_v2_step1.ticks_for."""
    import det_eval as d
    import pandas as pd
    import shadow_v2_step1 as s1
    dump = run.path / "shadow-v2" / "v1-samples-owd" / f"{s}.csv"
    if not dump.exists():
        return None
    a = pd.read_csv(dump, usecols=lambda c: c in ("mono_us", "rtt_us", "min_rtt_us", "mask", "phase"))
    a = a[a["rtt_us"].notna() & (a["min_rtt_us"] > 0)]
    t_ack = (a["mono_us"].to_numpy() * 1000 - run.epoch_mono_ns) / 1e9
    o = np.argsort(t_ack)
    a, t_ack = a.iloc[o], t_ack[o]
    T = s1.tick_s(run)
    edges = np.arange(0.0, run.duration - d.SHUTDOWN_S + T, T)
    n = len(edges) - 1
    if n != len(df):
        return {"error": f"tick count {n} != {len(df)}"}
    k = np.clip(np.searchsorted(edges, t_ack, side="right") - 1, 0, n - 1)
    lab = a["mask"].fillna("").astype(str).to_numpy()
    out = {}
    for m in MASKS:
        x = np.zeros(n, bool)
        np.logical_or.at(x, k, lab == m)
        out[m] = x
    other = np.zeros(n, bool)
    np.logical_or.at(other, k, (lab != "") & ~np.isin(lab, MASKS))
    union = other | np.logical_or.reduce([out[m] for m in MASKS])
    ph = np.full(n, "", dtype=object)
    ph[k] = a["phase"].astype(str).to_numpy()                 # last ACK of the tick wins
    ph = pd.Series(ph).replace("", np.nan).ffill().fillna("none").to_numpy()
    return {"masks": out, "other": other, "phase": ph,
            "union_matches": bool((union == df.masked.to_numpy()).all()),
            "union_diff_ticks": int((union != df.masked.to_numpy()).sum())}


def corr_sums(r, df, eps, warm):
    """Sums for pooled correlations of the per-tick signal scores: calm / first FIRST_S of an episode / rest."""
    t = df.t.to_numpy()
    X = np.vstack([np.nan_to_num(np.asarray(r["s_f"][f], float)) for f in SIG]).T
    act = np.asarray(r["G"]) > -1
    grp = np.zeros(len(t), np.int8)                       # 0 calm, 1 first, 2 rest, -1 excluded
    grp[t < warm] = -1
    for a, b in eps:
        i0, i1, i2 = np.searchsorted(t, [a, min(b, a + FIRST_S), b])
        grp[i0:i1] = 1
        grp[i1:i2 + 1] = 2
    nod = df.no_data.to_numpy() | df.masked.to_numpy()
    out = {}
    for gi, gn in ((0, "calm"), (1, "first"), (2, "rest")):
        m = (grp == gi) & ~nod & act
        Y = X[m]
        out[gn] = {"n": int(len(Y)), "s": Y.sum(0).round(4).tolist(), "ss": (Y.T @ Y).round(4).tolist()}
    return out


def _worker(item):
    import det_eval as d
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    rd, gtl = item
    t0 = time.time()
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    dur = run.duration
    g = fz.FROZEN["OWD"]["g_ref"]["v2"]
    gref = json.loads(r2.GREF_FILE.read_text())
    sv = symcap()
    fl = r2.flows(run)
    t1 = time.time()
    spans = defaultdict(dict)
    contrib, corr, mact, symdiff, mchk = {}, {}, {}, {}, {}
    for s, df in fl.items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, g, False)
        spans["v2-owd"][s] = spans_of(r, dur)
        contrib[s] = K.signed_contribution(r)
        eps = [(a, b) for a, b in gtl.get(s, []) if a >= d.WARMUP_S]
        corr[s] = corr_sums(r, df, eps, d.WARMUP_S)
        for name in ABL_ROWS:
            spans[name][s] = spans_of(r2.cusum(df, name, gref[name]["g_ref"], r2.ABL[name][4]), dur)
        for name, base in AT_G.items():
            spans[name][s] = spans_of(r2.cusum(df, base, g, r2.ABL[base][4]), dur)
        rv = sv.run_cusum(df, r2.FROZEN_LABEL, g, False)
        spans["sym-cap"][s] = spans_of(rv, dur)
        a_f = {x for x, _ in spans["v2-owd"][s]}
        a_v = {x for x, _ in spans["sym-cap"][s]}
        symdiff[s] = {"frozen_only": sorted(a_f - a_v), "symcap_only": sorted(a_v - a_f)}
        mk = mask_ticks(run, s, df)
        if mk is None or "error" in mk:
            mchk[s] = mk or {"error": "no dump"}
        else:
            mchk[s] = {"union_matches": mk["union_matches"], "union_diff_ticks": mk["union_diff_ticks"],
                       "other_ticks": int(mk["other"].sum())}
            for m in MASKS:
                df2 = df.copy()
                df2["masked"] = mk["other"] | np.logical_or.reduce([mk["masks"][x] for x in MASKS if x != m])
                spans[f"mask-off:{m}"][s] = spans_of(s3.run_cusum(df2, r2.FROZEN_LABEL, g, False), dur)
            t = df.t.to_numpy()
            ok = t >= d.WARMUP_S
            lab = np.full(len(t), "", dtype=object)
            for m in MASKS:                       # one label per tick for the activity table (priority order)
                lab[(lab == "") & mk["masks"][m]] = m
            cnt = Counter(zip(lab[ok], mk["phase"][ok]))
            at_on = []
            for a, b in eps:
                i = min(len(t) - 1, int(np.searchsorted(t, a)))
                j = min(len(t), int(np.searchsorted(t, a + 1.0)))
                at_on.append([str(lab[i]), str(mk["phase"][i]), sorted({str(x) for x in lab[i:j] if x})])
            mact[s] = {"ticks": [[m, p, c] for (m, p), c in cnt.items()], "tick_s": float(t[1] - t[0]),
                       "at_onset": at_on}
        for name, sp in r2.d3(df).items():
            spans[name][s] = [(fin(a, dur), fin(b, dur)) for a, b in sp]
    t2 = time.time()
    for s in run.subs:
        x = r2.d1(run, s)
        x.pop("_pacing_w_s", None)
        for name, sp in {**x, **r2.d2(run, s)}.items():
            spans[name][s] = [(fin(a, dur), fin(b, dur)) for a, b in sp]
        spans["D4-rfc8382"][s] = [(fin(a, dur), fin(b, dur)) for a, b in r2.d4(run, s, True)]
        spans["D4-rfc8382-noloss"][s] = [(fin(a, dur), fin(b, dur)) for a, b in r2.d4(run, s, False)]
    t3 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        for name, per in r2.v1_replay(run, Path(tmp)).items():
            for s, sp in per.items():
                spans[name][s] = [(fin(a, dur), fin(b, dur)) for a, b in sp]
    t4 = time.time()
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": rd.name, "campaign": rd.parent.name, "duration": dur, "spans": dict(spans), "contrib": contrib,
            "corr": corr, "mask_activity": mact, "mask_check": mchk, "symcap_diff": symdiff,
            "cpu_s": {"ticks": round(t1 - t0, 1), "cusum_variants": round(t2 - t1, 1), "d1_d2_d4": round(t3 - t2, 1),
                      "v1_replay": round(t4 - t3, 1)}, "run_folder_unchanged": True}


def worker(item):
    try:
        return _worker(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item[0].name, "campaign": item[0].parent.name, "error": repr(ex),
                "tb": traceback.format_exc()[-2500:]}


def items(only=None):
    out = []
    with STEPB.open() as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            if "error" in r or (only and r["run"] not in only):
                continue
            out.append((run_dir(r["campaign"], r["run"]), {s: f["gtl"] for s, f in r["flows"].items()}))
    return out


def main(argv):
    if argv[:1] != ["rows"]:
        print(__doc__)
        return 2
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 1
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "rows.jsonl"
    done = set()
    if f.exists():
        good = [x for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {json.loads(x)["run"] for x in good}
        f.write_text("".join(x + "\n" for x in good))
    todo = [it for it in items(only) if it[0].name not in done]
    print(f"{len(todo)} runs to do ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            fd = FARM / r.get("campaign", "") / r["run"]
            if "error" not in r and r.get("run_folder_unchanged") and fd.is_dir() and fd.resolve().is_relative_to(FARM):
                shutil.rmtree(fd)
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
