#!/usr/bin/env python3
"""T1c: GT-L chains. Read only. For every pair of consecutive stored GT-L episodes (step-B rows, gtl, CAKE runs out)
of one client that share an onset, find the frame-log gap that ended the first one (gt3.py:195: the next frame of the
client frame log comes >= p_off = 0.5 s after the last active frame + dt) and classify the frame indices missing in it
from the publisher logs:
  dropped at sender   index in publishers/<pub>/<sid>-drops.csv (sender drop by age)
  sent, not received  index in publishers/<pub>/<sid>-frames.csv but not in clients/<sid>-frames.csv
  never logged        index in neither
  none missing        consecutive indices, send times >= 0.5 s apart (sender did not send for 0.5 s)
Also: keyframe among the missing frames, client stall counter increasing in the gap (clients/<sid>-playback.csv).

    t1c.py rows [--jobs N]  -> scratchpad/t1c/rows.jsonl ;  t1c.py report -> T1c/t1c-*.csv + stdout
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

Q = Path("/home/ubuntu/Research/Repos/multirelay/quiclab")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(Q / "scripts"), str(Q / "reports"), str(Q / "reports" / "scoring-audit-2026-11-19"), str(Q / "reports" / "k5-contrib-2026-11-19")]
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/t1c")
STEPB = Q / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
WARM = 3.0  # not used for selection; stored onset kept as is


def pairs_of(r):
    out = {}
    for s, f in r["flows"].items():
        E = f["gtl"]
        p = [(i, a0, b0, a1, b1) for i, ((a0, b0), (a1, b1)) in enumerate(zip(E, E[1:])) if a1 == a0]
        if p:
            out[s] = p
    return out


def one(item):
    import det_eval as d
    import gt3
    import k5_contrib as K
    from runpath import run_dir
    camp, name, pairs = item
    rd = run_dir(camp, name)
    before = K.folder_state(rd)
    run = d.Run(rd)
    ep = run.epoch_unix_ns
    pub = rd / "publishers" / run.pub
    rows = []
    for s, ps in pairs.items():
        t, _ = gt3.source_b(rd, s)
        cf = pd.read_csv(rd / "clients" / f"{s}-frames.csv", usecols=["index", "send_us"])
        cf["t"] = (cf.send_us.to_numpy() * 1000 - ep) / 1e9
        cf = cf.sort_values("t")
        ct, ci = cf.t.to_numpy(), cf["index"].to_numpy()
        sent = set(pd.read_csv(pub / f"{s}-frames.csv", usecols=["index"])["index"])
        dp = pub / f"{s}-drops.csv"
        dr = pd.read_csv(dp, usecols=["index", "keyframe", "age_us"]) if dp.exists() else pd.DataFrame(columns=["index", "keyframe", "age_us"])
        drop = dict(zip(dr["index"], dr["keyframe"]))
        pf = pd.read_csv(pub / f"{s}-frames.csv", usecols=["index", "keyframe"])
        kf = dict(zip(pf["index"], pf["keyframe"]))
        pb = pd.read_csv(rd / "clients" / f"{s}-playback.csv", usecols=["t_us", "stalls"])
        pt = (pb.t_us.to_numpy() * 1000 - ep) / 1e9
        st = pb.stalls.to_numpy()
        dtf = float(np.median(np.diff(t))) if len(t) > 1 else 1 / 30
        for i, a0, b0, a1, b1 in ps:
            k = int(np.searchsorted(ct, b0 - 1e-4, side="right")) - 1   # last frame <= b0 (b0 = t_last + dt)
            if k < 0 or k + 1 >= len(ct):
                rows.append({"run": name, "client": s, "kind": "no next frame"}); continue
            tl, tn, il, inx = ct[k], ct[k + 1], int(ci[k]), int(ci[k + 1])
            miss = list(range(il + 1, inx))
            nd = sum(1 for x in miss if x in drop)
            nsn = sum(1 for x in miss if x not in drop and x in sent)
            nnl = len(miss) - nd - nsn
            key = any((drop.get(x, 0) == 1) or (kf.get(x, 0) == 1) for x in miss)
            a, b = np.searchsorted(pt, tl), np.searchsorted(pt, tn)
            stall = bool(b < len(st) and a > 0 and st[min(b, len(st) - 1)] > st[a - 1])
            kind = ("none missing" if not miss else "dropped at sender" if nd == len(miss) else
                    "sent, not received" if nsn == len(miss) else "never logged" if nnl == len(miss) else "mixed")
            rows.append({"run": name, "client": s, "gap_s": round(tn - tl, 4), "dt": round(dtf, 4), "missing": len(miss),
                         "dropped": nd, "sent_not_recv": nsn, "never": nnl, "keyframe": key, "stall": stall, "kind": kind,
                         "ep_s": round(b0 - a0, 3)})
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return rows


def one_w(item):
    try:
        return one(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return [{"run": item[1], "error": repr(ex), "tb": traceback.format_exc()[-1200:]}]


def items():
    out = []
    for line in open(STEPB):
        r = json.loads(line)
        if "error" in r or r.get("aqm") == "cake":
            continue
        p = pairs_of(r)
        if p:
            out.append((r["campaign"], r["run"], p))
    return out


def report():
    rows = [json.loads(x) for x in (SCR / "rows.jsonl").read_text().splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    ok = [r for r in rows if "error" not in r and "kind" in r and "gap_s" in r]
    print("pairs", len(rows), "errors", len(bad), "classified", len(ok))
    for b in bad[:3]:
        print(b)
    C = Counter(r["kind"] for r in rows if "kind" in r)
    print("kind", dict(C))
    print("gap >= 0.5 + dt:", sum(r["gap_s"] >= 0.5 for r in ok), "/", len(ok))
    print("keyframe among missing", sum(r["keyframe"] for r in ok), "stall in gap", sum(r["stall"] for r in ok))
    g = np.array([r["gap_s"] for r in ok])
    print("gap p10/p50/p90 s", np.percentile(g, [10, 50, 90]).round(3).tolist())
    fam = Counter()
    for r in ok:
        fam[r["run"].split("-")[1]] += 1
    print("by block (top 15)", fam.most_common(15))
    runs = Counter(r["run"] for r in ok)
    print("runs with chains", len(runs), "top", runs.most_common(5))
    with open(HERE / "t1c-kinds.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "pairs", "share", "with keyframe missing", "with client stall"])
        for k, n in C.most_common():
            sub = [r for r in ok if r["kind"] == k]
            w.writerow([k, n, round(n / max(1, sum(C.values())), 4), sum(r["keyframe"] for r in sub), sum(r["stall"] for r in sub)])
    with open(HERE / "t1c-blocks.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["block", "pairs"] + sorted(C))
        bk = {}
        for r in ok:
            bk.setdefault(r["run"].split("-")[1], Counter())[r["kind"]] += 1
        for b, c in sorted(bk.items(), key=lambda x: -sum(x[1].values())):
            w.writerow([b, sum(c.values())] + [c.get(k, 0) for k in sorted(C)])


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "report":
        report(); sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    print(len(its), "runs with same-onset pairs", sum(len(p) for _, _, x in its for p in x.values()), "pairs", flush=True)
    if "--test" in a:
        its = its[:2]
    SCR.mkdir(parents=True, exist_ok=True)
    with Pool(jobs, maxtasksperchild=20) as p, (SCR / "rows.jsonl").open("w") as fh:
        for k, rs in enumerate(p.imap_unordered(one_w, its), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            if k % 50 == 0 or any("error" in r for r in rs):
                print(k, rs[0]["run"] if rs else "", rs[0].get("error", "") if rs else "", flush=True)
