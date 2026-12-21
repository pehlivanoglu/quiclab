#!/usr/bin/env python3
"""Stress columns (user 2026-11-20; POST-HOC; frozen detector and readers, no change):
  - sstress (v3 M9, K3 M m9; single bottleneck): the u = 2.0 bursts split by burst length (0.2-0.5 s / 2 s / 5 s), next
    to the in-level u = 1.3 bursts of the same runs;
  - smild (K2 T3, u 1.05 / 1.10 / 1.15; single bottleneck): long episodes (d > 10 s) vs d <= 10 s, by u. smild d is
    drawn, not set: with p 0.15 from U(10, 20), else from U(1, 4), independent of u (scripts/v4_suite.py:582).

    stress.py rows [--jobs 2]   -> stress/rows.jsonl   (frozen v2-owd spans + GT-L episodes per run)
    stress.py report            -> stress.md

Detector, per planned stimulus window: the GT-L (GT3 source B) episodes of every client that start in [start, end +
1 s]; detected = an alarm start of that client in [t_on - PRE_ONSET_LEAD_S, min(t_end, t_on + 2 s)] (the frozen 2 s
rule, gt_score_v2); recall = detected / episodes, delay = alarm start - t_on (>= 0) of the detected ones; alarm-on
recall = the client's alarm is on at some time in [t_on, t_on + 2 s] (an alarm already on counts; the start-based
recall misses episodes that begin while the alarm is still on, frequent inside long windows); window hit = at
least one client's alarm starts in [start, end + 2 s]. Grouping (K3 / K2 runs with per-read rows, factor/rows.jsonl):
the reads made during episodes of that class; these are single-leaf runs, so the informative number is the false-split
rate FN / (TP + FN) and the share of reads with a false split (pair P there only says the starting output was kept).
Alignment: whole-run (the factor rows). Farm for the detector outside quiclab (/home/ubuntu/a5-farm-tmp/stress),
deleted per run after its row is written.
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import campaign_dir, resolve, run_dir  # noqa: E402,F401  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402

FARM = Path("/home/ubuntu/a5-farm-tmp/stress")
OUT = HERE / "stress"
CAMPS = {"v3": "2026-11-14_1818_v3", "K2": "2026-11-16_0105_v4-K2", "K3": "2026-11-16_0105_v4-K3"}


def runs():
    R = [json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()]
    return [run_dir(CAMPS[r["campaign"]], r["run"]) for r in R
            if r["campaign"] in CAMPS and ("-sstress-" in r["run"] or "-smild-" in r["run"])]


def _worker(rd):
    import det_eval as d
    import gt3
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    starts, spans = {}, {}
    for s, df in r2.flows(run).items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
        sp = [(a, b) for a, b, _ in s5.on_spans(r, s3.THETA_ON)]
        spans[s] = sp
        starts[s] = [a for a, _ in sp if a >= d.WARMUP_S]
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    stim = list(csv.DictReader(open(rd / "v3-stimuli.csv")))
    wins = []
    for x in stim:
        a, b = float(x["start"]), float(x["end"])
        eps, det, lat, aon = 0, 0, [], 0
        for s, (E, _) in view.items():
            al = starts.get(s, [])
            for t_on, t_end in E:
                if not (a <= t_on <= b + 1.0) or t_on < d.WARMUP_S:
                    continue
                eps += 1
                aon += any(lo <= t_on + 2.0 and hi >= t_on for lo, hi in spans.get(s, []))
                hit = next((z for z in al if t_on - d.PRE_ONSET_LEAD_S <= z <= min(t_end, t_on + 2.0)), None)
                if hit is not None:
                    det += 1
                    lat.append(max(0.0, hit - t_on))
        any_hit = any(a <= z <= b + 2.0 for al in starts.values() for z in al)
        wins.append({"start": a, "end": b, "u": float(x["u_nominal"]), "d": float(x["d"]), "eps": eps, "det": det,
                     "lat": lat, "hit": any_hit, "aon": aon})
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    shutil.rmtree(fd, ignore_errors=True)
    return {"run": rd.name, "campaign": rd.parent.name, "windows": wins}


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def cmd_rows(jobs):
    OUT.mkdir(exist_ok=True)
    f = OUT / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x} \
        if f.exists() else set()
    todo = [r for r in runs() if r.name not in done]
    print(f"{len(todo)} runs", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=1) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)
    return 0


def sclass(w):
    if "sstress" in w["run"]:
        if w["u"] >= 2.0:
            return f"u 2.0, d {'0.2-0.5' if w['d'] <= 0.5 else '2' if w['d'] <= 2 else '5'} s"
        return f"u {w['u']:g} (in level), d {w['d']:g} s"
    return f"u {w['u']:.2f}, {'d > 10 s' if w['d'] > 10 else 'd <= 10 s'}"


def cmd_report():
    sys.path.insert(0, str(HERE))
    import factor_report as F
    R = [json.loads(x) for x in (OUT / "rows.jsonl").read_text().splitlines() if x.strip()]
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    det = defaultdict(lambda: {"runs": set(), "w": 0, "eps": 0, "det": 0, "lat": [], "hit": 0, "aon": 0})
    for r in R:
        if "error" in r:
            continue
        blk = "sstress" if "sstress" in r["run"] else "smild"
        aqm = r["run"].rsplit("-", 2)[1]
        for w in r["windows"]:
            w = dict(w, run=r["run"])
            for key in ((blk, sclass(w), aqm), (blk, sclass(w), "all")):
                a = det[key]
                a["runs"].add(r["run"])
                a["w"] += 1
                a["eps"] += w["eps"]
                a["det"] += w["det"]
                a["lat"] += w["lat"]
                a["hit"] += w["hit"]
                a["aon"] += w.get("aon", 0)
    # grouping from factor rows
    G = defaultdict(lambda: {"runs": set(), "P": np.zeros(5), "reads": 0, "fsreads": 0})
    for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines():
        r = json.loads(x)
        if "error" in r or not ("-sstress-" in r["run"] or "-smild-" in r["run"]):
            continue
        blk = "sstress" if "sstress" in r["run"] else "smild"
        per, eps, _ = F.run_events(r)
        for name in ("NPR-B", "NPR-A", "SETS-v1.1"):
            for ev in per[name]:
                if ev["ep"] is None:
                    continue
                e = eps[ev["ep"]]
                w = {"run": r["run"], "u": e["u"] or 0.0, "d": e["d"]}
                g = G[(blk, sclass(w), name)]
                g["runs"].add(r["run"])
                g["P"] += ev["P"]
                g["reads"] += 1
                g["fsreads"] += ev["P"][2] > 0
    used = {r["run"] for r in R}
    L = ["# Stress columns: sstress by burst length, smild long vs short by u (POST-HOC; frozen detector and readers)\n",
         f"Client disconnects (standing rule): {len(used & lost)} of {len(used)} runs had a client whose connection "
         "ended early.\n", "Few-runs notice: 8 sstress runs (v3 and K3, codel / pfifo, 2 seeds), 12 smild runs (K2, 3 "
         "levels x codel / pfifo x 2 seeds); per-AQM rows rest on 2-4 runs.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    for blk, title in (("sstress", "sstress (M9 / m9)"), ("smild", "smild (T3)")):
        L.append(f"## {title}: detector\n")
        L.append("| class | AQM | runs | windows | windows with an alarm | GT-L episodes | GT-L recall (2 s) | alarm-on recall | "
                 "delay p50 / p90 ms |")
        L.append("|---" * 9 + "|")
        for key in sorted(k for k in det if k[0] == blk):
            a = det[key]
            lat = a["lat"]
            L.append(f"| {key[1]} | {key[2]} | {len(a['runs'])} | {a['w']} | {a['hit'] / a['w']:.2f} | {a['eps']} | "
                     f"{a['det'] / a['eps'] if a['eps'] else float('nan'):.3f} | "
                     f"{a['aon'] / a['eps'] if a['eps'] else float('nan'):.3f} | "
                     f"{(f'{np.percentile(lat, 50) * 1e3:.0f} / {np.percentile(lat, 90) * 1e3:.0f}') if lat else '-'} |")
        L.append("")
        L.append(f"## {title}: grouping (single bottleneck: false splits are the informative number)\n")
        L.append("| class | candidate | runs | reads in episodes of the class | false-split rate | reads with a false split |"
                 " pair P |")
        L.append("|---" * 7 + "|")
        for key in sorted(k for k in G if k[0] == blk):
            g = G[key]
            P = g["P"]
            L.append(f"| {key[1]} | {key[2]} | {len(g['runs'])} | {g['reads']} | "
                     f"{P[2] / (P[0] + P[2]) if P[0] + P[2] else float('nan'):.3f} | {g['fsreads'] / g['reads']:.2f} | "
                     f"{F.f3(F.pP(P))} |")
        L.append("")
    L.append("v3 sstress runs have no per-read grouping rows (not in the A.4 sets); their grouping columns come from the "
             "K3 runs only. Nearest in-scope cells for comparison: 5a (a5-report.md) and single-leaf.md.\n")
    (HERE / "stress.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        sys.exit(cmd_rows(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2))
    if a[:1] == ["report"]:
        sys.exit(cmd_report())
    print(__doc__)
