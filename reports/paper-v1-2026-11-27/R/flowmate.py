#!/usr/bin/env python3
"""FlowMate (Younis & Fahmy, ICNP 2002 / journal) with Rubenstein's delay-corr comparison test (ToN 2002) as an offline
grouping baseline. Spec and every choice: R/flowmate-spec.md (user-approved 2026-12-15). Run folders are only read
(folder state checked per run); outputs under analysis-cache/paper-v1-2026-11-27/flowmate/.

    flowmate.py selftest              validations 1-2 (FlowMate Table I / Table II, synthetic M/M/1 shared vs separate)
    flowmate.py one RUN               labels + scored row for one list-G run, wrapper check, timing
    flowmate.py batch [--jobs 4]      every reachable list-G run -> labels.jsonl, rows.jsonl (resume-safe)
    flowmate.py report                -> R/flowmate.md, R/flowmate/summary.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
QL = HERE.parents[2]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = CR / "flowmate"
RESC = CR / "rescore"
K, M, DMAX = 10, 20, 6.0          # k >= 10 usable samples, M = 2k per interval, d_max = 6 s (FM-C 3.5, 4.2)
SINGLE = 1_000_000                 # singleton label base, as the SBD label files


# ── Pearson from running sums (FM-J IV-F) ───────────────────────────────────

class Stat:
    __slots__ = ("n", "sx", "sy", "sxy", "sxx", "syy")

    def __init__(self):
        self.n = 0
        self.sx = self.sy = self.sxy = self.sxx = self.syy = 0.0

    def add(self, x: np.ndarray, y: np.ndarray) -> None:
        if len(x):
            self.n += len(x)
            self.sx += float(x.sum()); self.sy += float(y.sum())
            self.sxy += float((x * y).sum()); self.sxx += float((x * x).sum()); self.syy += float((y * y).sum())

    def r(self) -> float:
        if self.n < 2:
            return math.nan
        vx = self.sxx - self.sx * self.sx / self.n
        vy = self.syy - self.sy * self.sy / self.n
        if vx <= 0 or vy <= 0:
            return math.nan
        return (self.sxy - self.sx * self.sy / self.n) / math.sqrt(vx * vy)


# ── sample pairs of one test (RU eqs. 6-7, FM-C 3.4) ────────────────────────

def pairs(sr, dr, sc, dc):
    """r = representative (RU f1), c = candidate (RU f2); s = send times, d = delays, one interval.
    Returns (Mx x, Mx y, Ma x, Ma y)."""
    s = np.concatenate([sr, sc])
    fl = np.concatenate([np.zeros(len(sr), np.int8), np.ones(len(sc), np.int8)])
    d = np.concatenate([dr, dc])
    o = np.argsort(s, kind="stable")
    s, fl, d = s[o], fl[o], d[o]
    t = float(np.mean(np.diff(s))) if len(s) > 1 else 0.0
    ci = np.flatnonzero(fl == 1)
    valid = np.zeros(len(s), bool)
    if len(ci):
        g = np.diff(s[ci], prepend=-np.inf)
        valid[ci[g > t]] = True
    vc = np.flatnonzero(valid)
    max_, may = d[vc[:-1]], d[vc[1:]]
    j = np.flatnonzero((fl[:-1] == 0) & valid[1:])
    return d[j], d[j + 1], max_, may


# ── partitioning (FM-J Fig. 3 + re-organize) ────────────────────────────────

def partition(flows, test, reorganize=True):
    """flows: eligible flows in fixed order; test(rep, cand) -> (yes, Mx). Returns list of groups, rep first."""
    groups: list[list] = []
    for f in flows:
        if not groups:
            groups.append([f])
            continue
        best, bmx = None, -math.inf
        for gi, g in enumerate(groups):
            ok, mx = test(g[0], f)
            if ok and mx > bmx:
                best, bmx = gi, mx
        if best is not None:
            groups[best].append(f)
            continue
        groups.append([f])
        if reorganize:
            n = f
            for g in groups[:-1]:
                for m in list(g[1:]):
                    ok, mx = test(n, m)
                    if ok and mx > test(g[0], m)[1]:
                        g.remove(m)
                        groups[-1].append(m)
    return groups


class FlowMate:
    def __init__(self, order, reorganize=True):
        self.order = list(order)
        self.reorg = reorganize
        self.st: dict[tuple, tuple[Stat, Stat]] = {}

    def tick(self, cur: dict):
        """cur: flow -> (send times, delays) of this interval, sorted by send time. Returns (groups, eligible)."""
        elig = [f for f in self.order if f in cur and len(cur[f][0]) >= M]
        es = set(elig)
        done = set()
        for (r, c), (sx, sa) in self.st.items():           # history of tested pairs: updated with the new samples
            if r in es and c in es:
                a, b, x, y = pairs(*cur[r], *cur[c])
                sx.add(a, b); sa.add(x, y)
                done.add((r, c))
        memo = {}

        def test(r, c):
            if (r, c) not in memo:
                if (r, c) not in self.st:                    # first test of this pair: history starts now
                    sx, sa = Stat(), Stat()
                    a, b, x, y = pairs(*cur[r], *cur[c])
                    sx.add(a, b); sa.add(x, y)
                    self.st[(r, c)] = (sx, sa)
                sx, sa = self.st[(r, c)]
                mx, ma = sx.r(), sa.r()
                ok = sx.n >= K and sa.n >= K and not math.isnan(mx) and not math.isnan(ma) and mx > ma
                memo[(r, c)] = (ok, mx if not math.isnan(mx) else -math.inf)
            return memo[(r, c)]
        return partition(elig, test, self.reorg), elig


def labels_of(groups, flows):
    lab = {}
    for gi, g in enumerate(groups):
        for f in g:
            lab[f] = gi
    for i, f in enumerate(flows):
        lab.setdefault(f, SINGLE + i)
    return [[f, lab[f]] for f in flows]


# ── one run: input and windows ──────────────────────────────────────────────

def _csv(f: Path, cols):
    if f.suffix == ".zst":
        import io
        import subprocess
        raw = subprocess.run(["zstd", "-dc", str(f)], capture_output=True, check=True).stdout
        return pd.read_csv(io.BytesIO(raw), usecols=cols)
    return pd.read_csv(f, usecols=cols)


def load(rd: Path):
    """per-ACK forward OWD per flow, run clock (events.csv epoch, as det_eval.Run); plain or .zst (simulation) files"""
    evf = rd / "events.csv" if (rd / "events.csv").exists() else rd / "events.csv.zst"
    ev = _csv(evf, ["event", "applied_mono_ns", "applied_s"]).head(1)
    assert ev.event[0] == "epoch", f"{rd}: events.csv must start with epoch"
    epoch = int(ev.applied_mono_ns[0]) - round(float(ev.applied_s[0]) * 1e9)
    pubs = [p for p in (rd / "publishers").iterdir() if p.is_dir()]
    assert len(pubs) == 1, f"{rd}: {len(pubs)} publishers (inverted-Y needs one)"
    data = {}
    for f in sorted(pubs[0].glob("*-acks.csv*")):
        a = _csv(f, ["mono_us", "sent_mono_us", "owd_us"]).dropna()
        a = a[(a.owd_us > 0) & (a.sent_mono_us > 0)].drop_duplicates("sent_mono_us")
        s = (a.sent_mono_us.to_numpy(float) * 1000 - epoch) / 1e9
        r = (a.mono_us.to_numpy(float) * 1000 - epoch) / 1e9
        data[f.name.split("-acks.csv")[0]] = (s, a.owd_us.to_numpy(float) / 1000, r)
    dur = 0.0
    if (rd / "scenario.yaml").exists():
        import yaml
        dur = float(yaml.safe_load((rd / "scenario.yaml").read_text())["duration_s"])
    return data, dur


def windows(data, duration, reorganize=True):
    flows = sorted(data)
    fm = FlowMate(flows, reorganize)
    out, stats = [], {"ticks": 0, "eligible": [], "groups": [], "tick_ms": [], "pairs": []}
    tend = max(duration, max((v[2].max() for v in data.values() if len(v[2])), default=0))
    m = 1
    while m * DMAX <= tend + 1e-9:
        a, b = (m - 1) * DMAX, m * DMAX
        cur = {}
        for f, (s, d, r) in data.items():
            k = (r > a) & (r <= b)
            o = np.argsort(s[k], kind="stable")
            cur[f] = (s[k][o], d[k][o])
        t_ = time.perf_counter()
        groups, elig = fm.tick(cur)
        stats["tick_ms"].append(1000 * (time.perf_counter() - t_))
        stats["pairs"].append(len(fm.st))
        out.append([round(a, 3), DMAX, labels_of(groups, flows)])
        stats["ticks"] += 1
        stats["eligible"].append(len(elig))
        stats["groups"].append(len(groups))
        m += 1
    return out, stats


# ── scoring through the standard window-label reader (c7.baselines) ─────────

def _imports():
    import os
    sys.path[:0] = [str(HERE), str(P1), str(P1 / "S2B"), str(P1 / "S2C"), str(QL / "reports")]
    os.environ["S2C_END"] = "1"
    import s2c  # noqa: F401  (ARI / end-snapshot hook, as the rescore rows: cfgscore._rows)
    import s2b  # noqa: F401  (sets the C7 / T1b / scripts paths)
    import t1b_q5 as Q5
    import c7
    import b2
    return s2b, Q5, c7, b2


def accuracy_index(out_groups, true_groups, n):
    """FM-J eq. 2: out_groups / true_groups are lists of sets over the same n flows."""
    nfs, cnt = 0, [0] * len(true_groups)
    for g in out_groups:
        ov = [len(g & t) for t in true_groups]
        j = int(np.argmax(ov))
        nfs += len(g) - ov[j]
        cnt[j] += 1
    return 1 - nfs / n - sum(max(c - 1, 0) for c in cnt) / n


def score(run, rd, wins, extra=(), sim_cache=None):
    import bisect
    s2b, Q5, c7, b2 = _imports()
    if sim_cache:                       # simulation: the cache already holds the plan rule (s2b.one, kind 'sim')
        import pickle
        d = pickle.loads(Path(sim_cache).read_bytes())
        own = d["own"]
    else:
        bld = {json.loads(x)["run"]: json.loads(x) for x in (RESC / "build-emu.jsonl").read_text().splitlines()}
        d, own = Q5.plan_own(("list G", "v3 n6", run, bld[run]["cache"], str(rd)))
    clients, leaves, events = d["clients"], d["leaves"], d["events"]
    seq, acc = [], {}
    for i in range(len(events)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    lab = {"flowmate": wins}
    for m, w in extra:
        lab[m] = w
    c7.METHODS = tuple((m, m) for m in lab)
    c7._LAB = {b2.bare(run): lab}
    base = c7.baselines(run, clients, leaves, events, seq) or {}
    # Accuracy Index at every event close (latest window ended by the close; singletons kept)
    cset = set(clients)
    truth = [set(m) & cset for m in leaves.values() if set(m) & cset]
    rest = cset - set().union(*truth) if truth else cset
    truth += [{c} for c in sorted(rest)]
    ends = [a + w for a, w, _ in wins]
    ai = []
    for _t0, close, _n in events:
        j = bisect.bisect_right(ends, close + 1e-9) - 1
        if j < 0:
            continue
        by = {}
        for c, lb in wins[j][2]:
            if c in cset:
                by.setdefault(lb, set()).add(c)
        ai.append(accuracy_index(list(by.values()), truth, len(cset)))
    return base, (float(np.mean(ai)) if ai else None), len(ai)


def lists_g():
    return [r for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["G"] == "True"]


def one(item):
    run, camp = item["run"], item["campaign"]
    try:
        sys.path[:0] = [str(QL / "reports"), str(QL / "reports" / "k5-contrib-2026-11-19")]
        from runpath import run_dir
        import k5_contrib as KC
        rd = run_dir(camp, run)
        if not rd.is_dir():
            return {"run": run, "error": "unreachable (external disk not mounted?)", "path": str(rd)}
        t0 = time.time()
        before = KC.folder_state(rd)
        data, dur = load(rd)
        wins, st = windows(data, dur)
        base, ai, n_ai = score(run, rd, wins)
        if KC.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        return {"run": run, "windows": wins, "flows": sorted(data),
                "samples_per_s": {f: round(len(v[0]) / max(dur, 1), 1) for f, v in data.items()},
                "ticks": st["ticks"], "eligible_mean": float(np.mean(st["eligible"])) if st["eligible"] else 0,
                "groups_mean": float(np.mean(st["groups"])) if st["groups"] else 0,
                "flowmate": base.get("flowmate"), "ai": ai, "ai_events": n_ai,
                "run_folder_unchanged": True, "wall_s": round(time.time() - t0, 2)}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": run, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


# ── simulation ──────────────────────────────────────────────────────────────

SIMB = CR / "simgv" / "build.jsonl"
SIMROWS = CR / "fbr" / "rows-simbase.jsonl"
DENSE = ("-C2-L10-", "-C3-", "-C4-")        # dense block (C2 L10 300, C3 / C4 1000): own block in every table


def sim_items():
    want = {json.loads(x)["run"] for x in SIMROWS.read_text().splitlines() if '"error"' not in x[:300]}
    out = []
    for x in SIMB.read_text().splitlines():
        m = json.loads(x)
        if "error" not in m and m["run"] in want:
            out.append({"run": m["run"], "set": m["set"], "path": m["path"], "cache": m["cache"]})
    return out


def one_sim(it):
    import pickle
    import resource
    try:
        sys.path[:0] = [str(QL / "reports"), str(QL / "reports" / "k5-contrib-2026-11-19"), str(HERE), str(P1)]
        import k5_contrib as KC
        rd = Path(it["path"])
        if not rd.is_dir():
            return {"run": it["run"], "set": it["set"], "error": "unreachable (external disk not mounted?)"}
        before = KC.folder_state(rd)
        t0 = time.time()
        a = time.perf_counter()
        data, dur = load(rd)
        load_s = time.perf_counter() - a
        a = time.perf_counter()
        wins, st = windows(data, dur)
        fm_s = time.perf_counter() - a
        base, ai, n_ai = score(it["run"], rd, wins, sim_cache=it["cache"])
        # ours: grouping v2 (variant S, adopted) event by event on the same event list
        import grouping_v2s as V2S
        d = pickle.loads(Path(it["cache"]).read_bytes())
        G = V2S.GroupingV2S(d["clients"])
        ours_ms = []
        for ins, outs, na in d["marks"]:
            b = time.perf_counter()
            G.add(ins, outs, na)
            ours_ms.append(1000 * (time.perf_counter() - b))
        if KC.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        span = max((v[2].max() for v in data.values() if len(v[2])), default=dur)
        return {"run": it["run"], "set": it["set"], "flows": len(data), "clients": len(d["clients"]),
                "duration": float(max(dur, span)), "windows": wins,
                "samples_per_s": float(np.median([len(v[0]) for v in data.values()]) / max(dur, span, 1)),
                "tick_ms": st["tick_ms"], "pairs_end": st["pairs"][-1] if st["pairs"] else 0,
                "eligible": st["eligible"], "groups": st["groups"], "flowmate_s": fm_s, "load_s": load_s,
                "ours_ms": ours_ms, "events": len(d["marks"]),
                "flowmate": base.get("flowmate"), "ai": ai, "ai_events": n_ai,
                "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
                "run_folder_unchanged": True, "wall_s": round(time.time() - t0, 1)}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "set": it.get("set"), "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def batch_sim(jobs, only=None):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "sim-rows.jsonl"
    have = done_runs(f)
    its = [i for i in sim_items() if i["run"] not in have and (not only or i["run"] in only)]
    its.sort(key=lambda i: -("n1000" in i["run"]))           # big runs first
    print(f"{len(its)} simulation runs to do", flush=True)
    dump = lambda r: json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o))  # noqa: E731
    with Pool(jobs, maxtasksperchild=1) as p, open(f, "a") as fh:
        for i, r in enumerate(p.imap_unordered(one_sim, its)):
            fh.write(dump(r) + "\n")
            fh.flush()
            print(i + 1, r["run"], r.get("error", f"{r.get('wall_s')} s, rss {r.get('peak_rss_mb', 0):.0f} MB"), flush=True)


def _q(v):
    v = np.asarray(v, float)
    if not len(v):
        return ["-"] * 6
    p = np.percentile(v, [50, 90, 99])
    return [f"{v.mean():.3g}", f"{p[0]:.3g}", f"{p[1]:.3g}", f"{p[2]:.3g}", f"{v.max():.3g}", str(len(v))]


def report_sim():
    sys.path[:0] = [str(HERE)]
    import gco_report as G
    fm = {}
    for x in (OUT / "sim-rows.jsonl").read_text().splitlines():
        r = json.loads(x)
        if "error" not in r:
            fm[r["run"]] = r
    base = {json.loads(x)["run"]: json.loads(x) for x in SIMROWS.read_text().splitlines() if '"error"' not in x[:300]}
    n_all = len(base)
    runs = sorted(set(fm) & set(base))
    rows = []
    for r in runs:
        b = dict(base[r])
        b["methods"] = dict(b["methods"])
        b["methods"]["flowmate"] = fm[r]["flowmate"]
        rows.append(b)
    dense = lambda r: any(k in r for k in DENSE)  # noqa: E731
    GK = ["F1", "ARI", "exact", "outside", "ungrouped_end", "end_exact"] + [f"ex{k}" for k in G.KS]
    meths = [("v2", "ours (grouping v2)"), ("flowmate", "FlowMate"), ("fb02", "FlowBot r 0.2 (published code)"),
             ("one", "all clients in one group"), ("alone", "every client alone")]
    T = ["# FlowMate and ours in simulation: accuracy and speed", "",
         f"Generated by R/flowmate.py sim / sim-report (spec R/flowmate-spec.md). **{len(runs)} / {n_all} simulation "
         f"grouping runs** (fbr/rows-simbase.jsonl): the other {n_all - len(runs)} (all 300-client C2 L10 runs and all C5 "
         "runs) are only on the external disk, which was not mounted.", "",
         "Event lists: simgv, OLD frozen shadow-v2 OWD detector (the simulation pass with the 2026-12-01 detector, d1201, "
         "has not run). Ours = grouping v2 on those lists; FlowMate is detector-independent but is read at the same event "
         "closes (latest 6 s window ended by the close). Dense sets (C2 L10 300, C3 / C4 1000) in their own block, as in "
         "every table. Configuration means over runs of a set; sets listed separately.", ""]
    sets = sorted({b["set"] for b in rows}, key=lambda z: (dense(next(x["run"] for x in rows if x["set"] == z)), z))
    for blk, keep in (("Main block", lambda r: not dense(r)), ("Dense block (C2 L10 300, C3 / C4 1000)", dense)):
        T += [f"## Accuracy, {blk}", "", "| set | runs | method | " + " | ".join(GK) + " | exact n / N |",
              "|---|---|---|" + "---|" * len(GK) + "---|"]
        for sname in sets:
            rr = [x for x in rows if x["set"] == sname and keep(x["run"])]
            if not rr:
                continue
            for m, name in meths:
                q = [x for x in rr if x["methods"].get(m)]
                if not q:
                    continue
                p = G.grp(q, m)
                vals = {k: G.mean_of(p, k)[0] for k in GK}
                T.append(f"| {sname.replace('simulation, ', '')} | {len(q)} | {name} | " + " | ".join(G.f3(vals[k]) for k in GK) +
                         f" | {sum(v['exact_n'] for v in p.values())} / {sum(v['leaves'] for v in p.values())} |")
        T.append("")
    T += ["## Per configuration (ours / FlowMate)", "",
          "Leaves = true groups of the configuration summed over its runs. L100-n100 is the single-leaf configuration "
          "(all 100 clients behind one leaf); every other configuration is multi-leaf.", "",
          "| configuration | block | leaves | ours exact | FlowMate exact | ours ARI | FlowMate ARI | ours ex1 | FlowMate ex1 | FlowMate groups / tick |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    pv, pf = G.grp(rows, "v2"), G.grp(rows, "flowmate")
    for c in sorted(pv, key=lambda z: (dense(z + "-"), z)):
        a, b = pv[c], pf.get(c)
        gt = np.mean([np.mean(fm[r]["groups"]) for r in runs if r.startswith(c)])
        T.append(f"| {c} | {'dense' if dense(c + '-') else 'main'} | {a['leaves']} | {G.f3(a['exact'])} | {G.f3(b['exact'])} | "
                 f"{G.f3(a['ARI'])} | {G.f3(b['ARI'])} | {G.f3(a.get('ex1'))} | {G.f3(b.get('ex1'))} | {gt:.1f} |")
    T += ["", "FlowMate Accuracy Index (FM-J eq. 2) at the event closes, mean per run:", "", "| set | runs | AI |", "|---|---|---|"]
    for sname in sets:
        v = [fm[r]["ai"] for r in runs if fm[r]["set"] == sname and fm[r]["ai"] is not None]
        if v:
            T.append(f"| {sname.replace('simulation, ', '')} | {len(v)} | {np.mean(v):.3f} |")
    # speed
    T += ["", "## Speed (this machine, one thread per process, decisions timed with perf_counter, file reading excluded)", "",
          "One decision: ours = one event (GroupingV2S.add); FlowMate = one 6 s tick (pair samples, correlation update, "
          "partitioning). Pooled over all decisions of the runs of a client count.", "",
          "| clients | method | mean ms | p50 ms | p90 ms | p99 ms | max ms | decisions | decisions / s | CPU ms per s of run |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for n in sorted({fm[r]["clients"] for r in runs}):
        rr = [fm[r] for r in runs if fm[r]["clients"] == n]
        dur = sum(x["duration"] for x in rr)
        for key, name in (("ours_ms", "ours (grouping only)"), ("tick_ms", "FlowMate")):
            v = np.concatenate([np.asarray(x[key], float) for x in rr])
            rate = len(v) / dur
            T.append(f"| {n} | {name} | " + " | ".join(_q(v)) + f" | {rate:.3f} | {v.sum() / dur:.3g} |")
    T += ["", "Runs were timed 4 at a time in parallel (batch_guard, 4 cores). The same 1000-client run alone "
          "(sim-C-C3-L100-n1000-pfifo-r1, test before the batch): FlowMate 548 ms per tick (p50 556, p99 641, max 646), "
          "ours 0.59 ms per event. FlowMate's tick grows with flows x groups: L50 (20 leaves) has about 20 groups per tick "
          "against about 10 for L100.", "",
          "Ours also needs its detector on every flow: R/rq4.py measured 13 us per flow update at 30 updates / s "
          "(analysis-cache rq4-cost.json): CPU share of one core 0.04 at 100 flows, 0.12 at 300, 0.39 at 1000 "
          "(= 38, 117, 395 ms per s of run). FlowMate's per-flow work (sample handling) is inside its tick time above.", "",
          "| clients | runs | FlowMate peak RSS MB (whole process, incl. loading) | tested pairs kept at the end | eligible flows / tick | groups / tick | median ACK samples / s per flow |",
          "|---|---|---|---|---|---|---|"]
    for n in sorted({fm[r]["clients"] for r in runs}):
        rr = [fm[r] for r in runs if fm[r]["clients"] == n]
        T.append(f"| {n} | {len(rr)} | {np.median([x['peak_rss_mb'] for x in rr]):.0f} (max {max(x['peak_rss_mb'] for x in rr):.0f}) | "
                 f"{np.median([x['pairs_end'] for x in rr]):.0f} (max {max(x['pairs_end'] for x in rr)}) | "
                 f"{np.mean([np.mean(x['eligible']) for x in rr]):.0f} | {np.mean([np.mean(x['groups']) for x in rr]):.1f} | "
                 f"{np.median([x['samples_per_s'] for x in rr]):.1f} |")
    (HERE / "flowmate").mkdir(exist_ok=True)
    (HERE / "flowmate-sim.md").write_text("\n".join(T) + "\n")
    print("\n".join(T))


# ── validations ─────────────────────────────────────────────────────────────

def mm1(arr, rng, mu):
    """FIFO single server, exponential service: delay (wait + service) of each arrival (Lindley)."""
    svc = rng.exponential(1 / mu, len(arr))
    d = np.empty(len(arr))
    w = 0.0
    for i in range(len(arr)):
        if i:
            w = max(0.0, w + svc[i - 1] - (arr[i] - arr[i - 1]))
        d[i] = w + svc[i]
    return d


def synth(rng, shared, T=60.0, lf=25.0, lb=400.0, mu=500.0):
    """two Poisson foreground flows (rate lf) through one queue (shared) or two queues (separate), background lb."""
    f1 = np.cumsum(rng.exponential(1 / lf, int(T * lf * 1.5)))
    f1 = f1[f1 < T]
    f2 = np.cumsum(rng.exponential(1 / lf, int(T * lf * 1.5)))
    f2 = f2[f2 < T]

    def through(fgs):
        bg = np.cumsum(rng.exponential(1 / lb, int(T * lb * 1.5)))
        bg = bg[bg < T]
        allt = np.concatenate([bg] + fgs)
        tag = np.concatenate([np.full(len(bg), -1)] + [np.full(len(x), i) for i, x in enumerate(fgs)])
        o = np.argsort(allt, kind="stable")
        dd = mm1(allt[o], rng, mu)
        res = []
        for i in range(len(fgs)):
            res.append(dd[tag[o] == i])
        return res
    if shared:
        d1, d2 = through([f1, f2])
    else:
        (d1,), (d2,) = through([f1]), through([f2])
    return (f1, d1 + 0.020), (f2, d2 + 0.045)   # different constant path delays: must not matter


def selftest():
    res = {}
    # 1. FlowMate Table I (mocked test): expected {f1,f3},{f2,f4},{f5}
    T = {("f1", "f2"): (False, 0.1), ("f1", "f3"): (True, 0.6), ("f2", "f3"): (False, 0.1),
         ("f1", "f4"): (True, 0.5), ("f2", "f4"): (True, 0.7), ("f1", "f5"): (False, 0.0),
         ("f2", "f5"): (False, 0.0), ("f5", "f3"): (False, 0.0), ("f5", "f4"): (False, 0.0)}
    g = partition(["f1", "f2", "f3", "f4", "f5"], lambda r, c: T[(r, c)])
    res["table_I"] = {"got": g, "pass": [sorted(x) for x in g] == [["f1", "f3"], ["f2", "f4"], ["f5"]]}
    # 2. Accuracy Index, FM-J Table II (10 flows, correct {1..5},{6..10}) and the 6-flow example (0.67)
    C = [set(range(1, 6)), set(range(6, 11))]
    cases = [([{i} for i in range(1, 11)], 0.2), ([set(range(1, 11))], 0.5),
             ([{1, 2, 3}, {4, 5}, {6, 7, 8}, {9, 10}], 0.8), ([{1, 2}, {3, 4}, {5}, {6}, {7, 8}, {9, 10}], 0.6),
             ([set(range(1, 8)), {8, 9, 10}], 0.8), ([set(range(1, 10)), {10}], 0.6),
             ([{1, 2, 3}, {4, 5, 6, 7}, {8, 9, 10}], 0.7), ([{1, 2}, {3, 4}, {5, 6}, {7, 8}, {9, 10}], 0.6)]
    got = [round(accuracy_index(o, C, 10), 3) for o, _ in cases]
    six = round(accuracy_index([{1, 2}, {3, 4, 5}, {6}], [{1, 2, 3}, {4, 5, 6}], 6), 2)
    res["table_II"] = {"got": got, "expected": [e for _, e in cases], "six_flow": six,
                       "pass": got == [e for _, e in cases] and six == 0.67}
    # 3. Rubenstein comparison test, synthetic M/M/1 (rho ~0.9), 20 seeds each
    out = {}
    for shared in (True, False):
        ok = 0
        mxs, mas = [], []
        for seed in range(20):
            rng = np.random.default_rng(seed + (0 if shared else 1000))
            (s1, d1), (s2, d2) = synth(rng, shared)
            a, b, x, y = pairs(s1, d1, s2, d2)
            sx, sa = Stat(), Stat()
            sx.add(a, b); sa.add(x, y)
            mxs.append(sx.r()); mas.append(sa.r())
            ok += (sx.r() > sa.r()) == shared
        out["shared" if shared else "separate"] = {"correct_of_20": ok, "Mx_median": round(float(np.median(mxs)), 3),
                                                   "Ma_median": round(float(np.median(mas)), 3)}
    res["rubenstein_mm1"] = out
    # 4. Whole FlowMate on synthetic data: 4 flows, {A1,A2} through queue A, {B1,B2} through queue B, 6 s ticks
    rng = np.random.default_rng(7)
    (sa1, da1), (sa2, da2) = synth(rng, True)
    (sb1, db1), (sb2, db2) = synth(rng, True)
    data = {n: (s, d, s + d) for n, (s, d) in
            {"A1": (sa1, da1), "A2": (sa2, da2), "B1": (sb1, db1), "B2": (sb2, db2)}.items()}
    wins, _ = windows(data, 60.0)
    final = {}
    for c, lb in wins[-1][2]:
        final.setdefault(lb, []).append(c)
    ais = [accuracy_index([set(v) for v in _grp(w).values()], [{"A1", "A2"}, {"B1", "B2"}], 4) for w in wins]
    res["flowmate_synthetic"] = {"final_groups": sorted(final.values()), "AI_per_tick": [round(x, 2) for x in ais],
                                 "pass": sorted(final.values()) == [["A1", "A2"], ["B1", "B2"]]}
    print(json.dumps(res, indent=1))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "selftest.json").write_text(json.dumps(res, indent=1))
    return res


def _grp(w):
    by = {}
    for c, lb in w[2]:
        by.setdefault(lb, set()).add(c)
    return by


def wrapper_check(run):
    """re-score RFC 8382 SBD, 'one' and 'alone' through score() and compare with the rescore row (must be equal)."""
    s2b, *_ = _imports()
    row = next(json.loads(x) for x in (RESC / "rows-emu.jsonl").read_text().splitlines() if json.loads(x)["run"] == run)
    it = next(r for r in lists_g() if r["run"] == run)
    sys.path[:0] = [str(QL / "reports")]
    from runpath import run_dir
    rd = run_dir(it["campaign"], run)
    d = __import__("pickle").loads(Path(json.loads(next(x for x in (RESC / "build-emu.jsonl").read_text().splitlines()
                                                         if json.loads(x)["run"] == run))["cache"]).read_bytes())
    import cfgscore
    cfgscore.ROOT = RESC
    cfgscore.patch_labels()
    lab = s2b.labels_for(run, d["clients"])
    extra = [(m, lab[m]) for m in ("rmcat_sbd", "dcw", "fb02", "one", "alone") if m in lab]
    base, _, _ = score(run, rd, [[0.0, 0.0, [[c, 0] for c in d["clients"]]]], extra)
    rt = lambda x: json.loads(json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)))  # noqa: E731
    return {m: rt(base[m]) == row["methods"][m] for m, _ in extra}


# ── batch and report ────────────────────────────────────────────────────────

def done_runs(p):
    if not p.exists():
        return set()
    return {json.loads(x)["run"] for x in p.read_text().splitlines() if '"error"' not in x}


def batch(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "rows.jsonl"
    have = done_runs(f)
    its = [r for r in lists_g() if r["run"] not in have]
    print(f"{len(its)} runs to do, {len(have)} done", flush=True)
    with Pool(jobs) as p, open(f, "a") as fh:
        for i, r in enumerate(p.imap_unordered(one, its)):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            print(i + 1, r["run"], r.get("error", f"{r.get('wall_s')} s"), flush=True)


def report():
    sys.path[:0] = [str(HERE)]
    import gco_report as G
    import cfg as CF
    fm = {}
    for x in (OUT / "rows.jsonl").read_text().splitlines():
        r = json.loads(x)
        if "error" not in r:
            fm[r["run"]] = r
    base = {json.loads(x)["run"]: json.loads(x) for x in (RESC / "rows-emu.jsonl").read_text().splitlines()}
    runs = sorted(set(fm) & set(base))
    rows = []
    for r in runs:
        b = dict(base[r])
        b["methods"] = dict(b["methods"])
        b["methods"]["flowmate"] = fm[r]["flowmate"]
        rows.append(b)
    GK = ["F1", "ARI", "exact", "outside", "ungrouped_end", "end_exact"] + [f"ex{k}" for k in G.KS]
    meths = [("v2", "ours (grouping v2)"), ("flowmate", "FlowMate (Younis & Fahmy + Rubenstein delay-corr)"),
             ("rmcat_sbd", "RFC 8382 SBD"), ("dc_sbd", "dcSBD"), ("dcw", "DCW"), ("rfc8382", "RFC 8382 (corrected)"),
             ("hayes", "Hayes et al. (corrected)"), ("fb02", "FlowBot r 0.2"), ("fb04", "FlowBot r 0.4"),
             ("one", "all clients in one group"), ("alone", "every client alone")]
    n_all = len(lists_g())
    T = ["# FlowMate as a grouping baseline", "",
         f"Generated by R/flowmate.py (spec R/flowmate-spec.md). **{len(runs)} / {n_all} list-G runs**: the other "
         f"{n_all - len(runs)} are only on the external disk, which was not mounted. Every row below uses the same "
         f"{len(runs)} runs. Configuration-weighted means (R/cfg.py measures), frozen event lists (rescore), "
         "window-label reading rule of the SBD / FlowBot baselines (latest window ended by the event close).", ""]
    csvrows = []
    T += ["| method | configurations | " + " | ".join(GK) + " | exact n / N |", "|---|---|" + "---|" * len(GK) + "---|"]
    for m, name in meths:
        rr = [x for x in rows if m in x["methods"] and x["methods"][m]]
        if not rr:
            continue
        p = G.grp(rr, m)
        vals = {k: G.mean_of(p, k)[0] for k in GK}
        T.append(f"| {name} | {len(p)} | " + " | ".join(G.f3(vals[k]) for k in GK) +
                 f" | {sum(v['exact_n'] for v in p.values())} / {sum(v['leaves'] for v in p.values())} |")
        csvrows.append({"method": m, "runs": len(rr), "configurations": len(p), **vals})
    # AI per configuration (mean over runs, then over configurations)
    byc = {}
    for r in runs:
        if fm[r]["ai"] is not None:
            byc.setdefault(CF.cfg_of(r), []).append(fm[r]["ai"])
    ai = float(np.mean([np.mean(v) for v in byc.values()])) if byc else math.nan
    sps = [v for r in runs for v in fm[r]["samples_per_s"].values()]
    T += ["", f"FlowMate Accuracy Index (FM-J eq. 2) at the event closes, configuration mean: **{ai:.3f}** "
          f"({len(byc)} configurations).", "",
          f"Input: per-ACK forward OWD, {np.median(sps):.1f} samples/s per flow (median; 5 % {np.percentile(sps, 5):.1f}, "
          f"95 % {np.percentile(sps, 95):.1f}). Eligible flows per 6 s tick (mean over runs): "
          f"{np.mean([fm[r]['eligible_mean'] for r in runs]):.2f}; groups per tick: {np.mean([fm[r]['groups_mean'] for r in runs]):.2f}.", ""]
    T += ["## Validation (flowmate.py selftest / one)", "",
          "- FlowMate journal Table I (partitioning with a mocked test) reproduced: {f1,f3},{f2,f4},{f5}.",
          "- Accuracy Index: the 8 values of FlowMate Table II and the 6-flow example (0.67) reproduced exactly.",
          "- Rubenstein delay-corr test on synthetic M/M/1 (rho about 0.9, Poisson foreground 25/s, 60 s, 20 seeds each): "
          "shared queue Mx > Ma in 20/20, separate queues Mx < Ma in 20/20.",
          "- Whole FlowMate on 4 synthetic flows behind two queues: correct groups from the first 6 s tick (AI 1.0 at every tick).",
          "- Reader wrapper: RFC 8382 SBD, DCW, FlowBot r 0.2, 'one group' and 'every client alone' re-scored through this "
          "script's reader equal the rescore rows exactly (run v3-C10-hindep-s030-codel-r2).",
          "- Run folders unchanged (folder state before / after, every run).", "",
          "## Reading", "",
          "- Ground truth in list G is the static leaf membership of each run. FlowMate keeps the correlation history "
          "of the whole run (paper default), so it learns that static partition over time: its exact at the first own "
          "event (ex1) is far below ours, and it catches up at later events.",
          "- FlowMate has no congestion gate (user choice, paper-faithful) and partitions all flows every 6 s; the "
          "grouping measures read it only at our event closes, so its calm-period groupings are not scored here.",
          "- Families and queues with 1-2 configurations are too small for a ranking.", ""]
    # breakdowns (all list-G runs are multi-leaf: 2-4 leaves; no single-leaf rows exist in list G)
    meta = {r["run"]: r for r in lists_g()}
    sub = [("v2", "ours"), ("flowmate", "FlowMate"), ("dcw", "DCW"), ("hayes", "Hayes")]
    brows = []
    for col, title in (("family", "family"), ("queue", "queue"), ("leaves2", "leaves")):
        T += [f"## exact / ex1 / F1 by {title}", "", "| " + title + " | configurations | " +
              " | ".join(f"{n} exact | {n} ex1 | {n} F1" for _, n in sub) + " |",
              "|---|---|" + "---|---|---|" * len(sub)]
        for key in sorted({meta[r][col] for r in runs}):
            rr = [x for x in rows if meta[x["run"]][col] == key]
            cells, ncfg = [], 0
            for m, _n in sub:
                p = G.grp([x for x in rr if x["methods"].get(m)], m)
                ncfg = max(ncfg, len(p))
                v = {k: G.mean_of(p, k)[0] for k in ("exact", "ex1", "F1")}
                cells += [G.f3(v["exact"]), G.f3(v["ex1"]), G.f3(v["F1"])]
                brows.append({"by": col, "key": key, "method": m, "configurations": len(p), **v})
            T.append(f"| {key} | {ncfg} | " + " | ".join(cells) + " |")
        T.append("")
    (HERE / "flowmate").mkdir(exist_ok=True)
    with open(HERE / "flowmate" / "by-group.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(brows[0]))
        w.writeheader()
        w.writerows(brows)
    with open(HERE / "flowmate" / "summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csvrows[0]))
        w.writeheader()
        w.writerows(csvrows)
    (HERE / "flowmate.md").write_text("\n".join(T) + "\n")
    print("\n".join(T))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["selftest", "one", "batch", "report", "sim", "sim-report"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    if a.cmd == "selftest":
        selftest()
    elif a.cmd == "one":
        it = next(r for r in lists_g() if r["run"] == a.run)
        r = one(it)
        print(json.dumps({k: v for k, v in r.items() if k not in ("windows",)}, indent=1)[:4000])
        print("wrapper check (rescore rows):", wrapper_check(a.run))
    elif a.cmd == "batch":
        batch(a.jobs)
    elif a.cmd == "sim":
        batch_sim(a.jobs, [a.run] if a.run else None)
    elif a.cmd == "sim-report":
        report_sim()
    else:
        report()


if __name__ == "__main__":
    main()
