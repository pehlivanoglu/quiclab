#!/usr/bin/env python3
"""K5 additions (user 2026-11-21, after the item 1 report). Numbers only, no thresholds chosen.

    k5_extra.py rows [--jobs N]   -> extra/rows.jsonl     (K5 runs incl. re-runs, gate runs, reference cells)
    k5_extra.py gate              -> gate/rows.jsonl      (k5_contrib._worker on the gate runs: sub-d, 6 b)
    k5_extra.py report            -> extra-report.md

6 a  Congestion controller's first reduction after an alarm start, with the reduction counted only when the rate falls
     below (1 - f) x its value at the alarm start, f = 0 (the K5 report's rule), 5, 10 and 20 % side by side (BBR
     bw_est_bps, Copa pacing_bps, cc.csv). "No reduction" = none before that alarm episode ends (as the K5 report).
A    Adaptation (adapt.csv: estimate_bps, target_bps, scale), per controller x AQM, adaptation-on runs:
     - calm time = after warm-up, before shut-down, outside every forward GT-Q collar [t0 - W, t1 + d_obs + W] of the
       client (GT-Q truth regenerated with gtq.score, default parameters, in a farm outside quiclab): share of calm
       time with scale < 1, scale p50 / p10 / min (time-weighted), estimate / nominal (nominal = the client's rendition,
       topology rate_kbps) p5 / p50 / p95, per client bitrate;
     - per forward GT-Q episode: GT-Q onset t0 -> first adapt row with scale below its value at t0 (none before t1 =
       no cut), lowest scale in [t0, t1], share of [t0, t1] at the floor (scale <= adapt_floor), t1 -> first row with
       scale back at 1 (none before the run's end = censored);
     - Copa: per run, the longest t1 -> back-at-1 time and the share of post-episode calm time below 1 (all Copa
       adaptation runs listed, sorted).
     Check: scale = clamp(x * estimate / nominal, floor, 1) row by row (rows with a fresh estimate), share matching.
Nothing is written in a run folder (farm /home/ubuntu/a5-farm-tmp/k5extra, deleted per run).
"""
from __future__ import annotations

import csv
import json
import math
import os
import shutil
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault("K5_FARM", "/home/ubuntu/a5-farm-tmp/k5gate")
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import k5_contrib as K  # noqa: E402

ROOT = HERE.parents[1]
FARM = Path("/home/ubuntu/a5-farm-tmp/k5extra")
CAMPS = ("2026-11-19_2213_v4-K5", "2026-11-20_2211_v4-K5-rerun")
FRACS = (0.0, 0.05, 0.10, 0.20)
FLAGGED = {"v4-G1-hhier-bbr-b1000-on-red-r2", "v4-G1-hhier-copa-b1000-on-red-r2", "v4-G2-hhier-copa-b1000-off-red-r2"}


def runs():
    out = []
    for c in CAMPS:
        cd = K.campaign_dir(c)
        for p in sorted(cd.iterdir()):
            if not (p.is_dir() and p.name.startswith("v4-") and (p / "v3-checks.json").exists()):
                continue
            if c == CAMPS[0] and p.name in FLAGGED:
                continue                       # the re-runs are the main rows (user 2026-11-20)
            out.append(p)
    out += K.runs_of("ref")
    return out


def tw_quantiles(t, v, lo, hi, mask_fn):
    """time-weighted samples of a step series v(t) over [lo, hi] restricted by mask_fn(t) (100 ms grid)"""
    g = np.arange(lo, hi, 0.1)
    if not len(g):
        return np.array([])
    g = g[mask_fn(g)]
    i = np.searchsorted(t, g, side="right") - 1
    ok = i >= 0
    return v[i[ok]]


def first_cut(ts, vs, a, b, frac):
    i = int(np.searchsorted(ts, a, side="right")) - 1
    if i < 0:
        return None
    lim = (1 - frac) * vs[i] if frac else vs[i]
    j = i + 1
    while j < len(ts) and ts[j] <= b:
        if vs[j] < lim:
            return ts[j] - a
        j += 1
    return None


def _worker(rd: Path) -> dict:
    import yaml

    import det_eval as d
    import gtq
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    run = d.Run(fd)
    topo = yaml.safe_load((fd / "topology.yaml").read_text())
    pub = next(iter(topo["publishers"].values()))
    x, floor = pub.get("adapt_x") or 0.0, pub.get("adapt_floor") or 0.0
    dur = run.duration
    # alarm spans of the frozen detector: from the K5 / ref rows (same code), else recomputed
    spans = ALARMS.get(rd.name)
    out = {"run": rd.name, "campaign": rd.parent.name, "adapt": bool(x), "adapt_x": x, "adapt_floor": floor,
           "cc_cut": {}, "clients": {}}
    gq = defaultdict(list)
    if x:
        if not (fd / "truth" / "gtq.csv").exists() and not (fd / "truth" / "gtq-status.csv").exists():
            gtq.score(fd)
        if (fd / "truth" / "gtq.csv").exists():
            for e in d.rows(fd / "truth" / "gtq.csv"):
                if e["direction"] == "forward":
                    gq[e["flow"]].append((float(e["t0"]), float(e["t1"]), float(e["W_ms"]) / 1e3,
                                          float(e["d_obs_ms"] or 0) / 1e3))
    pubdir = fd / "publishers" / "pub"
    for s in run.subs:
        if s == "sub-ctrl":
            continue
        c = {}
        ccf = pubdir / f"{s}-cc.csv"
        if ccf.exists() and spans is not None:
            cc = list(csv.DictReader(open(ccf)))
            if cc:
                ct = np.array([run.t_unix_us(float(r["t_us"])) for r in cc])
                col = "bw_est_bps" if cc[0]["cc"] == "bbr" else "pacing_bps"
                cv = np.array([float(r[col] or 0) for r in cc])
                cuts = {str(f): [] for f in FRACS}
                for a, b in spans.get(s, []):
                    if a < d.WARMUP_S:
                        continue
                    for f in FRACS:
                        cuts[str(f)].append(first_cut(ct, cv, a, b, f))
                out["cc_cut"][s] = {"cc": cc[0]["cc"], "cuts": cuts}
        adf = pubdir / f"{s}-adapt.csv"
        if x and adf.exists():
            ad = list(csv.DictReader(open(adf)))
            at = np.array([run.t_unix_us(float(r["t_us"])) for r in ad])
            sc = np.array([float(r["scale"]) for r in ad])
            est = np.array([float(r["estimate_bps"]) for r in ad])
            nom = float(topo["subscribers"][s]["rate_kbps"]) * 1000
            pred = np.clip(x * est / nom, floor, 1.0)
            fresh = est > 0
            chk = float(np.mean(np.abs(pred[fresh] - sc[fresh]) < 1e-3)) if fresh.any() else None
            eps = gq.get(s, [])
            col = [(t0 - W, t1 + dobs + W) for t0, t1, W, dobs in eps]
            lo, hi = d.WARMUP_S, dur - d.SHUTDOWN_S
            calm = lambda g: ~np.array([any(a <= t <= b for a, b in col) for t in g], bool) if col else np.ones(len(g), bool)  # noqa: E731
            cs = tw_quantiles(at, sc, lo, hi, calm)
            ce = tw_quantiles(at, est / nom, lo, hi, calm)
            per = []
            for t0, t1, W, dobs in eps:
                if t0 < lo:
                    continue
                i0 = int(np.searchsorted(at, t0, side="right")) - 1
                if i0 < 0:
                    continue
                v0 = sc[i0]
                j = np.flatnonzero((at > t0) & (at <= t1) & (sc < v0 - 1e-9))
                inside = tw_quantiles(at, sc, t0, t1, lambda g: np.ones(len(g), bool))
                k = np.flatnonzero((at >= t1) & (sc >= 1 - 1e-9))
                per.append({"t0": t0, "t1": t1, "cut_s": float(at[j[0]] - t0) if len(j) else None,
                            "min_scale": float(min([v0, *sc[(at > t0) & (at <= t1)]])),
                            "floor_share": float(np.mean(inside <= floor + 1e-9)) if len(inside) else 0.0,
                            "back1_s": float(at[k[0]] - t1) if len(k) else None,
                            "back1_censor_s": float(dur - t1)})
            post_calm = []          # calm time after an episode end, before the next collar
            c.update({"nominal_bps": nom, "scale_check": chk, "calm_s": float(len(cs) * 0.1),
                      "calm_below1": float(np.mean(cs < 1 - 1e-9)) if len(cs) else None,
                      "calm_scale_p": [float(np.percentile(cs, q)) for q in (50, 10)] + [float(cs.min())] if len(cs) else None,
                      "calm_est_nom_p": [float(np.percentile(ce, q)) for q in (5, 50, 95)] if len(ce) else None,
                      "episodes": per})
            del post_calm
        out["clients"][s] = c
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["run_folder_unchanged"] = True
    return out


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


ALARMS: dict = {}


def load_alarms():
    for sub in ("k5", "k5rerun", "ref"):
        for x in (HERE / sub / "rows.jsonl").read_text().splitlines():
            if x.strip():
                r = json.loads(x)
                if "alarm_spans" in r:
                    ALARMS[r["run"]] = r["alarm_spans"]


def cmd_rows(jobs):
    load_alarms()
    rs = runs()
    (HERE / "extra").mkdir(exist_ok=True)
    f = HERE / "extra" / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} \
        if f.exists() else set()
    todo = [r for r in rs if r.name not in done]
    print(f"{len(todo)} runs ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            fd = FARM / r.get("campaign", "") / r["run"]
            if "error" not in r and fd.is_dir() and fd.resolve().is_relative_to(FARM):
                shutil.rmtree(fd)
            print(f"  {i}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


def cmd_gate():
    cd = K.campaign_dir(CAMPS[0])
    gates = sorted(p for p in cd.iterdir() if p.is_dir() and "-GATE-" in p.name)
    (HERE / "gate").mkdir(exist_ok=True)
    f = HERE / "gate" / "rows.jsonl"
    with f.open("w") as fh:
        for rd in gates:
            r = K.worker((rd, "gate"))
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            fd = K.FARM_BASE / "gate" / "farm" / rd.parent.name / rd.name
            if "error" not in r and fd.is_dir() and str(fd).startswith("/home/ubuntu/a5-farm-tmp/"):
                shutil.rmtree(fd)
            print(rd.name, r.get("error", "ok"), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        cmd_rows(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
    elif a[:1] == ["gate"]:
        cmd_gate()
    elif a[:1] == ["report"]:
        import k5_extra_report
        k5_extra_report.main()
    else:
        print(__doc__)
