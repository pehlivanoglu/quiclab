#!/usr/bin/env python3
"""GCC adaptive hold and persistence ablation (user request 2026-12-01). Diagnostic; existing testbed runs only;
no detector implementation, previous result or paper file is changed. One core.

Variants (all share GCC's unchanged overuse spans as the ONLY activation, except "ours"):
  gcc            GCC overuse spans as scored in the current tables (r2.py:213-220, gcc.py:206-217; detpass-2026-11-21
                 rows, then rescore/detbase.jsonl via rnew.spans_new).
  gcc+h1, +h3    fixed hold (R/gcchold.py `hold`): (a, b) -> (a, b + H), overlapping spans merged.
  gcc+rec(d,T)   recovery-based hold. Delay observations = the per-ACK one-way delays GCC itself uses
                 (publishers/<pub>/<sub>-acks.csv: sent_mono_us, owd_us; arrival = sent + owd, as r2.d2).
                 Bins of 50 ms: m_j = median OWD of the ACKs arriving in bin j (no ACK -> no value).
                 Baseline b_j = min of m over the bins of the last 10 s in which the alarm was OFF (a min filter, as a
                 base-delay estimate); while the alarm is ON the baseline is frozen at its value when the alarm came on.
                 Elevated_j = m_j > b_j + d (a bin without ACKs keeps the previous elevated flag).
                 Alarm ON at the start of a GCC overuse span. Alarm OFF at the end of the first bin j that is after
                 the last overuse span's end and such that the bins of the preceding T seconds are all not elevated.
                 Long elevated delay: the alarm stays on as long as the delay stays above the frozen baseline + d,
                 i.e. until run end if the delay never comes back (a route or baseline change would hold it for good;
                 counted as 'open at run end'). Grid: d in {5, 15} ms x T in {0.3, 1.0} s (d 5 / T 1.0 = conservative,
                 d 15 / T 0.3 = responsive). Values set before scoring; none selected afterwards.
  gcc+ourhold    GCC activation with our detector's persistence logic (scripts/shadow_v2_step3.py:268-271 hold rule,
                 shadow_v2_step5.py:44-63 off rule), per 33 ms tick of our detector's tick files:
                   hold_k = z(F1)_k >= delta/2 or z(F4)_k >= delta/2 or a loss within T_clear (exact condition of
                            step3.py:270; z >= delta/2 <=> s_f >= 0, step3.py:225, from run_cusum's returned s_f);
                   alarm ON at the start of a GCC overuse span; it stays on while GCC is overusing or hold_k holds;
                   OFF after T_clear = max(0.3 s, 2 srtt) of consecutive ticks with neither (step5.py:54-58).
                 Transferred exactly: the hold condition, T_clear, the off timing. Adapted: the CUSUM score is replaced
                 by GCC's overuse state (our rule keeps the SCORE from decaying; here it keeps the ALARM on).
                 Not transferable: the score accumulation and cap, the on / off levels (theta_on, theta_on / 2).
                 Coupling that remains: z(F1), z(F4) use our detector's calm statistics, which are updated only on
                 ticks where OUR score is quiet (step3.py:198-199). So this variant still carries a piece of our
                 detector's state; it is the closest well-defined ablation, not an exact transplant.
  ours           our detector (2026-12-01), rescore/spans.jsonl n6; checked equal to on_spans of the run_cusum here.

Scoring: rnew._run (same step-B truth, GT-L corrections, GT-H, confirmed rule) with every variant as a detector;
rnew.flow_tallies wrapped to add per flow: alarm-on time in CLEAR / outside periods, alarm durations (open at run end
flagged), activation latency per GT-L period whose start finds the alarm OFF at a - 0.5 s (first alarm START in
[a - 0.5 s, b], minus a; 'never' if none); periods that find the alarm already on are counted as 'inherited' and have no
activation latency, clearing latency per period end, lead split (alarm still on at harm vs started earlier and cleared).

    gccadapt.py          -> R/gcc-adaptive-hold/{rows.jsonl, summary.csv, perscen.csv, perrun.csv, clear.csv, *.png}
    gccadapt.py report   (tables and figures from rows.jsonl)
"""
import csv
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import gcchold as GH  # noqa: E402  (fixed hold, same definition as the quick diagnostic)
import rnew as RN  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = HERE / "gcc-adaptive-hold"
REC = [(5, 1.0), (5, 0.3), (15, 1.0), (15, 0.3)]
BIN, BASE_W = 0.05, 10.0
RUNS = [
    ("sudden, drop-tail", "v4-A2-sburst-def-pfifo-r1"), ("sudden, drop-tail", "v4-A2-sburst-def-pfifo-r2"),
    ("sudden, CoDel", "v4-A2-sburst-def-codel-r1"), ("sudden, CoDel", "v4-A2-sburst-def-codel-r2"),
    ("sudden, PIE", "v4-A2-sburst-def-pie-r1"), ("sudden, PIE", "v4-A2-sburst-def-pie-r2"),
    ("persistent / long", "v4-N2-spersist-def-pfifo-r1"), ("persistent / long", "v4-N2-spersist-def-pfifo-r2"),
    ("persistent / long", "v3-C13-llong-s030-pfifo-r1"),
    ("slow rise / joining", "v4-A3-sjoin-def-pfifo-r1"), ("slow rise / joining", "v4-A3-sjoin-def-pfifo-r2"),
    ("slow rise / joining", "v4-N7-hjoin-def-pfifo-r1"), ("slow rise / joining", "v4-N7-hjoin-def-pfifo-r2"),
    ("slow rise / joining", "v4-A3-sramp-def-pfifo-r1"),
    ("FQ-CoDel", "v4-A2-sburst-def-fq_codel-r1"), ("FQ-CoDel", "v4-A2-sburst-def-fq_codel-r2"),
    ("Hayes (T-HAYES teacup)", "v4-L8-hytb-bdp1-pfifo-r1"), ("Hayes (T-HAYES teacup)", "v4-L8-hytb-bdp1-pfifo-r2"),
    ("jitter 5 ms", "v4-T2-sburst-jit5-pfifo-r1"), ("jitter 5 ms", "v4-T2-sburst-jit5-codel-r1"),
    ("jitter 10 ms", "v4-T2-sburst-jit10-pfifo-r1"), ("jitter 10 ms", "v4-T2-sburst-jit10-pfifo-r2"),
    ("high load, no stimulus (U 0.85)", "v3-C1a-calm-s030u085-pfifo-r1"), ("high load, no stimulus (U 0.85)", "v3-C1a-calm-s030u085-pfifo-r2"),
    ("random loss", "v3-C15-nloss-s030u070-pfifo-r1"), ("random loss", "v3-C15-nloss-s030u070-pfifo-r2"),
    ("random loss", "v4-N8-neglossh-def-pfifo-r1"),
    ("calm", "v4-A1-calm-base-pfifo-r1"), ("calm", "v4-A1-calm-base-codel-r1")]
DETS = [("D2-gcc", "GCC"), ("gcc+h1", "GCC + 1 s hold"), ("gcc+h3", "GCC + 3 s hold")] + \
       [(f"gcc+rec{d}-{t:g}", f"GCC + recovery (d {d} ms, T {t:g} s)") for d, t in REC] + \
       [("gcc+ourhold", "GCC + our hold rule"), ("f6:n6", "our detector")]


# ------------------------------------------------------------------------------------------------ variants
def acks_owd(run, s):
    import pandas as pd
    f = run.sender_file(s, "acks")
    if f.exists():
        raw = f.read_bytes()
    elif f.with_name(f.name + ".zst").exists():
        raw = subprocess.run(["zstd", "-dcq", str(f.with_name(f.name + ".zst"))], capture_output=True, check=True).stdout
    else:
        return None
    a = pd.read_csv(io.BytesIO(raw), usecols=["sent_mono_us", "owd_us"]).dropna()
    a = a[(a.owd_us > 0) & (a.sent_mono_us > 0)].drop_duplicates("sent_mono_us")
    t = ((a.sent_mono_us.to_numpy() + a.owd_us.to_numpy()) * 1000 - run.epoch_mono_ns) / 1e9
    o = np.argsort(t)
    return t[o], a.owd_us.to_numpy()[o] / 1000.0


def recovery(gspans, t, owd, dur, d, T):
    n = int(math.ceil(dur / BIN)) + 1
    m = np.full(n, np.nan)
    idx = np.clip((t / BIN).astype(int), 0, n - 1)
    for j in np.unique(idx):
        m[j] = np.median(owd[idx == j])
    starts = sorted((float(a), float(b)) for a, b in gspans)
    gi, out, on, last_end, start = 0, [], False, -1.0, None
    win, base, elev, quiet = [], None, False, 0
    need = int(round(T / BIN))
    for j in range(n):
        t0, t1 = j * BIN, (j + 1) * BIN
        if not on:
            if np.isfinite(m[j]):
                win.append((t0, m[j]))
            win = [(x, v) for x, v in win if x > t1 - BASE_W]
            base = min((v for _x, v in win), default=None)
        if np.isfinite(m[j]) and base is not None:
            elev = m[j] > base + d
        while gi < len(starts) and starts[gi][0] < t1:
            a, b = starts[gi]
            if not on:
                on, start, quiet = True, a, 0
            last_end = max(last_end, b)
            gi += 1
        if on:
            quiet = 0 if elev else quiet + 1
            if t1 >= last_end and quiet >= need:
                out.append((start, t1))
                on = False
    if on:
        out.append((start, dur))
    return out


def ourhold(gspans, r, lost, confirm=None, f4=True, invalid=None, held_only=False):
    """GCC activation + our hold / off rule. confirm = "F1" or "F4" (variants A-F1 / A-F4, user 2026-12-01): a GCC
    overuse start activates the alarm only if z(F1) >= delta/2 (resp. z(F4) >= delta/2) at that tick, i.e. s_f >= 0
    after arming (step3.py:225); no loss term in the confirmation; an unconfirmed overuse span is ignored. No new
    parameter. confirm = "F1any" (variant A', user 2026-12-01): the same z(F1) >= delta/2 confirmation, but it may come
    at any tick while the GCC overuse lasts (a span unconfirmed at its first tick is kept pending and dropped only when
    GCC stops overusing); the alarm then starts at the confirmation tick (at the overuse start if confirmed at the
    first tick). Persistence and clearing unchanged (the hold condition there keeps its loss clause). invalid: boolean
    per tick (masked or no data) -> the last valid tick's z is carried over (fix 2026-12-02; before it such ticks passed
    the s_f >= 0 test). held_only=True (hold gate, user 2026-12-02): only alarms in which our hold condition was true at
    some tick AFTER the last GCC overuse of the alarm ended (the alarm persisted beyond GCC's own signal) are returned; the
    others are dropped; start / end times of the kept alarms are unchanged. f4=False
    (ablation, user 2026-12-01): the hold condition without its z(F4) term, i.e. z(F1) >= delta/2 or a loss within T_clear."""
    t, sf, srtt, armed = r["t"], r["s_f"], r["srtt"], r["armed"]
    if invalid is not None and armed is not None:
        # Masked / no-data ticks (BBR phase rule, no ACK): run_cusum skips them and leaves s_f at 0, which the test
        # s_f >= 0 would read as "z >= delta/2". Our detector freezes its state on such ticks; the same here: the
        # last valid tick's z values are carried over (before the first valid tick: not confirmed).
        sf = {f: np.array(sf[f], float) for f in ("F1", "F4")}
        last = {"F1": -1.0, "F4": -1.0}
        for k in range(armed, len(t)):
            for f in ("F1", "F4"):
                if invalid[k]:
                    sf[f][k] = last[f]
                else:
                    last[f] = sf[f][k]
    starts = sorted((float(a), float(b)) for a, b in gspans)
    out, on, start, below, gi, last_end, last_loss, pend = [], False, None, None, 0, -1.0, -math.inf, None
    engaged = False
    for k in range(len(t)):
        tk = float(t[k])
        if lost[k] > 0:
            last_loss = tk
        t_clear = max(0.3, 2 * (srtt[k] / 1000 if np.isfinite(srtt[k]) else 0.0))
        hold = armed is not None and k >= armed and (sf["F1"][k] >= 0 or (f4 and sf["F4"][k] >= 0) or tk - last_loss <= t_clear)
        zok = lambda f: armed is not None and k >= armed and sf[f][k] >= 0  # noqa: E731
        while gi < len(starts) and starts[gi][0] <= tk:
            a, b = starts[gi]
            if confirm == "F1any":                       # A': confirmation may come any time while the overuse lasts
                if not on and zok("F1"):
                    on, start, below = True, a, None     # confirmed on the first tick: the alarm starts with the overuse
                elif not on:
                    pend = (a, b) if pend is None else (pend[0], max(pend[1], b))
            else:
                ok = confirm is None or zok(confirm)
                if not on and ok:
                    on, start, below = True, a, None
            if on:
                last_end = max(last_end, b)
            gi += 1
        if confirm == "F1any" and pend is not None and not on:
            if tk > pend[1]:
                pend = None                              # the overuse ended unconfirmed: dropped
            elif zok("F1"):
                on, start, below = True, tk, None        # confirmed later: the alarm starts at the confirmation tick
                last_end = max(last_end, pend[1])
                pend = None
        if on:
            pend = None
        if not on:
            continue
        if tk > last_end and hold:
            engaged = True
        if tk <= last_end or hold:
            below = None
        else:
            below = tk if below is None else below
            if tk - below >= t_clear:
                if engaged or not held_only:
                    out.append((start, tk))
                on, engaged = False, False
    if on and (engaged or not held_only):
        out.append((start, float(t[-1])))
    return out


def variants(it, gcc):
    """our run_cusum per flow on fresh tick files (as rescore._spans) -> GCC + our hold; per-ACK OWD -> recovery"""
    import cfgscore as C
    import det_eval as d
    import f6pass as F
    import k5_contrib as K
    import r2
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import shadow_v3_n6 as N6
    rd = C.rpath(it["rel"])
    before = K.folder_state(rd)
    F.B.b3.TMP_ROOT = CR / "gccadapt" / "ticks"
    F.B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    out, ours = defaultdict(dict), {}
    try:
        F.B.b3.patch_ticks(tmp)
        C.use_fresh_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        F.tick_frames(run, tmp)
        files = N6.tick_files(run)      # our detector's own tick files (33 ms for every frame rate), under the same
                                        # patches as rescore._spans (fresh files in tmp, nothing in the run folder)
        N6.setup()
        for s, f in files.items():
            df = s3.load_flow(f)
            r = s3.run_cusum(df, N6.LABEL, N6.G_REF, False)
            inval = (df.masked | df.no_data).to_numpy()
            ours[s] = s5.on_spans(r, s3.THETA_ON)
            g = gcc.get(s, [])
            out["gcc+ourhold"][s] = ourhold(g, r, df.l.to_numpy(), invalid=inval)
            for zc in ("F1", "F4"):
                out[f"gcc+ourhold-A{zc}"][s] = ourhold(g, r, df.l.to_numpy(), invalid=inval, confirm=zc)
            out["gcc+ourhold-AF1-noF4"][s] = ourhold(g, r, df.l.to_numpy(), invalid=inval, confirm="F1", f4=False)
            out["gcc+ourhold-AF1-noF4-held"][s] = ourhold(g, r, df.l.to_numpy(), invalid=inval, confirm="F1", f4=False, held_only=True)
            out["gcc+ourhold-AF1any-noF4"][s] = ourhold(g, r, df.l.to_numpy(), invalid=inval, confirm="F1any", f4=False)
            import gcc_indep as GI                     # independent of run_cusum: own normalisation gate (R/gcc_indep.py)
            fl = (df.t.to_numpy(), df.F1.to_numpy(), df.l.to_numpy(), df.srtt.to_numpy(), df.masked.to_numpy(), df.no_data.to_numpy(), g)
            for cf, nm in (("start", "AF1"), ("any", "AF1any")):   # spans (start, end, activating overuse start)
                out[f"gcc+indep-{nm}"][s] = GI.indep_alarms(*fl, confirm=cf)["spans"]
                out[f"gcc+indep-{nm}-held"][s] = GI.indep_alarms(*fl, held_only=True, confirm=cf)["spans"]
            ao = acks_owd(run, s)
            for dd, T in REC:
                out[f"gcc+rec{dd}-{T:g}"][s] = recovery(g, *ao, run.duration, dd, T) if ao else [tuple(x[:2]) for x in g]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return out, ours, run.duration


# ------------------------------------------------------------------------------------------------ extra tallies
_orig = RN.flow_tallies


def tallies(f, sp, S, g1w, hl):
    d = GH.tallies(f, sp, S, g1w, hl)          # rnew tallies + on_clear / on_out / dur (R/gcchold.py)
    dur_run = len(f["_code"]) * S.GRID
    sp = sorted(sp)
    eps = sorted((a, b) for a, b in f["gtl"] if a >= S.WARM)
    act, clear, cens, inh = [], [], 0, 0
    for i, (a, b) in enumerate(eps):
        if any(p < a - 0.5 <= q for p, q in sp):      # alarm already on at a - 0.5 s: inherited, no activation
            inh += 1
        else:
            x = next((p for p, _q in sp if a - 0.5 <= p <= b), None)
            act.append(None if x is None else round(x - a, 4))
        cov = [(p, q) for p, q in sp if p <= b <= q]
        if not cov:
            clear.append(0.0)
            continue
        q = max(q for _p, q in cov)
        nxt = eps[i + 1][0] if i + 1 < len(eps) else math.inf
        if q >= nxt or q >= dur_run - S.SHUT:
            cens += 1
        else:
            clear.append(round(q - b, 4))
    lead = {"on": 0, "cleared": 0, "none": 0}
    for th, a, b in (hl or {}).get("0.6", []):
        on_span = [(p, q) for p, q in sp if p <= th <= q]
        st = [p for p, q in sp if p <= th - 0.5 and q >= a - 0.5]
        if on_span and min(p for p, _q in on_span) <= th - 0.5:
            lead["on"] += 1
        elif st:
            lead["cleared"] += 1
        else:
            lead["none"] += 1
    d["x"].update({"inh": inh, "act": act, "clear": clear, "clear_cens": cens, "lead": lead,
                   "open_end": sum(1 for _p, q in sp if q >= dur_run - S.SHUT)})
    return d


def main():
    OUT.mkdir(exist_ok=True)
    lst = {r["run"]: r for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["D"] == "True"}
    RN.OUT = RN.W.OUT = CR
    import d4score
    d4score.SCR = CR / "d4"
    RN._LINES = RN.stepb_lines()
    SP = RN.spans_new()
    RN._SP, RN._DETS = {}, tuple(d for d, _n in DETS)
    RN.flow_tallies = tallies
    rows, check = [], []
    for scen, run in RUNS:
        r = lst[run]
        k = (r["campaign"], run)
        it = {"campaign": r["campaign"], "run": run, "rel": f".runs/{r['campaign']}/{run}", "fa_only": r["fa_only"] == "True"}
        sp = dict(SP[k])
        g = {s: GH.hold(v, 0.0) for s, v in sp["D2-gcc"].items()}
        sp["D2-gcc"] = g
        for h in (1.0, 3.0):
            sp[f"gcc+h{h:g}"] = {s: GH.hold(v, h) for s, v in g.items()}
        try:
            var, ours, dur = variants(it, g)
        except Exception as ex:  # noqa: BLE001
            rows.append({"run": run, "scenario": scen, "error": repr(ex)})
            print(run, "variant error", ex, flush=True)
            continue
        sp.update(var)
        n6 = sp["f6:n6"]
        same = all([(round(a, 3), round(b, 3)) for a, b, *_ in n6.get(s, [])] ==
                   [(round(a, 3), round(min(b, dur), 3)) for a, b, _o in ours[s]] for s in ours)
        check.append((run, same))
        RN._SP[k] = sp
        o = RN.run_w(it)
        o["scenario"] = scen
        rows.append(o)
        print(run, "error " + o["error"][:200] if "error" in o else "ok", "ours equal" if same else "OURS DIFFER", flush=True)
    with open(OUT / "rows.jsonl", "w") as fh:
        for o in rows:
            fh.write(json.dumps(o, default=float) + "\n")
    (OUT / "check-ours.json").write_text(json.dumps(check))
    report()


# ------------------------------------------------------------------------------------------------ report
def pooled(rows, det):
    on_c = clr = on_o = out = 0.0
    dur, act, clear, cens, openend, inh = [], [], [], 0, 0, 0
    lead = {"on": 0, "cleared": 0, "none": 0}
    for r in rows:
        for fo in r["flows"].values():
            d = fo["det"].get(det)
            if d is None:
                continue
            x = d["x"]
            on_c += x["on_clear"]
            on_o += x["on_out"]
            clr += fo["clear_s"]
            out += fo["out_s"]
            dur += x["dur"]
            act += x["act"]
            inh += x["inh"]
            clear += x["clear"]
            cens += x["clear_cens"]
            openend += x["open_end"]
            for kk in lead:
                lead[kk] += x["lead"][kk]
    a = np.array([math.inf if v is None else v for v in act], float)
    q = lambda arr, p: (float(np.percentile(arr, p)) if len(arr) else None)  # noqa: E731
    nl = sum(lead.values())
    return {"fa_on_clear": on_c / clr if clr else None, "fa_on_s_per_h_clear": 3600 * on_c / clr if clr else None,
            "fa_on_outside": on_o / out if out else None,
            "act_p50_ms": None if not len(a) else (1000 * q(a, 50) if np.isfinite(q(a, 50)) else math.inf),
            "act_p90_ms": None if not len(a) else (1000 * q(a, 90) if np.isfinite(q(a, 90)) else math.inf),
            "act_400": float((a <= 0.4).mean()) if len(a) else None, "act_600": float((a <= 0.6).mean()) if len(a) else None,
            "act_1000": float((a <= 1.0).mean()) if len(a) else None, "act_never": float(np.isinf(a).mean()) if len(a) else None,
            "periods": len(a) + inh, "inherited": inh / (len(a) + inh) if len(a) + inh else None, "dur_p50": q(np.array(dur), 50) if dur else None, "dur_p90": q(np.array(dur), 90) if dur else None,
            "spans": len(dur), "open_end": openend, "clear_p50": q(np.array(clear), 50) if clear else None,
            "clear_p90": q(np.array(clear), 90) if clear else None, "clear_n": len(clear), "clear_cens": cens,
            "lead_on": lead["on"] / nl if nl else None, "lead_cleared": lead["cleared"] / nl if nl else None, "harm_n": nl}


CFGK = ("inherited", "act_400", "act_1000", "act_never", "fa_on_clear", "fa_on_outside", "lead_on", "lead_cleared")


def cfg_mean(rows, det):
    """the same extra measures as a mean over configurations (R/cfg.py cfg_of), as rnew.measures weights them;
    times (activation p50, clearing p50) as the median over configurations"""
    by = defaultdict(list)
    for r in rows:
        by[RN.cfg_of(r["run"])].append(r)
    P = [pooled(rs, det) for rs in by.values()]
    o = {}
    for k in CFGK:
        v = [p[k] for p in P if p[k] is not None and not (k.startswith("act") and not p["periods"])]
        o["cm_" + k] = float(np.mean(v)) if v else None
    for k in ("act_p50_ms", "clear_p50"):
        v = [p[k] for p in P if p[k] is not None]
        o["cm_" + k] = float(np.median(v)) if v else None
    return o


def cols(rows, det, M):
    o = RN.measures(rows, M, det, lambda k: True)
    dd = o["dist"] or {"at": {}, "Q50": None, "Q90": None}
    v = lambda t: None if t is None else t[0]  # noqa: E731
    return {"P_C": v(o["P_C"]), "alarm_on": v(o["AON"]), "on_400": dd["at"].get(0.4) if dd["at"] else None,
            "on_600": dd["at"].get(0.6) if dd["at"] else None, "on_1000": dd["at"].get(1.0) if dd["at"] else None,
            "ton_p50_ms": None if dd["Q50"] is None else 1000 * dd["Q50"], "ton_p90_ms": None if dd["Q90"] is None else 1000 * dd["Q90"],
            "on_at_harm": v(o["H0.6_hon"]), "FA_C_starts": v(o["FA_C"]), "cfg_ev": o["cfg_ev"], "cfg_fa": o["cfg_fa"],
            **pooled(rows, det), **cfg_mean(rows, det)}


def fmt(v, k):
    if v is None:
        return "-"
    if isinstance(v, float) and math.isinf(v):
        return "never"
    if k.endswith("_ms") or k.startswith(("act_p", "cm_act_p")):
        return f"{v:.0f}"
    if k in ("FA_C_starts", "fa_on_s_per_h_clear") or k.startswith(("dur", "clear_p", "cm_clear")):
        return f"{v:.2f}"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def report():
    M = RN.meta()
    rr = [json.loads(x) for x in (OUT / "rows.jsonl").read_text().splitlines() if x.strip()]
    rows = [o for o in rr if "error" not in o]
    bad = [(o["run"], o["error"][:120]) for o in rr if "error" in o]
    S = {det: cols(rows, det, M) for det, _n in DETS}
    keys = list(S[DETS[0][0]])
    with open(OUT / "summary.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["variant"] + keys)
        for det, name in DETS:
            w.writerow([name] + [S[det][k] for k in keys])
    scen = defaultdict(list)
    for r in rows:
        scen[r["scenario"]].append(r)
    ps, pr = [], []
    for sc, rs in scen.items():
        for det, name in DETS:
            ps.append({"scenario": sc, "runs": len(rs), "variant": name, **cols(rs, det, M)})
    for r in rows:
        for det, name in DETS:
            pr.append({"scenario": r["scenario"], "run": r["run"], "variant": name, **cols([r], det, M)})
    for fn, data in (("perscen.csv", ps), ("perrun.csv", pr)):
        with open(OUT / fn, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)
    with open(OUT / "clear.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["variant", "clear_latency_s"])
        for det, name in DETS:
            for r in rows:
                for fo in r["flows"].values():
                    if det in fo["det"]:
                        for v in fo["det"][det]["x"]["clear"]:
                            w.writerow([name, v])
    figures(S, rows)
    show = ["P_C", "alarm_on", "cm_inherited", "cm_act_400", "cm_act_1000", "cm_act_never", "cm_act_p50_ms", "on_400",
            "ton_p50_ms", "on_at_harm", "cm_lead_on", "cm_lead_cleared", "FA_C_starts", "cm_fa_on_clear", "cm_fa_on_outside",
            "cm_clear_p50", "inherited", "act_400", "act_1000", "act_never", "act_p50_ms", "on_400", "ton_p50_ms", "on_at_harm", "lead_on",
            "lead_cleared", "FA_C_starts", "fa_on_clear", "fa_on_s_per_h_clear", "fa_on_outside", "dur_p50", "dur_p90", "open_end",
            "clear_p50", "clear_p90", "clear_n", "clear_cens"]
    T = ["| variant | " + " | ".join(show) + " |", "|---|" + "---|" * len(show)]
    for det, name in DETS:
        T.append(f"| {name} | " + " | ".join(fmt(S[det][k], k) for k in show) + " |")
    sshow = ["alarm_on", "cm_act_400", "cm_act_never", "cm_act_p50_ms", "on_at_harm", "cm_lead_on", "FA_C_starts", "cm_fa_on_clear", "cm_fa_on_outside", "cm_clear_p50", "open_end"]
    T2 = ["| scenario | runs | variant | " + " | ".join(sshow) + " |", "|---|---|---|" + "---|" * len(sshow)]
    for p in ps:
        T2.append(f"| {p['scenario']} | {p['runs']} | {p['variant']} | " + " | ".join(fmt(p[k], k) for k in sshow) + " |")
    (OUT / "tables.md").write_text("\n".join(T) + "\n\n" + "\n".join(T2) + "\n\nerrors: " + json.dumps(bad) + "\n")
    print("\n".join(T))
    print("errors:", bad)


def figures(S, rows):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as ex:  # noqa: BLE001
        print("no figures:", ex)
        return
    col = {"GCC": "#7f7f7f", "hold": "#4a6fa5", "rec": "#4a9a6a", "ourhold": "#b07d2b", "ours": "#c0504d"}
    kind = lambda n: "ours" if n == "our detector" else "ourhold" if "our hold" in n else "rec" if "recovery" in n else \
        "hold" if "hold" in n else "GCC"  # noqa: E731
    for fn, yk, yl in (("timeliness-vs-fa-on.png", "cm_act_400", "alarm activated within 400 ms of onset (share of periods)"),
                       ("harm-vs-fa-on.png", "on_at_harm", "alarm on at harm (GT-H 0.6 s)")):
        fig, ax = plt.subplots(figsize=(5.6, 3.8))
        marks = iter("o^v<>DPX*s")
        for det, name in DETS:
            x, y = S[det]["cm_fa_on_clear"], S[det][yk]
            if x is None or y is None:
                continue
            ax.plot([x], [y], next(marks), color=col[kind(name)], ms=7, ls="none", label=name)
        ax.legend(fontsize=6, loc="lower right")
        ax.set_xlabel("share of CLEAR time with the alarm on (mean over configurations)")
        ax.set_ylabel(yl, fontsize=8)
        ax.set_ylim(0, 1.03)
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(OUT / fn, dpi=150)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(5.2, 3.6))
    for det, name in DETS:
        v = sorted(c for r in rows for fo in r["flows"].values() if det in fo["det"] for c in fo["det"][det]["x"]["clear"])
        if v:
            ax.step(v, np.arange(1, len(v) + 1) / len(v), where="post", label=name, color=col[kind(name)],
                    ls="-" if kind(name) in ("ours", "ourhold") else "--" if kind(name) == "rec" else ":")
    ax.set_xscale("symlog", linthresh=0.1)
    ax.set_xlabel("time to clear after the GT-L period ends (s; uncensored)")
    ax.set_ylabel("share of periods")
    ax.legend(fontsize=5.5)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT / "clear-cdf.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    report() if sys.argv[1:] == ["report"] else main()
