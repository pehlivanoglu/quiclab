#!/usr/bin/env python3
"""Item 5 (2026-11-22): does a true-leaf member that did not alarm still show the group's queueing-delay rise?
One measurement, no method change. Read-only on runs; writes only into this folder.

    qdelay.py measure [--runs R1,R2,..] [--jobs 2] [--out rows.jsonl]
    qdelay.py report  [--rows rows.jsonl]            -> qdelay-tables.md (included in qdelay.md by hand)

Rules (all FLAG, repeated in qdelay.md):
  Q1 per-ACK queueing delay = owd_us minus the client's causal running minimum of owd_us (expanding minimum over all
     earlier ACKs in ACK-arrival order, since the start of the recording).
  Q2 tick = 33 ms of SEND time (sent_mono_us -> run seconds via det_eval.Run); client tick value = mean of the per-ACK
     queueing delays whose packet was sent in that tick (empty tick = missing). An ACK-time copy (mono_us) is also kept.
  E1 group = plan egress targeted by a non-access stimulus (v3-plan.json egress.<target>.clients, only clients with an
     ACK record). Leaf = an egress with no other egress strictly inside it; others are 'inner'.
  E2 episode = union of overlapping non-access in-scope stimuli on the same target; window [start, end + 0.5 s];
     pre-episode window [start - 2 s, start].
  G1 group component per tick = min / 25 % / median (numpy linear) over the OTHER members (leave-one-out for members;
     all members for non-members); needs >= max(1, ceil(n_others/2)) others with a value in the tick.
  U1 "clearly up": group component > pre median + max(3 x pre std, 2 ms) (pre = same group version, >= 10 ticks).
  S1 slope: least squares of own tick value on group component over window ticks with both (>= 10 ticks).
     smallest residual = min over clearly-up ticks of (own - group component) (own present).
  C1 class 1 = member in the 'ones' of an E1-0.5 event with t0 in [start, end + 1 s]; NA in such an event -> excluded;
     class 2 = other members with >= 10 paired ticks; class 3 = non-member whose every egress has no non-access
     stimulus and which has no access stimulus intersecting [start - 2 s, end + 1 s]; class 4 = member with an access
     stimulus on itself intersecting [start - 2 s, end + 1 s] (T-ACCESS = runs whose stimuli include kind 'access';
     topology kind 'access'); class 4b = access-only window (access stimulus on X, no group stimulus on X's leaf
     intersecting it): X against its leaf's other members.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

sys.dont_write_bytecode = True
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports"))
sys.path.insert(0, str(ROOT / "scripts"))
from runpath import run_dir  # noqa: E402
import det_eval  # noqa: E402

TICK = 0.033
POST = 0.5
PRE = 2.0
ALARM_POST = 1.0
CALM_PRE, CALM_POST = 2.0, 1.0
MIN_TICKS = 10
UP_K, UP_FLOOR = 3.0, 2.0
VERS = ("min", "q25", "med")
QS = {"min": 0.0, "q25": 0.25, "med": 0.5}
SCOPE = ROOT / "reports" / "scope-2026-11-20" / "runs.jsonl"
ROWS0B = ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl"


def load_meta():
    S = {}
    for x in SCOPE.open():
        s = json.loads(x)
        S[s["run"]] = s
    R = {}
    for x in ROWS0B.open():
        r = json.loads(x)
        R[r["run"]] = r
    return S, R


def fragments(r):
    """NPR-B incremental reader at alpha 0.05 on the run's E1-0.5 events (emu_split.py section C)."""
    incr = ROOT / "reports" / "npr-2026-11-17" / "incr"
    sys.path[:0] = [str(incr)]
    import npr_b_incr as I  # noqa: F401
    try:
        import step12
    except ImportError:
        sys.path.append(str(incr.parent))
        import step12
    clients = list(r["clients"])
    rd = I.ReaderBIncr(clients)
    G = []
    for e in r["cands"]["E1-0.5"]:
        rd.add(step12.matrix_col(e, clients))
        G = [frozenset(g) for g in rd.read((0.05,))["groups"][0.05]]
    small = {}
    for c in clients:
        cg = [g for g in G if c in g]
        if cg:
            small[c] = min(cg, key=lambda g: (len(g), sorted(g)))
    parts = defaultdict(list)                      # partition by smallest group (emu_split.py "fragments")
    for c in clients:
        parts[small.get(c, ("none",))].append(c)
    rest = max(parts.values(), key=len)
    sizes = sorted((len(v) for v in parts.values()), reverse=True)
    return {c: (len(small[c]) if c in small else 0, c not in rest) for c in clients}, sizes


def client_ticks(run, sid, nt):
    f = run.sender_file(sid, "acks")
    if not f.exists():
        return None
    a = pd.read_csv(f, usecols=lambda c: c in ("mono_us", "sent_mono_us", "owd_us"))
    src = "acks.owd_us"
    if "owd_us" not in a.columns or a["owd_us"].notna().sum() == 0:
        return None
    a = a[a["owd_us"].notna()]
    if len(a) < 50:
        return None
    owd = a["owd_us"].to_numpy(float) / 1e3
    qd = owd - np.minimum.accumulate(owd)          # Q1 causal running min (ACK order = file order)
    out = {"src": src}
    for key, col in (("send", "sent_mono_us"), ("ack", "mono_us")):
        t = (a[col].to_numpy(float) * 1000 - run.epoch_mono_ns) / 1e9      # = det_eval.Run.t_mono_us
        k = np.floor(t / TICK).astype(int)
        ok = (k >= 0) & (k < nt)
        s = np.bincount(k[ok], weights=qd[ok], minlength=nt)
        n = np.bincount(k[ok], minlength=nt)
        with np.errstate(invalid="ignore", divide="ignore"):
            out[key] = np.where(n > 0, s / np.maximum(n, 1), np.nan)
    return out


def group_comp(M, q):
    """M: others x ticks. Quantile per tick with the presence rule G1."""
    if M.shape[0] == 0:
        return None
    need = max(1, math.ceil(M.shape[0] / 2))
    cnt = np.sum(~np.isnan(M), axis=0)
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        g = np.nanquantile(M, q, axis=0)
    g[cnt < need] = np.nan
    return g


def measure_one(own, G, pre_sl, win_sl):
    """own: ticks array (full run); G: group component (full-run slice covering pre+win as dict)."""
    res = {}
    gp = G[pre_sl]
    gw = G[win_sl]
    ow = own[win_sl]
    both = ~np.isnan(gw) & ~np.isnan(ow)
    res["n"] = int(both.sum())
    if both.sum() >= MIN_TICKS and np.nanvar(gw[both]) > 0:
        x, y = gw[both], ow[both]
        res["slope"] = float(np.polyfit(x, y, 1)[0])
    else:
        res["slope"] = None
    gpp = gp[~np.isnan(gp)]
    if len(gpp) >= MIN_TICKS:
        thr = float(np.median(gpp) + max(UP_K * np.std(gpp), UP_FLOOR))
        up = ~np.isnan(gw) & (gw > thr)
        res["n_up"] = int(up.sum())
        uo = up & ~np.isnan(ow)
        res["n_up_own"] = int(uo.sum())
        res["minres"] = float(np.min(ow[uo] - gw[uo])) if uo.any() else None
        res["g_rise"] = float(np.nanmax(gw) - np.median(gpp)) if (~np.isnan(gw)).any() else None
    else:
        res.update(n_up=None, n_up_own=None, minres=None, g_rise=None)
    op = own[pre_sl]
    op = op[~np.isnan(op)]
    res["own_rise"] = float(np.nanpercentile(ow, 90) - np.median(op)) if len(op) and (~np.isnan(ow)).any() else None
    return res


def merge(iv):
    iv = sorted(iv)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def inter(a, b, iv):
    return any(x < b and y > a for x, y in iv)


def worker(args):
    name, campaign = args
    t0 = time.time()
    S, R = META
    s, r = S[name], R[name]
    rd = run_dir(r["campaign"], name)
    run = det_eval.Run(rd)
    plan = json.loads((rd / "v3-plan.json").read_text())
    topo = run.topology
    rate = {k: v.get("rate_kbps") for k, v in topo["subscribers"].items()}
    egress = {k: list(v["clients"]) for k, v in plan["egress"].items()}
    nt = int(math.ceil(run.duration / TICK)) + 2
    allc = sorted({c for v in egress.values() for c in v})
    T = {}
    for c in allc:
        x = client_ticks(run, c, nt)
        if x is not None:
            T[c] = x
    egress = {k: [c for c in v if c in T] for k, v in egress.items()}
    leafs = {k for k, v in egress.items() if not any(set(w) < set(v) for kk, w in egress.items() if kk != k and w)}
    stim = [t for t in s["stimuli"] if t.get("status") == "in"]
    gstim = defaultdict(list)     # target egress -> intervals (non-access)
    astim = defaultdict(list)     # client -> access intervals
    for t in stim:
        if t["kind"] in ("access", "loss"):
            astim[t["target"]].append((float(t["start"]), float(t["end"])))
        elif t["target"] in egress:
            gstim[t["target"]].append((float(t["start"]), float(t["end"])))
    c_egr = defaultdict(list)
    for k, v in egress.items():
        for c in v:
            c_egr[c].append(k)
    ev = r["cands"]["E1-0.5"]
    frag, fragsizes = (None, None)
    if name.startswith("v4-G1-sburst-n24") or name.startswith("v4-G1-sburst-n40"):
        frag, fragsizes = fragments(r)
    truth_lvl = {k: v["level"] for k, v in r["truth"].items()}
    out = []

    def busy(c, a, b, skip=None):
        if inter(a, b, astim.get(c, [])):
            return True
        return any(inter(a, b, gstim.get(k, [])) for k in c_egr[c] if k != skip)

    def emit(base, own_c, others, ep, cls, extra):
        a, b = ep
        pre_sl = slice(max(0, int(math.floor((a - PRE) / TICK))), int(math.floor(a / TICK)))
        win_sl = slice(int(math.floor(a / TICK)), min(nt, int(math.ceil((b + POST) / TICK))))
        rowv = dict(base, client=own_c, cls=cls, rate_kbps=rate.get(own_c), **extra)
        for key in ("send", "ack"):
            sl = slice(pre_sl.start, win_sl.stop)
            M = np.array([T[o][key][sl] for o in others]) if others else np.zeros((0, sl.stop - sl.start))
            own = T[own_c][key][sl]
            ps = slice(0, pre_sl.stop - pre_sl.start)
            ws = slice(ps.stop, sl.stop - sl.start)
            for v in VERS:
                G = group_comp(M, QS[v])
                if G is None:
                    continue
                m = measure_one(own, G, ps, ws)
                for kk, vv in m.items():
                    if key == "send" or kk in ("slope", "minres"):
                        rowv[f"{kk}_{v}" + ("" if key == "send" else "_ack")] = vv
        out.append(rowv)

    for g, ivs in gstim.items():
        mem = egress[g]
        if len(mem) < 2:
            continue
        lvl = "leaf" if g in leafs else "inner"
        for k_ep, (a, b) in enumerate(merge(ivs)):
            base = dict(run=name, campaign=r["campaign"], aqm=r["aqm"], topology=s["topology"], block=r["block"],
                        group=g, level=lvl, truth_level=truth_lvl.get(g), size=len(mem), ep=k_ep, start=a, end=b)
            ones, nas = set(), set()
            for e in ev:
                if a <= e["t0"] <= b + ALARM_POST:
                    ones |= set(e["ones"])
                    nas |= set(e["na"])
            for c in mem:
                others = [o for o in mem if o != c]
                if inter(a - CALM_PRE, b + CALM_POST, astim.get(c, [])):
                    cls = "4"
                elif c in ones:
                    cls = "1"
                elif c in nas:
                    cls = "NA"
                else:
                    cls = "2"
                ex = {}
                if frag is not None:
                    ex = {"frag_size": frag[c][0], "frag": frag[c][1], "frag_sizes": fragsizes}
                emit(base, c, others, (a, b), cls, ex)
            for c in T:
                if c in mem or not c_egr[c]:
                    continue
                if busy(c, a - CALM_PRE, b + CALM_POST):
                    continue
                emit(base, c, list(mem), (a, b), "3", {})
    # 4b: access-only windows
    for c, ivs in astim.items():
        if c not in T:
            continue
        lf = [k for k in c_egr[c] if k in leafs]
        if not lf:
            continue
        g = min(lf, key=lambda k: len(egress[k]))
        mem = egress[g]
        if len(mem) < 2:
            continue
        for k_ep, (a, b) in enumerate(merge(ivs)):
            if any(inter(a - CALM_PRE, b + CALM_POST, gstim.get(k, [])) for k in c_egr[c]):
                continue
            base = dict(run=name, campaign=r["campaign"], aqm=r["aqm"], topology=s["topology"], block=r["block"],
                        group=g, level="leaf", truth_level=truth_lvl.get(g), size=len(mem), ep=k_ep, start=a, end=b)
            emit(base, c, [o for o in mem if o != c], (a, b), "4b", {})
    return name, out, time.time() - t0


def init(meta):
    global META
    META = meta


def complete_runs(rows_file, log_file):
    """Runs whose logged row count equals the rows present in rows_file (rows of a run are written together, then
    logged; a run cut mid-write or never logged is not complete)."""
    import re
    if not (HERE / rows_file).exists() or not (HERE / log_file).exists():
        return set()
    log = {m.group(1): int(m.group(2)) for m in re.finditer(r"^(\S+) rows=(\d+)", (HERE / log_file).read_text(), re.M)}
    c = defaultdict(int)
    for x in (HERE / rows_file).open():
        try:
            c[json.loads(x)["run"]] += 1
        except json.JSONDecodeError:
            pass
    return {k for k, v in log.items() if c.get(k) == v}


PARTS = (("rows.jsonl", "measure.log"), ("rows2.jsonl", "measure2.log"))
AQM_ORDER = {"pfifo": 0, "codel": 1}


def cmd_measure(a):
    S, R = load_meta()
    names = [n for n in R if n in S and S[n]["status"] == "in"]
    if a.runs:
        names = [n for n in a.runs.split(",")]
    if a.resume:
        done = set()
        for rf, lf in PARTS:
            if rf != a.out:
                done |= complete_runs(rf, lf)
        names = [n for n in names if n not in done]
    names.sort(key=lambda n: AQM_ORDER.get(R[n]["aqm"], 2))      # pfifo and CoDel first (user 2026-11-22)
    print(f"todo {len(names)} runs", flush=True)
    t = time.time()
    outp = HERE / a.out
    nrow = 0
    with outp.open("w") as fh, Pool(a.jobs, initializer=init, initargs=((S, R),)) as P:
        for name, rows, dt in P.imap(worker, [(n, None) for n in names]):
            for x in rows:
                fh.write(json.dumps(x) + "\n")
            fh.flush()
            nrow += len(rows)
            print(f"{name} rows={len(rows)} {dt:.1f}s", flush=True)
    print(f"done {len(names)} runs {nrow} rows wall {time.time() - t:.1f}s jobs {a.jobs}", flush=True)


# ── report ───────────────────────────────────────────────────────────────

def pct(v):
    v = [x for x in v if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if not v:
        return "–", 0
    p = np.percentile(v, [10, 50, 90])
    return f"{p[0]:.2f} / {p[1]:.2f} / {p[2]:.2f}", len(v)


def auc(pos, neg):
    pos = [x for x in pos if x is not None]
    neg = [x for x in neg if x is not None]
    if not pos or not neg:
        return None
    a = np.array(pos)[:, None]
    b = np.array(neg)[None, :]
    return float(((a > b).sum() + 0.5 * (a == b).sum()) / (a.size * b.size))


def fa(x):
    return "–" if x is None else f"{x:.2f}"


def cmd_report(a):
    if a.rows == "auto":
        rows = []
        for rf, lf in PARTS:
            ok = complete_runs(rf, lf)
            if ok:
                for x in (HERE / rf).open():
                    try:
                        y = json.loads(x)
                    except json.JSONDecodeError:
                        continue
                    if y["run"] in ok:
                        rows.append(y)
    else:
        rows = [json.loads(x) for x in (HERE / a.rows).open()]
    L = []
    FQ = ("fq_codel", "cake")
    main = [x for x in rows if x["level"] == "leaf" and x["aqm"] not in FQ]
    ra = defaultdict(set)
    for x in rows:
        ra[x["aqm"]].add(x["run"])
    L.append(f"rows {len(rows)}; runs {len({x['run'] for x in rows})}; runs per AQM: "
             + ", ".join(f"{k} {len(v)}" for k, v in sorted(ra.items())) + "\n")

    def cls_table(rs, title):
        L.append(f"### {title}\n")
        L.append("| class | version | n slope | slope p10/p50/p90 | n minres | smallest residual ms p10/p50/p90 | "
                 "own rise ms p50 | group rise ms p50 |")
        L.append("|---|---|---|---|---|---|---|---|")
        for c in ("1", "2", "3", "4", "4b", "NA"):
            sub = [x for x in rs if x["cls"] == c]
            if not sub:
                continue
            for v in VERS:
                ps, n = pct([x.get(f"slope_{v}") for x in sub])
                pr, m = pct([x.get(f"minres_{v}") for x in sub])
                orr = pct([x.get(f"own_rise_{v}") for x in sub])[0].split(" / ")
                gr = pct([x.get(f"g_rise_{v}") for x in sub])[0].split(" / ")
                L.append(f"| {c} | {v} | {n} | {ps} | {m} | {pr} | {orr[1] if len(orr) > 1 else '–'} | "
                         f"{gr[1] if len(gr) > 1 else '–'} |")
        L.append("")

    cls_table(main, "A. Class distributions, true leaves, AQM pfifo/codel/pie/red/mixab (fq_codel, cake apart)")
    cls_table([x for x in rows if x["level"] == "leaf" and x["aqm"] in FQ], "A2. Same, fq_codel + cake")
    cls_table([x for x in rows if x["level"] == "inner"], "A3. Same, inner (non-leaf) groups, all AQMs")

    def sep(rs, key, title):
        L.append(f"### {title}\n")
        L.append("| " + key + " | n class1 | n class2 | n class3 | " +
                 " | ".join(f"AUC slope {v} (1+2 vs 3) | AUC slope {v} (2 vs 3)" for v in VERS) +
                 " | AUC minres med (1+2 vs 3) | AUC minres med (2 vs 3) |")
        L.append("|" + "---|" * (6 + 2 * len(VERS)))
        groups = defaultdict(list)
        for x in rs:
            groups[x[key]].append(x)
        for k in sorted(groups, key=str):
            g = groups[k]
            c1 = [x for x in g if x["cls"] == "1"]
            c2 = [x for x in g if x["cls"] == "2"]
            c3 = [x for x in g if x["cls"] == "3"]
            cells = []
            for v in VERS:
                f = f"slope_{v}"
                cells += [fa(auc([x.get(f) for x in c1 + c2], [x.get(f) for x in c3])),
                          fa(auc([x.get(f) for x in c2], [x.get(f) for x in c3]))]
            f = "minres_med"
            cells += [fa(auc([x.get(f) for x in c1 + c2], [x.get(f) for x in c3])),
                      fa(auc([x.get(f) for x in c2], [x.get(f) for x in c3]))]
            L.append(f"| {k} | {len(c1)} | {len(c2)} | {len(c3)} | " + " | ".join(cells) + " |")
        L.append("")

    leaf_all = [x for x in rows if x["level"] == "leaf"]
    for x in leaf_all:
        x["all"] = "all non-FQ" if x["aqm"] not in FQ else "all FQ"
    sep(leaf_all, "all", "B. Member vs non-member separation (true leaves)")
    sep(leaf_all, "aqm", "B1. By AQM")
    sep(main, "rate_kbps", "B2. By client bitrate (kb/s), non-FQ")
    sep(main, "size", "B3. By leaf size, non-FQ")

    # class 2 slope distribution per AQM
    L.append("### C. Class 2 (member, did not alarm) slope (med version) per AQM, true leaves\n")
    L.append("| aqm | n | slope med p10/p50/p90 | share slope > 0.5 | minres med p10/p50/p90 | n minres |")
    L.append("|---|---|---|---|---|---|")
    by = defaultdict(list)
    for x in leaf_all:
        by[x["aqm"]].append(x)
    for k in sorted(by):
        for c in ("2", "3"):
            sub = [x["slope_med"] for x in by[k] if x["cls"] == c and x.get("slope_med") is not None]
            ps, n = pct(sub)
            pr, m = pct([x.get("minres_med") for x in by[k] if x["cls"] == c])
            sh = f"{np.mean(np.array(sub) > 0.5):.2f}" if sub else "–"
            L.append(f"| {k} class {c} | {n} | {ps} | {sh} | {pr} | {m} |")
    L.append("")

    # send vs ack time
    L.append("### D. Send-time vs ACK-time indexing (true leaves, non-FQ, classes 1-3)\n")
    L.append("| version | n | median slope send | median slope ack | median |send-ack| slope | "
             "median minres send | median minres ack |")
    L.append("|---|---|---|---|---|---|---|")
    for v in VERS:
        pr = [(x.get(f"slope_{v}"), x.get(f"slope_{v}_ack")) for x in main if x["cls"] in ("1", "2", "3")]
        pr = [p for p in pr if p[0] is not None and p[1] is not None]
        mr = [(x.get(f"minres_{v}"), x.get(f"minres_{v}_ack")) for x in main if x["cls"] in ("1", "2", "3")]
        mr = [p for p in mr if p[0] is not None and p[1] is not None]
        if pr:
            p = np.array(pr)
            m = np.array(mr) if mr else np.full((1, 2), np.nan)
            L.append(f"| {v} | {len(p)} | {np.median(p[:, 0]):.2f} | {np.median(p[:, 1]):.2f} | "
                     f"{np.median(np.abs(p[:, 0] - p[:, 1])):.3f} | {np.nanmedian(m[:, 0]):.2f} | "
                     f"{np.nanmedian(m[:, 1]):.2f} |")
    L.append("")

    # fragments
    fr = [x for x in rows if "frag" in x]
    L.append("### E. False fragments of the 24/40-client single-leaf runs (members only, classes 1/2)\n")
    L.append("| run | fragment sizes | group | n rows | slope med p10/p50/p90 | minres med p10/p50/p90 | "
             "slope min p50 | share alarmed (class 1) | AUC slope med frag vs rest |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    byr = defaultdict(list)
    for x in fr:
        byr[x["run"]].append(x)
    for k in sorted(byr):
        g = [x for x in byr[k] if x["cls"] in ("1", "2")]
        fsz = byr[k][0]["frag_sizes"]
        fg = [x for x in g if x["frag"]]
        rs = [x for x in g if not x["frag"]]
        for lab, sub in (("fragment", fg), ("rest", rs)):
            if not sub:
                continue
            L.append(f"| {k} | {fsz} | {lab} ({len({x['client'] for x in sub})} cl) | {len(sub)} | "
                     f"{pct([x.get('slope_med') for x in sub])[0]} | {pct([x.get('minres_med') for x in sub])[0]} | "
                     f"{pct([x.get('slope_min') for x in sub])[0].split(' / ')[1] if sub else '–'} | "
                     f"{np.mean([x['cls'] == '1' for x in sub]):.2f} | "
                     f"{fa(auc([x.get('slope_med') for x in fg], [x.get('slope_med') for x in rs])) if lab == 'fragment' else ''} |")
    L.append("")
    (HERE / a.md).write_text("\n".join(L) + "\n")
    print("\n".join(L))


def main(argv):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("measure")
    m.add_argument("--runs")
    m.add_argument("--jobs", type=int, default=2)
    m.add_argument("--out", default="rows.jsonl")
    m.add_argument("--resume", action="store_true")
    rp = sp.add_parser("report")
    rp.add_argument("--rows", default="auto")
    rp.add_argument("--md", default="qdelay-tables.md")
    a = ap.parse_args(argv)
    if a.jobs if a.cmd == "measure" else False:
        a.jobs = min(a.jobs, 2)
    {"measure": cmd_measure, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main(sys.argv[1:])
