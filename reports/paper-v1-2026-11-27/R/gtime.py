#!/usr/bin/env python3
"""Time of one grouping decision per method, on the reachable list-G emulation runs (user 2026-12-15). Single thread
per process (OMP / OpenBLAS / MKL 1), perf_counter around each decision; run folders read only.

One decision:
  ours       one event: GroupingV2S.add (refinement + merge; variant S, the adopted implementation), rescore event list
  FlowMate   one 6 s tick: FlowMate.tick (pair samples + correlation update + partitioning), R/flowmate.py
  RFC 8382 / Hayes (corrected, S2B/sbdfix.py)   one 350 ms interval: per-flow statistics + grouping (R/cost.py loop)
  DCW        one 1.5 s window: FlowBot code CobottleneckDetector, select + classify over the run / windows (mean only)
  FlowBot    one 1.5 s window: recorded driver CPU time (incl. model load) / windows, from the existing outputs (mean only)
Input loading (file reads) is timed separately and not counted in a decision.

    gtime.py run [--jobs 4]   -> analysis-cache/.../gtime/runs.jsonl
    gtime.py report           -> R/gtime.md, R/gtime/summary.csv
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import pickle  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
Q = P1.parents[1]
REP = Q / "reports"
sys.path[:0] = [str(HERE), str(P1), str(P1 / "S2B"), str(Q / "scripts"), str(REP), str(REP / "k5-contrib-2026-11-19"),
                str(REP / "scope-2026-11-20"), str(REP / "npr-2026-11-17" / "a4-diag")]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = CR / "gtime"


def items():
    import flowmate as F
    bld = {json.loads(x)["run"]: json.loads(x) for x in (CR / "rescore" / "build-emu.jsonl").read_text().splitlines()}
    return [{"run": r["run"], "campaign": r["campaign"], "cache": bld[r["run"]]["cache"]}
            for r in F.lists_g() if r["run"] in bld]


def one(it):
    import flowmate as F
    import k5_contrib as KC
    from runpath import run_dir
    rd = run_dir(it["campaign"], it["run"])
    if not rd.is_dir():
        return {"run": it["run"], "error": "unreachable (external disk not mounted?)"}
    before = KC.folder_state(rd)
    out = {"run": it["run"]}
    pc = time.perf_counter
    # ours
    import grouping_v2s as V2S
    d = pickle.loads(Path(it["cache"]).read_bytes())
    G = V2S.GroupingV2S(d["clients"])
    ms = []
    for ins, outs, na in d["marks"]:
        a = pc()
        G.add(ins, outs, na)
        ms.append(1000 * (pc() - a))
    out["clients"] = len(d["clients"])
    out["ours"] = ms
    # FlowMate
    a = pc()
    data, dur = F.load(rd)
    out["flowmate_load_s"] = pc() - a
    fm = F.FlowMate(sorted(data))
    tend = max(dur, max(v[2].max() for v in data.values() if len(v[2])))
    ms, m = [], 1
    while m * F.DMAX <= tend + 1e-9:
        lo, hi = (m - 1) * F.DMAX, m * F.DMAX
        cur = {}
        for f, (s, dl, r) in data.items():
            k = (r > lo) & (r <= hi)
            o = np.argsort(s[k], kind="stable")
            cur[f] = (s[k][o], dl[k][o])
        a = pc()
        fm.tick(cur)
        ms.append(1000 * (pc() - a))
        m += 1
    out["flowmate"] = ms
    out["flowmate_flows"] = len(data)
    out["duration"] = float(dur)
    # RFC 8382 / Hayes (corrected): the R/cost.py loop over the whole run
    import sbdfix as SF
    a = pc()
    flows, t0, K = SF.load(rd)
    clients = sorted(flows)
    dat = {c: SF.per_interval(flows[c], t0, K) for c in clients}
    out["sbd_load_s"] = pc() - a
    for meth in ("rfc8382", "hayes"):
        hay = meth == "hayes"
        fl = {c: SF.Flow(hay) for c in clients}
        H = SF.Hayes(clients)
        ms = []
        for k in range(K):
            a = pc()
            st = {c: fl[c].step(dat[c][0][k], dat[c][1][k], dat[c][2][k]) for c in clients}
            Bn = [c for c in clients if st[c]["btnk"] and st[c]["skew"] is not None]
            if hay:
                for c in clients:
                    if c not in Bn:
                        H.cls.pop(c, None)
                if Bn:
                    H.step(st, Bn)
            elif Bn:
                SF.rfc_groups(st, Bn)
            ms.append(1000 * (pc() - a))
        out[meth] = ms
    # DCW (FlowBot code), whole run: mean per window only
    import sbd_baselines as B
    from baselines.sbd.detector import CobottleneckDetector
    df, _cl = B.flow_table(rd, "oracle", 0.005)
    det = CobottleneckDetector(df, 1.5, t_unit=0.005, model_th=0.8)
    seq = int(1.5 / 0.005)
    a = pc()
    sel = det._get_selected_dfs(0, df.time.max(), seq)
    det.classify(0, df.time.max(), sel, method="dcw", seq_len=seq)
    out["dcw_mean_ms"] = 1000 * (pc() - a) / max(1, len(sel))
    out["dcw_windows"] = len(sel)
    # FlowBot: recorded CPU / windows
    for name, fo in ((it["run"], P1 / "FB" / "out"), (it["run"], CR / "cfgtab" / "fb-out")):
        f = fo / f"{name}.v9.json"
        if f.exists():
            j = json.loads(f.read_text())
            out["flowbot_mean_ms"] = 1000 * j["cpu_s"] / max(1, len(j["windows"]))
            out["flowbot_windows"] = len(j["windows"])
            break
    if KC.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return out


def one_w(it):
    try:
        return one(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def run(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "runs.jsonl"
    have = {json.loads(x)["run"] for x in f.read_text().splitlines() if '"error"' not in x} if f.exists() else set()
    its = [i for i in items() if i["run"] not in have]
    print(f"{len(its)} runs to do", flush=True)
    with Pool(jobs, maxtasksperchild=1) as p, f.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(one_w, its), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(k, r["run"], r.get("error", ""), flush=True)


def report():
    import csv
    R = [json.loads(x) for x in (OUT / "runs.jsonl").read_text().splitlines()]
    R = [r for r in R if "error" not in r]
    meths = [("ours", "ours (grouping v2, S)", "event"), ("flowmate", "FlowMate", "6 s tick"),
             ("rfc8382", "RFC 8382 (corrected)", "350 ms interval"), ("hayes", "Hayes et al. (corrected)", "350 ms interval")]
    T = ["# Time of one grouping decision", "",
         f"Generated by R/gtime.py. {len(R)} / 276 list-G emulation runs (the other 30 are on the external disk, not mounted). "
         "One process per run, one thread, 4 runs in parallel on this machine; perf_counter around each decision; "
         "input file reading excluded. Pooled over all decisions of all runs.", "",
         "| method | one decision = | decisions | decisions / s of run | mean ms | p50 ms | p90 ms | p99 ms | max ms |",
         "|---|---|---|---|---|---|---|---|---|"]
    rows = []
    for k, name, unit in meths:
        v = np.concatenate([np.asarray(r[k], float) for r in R if r.get(k)])
        per_s = {"event": None, "6 s tick": 1 / 6, "350 ms interval": 1 / 0.35}[unit]
        if per_s is None:
            ev = sum(len(r["ours"]) for r in R)
            per_s = ev / sum(r["duration"] for r in R)
            rate = f"{per_s:.3f} (events)"
        else:
            rate = f"{per_s:.2f}"
        q = np.percentile(v, [50, 90, 99])
        T.append(f"| {name} | {unit} | {len(v)} | {rate} | {v.mean():.3f} | {q[0]:.3f} | {q[1]:.3f} | {q[2]:.3f} | {v.max():.3f} |")
        rows.append({"method": k, "unit": unit, "decisions": len(v), "mean_ms": v.mean(), "p50_ms": q[0], "p90_ms": q[1],
                     "p99_ms": q[2], "max_ms": v.max()})
    for k, name, w in (("dcw_mean_ms", "DCW (FlowBot code)", "dcw_windows"), ("flowbot_mean_ms", "FlowBot r 0.2 (recorded CPU)", "flowbot_windows")):
        v = np.array([r[k] for r in R if k in r])
        if not len(v):
            continue
        q = np.percentile(v, [50, 90, 99])
        T.append(f"| {name} | 1.5 s window | {sum(r.get(w, 0) for r in R if k in r)} | 0.67 | {v.mean():.3f} | {q[0]:.3f}* | "
                 f"{q[1]:.3f}* | {q[2]:.3f}* | {v.max():.3f}* |")
        rows.append({"method": k, "unit": "1.5 s window", "decisions": int(sum(r.get(w, 0) for r in R if k in r)),
                     "mean_ms": v.mean(), "p50_ms": q[0], "p90_ms": q[1], "p99_ms": q[2], "max_ms": v.max()})
    cl = np.array([r["clients"] for r in R])
    T += ["", "\\* DCW and FlowBot: only the run total is available (their code classifies all windows in one call), so the "
          "percentiles are over the per-run means, not over single windows. FlowBot: driver CPU time including model "
          "loading, recorded when its outputs were made (other machine load at that time unknown).", "",
          f"Clients per run: p50 {np.median(cl):.0f}, max {cl.max()}. Ours runs only at events; the others decide on a fixed "
          "cadence whether or not anything happens.", ""]
    (HERE / "gtime").mkdir(exist_ok=True)
    with open(HERE / "gtime" / "summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (HERE / "gtime.md").write_text("\n".join(T) + "\n")
    print("\n".join(T))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "run":
        run(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 4)
    else:
        report()
