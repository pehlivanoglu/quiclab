#!/usr/bin/env python3
"""5c worked detector runs (user 2026-11-20): for the weakest 5a cells, per client what the frozen detector (v2-owd)
did against GT-L (GT3 source B, 2 s rule). Read-only; farm outside quiclab (/home/ubuntu/a5-farm-tmp/worked, deleted).

    a5_worked.py RUN [RUN ...]   -> a5-worked.md

Per client: join / leave time (grouping_adapter.sessions_of), GT-L episodes after warm-up, detected (alarm start in
[t_on - lead, min(t_end, t_on + 2 s)]), missed split by what the alarm did: "alarm already on" (an alarm span covers
t_on), "alarm later" (first alarm start after the window but inside the episode), "no alarm in the episode"; false
alarms = alarm starts in GT-L CLEAR time; first 8 episodes and first 8 false alarms listed with times.
"""
import shutil
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import campaign_dir, resolve, run_dir  # noqa: E402,F401  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402

FARM = Path("/home/ubuntu/a5-farm-tmp/worked")
CAMPS = ("2026-11-14_1818_v3", "2026-11-16_0105_v4-K1", "2026-11-16_0105_v4-K2", "2026-11-16_0105_v4-K3")


def one(name):
    import numpy as np
    import det_eval as d
    import grouping_adapter as ga
    import gt3
    import gt_bands
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    from gt_score import GRID_S, RANK
    rd = next(run_dir(c, name) for c in CAMPS if run_dir(c, name).is_dir())
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    spans = {}
    for s, df in r2.flows(run).items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
        spans[s] = [(a, b) for a, b, _ in s5.on_spans(r, s3.THETA_ON)]
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    sess = ga.sessions_of(run)
    L = [f"## {name}\n", "| client | join / leave s | GT-L episodes | detected | missed: alarm already on / alarm later / "
         "no alarm | false alarms (clear time) | first episodes (t_on: outcome, delay ms) | first false alarms s |",
         "|---" * 8 + "|"]
    tot = [0] * 6
    for s in sorted(view):
        if s == "sub-ctrl":
            continue
        E, code = view[s]
        sp = spans.get(s, [])
        st = [a for a, _ in sp if a >= d.WARMUP_S]
        n = det = on = later = none = 0
        shown = []
        for t_on, t_end in E:
            if t_on < d.WARMUP_S:
                continue
            n += 1
            hit = next((z for z in st if t_on - d.PRE_ONSET_LEAD_S <= z <= min(t_end, t_on + 2.0)), None)
            if hit is not None:
                det += 1
                out = f"hit {max(0, hit - t_on) * 1e3:.0f}"
            elif any(a <= t_on <= b for a, b in sp):
                on += 1
                out = "on already"
            elif any(t_on + 2.0 < z <= t_end for z in st):
                later += 1
                out = "later"
            else:
                none += 1
                out = "none"
            if len(shown) < 8:
                shown.append(f"{t_on:.1f}: {out}")
        cells = code[int(d.WARMUP_S / GRID_S):]
        fa = [z for z in st if 0 <= int(z / GRID_S) < len(code) and code[int(z / GRID_S)] == RANK[gt_bands.CLEAR]]
        j, lv = sess.get(s, (0.0, None))
        tot = [a + b for a, b in zip(tot, (n, det, on, later, none, len(fa)))]
        L.append(f"| {s} | {j:.1f} / {'-' if lv is None else f'{lv:.1f}'} | {n} | {det} | {on} / {later} / {none} | "
                 f"{len(fa)} | {'; '.join(shown) or '-'} | {', '.join(f'{z:.1f}' for z in fa[:8]) or '-'} |")
    L.append(f"| all | | {tot[0]} | {tot[1]} | {tot[2]} / {tot[3]} / {tot[4]} | {tot[5]} | | |")
    L.append("")
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    shutil.rmtree(fd, ignore_errors=True)
    return L


def main(names):
    L = ["# 5c: worked detector runs, weakest 5a cells (frozen v2-owd vs GT-L, 2 s rule; read-only)\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    for n in names:
        L += one(n)
    (HERE / "a5-worked.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1:])
