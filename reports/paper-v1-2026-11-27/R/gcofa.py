#!/usr/bin/env python3
"""Diagnostic (user 2026-12-01): why "GCC overuse + our hold" starts many false alarms, and what candidate activation
filters would remove. Reading only; a handful of runs; NOTHING is selected here (any filter value must be fixed on an
independent calibration split before evaluation).

For every activation of the alternative (start of an alternative alarm span = a GCC overuse start, gco/det.jsonl):
  class     'onset' = start inside [a - 0.5 s, b] of a GT-L period (the rule's window), 'FA CLEAR' = start in a CLEAR
            cell outside every window (rule C false alarm), 'other' = otherwise (ambiguous / no-data cells)
  gcc_dur   duration of the GCC overuse span that activated it (s)
  hold      our hold condition at the activation tick (z(F1) >= delta/2 or z(F4) >= delta/2 or a loss within T_clear)
  z1        z(F1) proxy: s_f["F1"] / delta + delta / 2 at that tick
  kf_ago    time since the flow's last keyframe was sent (s), sender frames log
Candidate filters (evaluated on these runs only, for the mechanism): A = activate only if `hold`; B(x) = only if the
overuse span lasts >= x (activation delayed by x); K(w) = not within w after a keyframe send.

    gcofa.py   -> R/gcc-ourhold-full/fa-diagnostic.md, fa-diagnostic.csv
"""
import csv
import json
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfgscore as C  # noqa: E402
import gcchold as GH  # noqa: E402
import rnew as RN  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = HERE / "gcc-ourhold-full"
FAMS = {"legacy setup": 2, "bitrate": 2, "share s": 2, "calm / share s / load U": 3, "sburst (surge on one bottleneck)": 2,
        "hhier (two-level hierarchy)": 1, "join (viewers joining)": 1, "teacup replication": 1}


def flows_truth(it, run, S):
    import gtl_fix as FX
    line = RN._LINES.get((it["campaign"], it["run"]))
    if line is None:
        return RN._truth_from_folder(run, S)
    r = json.loads(line)
    S.prep(r)
    out = {}
    for s, f in r["flows"].items():
        if s != "sub-ctrl":
            FX.fix_flow(f, S)
            out[s] = f
    return out


def one(it, alt, gcc):
    import det_eval as d
    import f6pass as F
    import pandas as pd
    import r2
    import shadow_v2_step3 as s3
    import shadow_v3_n6 as N6
    import stepb_report as S
    rd = C.rpath(it["rel"])
    F.B.b3.TMP_ROOT = C.mkdir(CR / "gcofa" / "ticks")
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    rows = []
    try:
        F.B.b3.patch_ticks(tmp)
        C.use_fresh_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        F.tick_frames(run, tmp)
        files = N6.tick_files(run)
        N6.setup()
        truth = flows_truth(it, run, S)
        for s, f in files.items():
            if s not in truth or s not in alt:
                continue
            df = s3.load_flow(f)
            r = s3.run_cusum(df, N6.LABEL, N6.G_REF, False)
            t, sf, srtt, lost = r["t"], r["s_f"], r["srtt"], df.l.to_numpy()
            loss_t = t[lost > 0]
            fr = pd.read_csv(run.sender_file(s, "frames"), usecols=["keyframe", "send_us"])
            kf = np.sort(np.array([run.t_unix_us(x) for x in fr.loc[fr.keyframe == 1, "send_us"]]))
            tf = truth[s]
            code = tf["_code"]
            eps = sorted((a, b) for a, b in tf["gtl"] if a >= S.WARM)
            gd = {round(a, 3): b - a for a, b in gcc.get(s, [])}
            for a, _b in alt[s]:
                if a < S.WARM:
                    continue
                k = min(len(t) - 1, int(np.searchsorted(t, a)))
                tc = max(0.3, 2 * (srtt[k] / 1000 if np.isfinite(srtt[k]) else 0.0))
                hold = bool(r["armed"] is not None and k >= r["armed"] and
                            (sf["F1"][k] >= 0 or sf["F4"][k] >= 0 or ((loss_t <= a) & (loss_t >= a - tc)).any()))
                inwin = any(p - 0.5 <= a <= q for p, q in eps)
                ci = min(len(code) - 1, int(a / S.GRID))
                cls = "onset" if inwin else ("FA CLEAR" if code[ci] == S.CLEAR else "other")
                j = np.searchsorted(kf, a, side="right") - 1
                rows.append({"run": it["run"], "flow": s, "t": round(a, 3), "class": cls,
                             "gcc_dur": round(gd.get(round(a, 3), np.nan), 3), "hold": hold,
                             "z1": round(sf["F1"][k] / s3.DELTA + s3.DELTA / 2, 2) if r["armed"] is not None and k >= r["armed"] else None,
                             "kf_ago": round(a - kf[j], 3) if j >= 0 else None})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rows


def main():
    RN.OUT = RN.W.OUT = CR
    import d4score
    d4score.SCR = CR / "d4"
    RN._LINES = RN.stepb_lines()
    SP = RN.spans_new()
    det = {(r["campaign"], r["run"]): r for r in C.jl(CR / "gco" / "det.jsonl") if "error" not in r}
    lst = [r for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["D"] == "True"]
    pick, n = [], defaultdict(int)
    for r in lst:
        if r["family"] in FAMS and n[r["family"]] < FAMS[r["family"]] and "-pfifo" in r["run"] and (r["campaign"], r["run"]) in det:
            pick.append(r)
            n[r["family"]] += 1
    rows = []
    for r in pick:
        k = (r["campaign"], r["run"])
        it = {"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}"}
        g = {s: GH.hold(v, 0.0) for s, v in SP[k]["D2-gcc"].items()}
        rr = one(it, det[k]["alt_spans"], g)
        for x in rr:
            x["family"] = r["family"]
        rows += rr
        print(r["run"], len(rr), flush=True)
    with open(OUT / "fa-diagnostic.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    report(rows, pick)


def report(rows, pick):
    def share(sel, cond):
        return f"{sum(1 for x in sel if cond(x))}/{len(sel)} ({100 * sum(1 for x in sel if cond(x)) / max(1, len(sel)):.0f} %)"
    on = [x for x in rows if x["class"] == "onset"]
    fa = [x for x in rows if x["class"] == "FA CLEAR"]
    q = lambda v, p: f"{np.percentile([x for x in v if x is not None and np.isfinite(x)], p):.3f}" if v else "-"  # noqa: E731
    L = ["# Why GCC overuse + our hold starts many false alarms (diagnostic, a handful of runs)", "",
         "R/gcofa.py; data R/gcc-ourhold-full/fa-diagnostic.csv. Mechanism only: no filter value is chosen on these runs.", "",
         "Runs: " + ", ".join(f"{r['run']} ({r['family']})" for r in pick) + ".", "",
         f"Activations of the alternative: {len(rows)}; at a congestion onset (inside a GT-L window): {len(on)}; false alarm in CLEAR: "
         f"{len(fa)}; other (ambiguous / no data): {len(rows) - len(on) - len(fa)}.", "",
         "| feature | onset activations | false-alarm activations (CLEAR) |", "|---|---|---|",
         f"| GCC overuse span duration p10 / p50 / p90 s | {q([x['gcc_dur'] for x in on], 10)} / {q([x['gcc_dur'] for x in on], 50)} / "
         f"{q([x['gcc_dur'] for x in on], 90)} | {q([x['gcc_dur'] for x in fa], 10)} / {q([x['gcc_dur'] for x in fa], 50)} / {q([x['gcc_dur'] for x in fa], 90)} |",
         f"| our hold condition true at activation | {share(on, lambda x: x['hold'])} | {share(fa, lambda x: x['hold'])} |",
         f"| z(F1) at activation p50 / p90 | {q([x['z1'] for x in on], 50)} / {q([x['z1'] for x in on], 90)} | {q([x['z1'] for x in fa], 50)} / {q([x['z1'] for x in fa], 90)} |",
         f"| time since the last keyframe send p50 s | {q([x['kf_ago'] for x in on], 50)} | {q([x['kf_ago'] for x in fa], 50)} |",
         f"| within 0.2 s after a keyframe send | {share(on, lambda x: x['kf_ago'] is not None and x['kf_ago'] <= 0.2)} | "
         f"{share(fa, lambda x: x['kf_ago'] is not None and x['kf_ago'] <= 0.2)} |", "",
         "## What candidate activation filters would remove (these runs only)", "",
         "| filter | false-alarm activations removed | onset activations removed or delayed | note |", "|---|---|---|---|",
         f"| A: activate only if our hold condition holds | {share(fa, lambda x: not x['hold'])} | {share(on, lambda x: not x['hold'])} | "
         "removed onsets are not lost for good: a later GCC overuse in the same period may still activate |"]
    for xs in (0.033, 0.1, 0.2, 0.3):
        L.append(f"| B: overuse span >= {int(xs * 1000)} ms (activation delayed by {int(xs * 1000)} ms) | "
                 f"{share(fa, lambda x: not (x['gcc_dur'] >= xs))} | {share(on, lambda x: not (x['gcc_dur'] >= xs))} removed, all others delayed "
                 f"{int(xs * 1000)} ms | |")
    for w in (0.1, 0.2):
        L.append(f"| K: not within {int(w * 1000)} ms after a keyframe send | {share(fa, lambda x: x['kf_ago'] is not None and x['kf_ago'] <= w)} | "
                 f"{share(on, lambda x: x['kf_ago'] is not None and x['kf_ago'] <= w)} | |")
    L.append(f"| A and B 100 ms | {share(fa, lambda x: not x['hold'] or not (x['gcc_dur'] >= 0.1))} | "
             f"{share(on, lambda x: not x['hold'] or not (x['gcc_dur'] >= 0.1))} | |")
    by = defaultdict(lambda: [0, 0, 0])
    for x in rows:
        b = by[x["family"]]
        b[0] += x["class"] == "FA CLEAR"
        b[1] += x["class"] == "FA CLEAR" and not x["hold"]
        b[2] += x["class"] == "onset"
    L += ["", "## By family", "", "| family | FA activations | of which hold false (removed by A) | onset activations |", "|---|---|---|---|"] + \
         [f"| {k} | {v[0]} | {v[1]} | {v[2]} |" for k, v in sorted(by.items())]
    (OUT / "fa-diagnostic.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
