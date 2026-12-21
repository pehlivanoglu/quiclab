#!/usr/bin/env python3
"""Item 8 (user order 2026-11-21): general shared-bottleneck detection baselines DCW, rmcatSBD and dcSBD (vendored from
the FlowBot repository, baselines/sbd/, unchanged apart from its README's documented fixes; NOT FlowBot, which stays
parked) on the in-scope validation runs of the grouping tables, scored with the grouping tables' pair / leaf code.

    sbd8.py rows [--jobs N]   -> sbd8/rows.jsonl
    sbd8.py report            -> sbd8.md

Input as scripts/sbd_baselines.py (its flow_table, unchanged): per-client receiver OWD (oracle owd.csv, 5 ms bins,
sample-and-hold), drop = sender-declared loss in the step; t_unit 5 ms; DCW window 1.5 s, threshold 0.8 (FlowBot paper);
SBD windows 0.35 s (RFC 8382). The methods' calls are scripts/sbd_baselines.run_methods' (copied call sequence), but the
output is kept in memory and written here, never into the run folder.
Scoring (P, stated): every method window that overlaps a planned stimulus window [start, end + 2 s] is one read; groups =
the clients sharing a label in that window (a client alone in its label is "not grouped with anyone"); per read the pair
vector of a4-diag pair_loop (same leaf = truth leaf of the factor rows) and leaf F1 of factor_report.leaf_f1_groups;
pooled like the candidates (single_leaf.agg). The frozen candidates' reads are their events, so the two read sets differ
(labelled in the tables).
"""
from __future__ import annotations

import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT), str(ROOT / "scripts"), str(ROOT / "reports"),
                str(ROOT / "reports" / "npr-2026-11-17" / "a4-diag")]
OUT = HERE / "sbd8"
DCW_TH, T_UNIT, TAIL = 0.8, 0.005, 2.0
METHODS = ("dcw", "rmcat_sbd", "dc_sbd")


def run_one(rd):
    import sbd_baselines as B
    from baselines.sbd.detector import CobottleneckDetector
    df, clients = B.flow_table(rd, "oracle", T_UNIT)
    t_max = df.time.max()
    out = {}
    for method in METHODS:
        if method == "dcw":
            det = CobottleneckDetector(df, B.DCW_INTERVAL_S, t_unit=T_UNIT, model_th=DCW_TH)
            seq_len = int(B.DCW_INTERVAL_S / T_UNIT)
            selected = det._get_selected_dfs(0, t_max, seq_len)
            y = det.classify(0, t_max, selected, method="dcw", seq_len=seq_len)
            wins = [(round(t, 3), sorted(s.flow.unique()), B.DCW_INTERVAL_S) for t, s in zip(det.ticks, selected)]
        else:
            det = CobottleneckDetector(df, None, t_unit=T_UNIT)
            y = det.classify(0, t_max, None, method=method)
            sd = det.get_sbd_df()
            wins = [(round(t, 3), sorted(sd[sd.time == t].flow.unique()), 0.35) for t in sorted(sd.time.unique())]
        assert len(wins) == len(y)
        out[method] = [(t, w, [[clients[f], int(lab)] for f, lab in zip(fl, yy)]) for (t, fl, w), yy in zip(wins, y)]
    return out


def worker(item):
    try:
        import k5_contrib as K
        from runpath import resolve
        rd = resolve(item["path"])
        before = K.folder_state(rd)
        res = run_one(rd)
        if K.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        return {"run": item["run"], "windows": res, "run_folder_unchanged": True}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item["run"], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def rows(jobs):
    sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
    import gvar
    items = gvar.symcap_items()
    OUT.mkdir(exist_ok=True)
    f = OUT / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} \
        if f.exists() else set()
    todo = [it for it in items if it["run"] not in done]
    print(f"{len(todo)} runs ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


def report():
    import diag
    import factor_report as F
    from single_leaf import agg
    ref = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines()
           if x.strip() and '"error"' not in x[:300]}
    R = [json.loads(x) for x in (OUT / "rows.jsonl").read_text().splitlines() if x.strip()]
    err = [r["run"] for r in R if "error" in r]
    acc = {m: {"multi-leaf": [], "single leaf": []} for m in METHODS}
    for r in R:
        if "error" in r or r["run"] not in ref:
            continue
        fr = ref[r["run"]]
        leaves = {n: set(v["members"]) for n, v in fr["truth"].items() if v["level"] == "leaf"}
        if not leaves:
            continue
        kind = "single leaf" if len(leaves) == 1 else "multi-leaf"
        clients = list(fr["clients"])
        stim = [(float(s["start"]), float(s["end"])) for s in (fr.get("stim") or [])]
        leaf_of = {c: n for n, s in leaves.items() for c in s}
        same = sum(1 for i, a in enumerate(clients) for b in clients[i + 1:] if leaf_of.get(a) and leaf_of.get(a) == leaf_of.get(b))
        for m in METHODS:
            P, Fs, nr = np.zeros(5), [], 0
            for t, w, lab in r["windows"][m]:
                if not any(t < hi + TAIL and t + w > lo for lo, hi in stim):
                    continue
                groups = {}
                for c, lb in lab:
                    groups.setdefault(lb, set()).add(c)
                G = [frozenset(g) for g in groups.values()]
                P += diag.pair_loop(clients, leaves, G, set())[0]
                Fs.append(F.leaf_f1_groups([g for g in G if len(g) > 1], leaves))
                nr += 1
            acc[m][kind].append({"P": P, "same": same * nr, "Fsum": float(sum(x for x in Fs if x is not None)),
                                 "nF": sum(1 for x in Fs if x is not None), "reads": nr})
    L = ["# Item 8: shared-bottleneck detection baselines DCW, rmcatSBD, dcSBD (2026-11-21; not FlowBot)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Runs: {len(R)} (errors {len(err)}{': ' + ', '.join(err) if err else ''}). Client disconnects: see the factor "
         "rows (validation runs: 0 early ends in-scope).\n"]
    f_ = lambda mm, k: "-" if not np.isfinite(mm[k]) else f"{mm[k]:.3f}"  # noqa: E731
    for kind in ("multi-leaf", "single leaf"):
        L.append(f"## {kind} runs\n")
        L.append("| method | runs | reads (method windows in stimulus windows) | pair P | recall | leaf F1 | false-split rate |")
        L.append("|---" * 7 + "|")
        for m in METHODS:
            X = acc[m][kind]
            mm = agg(X)
            L.append(f"| {m} | {len(X)} | {sum(x['reads'] for x in X)} | {f_(mm, 'P')} | {f_(mm, 'R')} | {f_(mm, 'F')} | "
                     f"{f_(mm, 'FS')} |")
        L.append("")
    L.append("Frozen candidates on the same runs (their own reads = events): symcap-grouping.md 'frozen' rows.\n")
    (HERE / "sbd8.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        rows(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
    elif a[:1] == ["report"]:
        report()
    else:
        print(__doc__)
