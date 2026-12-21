#!/usr/bin/env python3
"""TASK 'open items for the paper'. Nothing frozen changes; outputs only under --out (outside quiclab and /tmp).

    rq4.py loss --out DIR [--jobs N]     item 7: random-loss runs (9, B4), per-ACK OWD around declared losses and the
                                         detector's tick F1 around loss ticks                  -> DIR/rq4-loss.jsonl
    rq4.py cost --out DIR --n 100 300 1000   item 10: frozen detector update cost, single process, recorded tick files of
                                         N video flows of the main list (30 fps runs, frozen OWD ticks)  -> DIR/rq4-cost.json
    rq4.py lossstart --out DIR [--jobs N]  item 7b: raw ACKs (OWD, RTT, ACK rate, losses) around the 9 video-flow alarm
                                         starts of R/loss-starts.csv vs reference times in the same loss windows
                                         -> DIR/rq4-ls.jsonl, DIR/rq4-ls.md  (lossstart-report: the .md only)
    rq4.py report --out DIR              items 2 (compact), 3, 5, 7, 10, 11 -> DIR/rq4.md

Item 7 (FLAG, defined here). Per video flow of the run: ACK i is 'after a loss' when an ACK with newly_lost > 0 lies in
(t_i - 0.2 s, t_i] (the loss ACK included), 'before' when one lies in (t_i, t_i + 0.2 s], else 'other'. OWD = owd_us of the
ACK (receiver timestamp of the newest acked packet minus its send time). Reported inside the run's loss windows (the
stimulus rows, kind 'loss', of the flow's own client) and outside. Ticks: F1 of the frozen tick file in the 3 ticks
before a tick with l > 0 and in that tick plus the next 3 (valid ticks only).
Item 10: an in-memory copy of scripts/shadow_v2_step3.py whose loop 'for k in range(n)' iterates a timer generator
(time.perf_counter_ns between successive iterations, generator overhead included); the detector itself is unchanged.
Tick files are loaded before the timing. Feature extraction from ACKs (shadow_v2_step1 ticks) is not part of the time.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import time
import types
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rnums as N  # noqa: E402  (paths)

FP = N.FP
P1 = HERE.parent
OUT = None


# ------------------------------------------------------------------------------------------- item 7
def _load(h, cols):
    """Run, tick frames {flow: df}, how the ticks were built, the loss stimulus rows, ACK frames and their run times.
    Ticks are built in OUT/ticks (removed after); the run folder is checked unchanged."""
    import pandas as pd
    import det_eval as d
    import k5_contrib as K
    from runpath import resolve
    rd = resolve(str(FP.Q / ".runs" / h["campaign"] / h["run"]))
    before = K.folder_state(rd)
    B = FP.B
    B.b3.TMP_ROOT = OUT / "ticks"
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        fl, how = FP.tick_frames(run, tmp)
        stim = [r for r in csv.DictReader(open(rd / "v3-stimuli.csv")) if r["kind"] == "loss"]
        acks = {s: pd.read_csv(run.sender_file(s, "acks"), usecols=cols) for s in run.subs}
        tmap = {s: np.array([run.t_mono_us(x) for x in a.mono_us.values]) for s, a in acks.items()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return run, fl, how, stim, acks, tmap


def _loss(h):
    try:
        run, fl, how, stim, acks, tmap = _load(h, ["mono_us", "owd_us", "newly_lost"])
        out = {"campaign": h["campaign"], "run": h["run"], "ticks": how, "flows": {}}
        for s in run.subs:
            if s == "sub-ctrl":
                continue
            a, t = acks[s], tmap[s]
            owd = a.owd_us.to_numpy(float) / 1000.0
            lost = a.newly_lost.to_numpy(float) > 0
            lt = t[lost]
            win = [(float(x["start"]), float(x["end"]), x["cell"]) for x in stim if x["target"] == s]
            j = np.searchsorted(lt, t, side="right")                     # losses <= t
            after = (j > 0) & (t - np.where(j > 0, lt[np.clip(j - 1, 0, None)], -1e9) < 0.2)
            k = np.searchsorted(lt, t, side="right")
            beforeL = (k < len(lt)) & (np.where(k < len(lt), lt[np.clip(k, 0, len(lt) - 1)], 1e9) - t <= 0.2) & ~after
            inw = np.zeros(len(t), bool)
            for s0, s1, _c in win:
                inw |= (t >= s0) & (t <= s1)
            ok = np.isfinite(owd) & (owd > 0)
            base = float(np.nanpercentile(owd[ok], 1)) if ok.any() else float("nan")
            res = {"base_owd_ms": base, "n_loss_acks": int(lost.sum()), "windows": [c for _a, _b, c in win]}
            for wname, wm in (("in", inw), ("out", ~inw)):
                for cname, cm in (("after", after), ("before", beforeL), ("other", ~after & ~beforeL)):
                    v = owd[ok & wm & cm] - base
                    res[f"{wname}_{cname}"] = [int(len(v)), float(np.mean(v)) if len(v) else None, float(np.median(v)) if len(v) else None,
                                               float(np.percentile(v, 90)) if len(v) else None]
            df = fl[s]
            F1, l = df["F1"].to_numpy(float), df["l"].to_numpy(float)
            valid = ~df.masked.to_numpy(bool) & ~df.no_data.to_numpy(bool) & np.isfinite(F1)
            tt = df.t.to_numpy(float)
            tin = np.zeros(len(tt), bool)
            for s0, s1, _c in win:
                tin |= (tt >= s0) & (tt <= s1)
            for wname, wm in (("in", tin), ("out", ~tin)):
                pre, post = [], []
                for kk in np.where((l > 0) & wm)[0]:
                    b0 = [F1[i] for i in range(max(0, kk - 3), kk) if valid[i]]
                    a0 = [F1[i] for i in range(kk, min(len(F1), kk + 4)) if valid[i]]
                    if b0 and a0:
                        pre.append(np.mean(b0))
                        post.append(np.mean(a0))
                calm = F1[valid & wm & (l == 0)]
                res[f"tick_{wname}"] = {"loss_ticks": int(((l > 0) & wm).sum()), "pairs": len(pre),
                                        "F1_before": float(np.mean(pre)) if pre else None, "F1_after": float(np.mean(post)) if post else None,
                                        "F1_all_noloss_p50": float(np.median(calm)) if len(calm) else None}
            out["flows"][s] = res
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"campaign": h["campaign"], "run": h["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def loss(jobs):
    b4 = json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json"))
    items = [{"campaign": it["path"].rstrip("/").split("/")[-2], "run": it["run"]} for it in b4 if "-nloss-" in it["run"] or "-neglossh-" in it["run"]]
    print(len(items), "runs", flush=True)
    with Pool(jobs) as p, (OUT / "rq4-loss.jsonl").open("w") as fh:
        for r in p.imap_unordered(_loss, items):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(r["run"], r.get("ticks", ""), r.get("error", ""), r.get("tb", "")[-600:], flush=True)


# ------------------------------------------------------------------------------------------- item 7b
# The 9 video-flow alarm starts of R/loss-starts.csv (R-DET 5b): what the raw ACKs show around each start, against
# reference times in the same flow's loss windows. FLAG (defined here):
#   PRE = [t - 3 s, t - 1 s], END = [t - 0.2 s, t] (t = alarm start, run time; the tick that opened the alarm ends at t)
#   OWD rise  = p50(OWD in END) - p50(OWD in PRE), per ACK (owd_us); RTT rise likewise from rtt_us - min_rtt_us
#   ACK rate  = ACKs per second in END / in PRE;  max ACK gap = longest gap between successive ACKs in [t - 0.5 s, t]
#   tick rise = min / p50 of the ACKs in [t - 0.033 s, t] (the tick that opened the alarm) minus p50 in PRE
#   losses    = sum of newly_lost over the ACKs in [t - 1 s, t];  F1 tick = tick F1 of the frozen tick frame at t
#   reference = up to 20 times per flow drawn uniformly (seeded by run + flow) inside the flow's own loss windows, at
#               least 3 s after the window start and at least 3 s away from every alarm start of the flow (all starts
#               of loss-starts.csv for that flow); the same quantities at each.
LS_PRE, LS_END, LS_GAP, LS_LOSS, LS_NREF = (-3.0, -1.0), (-0.2, 0.0), 0.5, 1.0, 20


def _ls_at(t, ta, owd, rq, lost, tt, F1):
    def m(a, b):
        return (ta >= t + a) & (ta <= t + b)
    pre, end = m(*LS_PRE), m(*LS_END)
    med = lambda v, k: float(np.nanmedian(v[k])) if k.any() else None  # noqa: E731
    r = {"t": float(t), "n_pre": int(pre.sum()), "n_end": int(end.sum())}
    for name, v in (("owd", owd), ("rtt", rq)):
        a, b = med(v, pre), med(v, end)
        r[f"{name}_pre"], r[f"{name}_end"] = a, b
        r[f"{name}_rise"] = None if a is None or b is None else b - a
        r[f"{name}_end_max"] = float(np.nanmax(v[end])) if end.any() else None
    tk = m(-0.033, 0.0)                                   # the ACKs of the tick that opened the alarm
    r["n_tick"] = int(tk.sum())
    for name, v in (("owd", owd), ("rtt", rq)):
        r[f"{name}_tick_min_rise"] = None if not tk.any() or r[f"{name}_pre"] is None else float(np.nanmin(v[tk])) - r[f"{name}_pre"]
        r[f"{name}_tick_p50_rise"] = None if not tk.any() or r[f"{name}_pre"] is None else float(np.nanmedian(v[tk])) - r[f"{name}_pre"]
    r["rate_ratio"] = (r["n_end"] / (LS_END[1] - LS_END[0])) / (r["n_pre"] / (LS_PRE[1] - LS_PRE[0])) if r["n_pre"] else None
    g = ta[m(-LS_GAP, 0.0)]
    r["max_gap"] = float(np.max(np.diff(np.concatenate(([t - LS_GAP], g, [t])))))
    r["losses"] = float(lost[m(-LS_LOSS, 0.0)].sum())
    i = int(np.searchsorted(tt, t - 1e-6))
    r["F1_tick"] = float(F1[i]) if i < len(F1) and abs(tt[i] - t) < 0.02 else None
    k = (tt >= t + LS_PRE[0]) & (tt <= t + LS_PRE[1])
    r["F1_pre_p50"] = float(np.nanmedian(F1[k])) if k.any() else None
    return r


def _ls(h):
    import zlib
    try:
        run, fl, how, stim, acks, tmap = _load(h, ["mono_us", "owd_us", "rtt_us", "min_rtt_us", "newly_lost"])
        out = {"campaign": h["campaign"], "run": h["run"], "ticks": how, "starts": [], "ref": []}
        for s, ts in h["flows"].items():
            a, ta = acks[s], tmap[s]
            o = np.argsort(ta, kind="stable")
            a, ta = a.iloc[o], ta[o]
            owd = a.owd_us.to_numpy(float) / 1000.0
            owd[~(owd > 0)] = np.nan
            rq = (a.rtt_us.to_numpy(float) - a.min_rtt_us.to_numpy(float)) / 1000.0
            lost = a.newly_lost.to_numpy(float)
            df = fl[s]
            tt = df.t.to_numpy(float)
            F1 = df["F1"].to_numpy(float)
            win = [(float(x["start"]), float(x["end"])) for x in stim if x["target"] == s]
            for t in ts["video"]:
                r = _ls_at(t, ta, owd, rq, lost, tt, F1)
                r.update(flow=s, in_window=any(w0 <= t <= w1 for w0, w1 in win))
                out["starts"].append(r)
            rng = np.random.default_rng(zlib.crc32(f"{h['run']}/{s}".encode()))
            cand = []
            for w0, w1 in win:
                if w1 - w0 > 3.0:
                    cand.append((w0 + 3.0, w1))
            n, tries = 0, 0
            while cand and n < LS_NREF and tries < 2000:
                tries += 1
                w0, w1 = cand[rng.integers(len(cand))]
                t = float(rng.uniform(w0, w1))
                if any(abs(t - x) < 3.0 for x in ts["all"]):
                    continue
                r = _ls_at(t, ta, owd, rq, lost, tt, F1)
                r["flow"] = s
                out["ref"].append(r)
                n += 1
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"campaign": h["campaign"], "run": h["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def lossstart(jobs):
    b4 = {it["run"]: it["path"].rstrip("/").split("/")[-2] for it in json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json"))}
    rows = list(csv.DictReader(open(HERE / "loss-starts.csv")))
    by = defaultdict(lambda: defaultdict(lambda: {"video": [], "all": []}))
    for r in rows:
        f = by[r["run"]][r["flow"]]
        f["all"].append(float(r["t"]))
        if r["flow"] != "sub-ctrl":
            f["video"].append(float(r["t"]))
    items = [{"campaign": b4[run], "run": run, "flows": {s: v for s, v in fl.items() if v["video"]}} for run, fl in by.items()]
    items = [it for it in items if it["flows"]]
    print(len(items), "runs,", sum(len(v["video"]) for it in items for v in it["flows"].values()), "video-flow starts", flush=True)
    res = []
    with Pool(jobs) as p, (OUT / "rq4-ls.jsonl").open("w") as fh:
        for r in p.imap_unordered(_ls, items):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            res.append(r)
            print(r["run"], r.get("ticks", ""), r.get("error", ""), r.get("tb", "")[-600:], flush=True)
    lossstart_report(res)


def lossstart_report(res=None):
    if res is None:
        res = [json.loads(x) for x in open(OUT / "rq4-ls.jsonl")]
    f = lambda v, d=2: "-" if v is None else f"{v:.{d}f}"  # noqa: E731
    st = [dict(r, run=x["run"]) for x in res if "error" not in x for r in x["starts"]]
    ref = [r for x in res if "error" not in x for r in x["ref"]]
    err = [x["run"] for x in res if "error" in x]

    def pct(v, key):
        a = np.array([r[key] for r in ref if r[key] is not None])
        return None if v is None or not len(a) else float(np.mean(a < v) + 0.5 * np.mean(a == v))
    L = ["# rq4 item 7b: raw ACKs around the 9 video-flow alarm starts in the random-loss runs", "",
         "Definitions: R/rq4.py (item 7b block). OWD / RTT in ms; rise = p50 in [t-0.2, t] minus p50 in [t-3, t-1]. "
         "pct = share of the reference times with a smaller value (same flow's loss windows, no alarm start within 3 s). "
         f"Errors: {', '.join(err) or 'none'}.", "",
         "| run | flow | t s | in loss window | F1 tick ms | F1 pre p50 | ACKs in tick | OWD tick min / p50 rise | RTT tick min / p50 rise | OWD rise | OWD rise pct | OWD max end | RTT rise | ACKs end / pre | ACK rate ratio | max ACK gap s | losses 1 s |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(st, key=lambda r: (r["run"], r["flow"], r["t"])):
        L.append(f"| {r['run']} | {r['flow']} | {r['t']:.3f} | {r['in_window']} | {f(r['F1_tick'])} | {f(r['F1_pre_p50'])} | {r['n_tick']} | {f(r['owd_tick_min_rise'])} / {f(r['owd_tick_p50_rise'])} | "
                 f"{f(r['rtt_tick_min_rise'])} / {f(r['rtt_tick_p50_rise'])} | {f(r['owd_rise'])} | "
                 f"{f(pct(r['owd_rise'], 'owd_rise'))} | {f(r['owd_end_max'])} | {f(r['rtt_rise'])} | {r['n_end']} / {r['n_pre']} | {f(r['rate_ratio'])} | "
                 f"{f(r['max_gap'], 3)} | {r['losses']:.0f} |")
    L += ["", f"## Starts (n = {len(st)}) against the reference times (n = {len(ref)}, {len({(x['run'], r['flow']) for x in res if 'error' not in x for r in x['ref']})} flows)", "",
          "| quantity | starts p50 | starts p10 / p90 | reference p50 | reference p10 / p90 |", "|---|---|---|---|---|"]
    for k in ("F1_tick", "n_tick", "owd_tick_min_rise", "owd_tick_p50_rise", "rtt_tick_min_rise", "owd_rise", "owd_end_max", "rtt_rise", "rate_ratio", "max_gap", "losses"):
        a = np.array([r[k] for r in st if r[k] is not None], float)
        b = np.array([r[k] for r in ref if r[k] is not None], float)
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        q = lambda v, p: "-" if not len(v) else f"{np.percentile(v, p):.2f}"  # noqa: E731
        L.append(f"| {k} | {q(a, 50)} | {q(a, 10)} / {q(a, 90)} | {q(b, 50)} | {q(b, 10)} / {q(b, 90)} |")
    L.append("")
    (OUT / "rq4-ls.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


# ------------------------------------------------------------------------------------------- item 10
def timed_module():
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    V.setup()
    src = (FP.Q / "scripts" / "shadow_v2_step3.py").read_text()
    a = "    for k in range(n):\n"
    assert src.count(a) == 1
    m = types.ModuleType("s3_timed")
    m.__file__ = str(FP.Q / "scripts" / "shadow_v2_step3.py")
    pre = ("import time as _time\nDT = []\n"
           "def _TIMED(n):\n    t = _time.perf_counter_ns()\n    for k in range(n):\n        yield k\n"
           "        u = _time.perf_counter_ns()\n        DT.append(u - t)\n        t = u\n")
    exec(compile(src.replace(a, "    for k in _TIMED(n):\n") + "\n" + pre, m.__name__, "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    return m


def load_flows(nmax):
    import det_eval as d
    import k5_contrib as K
    from runpath import resolve
    flows = []
    for h in sorted(N.main_items(), key=lambda h: (h["campaign"], h["run"])):
        if len(flows) >= nmax:
            break
        if "fps15" in h["run"] or "fps60" in h["run"]:
            continue
        rd = resolve(str(FP.Q / ".runs" / h["campaign"] / h["run"]))
        before = K.folder_state(rd)
        B = FP.B
        B.b3.TMP_ROOT = OUT / "ticks"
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
        if how != "frozen tick files":
            continue
        flows += [(h["run"], s, df) for s, df in fl.items() if s != "sub-ctrl"]
    return flows[:nmax]


def cost(ns):
    import shadow_v3 as V
    m = timed_module()
    res = {}
    allflows = load_flows(max(ns))
    for n in ns:
        fl = allflows[:n]
        m.DT.clear()
        t0 = time.perf_counter()
        ticks = 0
        for _r, _s, df in fl:
            m.run_cusum(df, V.LABEL, FP.G, False)
            ticks += len(df)
        wall = time.perf_counter() - t0
        dt = np.array(m.DT, float) / 1000.0           # microseconds
        res[n] = {"flows": len(fl), "runs": len({r for r, _s, _d in fl}), "updates": int(len(dt)), "ticks": ticks, "wall_s": wall,
                  "mean_us": float(dt.mean()), "p50_us": float(np.median(dt)), "p99_us": float(np.percentile(dt, 99)), "max_us": float(dt.max()),
                  "core_share_30hz": float(len(fl) * 30 * dt.mean() / 1e6)}
        print(n, res[n], flush=True)
    import platform
    import os
    res["host"] = {"python": platform.python_version(), "cpu": platform.processor() or platform.machine(), "cpus": os.cpu_count()}
    (OUT / "rq4-cost.json").write_text(json.dumps(res, indent=1))


# ------------------------------------------------------------------------------------------- report
def report():
    import rpool as RP
    R = RP.R
    L = ["# rq4: open items (way A, video flows, without sub-ctrl)", ""]
    # item 2 compact micro-benchmark table
    mb = list(csv.DictReader(open(OUT / "mb.csv")))
    fz = lambda x: None if x in ("", "None") else float(x)  # noqa: E731
    grp = defaultdict(list)
    for r in mb:
        gen = "v3" if r["cell"].startswith("v3-") else "v4"
        name = r["cell"].split("-", 1)[1].rsplit("-", 1)[0]          # block-type-variant without generation / queue
        grp[(r["change"], gen, name)].append(r)
    ks = ["P_C", "R", "AON", "D50", "D90", "FA_C"]
    lines = []
    for (chg, gen, name), rs in grp.items():
        runs = sum(int(r["runs"]) for r in rs)
        drs = {r["default"]: int(r["default_runs"]) for r in rs}
        mean = lambda pre, k: (lambda v: float(np.mean(v)) if v else None)([fz(r[f"{pre}{k}"]) for r in rs if fz(r[f"{pre}{k}"]) is not None])  # noqa: E731
        a = {k: mean("ours_", k) for k in ks}
        b = {k: mean("def_ours_", k) for k in ks}
        ep = sum(int(fz(r["ours_ep"]) or 0) for r in rs)
        lines.append((min(int(r["runs"]) for r in rs) < 3, chg, gen, name, len(rs), runs, ep, a, b, len(drs), sum(drs.values())))
    lines.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    f = lambda k, v: "-" if v is None else RP.fmt(k, v)  # noqa: E731
    L += ["## Item 2. Micro-benchmark, compact (our detector; mean over the cell's queue-type configurations; default = mean over the matching defaults)", "",
          "| change | cell (generation) | cfg / runs | episodes | P rule C | onset R | alarm-on R | delay p50 / p90 | FA rule C | default cfg / runs | def P rule C | def onset R | def alarm-on R | def delay p50 / p90 | def FA rule C |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for few, chg, gen, name, nc, runs, ep, a, b, nd, ndr in lines:
        L.append(f"| {chg} | {name} ({gen}){' **FEW**' if few else ''} | {nc} / {runs} | {ep} | {f('P_C', a['P_C'])} | {f('R', a['R'])} | {f('AON', a['AON'])} | "
                 f"{f('D50', a['D50'])} / {f('D90', a['D90'])} | {f('FA_C', a['FA_C'])} | {nd} / {ndr} | {f('P_C', b['P_C'])} | {f('R', b['R'])} | {f('AON', b['AON'])} | "
                 f"{f('D50', b['D50'])} / {f('D90', b['D90'])} | {f('FA_C', b['FA_C'])} |")
    L.append("")
    (OUT / "rq4.md").write_text("\n".join(L) + "\n")
    # items 3 and 5 from the rows (and F6-SIG part B rows when rebuilt)
    import b3
    import re as _re
    rows = [r for r in R.jl(OUT / "f6" / "rows.jsonl") if "error" not in r]
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    rm = FP.removed()
    mainr = [r for r in rows if (r["campaign"], r["run"]) in stepb and r["run"] not in rm and r.get("aqm") != "cake"]
    NOC = R.NOC[1]

    def amean(rs, det, k):
        _P, A, _B, _d = RP.compute(rs, det, NOC)
        v = [a[k] for a in A.values() if a[k] is not None]
        return (float(np.mean(v)) if v else None), len(v), len(A)
    SL = {}
    sp = OUT / "f6" / "sig-loss.jsonl"
    if sp.exists():
        for x in open(sp):
            q = json.loads(x)
            if "error" not in q:
                SL[(q["campaign"], q["run"])] = q
    L += ["## Item 3. Signals by queue type, way A (main list)", "",
          "| queue | cfg / runs | alarm-on R, frozen | alarm-on R, without queueing delay | delay p50 frozen ms | delay p50 without slope ms | "
          "starts before the first sender loss (share, mean over configurations) |", "|---|---|---|---|---|---|---|"]
    for q, qn in (("pfifo", "pfifo"), ("codel", "CoDel"), ("pie", "PIE"), ("red", "RED"), ("fq_codel", "FQ-CoDel"), ("mixab", "mixed")):
        rs = [r for r in mainr if r["aqm"] == q]
        a1, _n, nc = amean(rs, "f6:n6", "AON")
        a2, _n2, _ = amean(rs, "f6:noF1", "AON")
        d1, _n3, _ = amean(rs, "f6:n6", "D50")
        d2, _n4, _ = amean(rs, "f6:noF2", "D50")
        sh = "(needs F6-SIG loss rows)"
        if SL:
            per = defaultdict(lambda: [0, 0])
            for r in rs:
                g = SL.get((r["campaign"], r["run"]))
                if not g:
                    continue
                for fv in g["flows"].values():
                    if fv["ctrl"]:
                        continue
                    per[R.cell(r["run"])][0] += fv["before"] + fv["noloss"]
                    per[R.cell(r["run"])][1] += fv["before"] + fv["noloss"] + fv["after"]
            v = [b / t for b, t in per.values() if t]
            sh = f"{np.mean(v):.3f} ({len(v)} cfg)" if v else "-"
        L.append(f"| {qn}{R.few(len(rs))} | {nc} / {len(rs)} | {f('AON', a1)} | {f('AON', a2)} | {f('D50', d1)} | {f('D50', d2)} | {sh} |")
    C = {c["cell"]: c for c in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    Uof = lambda r: (lambda m: m.group(1) if m else None)(_re.search(r"U ([0-9.]+)", C.get(R.cell(r["run"]), {}).get("background", "")))  # noqa: E731
    u5 = [r for r in mainr if Uof(r) == "0.5"]
    slow = [r for r in mainr if r["type"] in ("sjoin", "hjoin")]
    L += ["", "## Item 5. Precision at U 0.5 without the slow-rise configurations", "",
          "| set | cfg | runs | P rule C (A) | P rule O (A) | FA rule C (A) |", "|---|---|---|---|---|---|"]
    for name, rs in (("U 0.5, all", u5), ("U 0.5 without sjoin / hjoin", [r for r in u5 if r["type"] not in ("sjoin", "hjoin")]),
                     ("U 0.7, all", [r for r in mainr if Uof(r) == "0.7"]),
                     ("U 0.7 without sjoin / hjoin", [r for r in mainr if Uof(r) == "0.7" and r["type"] not in ("sjoin", "hjoin")])):
        pc, _n, nc = amean(rs, "f6:n6", "P_C")
        po, _n, _ = amean(rs, "f6:n6", "P_O")
        fa, _n, _ = amean(rs, "f6:n6", "FA_C")
        L.append(f"| {name} | {nc} | {len(rs)} | {f('P_C', pc)} | {f('P_O', po)} | {f('FA_C', fa)} |")
    L += ["", "Slow-rise configurations and their U: " + ", ".join(f"{c} (U {Uof(next(r for r in slow if R.cell(r['run']) == c))}, "
                                                                  f"{sum(1 for r in slow if R.cell(r['run']) == c)} runs)" for c in sorted({R.cell(r['run']) for r in slow})), ""]
    # item 7
    lp = OUT / "rq4-loss.jsonl"
    if lp.exists():
        LS = [json.loads(x) for x in open(lp)]
        L += ["## Item 7. Random loss: OWD per ACK around declared losses (ms above the flow's 1st percentile)", "",
              f"Runs {len([r for r in LS if 'error' not in r])} (errors {sum('error' in r for r in LS)}).", "",
              "| where | ACK class | ACKs | mean | p50 | p90 |", "|---|---|---|---|---|---|"]
        for w in ("in", "out"):
            for c in ("after", "before", "other"):
                v = [fl[f"{w}_{c}"] for r in LS if "error" not in r for fl in r["flows"].values()]
                n = sum(x[0] for x in v)
                mw = sum(x[0] * x[1] for x in v if x[1] is not None) / n if n else float("nan")
                p50 = np.median([x[2] for x in v if x[2] is not None]) if n else float("nan")
                p90 = np.median([x[3] for x in v if x[3] is not None]) if n else float("nan")
                L.append(f"| {'inside' if w == 'in' else 'outside'} the loss windows | {c} a loss (0.2 s) | {n} | {mw:.2f} | {p50:.2f} (median of flows) | {p90:.2f} |")
        L += ["", "| where | loss ticks | pairs | F1 before (3 ticks) | F1 at + after (4 ticks) | F1 p50 of no-loss ticks |", "|---|---|---|---|---|---|"]
        for w in ("in", "out"):
            v = [fl[f"tick_{w}"] for r in LS if "error" not in r for fl in r["flows"].values()]
            pr = sum(x["pairs"] for x in v)
            b0 = sum(x["pairs"] * x["F1_before"] for x in v if x["F1_before"] is not None) / pr if pr else float("nan")
            a0 = sum(x["pairs"] * x["F1_after"] for x in v if x["F1_after"] is not None) / pr if pr else float("nan")
            L.append(f"| {'inside' if w == 'in' else 'outside'} | {sum(x['loss_ticks'] for x in v)} | {pr} | {b0:.2f} | {a0:.2f} | "
                     f"{np.median([x['F1_all_noloss_p50'] for x in v if x['F1_all_noloss_p50'] is not None]):.2f} |")
        L.append("")
    cp = OUT / "rq4-cost.json"
    if cp.exists():
        c = json.loads(cp.read_text())
        L += ["## Item 10. Cost of one detector update (frozen Python reference, single process)", "",
              "| connections | runs | updates | mean us | p50 us | p99 us | max us | share of one core at 30 updates/s |", "|---|---|---|---|---|---|---|---|"]
        for k, v in c.items():
            if k == "host":
                continue
            L.append(f"| {k} | {v['runs']} | {v['updates']} | {v['mean_us']:.1f} | {v['p50_us']:.1f} | {v['p99_us']:.1f} | {v['max_us']:.0f} | {v['core_share_30hz']:.3f} |")
        L += ["", f"Host: {c.get('host')}", ""]
    (OUT / "rq4.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    OUT = Path(a[a.index("--out") + 1]).resolve()
    N.OUT = OUT
    assert not str(OUT).startswith(("/tmp", str(FP.Q.resolve()))), "output must be outside /tmp and quiclab"
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "cost":
        i = a.index("--n")
        ns = []
        for x in a[i + 1:]:
            if x.startswith("--"):
                break
            ns.append(int(x))
        cost(ns)
    else:
        {"loss": lambda: loss(jobs), "lossstart": lambda: lossstart(jobs), "lossstart-report": lossstart_report, "report": report}[a[0]]()
