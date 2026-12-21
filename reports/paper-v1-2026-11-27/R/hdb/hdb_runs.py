#!/usr/bin/env python3
"""Run-by-run review of ours against HDBSCAN (user 2026-12-15): every emulation and simulation run of the trial.
Per run: exact (share of true groups exactly right at their last own event, the rows' reading rule) and ARI, for ours
(grouping v2 S), HDBSCAN main and HDBSCAN allow_single_cluster=True. For every true group that a method gets wrong:
what the method returned at that event (split / mixed with other clients / members not placed) and measured features
of the mark table up to that event (within-group Jaccard distance, distance to the nearest other group, unknown share,
members never marked). Reading only; quiclab/.venv.

    hdb_runs.py      -> analysis-cache/.../hdb/runs-review.jsonl, R/hdb/runs.csv, R/hdb/leaves.csv
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent), str(P1)]
OUT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/hdb")
METH = ("v2", "hdb_main", "hdb_single")


def tables(clients, marks, upto):
    idx = {c: i for i, c in enumerate(clients)}
    I = np.zeros((len(clients), upto), bool)
    K = np.zeros((len(clients), upto), bool)
    for j, (ins, outs, _na) in enumerate(marks[:upto]):
        for c in ins:
            I[idx[c], j] = K[idx[c], j] = True
        for c in outs:
            K[idx[c], j] = True
    return I, K, idx


def dist(I, K, a, b):
    """mean Jaccard distance (task formula) between client index lists a and b (a == b: pairs within)."""
    Ia, Ka, Ib, Kb = I[a].astype(float), K[a].astype(float), I[b].astype(float), K[b].astype(float)
    both = Ia @ Ib.T
    den = Ia @ Kb.T + Ka @ Ib.T - both
    d = np.where(den > 0, 1 - both / np.where(den > 0, den, 1), 1.0)
    if a is b:
        iu = np.triu_indices(len(a), 1)
        return float(d[iu].mean()) if len(iu[0]) else np.nan
    return float(d.mean())


def classify(groups, placed, members):
    gs = [g for g in groups if g & members]
    kinds = []
    if any(c not in placed for c in members):
        kinds.append("members not placed")
    if len(gs) > 1:
        kinds.append("split")
    if any(g - members for g in gs):
        kinds.append("mixed with others")
    return " + ".join(kinds) or "?"


def one(arg):
    kind, row = arg
    try:
        import grouping_v2s as V2S
        it = row["item"]
        d = pickle.loads(Path(it["cache"]).read_bytes())
        clients, marks, leaves = d["clients"], d["marks"], {n: set(m) for n, m in d["leaves"].items()}
        res, _G = V2S.read_marks(clients, marks)
        ours = [(list(map(set, g)), set(p)) for g, p in res]
        part = json.loads((OUT / "parts" / kind / f"{it['run']}.json").read_text())

        def hdb(v, e):
            by = {}
            for c, l in part["parts"][v][e].items():
                if l >= 0:
                    by.setdefault(l, set()).add(c)
            gs = [g for g in by.values() if len(g) >= 2]
            return gs, set().union(*gs) if gs else set()
        out = {"run": it["run"], "kind": kind, "set": it["set"], "clients": len(clients), "events": len(marks),
               "leaves_true": sum(1 for m in leaves.values() if len(m) >= 2), "leaf": []}
        per = {m: [] for m in METH}
        aris = {m: [] for m in METH}
        for n, m in leaves.items():
            snap = row["methods"]["v2"]["ownsnap"].get(n)
            if len(m) < 2 or not snap:
                continue
            own = [int(k) for k in snap if k != "0"]
            if not own:
                continue
            k = str(max(own))
            rec = {"leaf": n, "size": len(m), "own_events": int(k)}
            e = None
            for meth in METH:
                ent = row["methods"][meth]["ownsnap"][n][k]
                e = ent[3] - 1                                   # gscore stores i + 1
                per[meth].append(bool(ent[0]))
                aris[meth].append(ent[6])
                rec[f"{meth}_exact"] = bool(ent[0])
                if not ent[0]:
                    g, p = ours[e] if meth == "v2" else hdb(meth[4:], e)
                    rec[f"{meth}_what"] = classify(g, p, m)
            rec["event"] = e + 1
            I, K, idx = tables(clients, marks, e + 1)
            mi = [idx[c] for c in m]
            rec["within_d"] = round(dist(I, K, mi, mi), 3)
            others = [[idx[c] for c in mm] for nn, mm in leaves.items() if nn != n and len(mm) >= 1]
            rec["nearest_other_d"] = round(min((dist(I, K, mi, o) for o in others), default=np.nan), 3)
            rec["unknown_share"] = round(float(1 - K[mi].mean()), 3)
            rec["never_marked"] = int((~I[mi].any(axis=1)).sum())
            rec["ones_per_member"] = round(float(I[mi].sum(axis=1).mean()), 1)
            out["leaf"].append(rec)
        for meth in METH:
            out[f"{meth}_exact"] = float(np.mean(per[meth])) if per[meth] else None
            out[f"{meth}_ari"] = float(np.average(aris[meth], weights=[r["size"] for r in out["leaf"]])) if aris[meth] else None
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[1]["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def main():
    import hdb as H
    items = {k: {i["run"]: i for i in H.jl(OUT / f"items-{k}.jsonl")} for k in ("emu", "sim")}
    args = []
    for k in ("emu", "sim"):
        for r in H.merged(k):
            r["item"] = items[k][r["run"]]
            args.append((k, r))
    with Pool(4) as p:
        res = p.map(one, args)
    (OUT / "runs-review.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))
    err = [r for r in res if "error" in r]
    print(len(res), "runs,", len(err), "errors", err[:1])
    meta = {r["run"]: r for r in H.lists_g()}
    with open(HERE / "runs.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run", "kind", "set_or_family", "queue", "clients", "events", "true_groups",
                    "ours_exact", "hdb_main_exact", "hdb_single_exact", "ours_ari", "hdb_main_ari", "hdb_single_ari"])
        for r in res:
            if "error" in r:
                continue
            mm = meta.get(r["run"], {})
            w.writerow([r["run"], r["kind"], mm.get("family", r["set"]), mm.get("queue", ""), r["clients"], r["events"],
                        r["leaves_true"]] + [None if r[f"{m}_exact"] is None else round(r[f"{m}_exact"], 3) for m in METH] +
                       [None if r[f"{m}_ari"] is None else round(r[f"{m}_ari"], 3) for m in METH])
    with open(HERE / "leaves.csv", "w", newline="") as fh:
        keys = ["run", "leaf", "size", "own_events", "event", "v2_exact", "hdb_main_exact", "hdb_single_exact", "v2_what",
                "hdb_main_what", "hdb_single_what", "within_d", "nearest_other_d", "unknown_share", "never_marked", "ones_per_member"]
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for r in res:
            for x in r.get("leaf", []):
                w.writerow({"run": r["run"], **{k: x.get(k, "") for k in keys if k != "run"}})


if __name__ == "__main__":
    main()
