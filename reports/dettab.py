"""Standard detector table (user 2026-11-21, standing items C and D), built on the scoring audit's current-rule scorer
(reports/scoring-audit-2026-11-19/stepb_report.py: flow_score, gtq_score, prep; unchanged) so every detector is scored
by the same code as the frozen detector's 5a / step-B numbers.

Columns (roles of the ground-truth spec):
  precision (GT-Q); alarm on at the GT-H 600 ms harm onset; delay from the GT-Q onset: L_obs p50 / p90 over detected
  episodes, Kaplan-Meier p90 with misses censored at the collar end, and the delay curve = share of GT-Q episodes
  (misses included) with an alarm start in the collar by t_obs + 0.25 / 0.5 / 1 / 2 s;
  GT-L side: onset recall (2 s rule), alarm-on recall, stimulus recall (share of client-stimuli with >= 1 detected GT-L
  episode starting in [start, end + 1 s]), the three-way split of missed GT-L episodes (alarm already on / alarm later
  than 2 s / no alarm), false alarms per minute of CLEAR time.
"""
from __future__ import annotations

import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "scoring-audit-2026-11-19"))
import stepb_report as S  # noqa: E402

CURVE_X = (0.25, 0.5, 1.0, 2.0)


def stim_counts(f, r, spans):
    st = sorted(a for a, b in spans if a >= S.WARM)
    n = d = 0
    for lo, hi, *_ in r["stimuli"]:
        E = [(a, b) for a, b in f["gtl"] if lo <= a <= hi + 1.0 and a >= S.WARM]
        if not E:
            continue
        n += 1
        d += any(any(a - S.PRE <= z <= min(b, a + S.POST) for z in st) for a, b in E)
    return n, d


def score_run(r, spans_of, dets, groups, rule=None):
    """r: a step-B row (prep is applied here); spans_of(det, flow) -> spans or None (flow not covered by det);
    groups: list of group labels for this run. -> {(det, group): [T dicts, Q dicts, stim [n, d]]}"""
    rule = rule or {}
    S.prep(r)
    out = {}
    for det in dets:
        Ts, Qs, sd = [], [], [0, 0]
        for s, f in r["flows"].items():
            sp = spans_of(det, s)
            if sp is None:
                continue
            T = S.flow_score(f, r["duration"], rule, sp)
            Q = S.gtq_score(f, rule, sp)
            Ts.append({k: v for k, v in T.items()})
            Qs.append({k: v for k, v in Q.items()})
            n, d = stim_counts(f, r, sp)
            sd[0] += n
            sd[1] += d
        for g in groups:
            out[(det, g)] = [Ts, Qs, sd]
    for f in r["flows"].values():
        for k in ("_code", "_inep"):
            f.pop(k, None)
    return out


def merge(acc, part):
    for k, (T, Q, sd) in part.items():
        a = acc.setdefault(k, [[], [], [0, 0], 0])
        a[0] += T
        a[1] += Q
        a[2][0] += sd[0]
        a[2][1] += sd[1]
        a[3] += 1          # runs
    return acc


def summary(a):
    T, Q, sd, nr = a
    m = S.summarize(T, Q)
    lobs = [v for x in Q for v in x.get("lobs", [])]
    ncol = sum(len(x.get("km_t", [])) for x in Q)
    m["curve_q"] = [sum(1 for v in lobs if v <= x) / ncol if ncol else math.nan for x in CURVE_X]
    m["curve_l"] = m["late"][:4]
    m["stimR"] = sd[1] / sd[0] if sd[0] else math.nan
    m["stim_n"] = sd[0]
    m["runs"] = nr
    m["ncol"] = ncol
    return m


def fmt(v, d=3, ms=False):
    return S.fmt(v, d, ms)


HEAD = ("| detector | runs | precision (GT-Q) | on at harm (n) | L_obs p50 / p90 ms | L_obs KM p90 ms (censored) | GT-Q "
        "delay curve <= 0.25 / 0.5 / 1 / 2 s | GT-L onset R | alarm-on R | stimulus R | GT-L misses: already on / later "
        "than 2 s / none | FA / min | GT-L delay p50 / p90 ms, KM p90 |")


def row(label, m):
    ep = m["ep"]
    mis = m["miss_on"] + m["miss_later"] + m["miss_none"]
    sp = (lambda v: f"{v / mis:.2f}" if mis else "-")  # noqa: E731
    return (f"| {label} | {m['runs']} | {fmt(m['P_Q'])} | {fmt(m['HARM'])} ({int(m["hn"] or 0)}) | {fmt(m['LOBS50'], ms=True)} / "
            f"{fmt(m['LOBS90'], ms=True)} | {fmt(m['KQ90'], ms=True)} | "
            + " / ".join(fmt(x, 2) for x in m["curve_q"]) + f" | {fmt(m['R'])} | {fmt(m['AON'])} | {fmt(m['stimR'])} | "
            f"{sp(m['miss_on'])} / {sp(m['miss_later'])} / {sp(m['miss_none'])} ({int(mis)} of {int(ep)}) | "
            f"{fmt(m['FA'])} | {fmt(m['D50'], ms=True)} / {fmt(m['D90'], ms=True)}, {fmt(m['KM90'], ms=True)} |")


def table(acc, dets, group, labels=None):
    L = [HEAD, "|---" * 13 + "|"]
    for det in dets:
        a = acc.get((det, group))
        if a:
            L.append(row((labels or {}).get(det, det), summary(a)))
    return L
