#!/usr/bin/env python3
"""Scoring audit step B + item 3 inputs (user 2026-11-21): per in-scope run of 5a (scope v3 "in", v3 / K1 / K2 / K3),
the raw ingredients every strict variant needs, so the variants, the 100 shifted-alarm baselines and the miss splits
are computed by the report without another pass. Frozen detector spans are taken from the 5a rows (same code).

    stepb_rows.py rows [--jobs N]   -> stepb/rows.jsonl

Per flow (sub-ctrl included, as the frozen GT-L scorer): GT-L (GT3 source B, need_path) episodes at the frozen
Params (d_enter 10 / d_stay 5 ms) and, for the sensitivity rows only, at d_enter 5 and 20 ms with d_stay = d_enter / 2
(the frozen 10 / 5 ratio; proposed); the GT-L label code of the frozen view as run-length intervals (5 ms grid);
the frozen v2-owd alarm spans; GT-Q forward episodes (t0, t1, t_obs, W, d_obs, harmful_600, t_harm_600) and gray
intervals. Per shaped egress hop: median sojourn of dequeued packets in 100 ms bins (router trace; item 2a).
Farm outside quiclab (/home/ubuntu/a5-farm-tmp/stepb), deleted per run after its row is written.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import campaign_dir, resolve, run_dir  # noqa: E402,F401  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402

FARM = Path("/home/ubuntu/a5-farm-tmp/stepb")
OUT = HERE / "stepb"
A5 = ROOT / "reports" / "scope-2026-11-20" / "a5" / "rows.jsonl"
CAMPS = {"2026-11-14_1818_v3", "2026-11-16_0105_v4-K1", "2026-11-16_0105_v4-K2", "2026-11-16_0105_v4-K3",
         "2026-11-19_2030_v4-rerun"}
BIN_S = 0.1


def rle(code):
    out, start = [], 0
    for i in range(1, len(code) + 1):
        if i == len(code) or code[i] != code[start]:
            out.append((int(code[start]), start, i - start))
            start = i
    return out


def sojourn(fd, run, plan):
    import numpy as np
    import pandas as pd
    iface = {}
    f = fd / "router-trace" / "interfaces.csv"
    if not f.exists():
        return {}
    for x in csv.DictReader(open(f)):
        iface[x["hop"]] = x["iface"]
    out = {}
    for n, e in plan["egress"].items():
        if not e.get("shaped", True) or e["hop"] not in iface:
            continue
        p = fd / "router-trace" / f"{iface[e['hop']]}-packets.csv"
        if not p.exists():
            continue
        a = pd.read_csv(p, usecols=["kind", "t_enq_ns", "t_deq_ns"])
        a = a[(a.kind == "dequeue") & (a.t_enq_ns > 0)]
        t = run.t_mono_us(a.t_enq_ns.values / 1e3)
        q = (a.t_deq_ns.values - a.t_enq_ns.values) / 1e6
        b = (t / BIN_S).astype(int)
        ok = b >= 0
        s = pd.Series(q[ok]).groupby(b[ok]).median()
        nb = int(run.duration / BIN_S) + 1
        arr = np.full(nb, np.nan)
        idx = s.index.values
        keep = idx < nb
        arr[idx[keep]] = s.values[keep]
        out[e["hop"]] = {"egress": n, "clients": sorted(e["clients"]), "median_ms": [None if not np.isfinite(v) else
                                                                                   round(float(v), 3) for v in arr]}
    return out


def _worker(item):
    import det_eval as d
    import gt3
    import gtq
    rd = Path(item["path"])
    before = K.folder_state(rd)
    fd = K.farm(rd, FARM)
    run = d.Run(fd)
    plan = json.loads((fd / "v3-plan.json").read_text())
    out = {"run": rd.name, "campaign": rd.parent.name, "duration": run.duration, "aqm": plan.get("aqm"),
           "block": plan.get("block"), "type": plan.get("type"), "topology": plan.get("topology"), "flows": {}}
    gtl = {}
    for th in (10.0, 5.0, 20.0):
        P = gt3.Params() if th == 10.0 else gt3.Params(d_enter_ms=th, d_stay_ms=th / 2)
        eb, lb = gt3.run_truth(run, P, source="B")
        v = gt3.view_of(run, eb, lb, need_path=True)
        gtl[th] = v
    if not (fd / "truth" / "gtq.csv").exists() and not (fd / "truth" / "gtq-status.csv").exists():
        gtq.score(fd)
    eps = d.rows(fd / "truth" / "gtq.csv") if (fd / "truth" / "gtq.csv").exists() else []
    gray = d.rows(fd / "truth" / "gtq-gray.csv") if (fd / "truth" / "gtq-gray.csv").exists() else []
    st = d.rows(fd / "truth" / "gtq-status.csv")[0] if (fd / "truth" / "gtq-status.csv").exists() else None
    out["gtq_status"] = st
    fl = lambda x: None if x in (None, "") else float(x)  # noqa: E731
    for s in run.subs:
        E, code = gtl[10.0][s]
        out["flows"][s] = {
            "gtl": [(round(a, 4), round(b, 4)) for a, b in E],
            "gtl5": [(round(a, 4), round(b, 4)) for a, b in gtl[5.0][s][0]],
            "gtl20": [(round(a, 4), round(b, 4)) for a, b in gtl[20.0][s][0]],
            "code": rle(code), "spans": item["spans"].get(s, []),
            "gtq": [{"t0": float(e["t0"]), "t1": float(e["t1"]), "t_obs": fl(e["t_obs"]), "W": float(e["W_ms"]) / 1e3,
                     "d_obs": fl(e["d_obs_ms"]) and fl(e["d_obs_ms"]) / 1e3, "harm": e["harmful_600"] == "1",
                     "t_harm": fl(e["t_harm_600"]), "dir": e["direction"]} for e in eps if e["flow"] == s],
            "gray": [(float(g["t_start"]), float(g["t_end"])) for g in gray if g["flow"] == s
                     and g["direction"] == "forward"]}
    out["sojourn"] = sojourn(fd, run, plan)
    out["stimuli"] = [(float(x["start"]), float(x["end"]), x["target"], x.get("u_nominal"), x.get("d"), x["kind"])
                      for x in csv.DictReader(open(fd / "v3-stimuli.csv"))] if (fd / "v3-stimuli.csv").exists() else []
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    shutil.rmtree(fd, ignore_errors=True)
    out["run_folder_unchanged"] = True
    return out


def worker(item):
    try:
        return _worker(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": Path(item["path"]).name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def items():
    seen = {}
    for x in A5.read_text().splitlines():
        if x.strip():
            r = json.loads(x)
            if "error" not in r:
                seen[r["run"]] = r
    out = []
    for r in seen.values():
        p = run_dir(r["campaign"], r["run"])      # the campaign folder 5a scored (re-runs keep theirs)
        if p.is_dir():
            out.append({"path": str(p), "spans": r["spans"]})
    return sorted(out, key=lambda x: x["path"])


def main(argv):
    if argv[:1] != ["rows"]:
        print(__doc__)
        return 2
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    OUT.mkdir(exist_ok=True)
    f = OUT / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x} \
        if f.exists() else set()
    todo = [x for x in items() if Path(x["path"]).name not in done]
    print(f"{len(todo)} runs ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
