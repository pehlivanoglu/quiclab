#!/usr/bin/env python3
"""Scoring audit step B (user 2026-11-19 / 2026-11-21): strict re-scoring next to the current numbers on the 547
in-scope 5a runs, from stepb/rows.jsonl. Frozen detector, frozen truths; strict variants are extra columns only.

    stepb_report.py   -> stepb-report.md, stepb-shifts.json

CURRENT rules (as frozen, reproduced and checked against the 5a rows): GT-L onset recall / precision / FA with the 2 s
window [t_on - 1 s, min(t_end, t_on + 2 s)], other starts inside an episode ignored, FP only in CLEAR time; alarm-on
recall = an alarm span overlapping the window; delay = max(0, start - t_on) over detected episodes. GT-Q precision =
merged alarm starts (within the flow's W) inside a collar [t0 - W, t1 + d_obs + W] / all merged starts, gray ignored;
on at harm = an alarm span covering t_harm_600; L_obs / L_0 from the first start in the collar.
STRICT variants (one at a time, then all together):
  S1 tolerance = the flow's own GT-Q W before the onset and its median GT-Q d_obs + W after (flows without a GT-Q
     episode: listed, left out of S1, no substitute); S1n no tolerance: a start inside [t_on, t_end] (GT-L) and
     inside [t0, t1] (GT-Q);
  S2 AMBIGUOUS and NO_DATA counted as calm (FA counted there, their time in the denominator);
  S3 delay unclipped (start - t_on, early starts negative) and Kaplan-Meier with misses censored at the window end;
  S4 false alarms over all non-episode time (no CLEAR-only restriction), every start that is not a TP and not inside
     an episode counts; S5 in-episode starts outside the window counted false;
  S6 held alarms as misses: alarm-on recall and "on at harm" only from an alarm that STARTS in the window / in the
     GT-Q collar before t_harm (an alarm carried on from earlier does not count);
  GT-Q gray intervals counted as false (with S1n).
Extra columns: share of early detections (start before t_on) and the share of those early starts inside a GT-Q collar
of the flow; lead curve (share of harmful GT-Q episodes with a start at least 0 / 0.25 / 0.5 / 1 s before t_harm);
lateness curve (share of GT-L episodes with a start in [t_on - 1 s, t_on + x], x = 0.25 / 0.5 / 1 / 2 / 5 / 10 s).
Shifted-alarm baseline: each flow's alarm spans shifted circularly by one uniform offset within [warm-up, end], 100
shifts per flow, numpy seed 20261119; P, onset R, alarm-on R, on at harm, FA / min under the current and the all-
strict rules; mean and 2.5 / 97.5 percentiles over the shifts.
2a: bottleneck queue sojourn (median per 100 ms bin of the client's leaf egress, router trace) over [a - W, a] before
each early start a and its rise to [a, t_on], next to the same at the shifted starts; p10 / p50 / p90 per AQM.
"Survives" (proposed criterion, not used to choose anything): the strict value is within 0.02 (shares) or 10 % (delays,
false alarms) of the current one.
"""
from __future__ import annotations

import json
import math
import zlib
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GRID = 0.005
WARM, SHUT = 5.0, 1.0
PRE, POST = 1.0, 2.0
CLEAR, AMB, NODATA, CONG = 0, 1, -1, 2
NSHIFT, SEED = 100, 20261119
LATE_X = (0.25, 0.5, 1.0, 2.0, 5.0, 10.0)
LEAD_X = (0.0, 0.25, 0.5, 1.0)


def expand(rle, n):
    c = np.full(n, NODATA, dtype=np.int8)
    for v, s, ln in rle:
        c[s:s + ln] = v
    return c


def km_quantiles(times, events, qs=(0.5, 0.9)):
    """Kaplan-Meier: times (s), events 1 = detected, 0 = censored; quantile of the detection-time distribution."""
    if not times:
        return {q: math.nan for q in qs}
    o = np.argsort(times)
    t, e = np.array(times)[o], np.array(events)[o]
    n = len(t)
    surv, out, at_risk = 1.0, {}, n
    cdf = []
    for i in range(n):
        if e[i]:
            surv *= (1 - 1 / at_risk)
        at_risk -= 1
        cdf.append((t[i], 1 - surv))
    for q in qs:
        hit = next((tt for tt, c in cdf if c >= q), None)
        out[q] = hit if hit is not None else math.inf
    return out


def flow_score(f, dur, rule, spans=None):
    """GT-L tallies for one flow under a rule dict; spans default = the flow's alarm spans."""
    sp = f["spans"] if spans is None else spans
    starts = sorted(a for a, b in sp if a >= WARM)
    n = int(dur / GRID)
    code = f["_code"]
    E = [(a, b) for a, b in f["gtl"] if a >= WARM]
    t = defaultdict(float)
    t["lat"], t["lat_u"], t["km_t"], t["km_e"], t["late_hits"] = [], [], [], [], [0] * len(LATE_X)
    used = set()
    for a, b in E:
        t["ep"] += 1
        if rule.get("tol") == "none":
            lo, hi = a, b
        elif rule.get("tol") == "flow":
            if f.get("_W") is None:
                t["skip"] += 1
                continue
            lo, hi = a - f["_W"], min(b, a + f["_dobs"] + f["_W"])
        else:
            lo, hi = a - PRE, min(b, a + POST)
        hit = next((x for x in starts if lo <= x <= hi), None)
        on_before = any(x < lo and y >= a for x, y in sp)
        on_any = any(x <= hi and y >= lo for x, y in sp)
        if hit is not None:
            t["det"] += 1
            t["tp"] += 1
            t["lat"].append(max(0.0, hit - a))
            t["lat_u"].append(hit - a)
            t["early"] += hit < a
            t["km_t"].append(max(0.0, hit - a))
            t["km_e"].append(1)
        else:
            t["km_t"].append(hi - a)
            t["km_e"].append(0)
            t["miss_on"] += on_before                       # (i) alarm already on
            later = any(hi < x <= b for x in starts)
            t["miss_later"] += (not on_before) and later      # (ii) started later than the window
            t["miss_none"] += (not on_before) and not later   # (iii) no alarm start in the episode
        t["aon"] += (hit is not None) if rule.get("held_miss") else on_any
        for i, x in enumerate(LATE_X):
            t["late_hits"][i] += any(a - PRE <= z <= a + x for z in starts)
        used.update(z for z in starts if lo <= z <= hi)
    calm_codes = {CLEAR} if not rule.get("amb_calm") else {CLEAR, AMB, NODATA}
    inep = f["_inep"]
    t["calm_s"] = f["_calm"]["all" if rule.get("fa_all") else "amb" if rule.get("amb_calm") else "clear"]
    for x in starts:
        if x in used:
            continue
        k = min(n - 1, int(x / GRID))
        if inep[k]:
            t["fp"] += bool(rule.get("inep_false"))
            continue
        if rule.get("fa_all") or code[k] in calm_codes:
            t["fp"] += 1
    return t


def gtq_score(f, rule, spans=None):
    sp = f["spans"] if spans is None else spans
    fwd = [e for e in f["gtq"] if e["dir"] == "forward"]
    out = defaultdict(float)
    out["lobs"], out["l0"], out["km_t"], out["km_e"] = [], [], [], []
    out["lead_hits"] = [0] * len(LEAD_X)
    if not fwd:
        return out
    W = min(e["W"] for e in fwd)
    st = sorted(a for a, b in sp if a >= WARM)
    merged = []
    for x in st:
        if not merged or x - merged[-1] > W:
            merged.append(x)
    col = []
    for e in fwd:
        dobs = e["d_obs"] or 0.0
        if rule.get("tol") == "none":
            col.append((e["t0"], e["t1"], e))
        else:
            col.append((e["t0"] - e["W"], e["t1"] + dobs + e["W"], e))
    gray = f["gray"]
    for x in merged:
        out["alarms"] += 1
        if any(lo <= x <= hi for lo, hi, _ in col):
            out["matched"] += 1
        elif any(a <= x <= b for a, b in gray) and not rule.get("gray_false"):
            pass
        else:
            out["fp"] += 1
    for lo, hi, e in col:
        inside = [x for x in merged if lo <= x <= hi]
        tobs = e["t_obs"] if e["t_obs"] is not None else e["t0"]
        if inside:
            out["lobs"].append(inside[0] - tobs)
            out["l0"].append(inside[0] - e["t0"])
            out["km_t"].append(max(0.0, inside[0] - tobs))
            out["km_e"].append(1)
        else:
            out["km_t"].append(hi - tobs)
            out["km_e"].append(0)
        if e["harm"] and e["t_harm"] is not None and e["t_harm"] >= WARM:
            th = e["t_harm"]
            out["hn"] += 1
            if rule.get("held_miss"):
                out["hon"] += any(lo <= a <= th and b >= th for a, b in sp)
            else:
                out["hon"] += any(a <= th <= b for a, b in sp)
            first = inside[0] if inside else None
            for i, x in enumerate(LEAD_X):
                out["lead_hits"][i] += first is not None and th - first >= x
    return out


RULES = {"current": {}, "S1 flow tolerance": {"tol": "flow"}, "S1n no tolerance": {"tol": "none", "gray_false": True},
         "S2 AMBIGUOUS / NO_DATA as calm": {"amb_calm": True}, "S4 FA over all non-episode time": {"fa_all": True},
         "S5 in-episode starts false": {"inep_false": True}, "S6 held alarms as misses": {"held_miss": True},
         "all strict": {"tol": "flow", "amb_calm": True, "fa_all": True, "inep_false": True, "held_miss": True,
                        "gray_false": True}}


def prep(r):
    n = int(r["duration"] / GRID)
    lo_k, hi_k = int(WARM / GRID), int((r["duration"] - SHUT) / GRID)
    for s, f in r["flows"].items():
        f["_code"] = code = expand(f["code"], n)
        inep = np.zeros(n, bool)
        for a, b in f["gtl"]:
            if a >= WARM:
                inep[int(a / GRID):int(b / GRID) + 1] = True
        f["_inep"] = inep
        f["_calm"] = {"clear": float((code[lo_k:hi_k] == CLEAR).sum()) * GRID,
                      "amb": float(np.isin(code[lo_k:hi_k], [CLEAR, AMB, NODATA]).sum()) * GRID,
                      "all": float((~inep[lo_k:hi_k]).sum()) * GRID}
        fwd = [e for e in f["gtq"] if e["dir"] == "forward"]
        f["_W"] = min(e["W"] for e in fwd) if fwd else None
        d = [e["d_obs"] for e in fwd if e["d_obs"] is not None]
        f["_dobs"] = float(np.median(d)) if d else 0.0


def summarize(T, Q):
    s = lambda k: sum(x.get(k, 0) for x in T)  # noqa: E731
    sq = lambda k: sum(x.get(k, 0) for x in Q)  # noqa: E731
    lat = [v for x in T for v in x.get("lat", [])]
    latu = [v for x in T for v in x.get("lat_u", [])]
    km = km_quantiles([v for x in T for v in x.get("km_t", [])], [v for x in T for v in x.get("km_e", [])])
    lobs = [v for x in Q for v in x.get("lobs", [])]
    l0 = [v for x in Q for v in x.get("l0", [])]
    kq = km_quantiles([v for x in Q for v in x.get("km_t", [])], [v for x in Q for v in x.get("km_e", [])])
    ep = s("ep") - s("skip")
    pc = lambda a, q: float(np.percentile(a, q)) if a else math.nan  # noqa: E731
    return {"P_L": s("tp") / (s("tp") + s("fp")) if s("tp") + s("fp") else math.nan,
            "R": s("det") / ep if ep else math.nan, "AON": s("aon") / ep if ep else math.nan,
            "FA": s("fp") / (s("calm_s") / 60) if s("calm_s") else math.nan,
            "D50": pc(lat, 50), "D90": pc(lat, 90), "DU50": pc(latu, 50), "DU90": pc(latu, 90),
            "early": s("early") / s("det") if s("det") else math.nan, "KM50": km[0.5], "KM90": km[0.9],
            "miss_on": s("miss_on"), "miss_later": s("miss_later"), "miss_none": s("miss_none"), "ep": ep,
            "skip": s("skip"),
            "late": [sum(x.get("late_hits", [0] * len(LATE_X))[i] for x in T) / ep if ep else math.nan for i in range(len(LATE_X))],
            "P_Q": sq("matched") / sq("alarms") if sq("alarms") else math.nan,
            "HARM": sq("hon") / sq("hn") if sq("hn") else math.nan, "hn": sq("hn"),
            "LOBS50": pc(lobs, 50), "LOBS90": pc(lobs, 90), "L050": pc(l0, 50), "L090": pc(l0, 90),
            "KQ50": kq[0.5], "KQ90": kq[0.9],
            "lead": [sum(x.get("lead_hits", [0] * len(LEAD_X))[i] for x in Q) / sq("hn") if sq("hn") else math.nan for i in range(len(LEAD_X))]}


def shifted(f, dur, rng):
    lo, hi = WARM, dur - SHUT
    L = hi - lo
    off = rng.uniform(0, L)
    out = []
    for a, b in f["spans"]:
        a2 = (a - lo + off) % L + lo
        out.append((a2, a2 + (b - a)))
    return out


def run_part(arg):
    r, a = arg
    rng = np.random.default_rng([SEED, zlib.crc32(r["run"].encode())])   # 2026-11-21: was Python hash() (randomised per process)
    prep(r)
    g_all, g_aqm = "all", f"AQM {r['aqm']}"
    g_camp = f"campaign {r['campaign'].split('_')[-1]}"
    out = {"per": defaultdict(lambda: defaultdict(lambda: ([], []))), "shift": defaultdict(dict), "nowq": [],
           "check": None, "early": defaultdict(lambda: ([], []))}
    tp = fp = 0
    for s, f in r["flows"].items():
        if f["_W"] is None and f["gtl"]:
            out["nowq"].append((r["run"], s))
        for rn, rule in RULES.items():
            T = flow_score(f, r["duration"], rule)
            Q = gtq_score(f, rule)
            for g in (g_all, g_aqm, g_camp):
                out["per"][rn][g][0].append(T)
                out["per"][rn][g][1].append(Q)
            if rn == "current":
                tp += T["tp"]
                fp += T["fp"]
    if a:
        out["check"] = (r["run"], a["tp"], tp, a["fp"], fp)
    sh = {s: [shifted(f, r["duration"], rng) for _ in range(NSHIFT)] for s, f in r["flows"].items()}
    lite = lambda d: {k: v for k, v in d.items() if not isinstance(v, list) or k in ("late_hits", "lead_hits")}  # noqa: E731
    for rn in ("current", "all strict"):
        for k in range(NSHIFT):
            T = [lite(flow_score(f, r["duration"], RULES[rn], sh[s][k])) for s, f in r["flows"].items()]
            Q = [lite(gtq_score(f, RULES[rn], sh[s][k])) for s, f in r["flows"].items()]
            out["shift"][rn][(g_all, k)] = (T, Q)
            out["shift"][rn][(g_aqm, k)] = (T, Q)
    soj = r.get("sojourn") or {}
    for s, f in r["flows"].items():
        hop = min((h for h, v in soj.items() if s in v["clients"]), key=lambda h: len(soj[h]["clients"]), default=None)
        if hop is None or f["_W"] is None:
            continue
        m = np.array([np.nan if v is None else v for v in soj[hop]["median_ms"]], float)
        W = f["_W"]
        starts = sorted(x for x, y in f["spans"] if x >= WARM)
        for a_on, b_on in f["gtl"]:
            hit = next((x for x in starts if a_on - PRE <= x < a_on), None)
            if hit is None:
                continue
            span = r["duration"] - WARM - SHUT
            for which, x in (("real", hit), ("shift", (hit - WARM + rng.uniform(0, span)) % span + WARM)):
                i0, i1, i2 = int((x - W) / 0.1), int(x / 0.1), int((x + (a_on - hit)) / 0.1) + 1
                seg_b, seg_a = m[max(0, i0):max(i1, i0 + 1)], m[i1:max(i2, i1 + 1)]
                bef = float(np.nanmedian(seg_b)) if np.isfinite(seg_b).any() else math.nan
                aft = float(np.nanmedian(seg_a)) if np.isfinite(seg_a).any() else math.nan
                out["early"][r["aqm"]][0 if which == "real" else 1].append((bef, aft - bef))
    out["per"] = {k: dict(v) for k, v in out["per"].items()}
    out["shift"] = dict(out["shift"])
    out["early"] = dict(out["early"])
    for f in r["flows"].values():
        for k in ("_code", "_inep"):
            f.pop(k, None)
    return out


def fmt(v, d=3, ms=False):
    if v is None or (isinstance(v, float) and (math.isnan(v))):
        return "-"
    if isinstance(v, float) and math.isinf(v):
        return "not reached"
    return f"{v * 1e3:.0f}" if ms else f"{v:.{d}f}"


def main():
    sys.path.insert(0, str(ROOT / "reports" / "scope-2026-11-20"))
    R = [json.loads(x) for x in (HERE / "stepb" / "rows.jsonl").read_text().splitlines() if x.strip()]
    err = [r for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    a5 = {}
    for x in (ROOT / "reports" / "scope-2026-11-20" / "a5" / "rows.jsonl").read_text().splitlines():
        if x.strip():
            j = json.loads(x)
            a5[j["run"]] = j
    lost = {json.loads(x)["run"] for x in (ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl").read_text()
            .splitlines() if json.loads(x).get("early")}
    from multiprocessing import Pool
    per = defaultdict(lambda: defaultdict(lambda: ([], [])))   # rule -> group -> (T, Q)
    shift = defaultdict(lambda: defaultdict(list))             # rule -> (group, k) -> list of (T, Q)
    nowq, check = [], []
    early_q = defaultdict(lambda: ([], []))
    jobs = int(sys.argv[sys.argv.index("--jobs") + 1]) if "--jobs" in sys.argv else 8
    with Pool(jobs) as pool:
        for res in pool.imap_unordered(run_part, [(r, a5.get(r["run"], {}).get("gtl2")) for r in R], chunksize=2):
            for rn, groups in res["per"].items():
                for g, (T, Q) in groups.items():
                    per[rn][g][0].extend(T)
                    per[rn][g][1].extend(Q)
            for rn, d_ in res["shift"].items():
                for key, v in d_.items():
                    shift[rn][key].append(v)
            nowq += res["nowq"]
            if res["check"]:
                check.append(res["check"])
            for aqm, (a, b) in res["early"].items():
                early_q[aqm][0].extend(a)
                early_q[aqm][1].extend(b)
    used = {r["run"] for r in R}
    L = ["# Scoring audit step B: strict re-scoring next to the current numbers (2026-11-21; 547 in-scope runs of 5a; "
         "frozen detector v2-owd, frozen truths)\n",
         f"Client disconnects (standing rule): {len(used & lost)} of {len(used)} runs had a client whose connection "
         "ended early.\n",
         f"Few-runs notice: pooled over {len(used)} runs; per-AQM rows rest on 2-200 runs (counts in 5a). Row errors: "
         f"{len(err)}.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    bad = [c for c in check if c[1] != c[2] or c[3] != c[4]]
    L.append(f"Check: current-rule GT-L TP / FP reproduce the 5a rows in {len(check) - len(bad)} of {len(check)} runs"
             + (f" (differ: {bad[:5]})" if bad else "") + ".\n")
    L.append(f"Flows with GT-L episodes but no GT-Q episode (left out of S1, listed, no substitute): {len(nowq)}"
             + (f" ({', '.join(f'{a}:{b}' for a, b in nowq[:12])}{' ...' if len(nowq) > 12 else ''})" if nowq else "")
             + ".\n")
    HEAD = ("P_Q", "HARM", "LOBS50", "LOBS90", "L050", "L090", "R", "AON", "P_L", "FA", "D50", "D90")
    LAB = {"P_Q": "precision (GT-Q)", "HARM": "on at harm (GT-H)", "LOBS50": "L_obs p50 ms", "LOBS90": "L_obs p90 ms",
           "L050": "L_0 p50 ms", "L090": "L_0 p90 ms", "R": "GT-L onset R", "AON": "GT-L alarm-on R",
           "P_L": "GT-L precision", "FA": "FA / min (GT-L)", "D50": "GT-L delay p50 ms", "D90": "GT-L delay p90 ms"}
    MS = {"LOBS50", "LOBS90", "L050", "L090", "D50", "D90"}
    summ = {rn: {g: summarize(*per[rn][g]) for g in per[rn]} for rn in RULES}
    cur = summ["current"]["all"]

    def survives(k, v):
        c = cur[k]
        if not (np.isfinite(v) and np.isfinite(c)):
            return "-"
        if k in MS or k == "FA":
            return "yes" if abs(v - c) <= 0.1 * max(abs(c), 1e-9) else "no"
        return "yes" if abs(v - c) <= 0.02 else "no"
    allst = summ["all strict"]["all"]
    surv = [LAB[k] for k in HEAD if survives(k, allst[k]) == "yes"]
    fall = [LAB[k] for k in HEAD if survives(k, allst[k]) == "no"]
    L.insert(1, f"**First line: under all strict rules together, these headline numbers survive (within 0.02 / 10 %, "
                f"proposed criterion): {', '.join(surv) or 'none'}; these do not: {', '.join(fall) or 'none'}.**\n")
    L.append("## Headline numbers, all runs: current vs each strict variant\n")
    L.append("| rule | " + " | ".join(LAB[k] for k in HEAD) + " |")
    L.append("|---" * (len(HEAD) + 1) + "|")
    for rn in RULES:
        m = summ[rn]["all"]
        L.append(f"| {rn} | " + " | ".join(fmt(m[k], ms=k in MS) + ("" if rn == "current" else
                                             f" ({survives(k, m[k])})") for k in HEAD) + " |")
    L.append("")
    L.append("## Delay, current vs unclipped vs censored (Kaplan-Meier)\n")
    L.append("| group | GT-L delay p50 / p90 ms (clipped) | unclipped p50 / p90 ms | share early | KM p50 / p90 ms (misses "
             "censored) | GT-Q L_obs p50 / p90 ms | GT-Q KM p50 / p90 ms |")
    L.append("|---" * 7 + "|")
    for g, m in sorted(summ["current"].items()):
        L.append(f"| {g} | {fmt(m['D50'], ms=True)} / {fmt(m['D90'], ms=True)} | {fmt(m['DU50'], ms=True)} / "
                 f"{fmt(m['DU90'], ms=True)} | {fmt(m['early'])} | {fmt(m['KM50'], ms=True)} / {fmt(m['KM90'], ms=True)} | "
                 f"{fmt(m['LOBS50'], ms=True)} / {fmt(m['LOBS90'], ms=True)} | {fmt(m['KQ50'], ms=True)} / "
                 f"{fmt(m['KQ90'], ms=True)} |")
    L.append("")
    L.append("## Curves (current rules)\n")
    L.append("| group | lateness: share of GT-L episodes with a start by t_on + " + " / ".join(f"{x:g}" for x in LATE_X)
             + " s | lead: share of harmful GT-Q episodes with a start >= " + " / ".join(f"{x:g}" for x in LEAD_X)
             + " s before t_harm |")
    L.append("|---|---|---|")
    for g, m in sorted(summ["current"].items()):
        L.append(f"| {g} | " + " / ".join(fmt(v) for v in m["late"]) + " | " + " / ".join(fmt(v) for v in m["lead"]) + " |")
    L.append("")
    L.append("## Per AQM and campaign: current vs all strict\n")
    L.append("| group | " + " | ".join(f"{LAB[k]} cur / strict" for k in HEAD) + " |")
    L.append("|---" * (len(HEAD) + 1) + "|")
    for g in sorted(summ["current"]):
        if g == "all":
            continue
        a, b = summ["current"][g], summ["all strict"][g]
        L.append(f"| {g} | " + " | ".join(f"{fmt(a[k], ms=k in MS)} / {fmt(b[k], ms=k in MS)}" for k in HEAD) + " |")
    L.append("")
    L.append("## Shifted-alarm baseline (100 circular shifts per flow, seed 20261119): mean [2.5, 97.5 %]\n")
    L.append("| rule | group | precision (GT-Q) | on at harm | GT-L onset R | GT-L alarm-on R | GT-L precision | FA / min | "
             "frozen detector (same rule): precision (GT-Q) / on at harm / onset R / alarm-on R |")
    L.append("|---" * 9 + "|")
    shs = {}
    for rn in ("current", "all strict"):
        groups = sorted({g for g, _ in shift[rn]})
        for g in groups:
            vals = defaultdict(list)
            for k in range(NSHIFT):
                parts = shift[rn].get((g, k), [])
                T = [t for tt, qq in parts for t in tt]
                Q = [q for tt, qq in parts for q in qq]
                m = summarize(T, Q)
                for kk in ("P_Q", "HARM", "R", "AON", "P_L", "FA"):
                    vals[kk].append(m[kk])
            ci = {kk: (float(np.nanmean(v)), float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5)))
                  for kk, v in vals.items()}
            shs[f"{rn}|{g}"] = ci
            real = summ[rn].get(g, {})
            L.append(f"| {rn} | {g} | " + " | ".join(f"{fmt(c[0])} [{fmt(c[1], 2)}, {fmt(c[2], 2)}]" for c in
                                                     (ci["P_Q"], ci["HARM"], ci["R"], ci["AON"], ci["P_L"], ci["FA"]))
                     + f" | {fmt(real.get('P_Q'))} / {fmt(real.get('HARM'))} / {fmt(real.get('R'))} / "
                     f"{fmt(real.get('AON'))} |")
    L.append("")
    L.append("## 2a. Bottleneck queue sojourn around early detections vs shifted times (ms; p10 / p50 / p90)\n")
    L.append("| AQM | early starts | sojourn over [a - W, a]: real | shifted | rise from before a to [a, t_on]: real | "
             "shifted |")
    L.append("|---" * 6 + "|")
    for aqm, (re_, shf) in sorted(early_q.items()):
        def p3(v):
            v = [x for x in v if np.isfinite(x)]
            return "-" if not v else " / ".join(f"{np.percentile(v, q):.1f}" for q in (10, 50, 90))
        L.append(f"| {aqm} | {len(re_)} | {p3([x[0] for x in re_])} | {p3([x[0] for x in shf])} | "
                 f"{p3([x[1] for x in re_])} | {p3([x[1] for x in shf])} |")
    L.append("")
    (HERE / "stepb-report.md").write_text("\n".join(L) + "\n")
    (HERE / "stepb-shifts.json").write_text(json.dumps(shs))
    (HERE / "stepb-summary.json").write_text(json.dumps({rn: {g: {k: v for k, v in m.items()}
                                                               for g, m in d.items()} for rn, d in summ.items()},
                                                         default=float))
    print("\n".join(L[:30]))


if __name__ == "__main__":
    main()
