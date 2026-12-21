#!/usr/bin/env python3
"""In-episode evidence MEASUREMENT (user 2026-11-20). DEVELOPMENT on validation runs, POST-HOC (after the A.4
result). Measurement only: no change to NPR, the event formation or any frozen tool; no grouping rule; no method
scored. Seed r1 runs only (33 runs, list RUNS); r2 / r3+ of these cells and L3-L6 are never read.

    evid.py rows [--only RUN,...] [--jobs 2]   -> evid/rows/<run>.json

Gate: the frozen detector (v2-owd, shadow_v2_frozen ticks, s3.run_cusum with the frozen G_ref, s5.on_spans at
THETA_ON; as a4-diag/diag.detector). Only time inside a client's alarm spans is looked at.

Inputs per client (GT3 source A, gt3.source_a): 5 ms send-time bins, owd_min, packets sent, packets timed.
  queue delay q = owd_min - base, two bases side by side (user 2026-11-20):
    "roll":   rolling minimum over BASE_WIN_S = 10 s (gt3.Params.base_window_s; gt3._rolling_min), per bin;
    "frozen": the rolling base at the last bin with a value before the alarm span starts, held through the span.
  loss per bin = max(0, sent - timed) (GT3's loss channel, per bin instead of per 1 s window).
Sub-events (proposed; every constant swept, none chosen):
  rise at t: q(t + TAU) - q(t) >= A, consecutive qualifying bins collapsed into one sub-event at the first bin;
  fall: the same with <= -A.  TAU in TAUS, A in AMPS.
  loss burst: lossy bins merged when the gap is <= G (GAPS); time = first lossy bin.
Co-occurrence of a pair (measurement only; nothing pairwise is a method): over the intersection of both clients'
alarm spans, the share of each client's sub-events with one of the same kind in the other client within +-W (WINS),
and |dt| of matched ones. Pieces of the intersection are labelled by the planned stimulus active at their midpoint
(upstream / leaf / none) and by piece length.
Matrix view (non-pairwise): per union alarm episode of the run (merge of every client's spans), columns built from
all clients' rises: greedy, earliest unassigned rise opens a column [t, t + W]; a client is 1 if it has a rise in the
column, NA if it is not in alarm at t or has no OWD value within the column, else 0. Per episode: columns, distinct
patterns, all-1 share, leaf-pure share (the 1 set = the non-NA members of one leaf), leaf-consistent share (1s inside
one leaf), mixed share; mean Jaccard of the columns' 1 sets.
Curve view: Pearson correlation of the differenced q series (bins of DTS) over a pair's intersection.
Router view: per leaf egress, queue delay = backlog bytes * 8 / C_e (router-metrics *-queue.csv, 5 ms); correlation of
the differenced series (bins of DTS) over times when two leaves' clients are both in alarm (pieces >= MIN_PIECE_S).
"""

from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from itertools import combinations
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIAG = ROOT / "reports" / "npr-2026-11-17" / "a4-diag"
sys.path.insert(0, str(DIAG))
import diag  # noqa: E402,F401  (frozen tool paths)

OUT = HERE / "evid"
K1, K2, K3 = "2026-11-16_0105_v4-K1", "2026-11-16_0105_v4-K2", "2026-11-16_0105_v4-K3"
RUNS = {  # (campaign, run): group
    **{(K2, f"v4-N4-hconc-{f}-pfifo-r1"): "a" for f in ("f000", "f025", "f050", "f100")},
    **{(K3, f"v4-L9-sbnsb-{v}-pfifo-r1"): "a" for v in ("sb", "nsb")},
    **{(K3, f"v4-L1-fbload-def-{q}-r1"): "a" for q in ("codel", "pfifo", "pie")},
    **{(K3, f"v4-L2-fbcross-{x}-{q}-r1"): "a" for x in ("x20", "x40", "x60", "x80") for q in ("codel", "pie")},
    **{(K1, f"v4-A2-sburst-def-{q}-r1"): "b" for q in ("cake", "codel", "fq_codel", "pfifo", "pie", "red")},
    **{(K1, f"v4-G1-sburst-{n}-{q}-r1"): "b" for n in ("n8", "n24") for q in ("codel", "pfifo")},
    **{(K2, f"v4-T2-sburst-jit5-{q}-r1"): "b" for q in ("codel", "pfifo")},
    **{(K1, f"v4-A4-hhier-def-{q}-r1"): "c" for q in ("codel", "fq_codel", "pfifo", "pie")},
}
TICK_CACHES = (ROOT / "reports" / "npr-2026-11-17" / "a4" / "valset" / "cache",
               ROOT / "reports" / "scoring-audit-2026-11-19" / "k1" / "farm")
BIN_S = 0.005                       # GT3 source A bin
BASE_WIN_S = 10.0                   # gt3.Params.base_window_s
TAUS = (0.020, 0.050, 0.100)        # (proposed) s
AMPS = (2.0, 5.0, 10.0, 20.0)       # (proposed) ms
GAPS = (0.010, 0.050)               # (proposed) s
WINS = (0.005, 0.010, 0.020, 0.050, 0.100, 0.200)   # (proposed) s
DTS = (0.005, 0.020, 0.050, 0.100)  # (proposed) s, curve / router bins
LEN_BINS = (0, 2, 5, 10, 20, 1e9)   # s, episode / piece length classes
MIN_PIECE_S = 1.0                   # (proposed) shortest piece for a correlation
BASE_TOL_S = 0.010                  # two bases: a sub-event counts as the same when within +-10 ms
EXAMPLES = ("v4-N4-hconc-f100-pfifo-r1", "v4-L9-sbnsb-nsb-pfifo-r1", "v4-L1-fbload-def-pie-r1",
            "v4-A4-hhier-def-pfifo-r1", "v4-A2-sburst-def-pfifo-r1")
EX_COMBO = (0.050, 5.0, 0.020)      # matrix picture only (the sweep statistics cover every combination)


def lenbin(x):
    for i in range(len(LEN_BINS) - 1):
        if LEN_BINS[i] <= x < LEN_BINS[i + 1]:
            return f"{LEN_BINS[i]:g}-{LEN_BINS[i + 1]:g}" if LEN_BINS[i + 1] < 1e8 else f">={LEN_BINS[i]:g}"
    return "?"


def intersect(A, B):
    out, i, j = [], 0, 0
    while i < len(A) and j < len(B):
        a, b = max(A[i][0], B[j][0]), min(A[i][1], B[j][1])
        if b > a:
            out.append((a, b))
        if A[i][1] < B[j][1]:
            i += 1
        else:
            j += 1
    return out


def merge(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def inside(t, iv):
    if not iv:
        return np.zeros(len(t), bool)
    m = np.zeros(len(t), bool)
    for a, b in iv:
        m |= (t >= a) & (t <= b)
    return m


def steps(t, q, span, tau, amp):
    """rises and falls of q inside one span (q on the 5 ms grid t, nan allowed)."""
    a, b = span
    k = int(round(tau / BIN_S))
    m = (t >= a) & (t <= b - tau)
    idx = np.nonzero(m)[0]
    idx = idx[idx + k < len(q)]
    d = q[idx + k] - q[idx]
    out = {}
    for name, sel in (("rise", d >= amp), ("fall", d <= -amp)):
        ii = idx[sel & np.isfinite(d)]
        if len(ii):
            first = np.concatenate(([True], np.diff(ii) > 1))
            out[name] = t[ii[first]]
        else:
            out[name] = np.array([])
    return out


def bursts(t, lost, span, gap):
    a, b = span
    ii = np.nonzero((t >= a) & (t <= b) & (lost > 0))[0]
    if not len(ii):
        return np.array([])
    tt = t[ii]
    first = np.concatenate(([True], np.diff(tt) > gap + 1e-9))
    return tt[first]


def matched(x, y, w):
    """for each x, |dt| to the nearest y (inf if none) -> (n matched within w, dts of matched)."""
    if not len(x) or not len(y):
        return 0, []
    j = np.searchsorted(y, x)
    lo = np.abs(x - y[np.clip(j - 1, 0, len(y) - 1)])
    hi = np.abs(y[np.clip(j, 0, len(y) - 1)] - x)
    dt = np.minimum(lo, hi)
    ok = dt <= w + 1e-9
    return int(ok.sum()), dt[ok].tolist()


def binned(t, q, dt):
    k = max(1, int(round(dt / BIN_S)))
    n = len(q) // k
    qq = q[: n * k].reshape(n, k)
    with np.errstate(invalid="ignore"):
        v = np.nanmean(qq, axis=1)
    return t[: n * k: k], v


def corr_diff(ta, xa, xb, pieces):
    """Pearson of the differenced series over pieces (finite pairs only)."""
    xs, ys = [], []
    for a, b in pieces:
        m = (ta >= a) & (ta <= b)
        dx, dy = np.diff(xa[m]), np.diff(xb[m])
        ok = np.isfinite(dx) & np.isfinite(dy)
        xs.append(dx[ok])
        ys.append(dy[ok])
    x, y = (np.concatenate(xs), np.concatenate(ys)) if xs else (np.array([]), np.array([]))
    if len(x) < 10 or x.std() == 0 or y.std() == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


# ------------------------------------------------------------------------------------------------------ worker

def tick_dir(camp, run):
    for c in TICK_CACHES:
        p = c / camp / run / "shadow-v2"
        if (p / "ticks-frozen-owd").exists():
            return p
    p = OUT / "cache" / camp / run / "shadow-v2"       # built here (frozen builder), never in the run folder
    p.mkdir(parents=True, exist_ok=True)
    return p


def worker(item):
    try:
        return _worker(*item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item[1], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def _worker(camp, run_name, group):
    import os
    import time

    import det_eval as d
    import gt3
    import k5_contrib as K
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    t_start = time.time()
    rd = ROOT / ".runs" / camp / run_name
    before = K.folder_state(rd)
    fd = OUT / "farm" / camp / run_name
    fd.mkdir(parents=True, exist_ok=True)
    if not (fd / "shadow-v2").exists() and not (fd / "shadow-v2").is_symlink():
        os.symlink(tick_dir(camp, run_name), fd / "shadow-v2")
    fd = K.farm(rd, OUT / "farm")
    if (fd / "shadow-v2").resolve() == (rd / "shadow-v2").resolve():
        raise RuntimeError("tick folder would be the run folder's")
    plan = json.loads((rd / "v3-plan.json").read_text())
    eg = plan["egress"]
    sets = {n: frozenset(e["clients"]) for n, e in eg.items()}
    leaves = {n: s for n, s in sets.items() if not any(o < s for m, o in sets.items() if m != n)}
    leaf_of = {c: n for n, s in leaves.items() for c in s}
    clients = sorted(leaf_of)
    run = d.Run(fd)
    r2._setup()
    spans = {}
    for s, df in r2.flows(run).items():
        if s in leaf_of:
            r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
            spans[s] = [(max(a, d.WARMUP_S), b) for a, b, _ in s5.on_spans(r, s3.THETA_ON) if b > d.WARMUP_S]
    topo = run.topology["subscribers"]
    rate = {c: topo[c]["rate_kbps"] for c in clients}
    stim = []
    with open(rd / "v3-stimuli.csv") as fh:
        for x in csv.DictReader(fh):
            stim.append((float(x["start"]), float(x["end"]), x["target"]))

    def stim_label(t):
        tg = {g for a, b, g in stim if a <= t <= b}
        if not tg:
            return "none"
        if any(g not in leaves for g in tg):
            return "upstream"
        return "leaf"

    # per client series and sub-events
    S, base_med = {}, {}
    for c in clients:
        t, owd, sent, timed = gt3.source_a(fd, c)
        fin = np.isfinite(owd)
        base = np.full(len(t), np.nan)
        if fin.sum():
            bm = gt3._rolling_min(t[fin], owd[fin], BASE_WIN_S)
            base = np.interp(t, t[fin], bm)
        lost = np.maximum(0.0, sent - timed)
        qr = owd - base
        qf = qr.copy()
        for a, b in spans.get(c, []):
            m = (t >= a) & (t <= b)
            pre = np.nonzero(fin & (t < a))[0]
            if len(pre):
                qf[m] = owd[m] - base[pre[-1]]
        base_med[c] = float(np.nanmedian(base)) if fin.sum() else None
        ev = {}
        for bname, q in (("roll", qr), ("frozen", qf)):
            for tau in TAUS:
                for amp in AMPS:
                    acc = {"rise": [], "fall": []}
                    for sp in spans.get(c, []):
                        st = steps(t, q, sp, tau, amp)
                        acc["rise"].append(st["rise"])
                        acc["fall"].append(st["fall"])
                    for k in acc:
                        ev[(bname, tau, amp, k)] = np.sort(np.concatenate(acc[k])) if acc[k] else np.array([])
        for g in GAPS:
            bb = [bursts(t, lost, sp, g) for sp in spans.get(c, [])]
            ev[("loss", g)] = np.sort(np.concatenate(bb)) if bb else np.array([])
        S[c] = {"t": t, "qr": qr, "qf": qf, "ev": ev, "fin": fin}

    out = {"run": run_name, "campaign": camp, "group": group, "aqm": plan["aqm"], "block": plan["block"],
           "type": plan["type"], "variant": plan["variant"], "rep": plan["rep"], "clients": clients,
           "leaf_of": leaf_of, "n_leaves": len(leaves), "rate_kbps": rate, "base_med_ms": base_med,
           "spans": {c: spans.get(c, []) for c in clients},
           "constants": {"BIN_S": BIN_S, "BASE_WIN_S": BASE_WIN_S, "TAUS": TAUS, "AMPS": AMPS, "GAPS": GAPS,
                         "WINS": WINS, "DTS": DTS, "LEN_BINS": LEN_BINS[:-1], "MIN_PIECE_S": MIN_PIECE_S,
                         "BASE_TOL_S": BASE_TOL_S}}
    combos = [(b, tau, amp, k) for b in ("roll", "frozen") for tau in TAUS for amp in AMPS for k in ("rise", "fall")]
    kinds = combos + [("loss", g) for g in GAPS]
    key = lambda k: "|".join(str(x) for x in k)   # noqa: E731

    # 1. counts per client span (by span length), and roll vs frozen differences
    cnt = []
    for c in clients:
        for sp in spans.get(c, []):
            L = sp[1] - sp[0]
            row = {"client": c, "len": L, "n": {}}
            for k in kinds:
                x = S[c]["ev"][k]
                row["n"][key(k)] = int(((x >= sp[0]) & (x <= sp[1])).sum())
            diff = {}
            for tau in TAUS:
                for amp in AMPS:
                    for kk in ("rise", "fall"):
                        xr = S[c]["ev"][("roll", tau, amp, kk)]
                        xf = S[c]["ev"][("frozen", tau, amp, kk)]
                        xr = xr[(xr >= sp[0]) & (xr <= sp[1])]
                        xf = xf[(xf >= sp[0]) & (xf <= sp[1])]
                        mr, _ = matched(xr, xf, BASE_TOL_S)
                        mf, _ = matched(xf, xr, BASE_TOL_S)
                        diff[f"{tau}|{amp}|{kk}"] = [len(xr), len(xf), len(xr) - mr, len(xf) - mf]
            row["base_diff"] = diff
            cnt.append(row)
    out["counts"] = cnt

    # 2/3/5. pairs (curve bins on the common 5 ms grid of source A, per client once)
    BN = {(c, dt): binned(S[c]["t"], S[c]["qr"], dt) for c in clients for dt in DTS}
    pairs = []
    for a, b in combinations(clients, 2):
        I = intersect(spans.get(a, []), spans.get(b, []))
        if not I:
            continue
        pieces = [(x, y, stim_label((x + y) / 2), lenbin(y - x)) for x, y in I]
        rec = {"a": a, "b": b, "same_leaf": leaf_of[a] == leaf_of[b], "same_rate": rate[a] == rate[b],
               "dbase_ms": (abs(base_med[a] - base_med[b]) if base_med[a] is not None and base_med[b] is not None
                            else None), "overlap_s": sum(y - x for x, y in I), "by": {}}
        for lab in sorted({(p[2], p[3]) for p in pieces}) + [("all", "all")]:
            PI = [(x, y) for x, y, s, l in pieces if lab == ("all", "all") or (s, l) == lab]
            res = {"s": sum(y - x for x, y in PI)}
            for k in kinds:
                xa = S[a]["ev"][k]
                xb = S[b]["ev"][k]
                xa, xb = xa[inside(xa, PI)], xb[inside(xb, PI)]
                row = []
                for w in WINS:
                    ma, da = matched(xa, xb, w)
                    mb, db = matched(xb, xa, w)
                    dd = da + db
                    row.append([len(xa), len(xb), ma, mb, float(np.median(dd)) if dd else None,
                                float(np.percentile(dd, 90)) if dd else None])
                res[key(k)] = row
            if lab == ("all", "all"):
                cv = {}
                for dt in DTS:
                    ta, va = BN[(a, dt)]
                    tb, vb = BN[(b, dt)]
                    n = min(len(va), len(vb))
                    cv[str(dt)] = corr_diff(ta[:n], va[:n], vb[:n], [(x, y) for x, y in PI if y - x >= MIN_PIECE_S])
                res["curve"] = cv
            rec["by"]["|".join(lab)] = res
        pairs.append(rec)
    out["pairs"] = pairs

    # 4. matrix view (non-pairwise), per union alarm episode
    sp_arr = {c: (np.array([p for p, _ in spans.get(c, [])]), np.array([q for _, q in spans.get(c, [])]))
              for c in clients}
    cum = {c: np.concatenate(([0], np.cumsum(S[c]["fin"]))) for c in clients}

    def in_alarm(c, x):
        st, en = sp_arr[c]
        i = np.searchsorted(st, x, side="right") - 1
        return i >= 0 and x <= en[i]

    def has_value(c, a, b):
        t = S[c]["t"]
        i, j = np.searchsorted(t, a), np.searchsorted(t, b, side="right")
        return cum[c][j] - cum[c][i] > 0

    U = merge([sp for c in clients for sp in spans.get(c, [])])
    mats = []
    for ua, ub in U:
        ep = {"start": ua, "end": ub, "len": ub - ua, "label": stim_label((ua + ub) / 2), "stats": {}}
        for b in ("roll", "frozen"):
            for tau in TAUS:
                for amp in AMPS:
                    allr = sorted((float(x), c) for c in clients for x in S[c]["ev"][(b, tau, amp, "rise")]
                                  if ua <= x <= ub)
                    for w in WINS:
                        cols, used = [], set()
                        for i, (x, c) in enumerate(allr):
                            if i in used:
                                continue
                            ones = set()
                            for j in range(i, len(allr)):
                                if allr[j][0] > x + w + 1e-9:
                                    break
                                if j not in used and allr[j][1] not in ones:
                                    ones.add(allr[j][1])
                                    used.add(j)
                            col = {}
                            for cc in clients:
                                col[cc] = 1 if cc in ones else ("NA" if not in_alarm(cc, x) or
                                                                not has_value(cc, x, x + w) else 0)
                            cols.append((x, col))
                        st = matrix_stats(cols, leaves)
                        ep["stats"][f"{b}|{tau}|{amp}|{w}"] = st
                        if run_name in EXAMPLES and (tau, amp, w) == EX_COMBO:
                            ep.setdefault("example", {})[b] = [[x, [col[cc] for cc in sorted(
                                clients, key=lambda z: (leaf_of[z], z))]] for x, col in cols]
        mats.append(ep)
    out["matrix"] = mats
    out["order"] = sorted(clients, key=lambda z: (leaf_of[z], z))

    # 6. router view: per leaf queue delay, correlation over times both leaves' clients are in alarm
    rv = []
    if len(leaves) >= 2:
        iface = {}
        with open(rd / "router-trace" / "interfaces.csv") as fh:
            for x in csv.DictReader(fh):
                iface[x["hop"]] = (x["router"], x["iface"])
        Q = {}
        for n in leaves:
            hop = eg[n]["hop"]
            rt, ifc = iface[hop]
            qf_ = rd / "router-metrics" / rt / f"{ifc}-queue.csv"
            arr = np.genfromtxt(qf_, delimiter=",", skip_header=1, usecols=(0, 2))
            tq = (arr[:, 0] - run.epoch_mono_ns) / 1e9
            Q[n] = (tq, arr[:, 1] * 8 / (eg[n]["C_e_mbps"] * 1e6) * 1000)
        al = {n: merge([sp for c in leaves[n] for sp in spans.get(c, [])]) for n in leaves}
        for x, y in combinations(sorted(leaves), 2):
            I = [(p, q) for p, q in intersect(al[x], al[y]) if q - p >= MIN_PIECE_S]
            row = {"leaves": [x, y], "both_alarm_s": sum(q - p for p, q in I), "pieces": len(I), "corr": {},
                   "per_piece": {}}
            for dt in DTS:
                g0 = max(Q[x][0][0], Q[y][0][0])
                grid = np.arange(g0, min(Q[x][0][-1], Q[y][0][-1]), dt)
                vx = np.interp(grid, Q[x][0], Q[x][1])
                vy = np.interp(grid, Q[y][0], Q[y][1])
                row["corr"][str(dt)] = corr_diff(grid, vx, vy, I)
                row["per_piece"][str(dt)] = [[p, q, corr_diff(grid, vx, vy, [(p, q)])] for p, q in I]
            rv.append(row)
    out["router"] = rv
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["run_folder_unchanged"] = True
    out["cpu_s"] = time.time() - t_start
    return out


def matrix_stats(cols, leaves):
    n = len(cols)
    if not n:
        return {"cols": 0}
    pats, allone, pure, cons, mixed, single = set(), 0, 0, 0, 0, 0
    sets_ = []
    for _, col in cols:
        ones = frozenset(c for c, v in col.items() if v == 1)
        valid = frozenset(c for c, v in col.items() if v != "NA")
        pats.add((ones, valid))
        sets_.append(ones)
        if len(ones) == 1:
            single += 1
        if ones == valid:
            allone += 1
        lv = {n_ for n_, s in leaves.items() if ones & s}
        if len(lv) == 1:
            L = leaves[next(iter(lv))]
            cons += 1
            if ones == (L & valid) and len(ones) >= 2:
                pure += 1
        elif len(lv) >= 2:
            mixed += 1
    jac = []
    for i in range(len(sets_)):
        for j in range(i + 1, min(len(sets_), i + 50)):
            u = sets_[i] | sets_[j]
            if u:
                jac.append(len(sets_[i] & sets_[j]) / len(u))
    return {"cols": n, "patterns": len(pats), "all1": allone / n, "pure": pure / n, "consistent": cons / n,
            "mixed": mixed / n, "single": single / n, "jaccard": float(np.mean(jac)) if jac else None}


def main(argv):
    if argv[:1] != ["rows"]:
        print(__doc__)
        return 2
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    (OUT / "rows").mkdir(parents=True, exist_ok=True)
    todo = [(c, r, g) for (c, r), g in RUNS.items() if (not only or r in only)
            and not (OUT / "rows" / f"{r}.json").exists()]
    for c, r, _ in todo:
        if not r.endswith("-r1") or r.split("-")[1] in ("L3", "L4", "L5", "L6"):
            raise SystemExit(f"not allowed: {r}")
    print(f"{len(todo)} runs", flush=True)
    with Pool(jobs, maxtasksperchild=1) as pool:
        for i, r in enumerate(pool.imap_unordered(worker, todo), 1):
            name = r["run"]
            if "error" in r:
                (OUT / "rows" / f"{name}.error.json").write_text(json.dumps(r))
            else:
                (OUT / "rows" / f"{name}.json").write_text(json.dumps(
                    r, default=lambda o: None if isinstance(o, float) and not math.isfinite(o) else
                    sorted(o) if isinstance(o, (set, frozenset)) else str(o)))
            print(f"  {i}/{len(todo)} {name}{' ERROR ' + r['error'] if 'error' in r else ''}"
                  f"{'' if 'error' in r else ' cpu %.0f s' % r['cpu_s']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
