#!/usr/bin/env python3
"""Item 3 d / e (user order 2026-11-21). Read-only; farm outside quiclab (/home/ubuntu/a5-farm-tmp/item3de, deleted).

    item3de.py rows [--jobs N]   -> item3de/rows.jsonl
    item3de.py report            -> item3de.md

d. fq_codel in-scope runs: the frozen detector's false alarms (alarm start in GT-L CLEAR time, outside every GT-L
   episode) of each client, above all the client with no GT-L episode of its own: OWD rise at the alarm (F1 = RTT
   above its running minimum, ms, at the alarm tick and its maximum over the alarm), which signal drives it (R2
   contribution at the alarm: the largest positive tick sum), and whether another flow's queue is backlogged at the
   alarm start (a forward GT-Q episode of another client covering it; the egress' median sojourn in that 100 ms bin).
e. Join cells (sjoin, hjoin, in scope): alarms that start inside a stimulus window before the client's first GT-L
   onset of that window: seconds before that onset; inside a GT-Q episode of the client (collar); load relative to
   capacity at the alarm start (bytes dequeued at the client's leaf egress over the preceding 1 s / C_e); a keyframe of
   any video client sent in the 300 ms before the alarm start (proposed window), next to the same shares at uniformly
   drawn times in the same windows (seed 20261121, 20 draws per alarm).
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import campaign_dir, resolve, run_dir  # noqa: E402,F401  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402

FARM = Path("/home/ubuntu/a5-farm-tmp/item3de")
OUT = HERE / "item3de"
KEYWIN = 0.3


def runs():
    R = [json.loads(x) for x in (ROOT / "reports" / "scope-2026-11-20" / "a5" / "rows.jsonl").read_text().splitlines()
         if x.strip()]
    seen = {}
    for r in R:
        if "error" not in r and ("-fq_codel-" in r["run"] or "-sjoin-" in r["run"] or "-hjoin-" in r["run"]):
            seen[r["run"]] = run_dir(r["campaign"], r["run"])
    return sorted(seen.values())


def _worker(rd):
    import pandas as pd
    import det_eval as d
    import gt3
    import gt_bands
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import gtq
    from gt_score import GRID_S, RANK
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    plan = json.loads((fd / "v3-plan.json").read_text())
    fl = r2.flows(run)
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    if not (fd / "truth" / "gtq.csv").exists() and not (fd / "truth" / "gtq-status.csv").exists():
        gtq.score(fd)
    G = d.rows(fd / "truth" / "gtq.csv") if (fd / "truth" / "gtq.csv").exists() else []
    stim = [(float(x["start"]), float(x["end"])) for x in csv.DictReader(open(fd / "v3-stimuli.csv"))]
    leaf = {}
    for n, e in plan["egress"].items():
        for c in e["clients"]:
            if c not in leaf or len(e["clients"]) < len(plan["egress"][leaf[c]]["clients"]):
                leaf[c] = n
    iface = {x["hop"]: x["iface"] for x in csv.DictReader(open(fd / "router-trace" / "interfaces.csv"))} \
        if (fd / "router-trace" / "interfaces.csv").exists() else {}
    deq = {}

    def hop_series(n):
        if n in deq:
            return deq[n]
        e = plan["egress"][n]
        p = fd / "router-trace" / f"{iface.get(e['hop'], '')}-packets.csv"
        if not p.exists():
            deq[n] = None
            return None
        a = pd.read_csv(p, usecols=["kind", "t_enq_ns", "t_deq_ns", "len"])
        a = a[(a.kind == "dequeue") & (a.t_enq_ns > 0)]
        t = run.t_mono_us(a.t_deq_ns.values / 1e3)
        q = (a.t_deq_ns.values - a.t_enq_ns.values) / 1e6
        o = np.argsort(t)
        deq[n] = (t[o], q[o], a["len"].values[o].astype(float), float(e["C_e_mbps"]))
        return deq[n]
    keys = []
    for s in run.subs:
        pf = run.sender_file(s, "frames")
        if pf.exists():
            fr = pd.read_csv(pf, usecols=["keyframe", "send_us"])
            keys += [run.t_unix_us(float(x)) for x in fr.send_us[fr.keyframe == 1]]
    keys = np.sort(np.array(keys))
    rng = np.random.default_rng(20261121)
    out = {"run": rd.name, "campaign": rd.parent.name, "aqm": plan.get("aqm"), "type": plan.get("type"),
           "fa": [], "early": [], "early_rand": []}
    for s, df in fl.items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
        sp = [(a, b) for a, b, _ in s5.on_spans(r, s3.THETA_ON)]
        E, code = view.get(s, ([], None))
        t = r["t"]
        F1 = df["F1"].to_numpy() if "F1" in df else None
        contrib = r2.contribution(run, s, r, [a for a, _ in E if a >= d.WARMUP_S]) if s != "sub-ctrl" else {}
        al_c = {round(x["t"], 3): x for x in contrib.get("alarms", [])}
        other_gtq = [(float(e["t0"]), float(e["t1"])) for e in G if e["flow"] != s and e["direction"] == "forward"]
        own_col = [(float(e["t0"]) - float(e["W_ms"]) / 1e3, float(e["t1"]) + ((float(e["d_obs_ms"]) if e["d_obs_ms"]
                    else 0.0) + float(e["W_ms"])) / 1e3) for e in G if e["flow"] == s and e["direction"] == "forward"]
        for a, b in sp:
            if a < d.WARMUP_S:
                continue
            k = int(np.searchsorted(t, a))
            k2 = int(np.searchsorted(t, b))
            inep = any(x <= a <= y for x, y in E)
            c = code[min(len(code) - 1, int(a / GRID_S))] if code is not None else None
            if "-fq_codel-" in rd.name and not inep and c == RANK[gt_bands.CLEAR]:
                ca = al_c.get(round(a, 3))
                drv = max(("F1", "F2", "F3", "loss"), key=lambda f: ca.get(f, -9)) if ca else None
                n = leaf.get(s)
                hs = hop_series(n) if n else None
                soj = None
                if hs is not None:
                    m = (hs[0] >= a - 0.1) & (hs[0] < a)
                    soj = float(np.median(hs[1][m])) if m.any() else None
                out["fa"].append({"flow": s, "own_gtl_episodes": len(E), "t": a,
                                  "F1_at_ms": float(F1[k]) if F1 is not None and k < len(F1) else None,
                                  "F1_max_ms": float(np.nanmax(F1[k:max(k2, k + 1)])) if F1 is not None and k < len(F1)
                                  else None, "driver": drv,
                                  "other_gtq": any(x <= a <= y for x, y in other_gtq), "hop_sojourn_ms": soj})
            if out["type"] in ("sjoin", "hjoin") and s != "sub-ctrl":
                w = next(((lo, hi) for lo, hi in stim if lo <= a <= hi), None)
                if w is None:
                    continue
                first = min((x for x, y in E if w[0] <= x <= w[1] + 1.0), default=None)
                if first is None or a >= first:
                    continue
                n = leaf.get(s)
                hs = hop_series(n) if n else None

                def feats(x):
                    load = None
                    if hs is not None:
                        m = (hs[0] >= x - 1.0) & (hs[0] < x)
                        load = float(hs[2][m].sum() * 8 / 1e6 / hs[3]) if m.any() else 0.0
                    kk = int(np.searchsorted(keys, x)) if len(keys) else 0
                    key = bool(len(keys) and kk > 0 and x - keys[kk - 1] <= KEYWIN)
                    return {"gtq": any(lo <= x <= hi for lo, hi in own_col), "load": load, "key": key}
                out["early"].append({"flow": s, "before_s": first - a, **feats(a)})
                for _ in range(20):
                    x = rng.uniform(w[0], first)
                    out["early_rand"].append(feats(x))
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    shutil.rmtree(fd, ignore_errors=True)
    return out


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def cmd_rows(jobs):
    OUT.mkdir(exist_ok=True)
    f = OUT / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x} \
        if f.exists() else set()
    todo = [rd for rd in runs() if rd.name not in done]
    print(f"{len(todo)} runs ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=2) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"  {i} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)


def cmd_report():
    R = [json.loads(x) for x in (OUT / "rows.jsonl").read_text().splitlines() if x.strip()]
    err = [r for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    lost = {json.loads(x)["run"] for x in (ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl").read_text()
            .splitlines() if json.loads(x).get("early")}
    used = {r["run"] for r in R}
    pq = lambda v: "-" if not v else " / ".join(f"{np.percentile(v, q):.1f}" for q in (10, 50, 90))  # noqa: E731
    L = ["# Item 3 d / e: fq_codel false alarms and the join cells' early alarms (2026-11-21; frozen detector)\n",
         f"Client disconnects (standing rule): {len(used & lost)} of {len(used)} runs had a client whose connection "
         f"ended early. Errors: {len(err)}.\n", "Few-runs notice: fq_codel in-scope runs and the join cells only.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n", "## d. fq_codel false alarms\n",
         "| clients | false alarms | runs | F1 at alarm ms p10 / p50 / p90 | F1 max over alarm ms p10 / p50 / p90 | "
         "driving signal F1 / F2 / F3 / loss | another flow in a GT-Q episode | egress sojourn ms p10 / p50 / p90 |",
         "|---" * 8 + "|"]
    for lab, sel in (("with no GT-L episode of their own", lambda x: x["own_gtl_episodes"] == 0),
                     ("with GT-L episodes", lambda x: x["own_gtl_episodes"] > 0)):
        X = [(r["run"], x) for r in R for x in r["fa"] if sel(x)]
        if not X:
            L.append(f"| {lab} | 0 | | | | | | |")
            continue
        v = [x for _, x in X]
        drv = {k: sum(1 for x in v if x["driver"] == k) for k in ("F1", "F2", "F3", "loss")}
        L.append(f"| {lab} | {len(v)} | {len({a for a, _ in X})} | {pq([x['F1_at_ms'] for x in v if x['F1_at_ms'] is not None])} | "
                 f"{pq([x['F1_max_ms'] for x in v if x['F1_max_ms'] is not None])} | "
                 f"{drv['F1']} / {drv['F2']} / {drv['F3']} / {drv['loss']} | "
                 f"{sum(x['other_gtq'] for x in v) / len(v):.2f} | {pq([x['hop_sojourn_ms'] for x in v if x['hop_sojourn_ms'] is not None])} |")
    L.append("")
    L.append("## e. Join cells: alarms before the first GT-L onset of a stimulus window\n")
    L.append("| cells | early alarms | s before the first onset p10 / p50 / p90 | inside a GT-Q collar (random times) | load "
             "/ capacity over the previous 1 s p10 / p50 / p90 (random) | keyframe in the previous 300 ms (random) |")
    L.append("|---" * 6 + "|")
    for lab, sel in (("all join cells", lambda r: True), ("sjoin", lambda r: r["type"] == "sjoin"),
                     ("hjoin", lambda r: r["type"] == "hjoin")):
        E = [x for r in R if sel(r) for x in r["early"]]
        Z = [x for r in R if sel(r) for x in r["early_rand"]]
        if not E:
            L.append(f"| {lab} | 0 | | | | |")
            continue
        L.append(f"| {lab} | {len(E)} | {pq([x['before_s'] for x in E])} | {np.mean([x['gtq'] for x in E]):.2f} "
                 f"({np.mean([x['gtq'] for x in Z]):.2f}) | {pq([x['load'] for x in E if x['load'] is not None])} "
                 f"({pq([x['load'] for x in Z if x['load'] is not None])}) | {np.mean([x['key'] for x in E]):.2f} "
                 f"({np.mean([x['key'] for x in Z]):.2f}) |")
    L.append("")
    (HERE / "item3de.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        cmd_rows(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 4)
    elif a[:1] == ["report"]:
        cmd_report()
    else:
        print(__doc__)
