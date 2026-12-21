#!/usr/bin/env python3
"""NOTE R-DET: tables and readings for the Results section from existing rows. Nothing frozen changes; no value chosen.

    rdet.py ep [--jobs N]    per-episode / per-start pass on the step-B rows (main + B4), no run folder read
                             -> scratchpad f6/rdet-ep.jsonl
    rdet.py loss [--jobs N]  random-loss runs (9, B4): frozen detector replayed in memory, state at every alarm start
                             -> scratchpad f6/rdet-loss.jsonl
    rdet.py report           R/det-tables.md, R/delays.csv, ../R-detection.md section bodies (printed)

Sources (read only): step-B rows (b3.STEPB; B4 rows.jsonl) through stepb_report.prep + gtl_fix.fix_flow (the corrected
GT-L, as paper_score.py); alarm spans F6/rows.jsonl (n6 = frozen); scored rows scratchpad f6/rows.jsonl (paper_score.py)
for every column of F6/tables.md section 1; base RTT scratchpad f6/sig-rtt.json (gt1.base_rtts, F6-SIG part C).

Definitions here (FLAG):
  episode classes (stepb_report.flow_score, rule default, window [a - 1 s, min(b, a + 2 s)]): 'onset' = an alarm start in
    the window; else 'on before' = an alarm span that started before a - 1 s and is still on at a; else 'later' = a start
    after the window inside [a, b]; else 'none'. 'already on at a' (item 4) = some span with start < a and end >= a, split
    by start before a - 1 s (not an onset detection) or in [a - 1 s, a) (an onset detection).
  episodes per stimulus window: GT-L episodes (a >= warm-up) of one flow with onset a in [start, end] of a stimulus window
    (row 'stimuli'); counted over (flow, window) pairs with at least one episode.
  false starts: starts not used by an episode and outside every GT-L episode (stepb_report.flow_score loop); rule C =
    GT-L code CLEAR at the start, rule O = any code.
  own GT-Q queue at a start: the start lies inside a forward GT-Q episode of the same flow (a standing busy run of the flow's
    own queue, its fq_codel sub-queue under FQ-CoDel; gtq.py); 'within 1 s' = overlapping [x - 1 s, x + 1 s]. Reference:
    others_cover / stim_cover = share of the flow's scored time in which another flow of the run is in a GT-L episode / inside
    a stimulus window. Expected counts 'at random times' = sum over false starts of the cover of their flow.
  gtq_cover = share of the flow's scored time inside a forward GT-Q episode (harmful ones: gtq_harm_cover).
  GT-Q episode 'gives a GT-L episode': a forward GT-Q episode (t0 >= warm-up) overlapping a corrected GT-L episode of the
    same flow (no tolerance).
"""
from __future__ import annotations

import csv
import json
import math
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
F6 = P1 / "F6"
sys.path[:0] = [str(F6), str(P1 / "D4"), str(P1.parent / "scoring-audit-2026-11-19")]
import f6report as R  # noqa: E402
import f6pass as FP  # noqa: E402  (sets the remaining paths)

SCR = R.SCR
EP_OUT = SCR / "rdet-ep.jsonl"
LOSS_OUT = SCR / "rdet-loss.jsonl"
B4 = P1.parent / "paper-v1-2026-11-26" / "B4"
SP = {}


def lists():
    """{(campaign, run): 'main' | 'B4'} as F6/tables.md, and the B4 items."""
    import b3
    rm = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    out = {}
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            if h["run"] not in rm and h.get("aqm") != "cake":
                out[(h["campaign"], h["run"])] = "main"
    b4 = {}
    for it in json.load(open(B4 / "runs.json")):
        k = (it["path"].rstrip("/").split("/")[-2], it["path"].rstrip("/").split("/")[-1])
        b4[k] = it
    rows = {(r["campaign"], r["run"]) for r in R.jl(SCR / "rows.jsonl") if "error" not in r}
    for k in b4:
        if k in rows:
            out.setdefault(k, "B4")
    return out, b4


def stepb_lines(keep):
    import b3
    for src in (b3.STEPB, B4 / "rows.jsonl"):
        for x in open(src):
            if x.strip() and '"error"' not in x[:300]:
                h = json.loads(x[:x.index(', "duration"')] + "}")
                if (h["campaign"], h["run"]) in keep:
                    yield x


def _init():
    for x in open(F6 / "rows.jsonl"):
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            SP[(r["campaign"], r["run"])] = r["spans"].get("n6", {})


# ------------------------------------------------------------------------------------------------ pass 1
def _ep(line):
    import stepb_report as S
    import gtl_fix as FX
    r = json.loads(line)
    S.prep(r)
    dur = r["duration"]
    sp_all = SP.get((r["campaign"], r["run"]), {})
    stim = [(float(s[0]), float(s[1]), s[2]) for s in r.get("stimuli") or []]
    out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "type": r.get("type"), "stim": stim, "flows": {}}
    fixed = {}
    for s, f in r["flows"].items():
        FX.fix_flow(f, S)
        fixed[s] = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
    for s, f in r["flows"].items():
        sp = [tuple(v[:2]) for v in (sp_all.get(s) or [])]
        starts = sorted(a for a, b in sp if a >= S.WARM)
        E = fixed[s]
        n = int(dur / S.GRID)
        code, inep = f["_code"], f["_inep"]
        eps, used = [], set()
        for a, b in E:
            lo, hi = a - S.PRE, min(b, a + S.POST)
            hit = next((x for x in starts if lo <= x <= hi), None)
            on_at_a = [x for x, y in sp if x < a and y >= a]
            if hit is not None:
                cls = "onset"
            elif any(x < lo and y >= a for x, y in sp):
                cls = "on before"
            elif any(hi < x <= b for x in starts):
                cls = "later"
            else:
                cls = "none"
            pre = "before a-1" if any(x < lo for x in on_at_a) else ("in [a-1,a)" if on_at_a else "off")
            used.update(z for z in starts if lo <= z <= hi)
            eps.append([round(a, 4), round(b, 4), cls, pre, None if hit is None else round(hit - a, 4)])
        fwd = [(e["t0"], e["t1"]) for e in f["gtq"] if e["dir"] == "forward"]
        fwd_e = [e for e in f["gtq"] if e["dir"] == "forward"]
        near = lambda x, w=1.0: [e for e in fwd_e if e["t0"] <= x + w and e["t1"] >= x - w]  # noqa: E731
        lo_t, hi_t = S.WARM, dur - S.SHUT
        cov = np.zeros(int((hi_t - lo_t) / 0.01) + 1, bool)                 # share of time inside a forward GT-Q episode
        covh = cov.copy()
        for e in fwd_e:
            i0, i1 = max(0, int((e["t0"] - lo_t) / 0.01)), min(len(cov), int((e["t1"] - lo_t) / 0.01) + 1)
            if i1 > i0:
                cov[i0:i1] = True
                if e.get("harm"):
                    covh[i0:i1] = True
        def cover(iv):
            c = np.zeros(len(cov), bool)
            for a0, b0 in iv:
                i0, i1 = max(0, int((a0 - lo_t) / 0.01)), min(len(c), int((b0 - lo_t) / 0.01) + 1)
                if i1 > i0:
                    c[i0:i1] = True
            return round(float(c.mean()), 4)
        oth_cov = cover([e for o, eo in fixed.items() if o != s for e in eo])
        stim_cov = cover([(s0, s1) for s0, s1, _ in stim])
        false = []
        for x in starts:
            if x in used:
                continue
            k = min(n - 1, int(x / S.GRID))
            if inep[k]:
                continue
            others = sorted(o for o, eo in fixed.items() if o != s and any(a <= x <= b for a, b in eo))
            prev = max((b for a, b in E if b <= x), default=None)
            nxt = min((a for a, b in E if a >= x), default=None)
            false.append({"t": round(x, 3), "code": int(code[k]), "own_q": bool(near(x, 0.0)), "own_q_harm": any(e.get("harm") for e in near(x, 0.0)), "own_q_1s": bool(near(x)),
                          "others_in_ep": others, "since_ep": None if prev is None else round(x - prev, 3),
                          "to_ep": None if nxt is None else round(nxt - x, 3), "in_stim": any(s0 <= x <= s1 for s0, s1, _ in stim)})
        allE = [(a, b) for a, b in f["gtl"]]
        gq = [(t0, t1) for t0, t1 in fwd if t0 >= S.WARM]
        gh = [(e["t0"], e["t1"]) for e in f["gtq"] if e["dir"] == "forward" and e["t0"] >= S.WARM and e.get("harm")]
        out["flows"][s] = {"ctrl": s == "sub-ctrl", "eps": eps, "false": false, "gtq_n": len(gq), "gtq_harm": len(gh),
                           "gtq_harm_nogtl": sum(1 for t0, t1 in gh if not any(a <= t1 and b >= t0 for a, b in allE)),
                           "gtq_nogtl": sum(1 for t0, t1 in gq if not any(a <= t1 and b >= t0 for a, b in allE)),
                           "n_starts": len(starts), "gtq_cover": round(float(cov.mean()), 4), "gtq_harm_cover": round(float(covh.mean()), 4),
                           "others_cover": oth_cov, "stim_cover": stim_cov}
    return out


def ep_w(line):
    try:
        return _ep(line)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line[:line.index(', "duration"')] + "}")["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def ep(jobs):
    keep, _ = lists()
    ls = list(stepb_lines(keep))
    print(len(ls), "runs", flush=True)
    with Pool(jobs, initializer=_init, maxtasksperchild=60) as p, EP_OUT.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(ep_w, ls), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if "error" in r or k % 100 == 0:
                print(k, r["run"], r.get("error", ""), r.get("tb", "")[-500:], flush=True)


# ------------------------------------------------------------------------------------------------ pass 2
def _loss(it):
    import stepb_report as S
    import gtl_fix as FX
    import det_eval as d
    import k5_contrib as K
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    from runpath import resolve
    line = it
    r = json.loads(line)
    S.prep(r)
    rd = resolve(str(FP.Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    B = FP.B
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        fl, how = FP.tick_frames(run, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    V.setup()
    G = FP.G
    stim = [(float(s[0]), float(s[1]), s[2]) for s in r.get("stimuli") or []]
    out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "ticks": how, "stim": stim,
           "sojourn": r.get("sojourn"), "flows": {}}
    ref = SP.get((r["campaign"], r["run"]), {})
    for s, df in fl.items():
        f = r["flows"].get(s)
        if f is None:
            continue
        FX.fix_flow(f, S)
        res = s3.run_cusum(df, V.LABEL, G, False)
        on = s5.on_spans(res, s3.THETA_ON)
        same = [round(a, 3) for a, _b, _o in on] == [round(v[0], 3) for v in ref.get(s, [])]
        t, Gs, sf = res["t"], res["G"], res["s_f"]
        F1 = df["F1"].to_numpy(float)
        lost = df["l"].to_numpy(float)
        z1 = np.where(np.isfinite(F1), sf["F1"] / s3.DELTA + s3.DELTA / 2, np.nan)
        fwd = [(e["t0"], e["t1"]) for e in f["gtq"] if e["dir"] == "forward"]
        E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
        st = []
        for a_, _b, _o in on:
            if a_ < S.WARM:
                continue
            k = int(np.searchsorted(t, a_))
            k = min(k, len(t) - 1)
            k0 = k
            while k0 > 0 and Gs[k0 - 1] > 0:
                k0 -= 1
            pos_l = 0.0
            gate_open = held = neg = 0
            f1 = f2 = 0.0
            for j in range(k0, k + 1):
                w = z1[max(0, j - 2):j + 1]
                gate = bool(np.isfinite(w).any() and np.nanmax(w) >= s3.DELTA / 2)
                gate_open += gate
                pl = min(max(0.0, sf["L"][j]), max(0.0, G / 4 - pos_l)) if gate else 0.0
                pos_l += pl
                f1 += max(0.0, sf["F1"][j])
                f2 += max(0.0, sf["F2"][j])
                raw = sf["F1"][j] + sf["F2"][j] + pl + min(0.0, sf["L"][j])
                if raw < 0:
                    neg += 1
                    held += j > 0 and Gs[j] >= Gs[j - 1]
            st.append({"t": round(float(a_), 3), "x1_ms": round(float(F1[k]), 3) if np.isfinite(F1[k]) else None,
                       "z1": round(float(z1[k]), 3) if np.isfinite(z1[k]) else None,
                       "z1_max_exc": round(float(np.nanmax(z1[k0:k + 1])), 3) if np.isfinite(z1[k0:k + 1]).any() else None,
                       "exc_s": round(float(t[k] - t[k0]), 3), "sum_F1": round(f1, 2), "sum_F2": round(f2, 2), "sum_Lpos": round(pos_l, 2),
                       "neg_ticks": neg, "held_share": round(held / neg, 3) if neg else None,
                       "gate_share": round(gate_open / (k - k0 + 1), 3), "lost_exc": float(np.nansum(lost[k0:k + 1])),
                       "own_q": any(t0 <= a_ <= t1 for t0, t1 in fwd), "own_q_1s": any(t0 <= a_ + 1 and t1 >= a_ - 1 for t0, t1 in fwd),
                       "in_ep": any(a - S.PRE <= a_ <= b for a, b in E), "in_stim": [tg for s0, s1, tg in stim if s0 <= a_ <= s1]})
        out["flows"][s] = {"ctrl": s == "sub-ctrl", "same_as_frozen": same, "starts": st, "gtq_fwd": len(fwd), "eps": len(E),
                           "lost_total": float(np.nansum(lost))}
    return out


def loss_w(it):
    try:
        return _loss(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(it[:it.index(', "duration"')] + "}")["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def loss(jobs):
    keep, b4 = lists()
    rl = {k for k, it in b4.items() if k in keep and keep[k] == "B4" and ("-nloss-" in k[1] or "-neglossh-" in k[1])}
    ls = list(stepb_lines(rl))
    print(len(ls), "runs", flush=True)
    with Pool(jobs, initializer=_init) as p, LOSS_OUT.open("w") as fh:
        for r in p.imap_unordered(loss_w, ls):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(r["run"], r.get("error", ""), r.get("tb", "")[-800:], flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    if a[0] == "report":
        import rdet_report
        rdet_report.main()
    else:
        {"ep": lambda: ep(jobs), "loss": lambda: loss(jobs)}[a[0]]()
