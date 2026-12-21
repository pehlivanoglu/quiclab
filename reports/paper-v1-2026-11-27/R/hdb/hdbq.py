#!/usr/bin/env python3
"""HDBSCAN with queueing delay (spec R/hdb/hdbq-spec.md, user-approved 2026-12-15). Three stages:

    hdbq.py feat emu|sim [--jobs 4]     (quiclab/.venv)  q(c, e) per client and event      -> analysis-cache/.../hdb/q/feat/<kind>/<run>.json
    hdbq.py check                       (quiclab/.venv)  feature print on 3 runs + causality check
    hdbq.py part emu|sim [--jobs 4]     (hdb venv)       partitions Q1 / Q2 / Q3 per event -> .../hdb/q/parts/<kind>/<run>.json
    hdbq.py score emu|sim               (quiclab/.venv)  rows with the trial's scorer       -> .../hdb/q/rows-<kind>.jsonl
    hdbq.py report                      (quiclab/.venv)  -> R/hdb/hdbq.md

Fixed constants (spec): TICK 33 ms (detector F1 tick), base = running minimum OWD before the event, window = ACKs
received in [t0, t1] of the event, Q0 = 2 ms, d = (d_J + d_Q) / 2, HDBSCAN min_cluster_size 2 (defaults otherwise).
"""
from __future__ import annotations

import json
import os
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
A = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/hdb")
QD = A / "q"
TICK, Q0 = 0.033, 2.0
VARIANTS = {"q1": ("main", {}), "q2": ("main", {"allow_single_cluster": True}), "q3": ("delay", {})}


def jl(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()] if Path(p).exists() else []


# ── stage 1: features (quiclab venv) ─────────────────────────────────────────

def q_matrix(data, clients, events):
    """q[c][e] in ms (spec); data: client -> (send s, owd ms, ack time r) from flowmate.load (run clock)."""
    out, used_after = [], 0
    for c in clients:
        s, d, r = data.get(c, (np.array([]), np.array([]), np.array([])))
        o = np.argsort(r, kind="stable")
        r, d = r[o], d[o]
        cmin = np.minimum.accumulate(d) if len(d) else d
        row = []
        for t0, t1, _n in events:
            a, b = np.searchsorted(r, t0, "left"), np.searchsorted(r, t1, "right")
            if b <= a or a == 0:                   # no ACK in the window, or no ACK before it (no base)
                row.append(0.0)
                continue
            base = cmin[a - 1]
            rr, dd = r[a:b], d[a:b]
            used_after += int((rr > t1).sum())
            k = np.floor((rr - t0) / TICK).astype(int)
            starts = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
            tmin = np.minimum.reduceat(dd, starts)
            row.append(float(max(0.0, (tmin - base).max())))
        out.append(row)
    return out, used_after


def feat_one(arg):
    kind, it = arg
    try:
        sys.path[:0] = [str(HERE.parent), str(HERE.parents[2] / "k5-contrib-2026-11-19")]
        import flowmate as F
        import k5_contrib as KC
        rd = Path(it["path"])
        before = KC.folder_state(rd)
        d = pickle.loads(Path(it["cache"]).read_bytes())
        a = time.perf_counter()
        data, _dur = F.load(rd)
        t_load = time.perf_counter() - a
        a = time.perf_counter()
        q, after = q_matrix(data, d["clients"], d["events"])
        t_q = time.perf_counter() - a
        if KC.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        res = {"run": it["run"], "clients": list(d["clients"]), "q": q, "acks_after_close": after,
               "load_s": t_load, "feature_s": t_q, "missing_clients": [c for c in d["clients"] if c not in data]}
        out = QD / "feat" / kind / f"{it['run']}.json"
        out.write_text(json.dumps(res))
        return {"run": it["run"], "load_s": round(t_load, 2), "feature_s": round(t_q, 2)}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def feat(kind, jobs):
    (QD / "feat" / kind).mkdir(parents=True, exist_ok=True)
    its = [(kind, i) for i in jl(A / f"items-{kind}.jsonl") if not (QD / "feat" / kind / f"{i['run']}.json").exists()]
    print(f"{len(its)} runs (features, {kind})", flush=True)
    with Pool(jobs, maxtasksperchild=1) as p:
        for k, r in enumerate(p.imap_unordered(feat_one, its), 1):
            print(k, json.dumps(r)[:300], flush=True)


def check():
    its = {i["run"]: i for i in jl(A / "items-emu.jsonl")}
    for run in ("v4-N4-hconc-f100-pfifo-r1", "v4-N7-hjoin-def-pfifo-r1", "v3-C10-hindep-s030-codel-r1"):
        f = QD / "feat" / "emu" / f"{run}.json"
        if not f.exists():
            feat_one(("emu", its[run]))
        x = json.loads(f.read_text())
        d = pickle.loads(Path(its[run]["cache"]).read_bytes())
        leaf_of = {c: n for n, m in d["leaves"].items() for c in m}
        print(f"===== {run}: events {len(d['events'])}, ACKs after an event close used: {x['acks_after_close']}, "
              f"missing clients {x['missing_clients']}")
        print("q (ms) per event, mark in brackets (1 / . / ?), first 20 events:")
        for i, c in enumerate(x["clients"]):
            cells = []
            for e, (ins, outs, _na) in enumerate(d["marks"][:20]):
                m = "1" if c in ins else ("." if c in outs else "?")
                cells.append(f"{x['q'][i][e]:5.1f}{m}")
            print(f"  {c:>5} ({leaf_of.get(c, '-')}) " + " ".join(cells))
        # mean q on marked cells per leaf
        for n, mem in d["leaves"].items():
            v = [x["q"][x["clients"].index(c)][e] for c in mem for e, (ins, _o, _a) in enumerate(d["marks"]) if c in ins]
            print(f"  leaf {n}: q on marked cells mean {np.mean(v):.1f} ms, p50 {np.median(v):.1f}, n {len(v)}")


# ── stage 2: partitions (hdb venv, numpy + sklearn) ─────────────────────────

def part_one(arg, *, current_only=False, allow_single=False):
    kind, it = arg
    try:
        import resource
        import sklearn
        from sklearn.cluster import HDBSCAN
        d = pickle.loads(Path(it["cache"]).read_bytes())
        x = json.loads((QD / "feat" / kind / f"{it['run']}.json").read_text())
        clients, marks = d["clients"], d["marks"]
        assert x["clients"] == list(clients)
        N = len(clients)
        idx = {c: i for i, c in enumerate(clients)}
        Q = np.array(x["q"], float)                    # N x E
        both1 = np.zeros((N, N))
        union = np.zeros((N, N))                       # |E_ij| = both known and at least one 1
        sq = np.zeros((N, N))                          # sum of d_Q terms over E_ij
        tabled = np.zeros(N, bool)
        variants = {"q3_current": VARIANTS["q3"]} if current_only else VARIANTS
        if current_only and allow_single:
            variants = {"q3_current": ("delay", {"allow_single_cluster": True})}
        parts = {v: [] for v in variants}
        cost = []
        for e, (ins, outs, _na) in enumerate(marks):
            a = time.perf_counter()
            one = np.zeros(N, bool)
            known = np.zeros(N, bool)
            for c in ins:
                one[idx[c]] = known[idx[c]] = True
            for c in outs:
                known[idx[c]] = True
            tabled |= one
            kk = np.outer(known, known)
            u = kk & (one[:, None] | one[None, :])
            both1 += np.outer(one, one)
            union += u
            q = Q[:, e]
            den = np.maximum(np.maximum(q[:, None], q[None, :]), Q0)
            sq += np.where(u, np.minimum(1.0, np.abs(q[:, None] - q[None, :]) / den), 0.0)
            rows = np.flatnonzero(one if current_only else tabled)
            U = union[np.ix_(rows, rows)]
            dJ = np.where(U > 0, 1 - both1[np.ix_(rows, rows)] / np.where(U > 0, U, 1), 1.0)
            dQ = np.where(U > 0, sq[np.ix_(rows, rows)] / np.where(U > 0, U, 1), 1.0)
            dist = {"main": (dJ + dQ) / 2, "delay": dQ}
            for D in dist.values():
                np.fill_diagonal(D, 0.0)
            t_dist = time.perf_counter() - a
            rec = {"event": e, "n": int(len(rows)), "dist_ms": 1000 * t_dist}
            for v, (dk, kw) in variants.items():
                a = time.perf_counter()
                if len(rows) < 2:
                    lab = np.full(len(rows), -1)
                else:
                    lab = HDBSCAN(metric="precomputed", min_cluster_size=2, **kw).fit(dist[dk]).labels_
                rec[f"{v}_ms"] = 1000 * (time.perf_counter() - a)
                parts[v].append({clients[r]: int(l) for r, l in zip(rows, lab)})
            cost.append(rec)
        res = {"run": it["run"], "clients": list(clients), "n_events": len(marks), "parts": parts, "cost": cost,
               "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, "sklearn": sklearn.__version__}
        dest = QD / ("current-single" if allow_single else "current") if current_only else QD
        (dest / "parts" / kind / f"{it['run']}.json").write_text(json.dumps(res))
        return {"run": it["run"], "events": len(marks), "peak_rss_mb": round(res["peak_rss_mb"])}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def part(kind, jobs):
    (QD / "parts" / kind).mkdir(parents=True, exist_ok=True)
    its = [(kind, i) for i in jl(A / f"items-{kind}.jsonl")
           if (QD / "feat" / kind / f"{i['run']}.json").exists() and not (QD / "parts" / kind / f"{i['run']}.json").exists()]
    print(f"{len(its)} runs (partitions, {kind})", flush=True)
    with Pool(jobs, maxtasksperchild=1) as p:
        for k, r in enumerate(p.imap_unordered(part_one, its), 1):
            print(k, json.dumps(r)[:300], flush=True)


# ── stage 3: scoring and report (quiclab venv) ───────────────────────────────

def _score_one(arg):
    it, kind = arg
    try:
        import hdb as H
        part_ = json.loads((QD / "parts" / kind / f"{it['run']}.json").read_text())
        d, own = H.own_of(it, kind)
        assert part_["clients"] == list(d["clients"]) and part_["n_events"] == len(d["events"])
        meth = H.score_parts(d, own, {f"hdb_{v}": part_["parts"][v] for v in VARIANTS})
        return {"run": it["run"], "set": it["set"], "methods": meth}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def score(kind):
    sys.path[:0] = [str(HERE)]
    import hdb as H
    f = QD / f"rows-{kind}.jsonl"
    have = {r["run"] for r in jl(f) if "error" not in r}
    its = [(i, kind) for i in jl(A / f"items-{kind}.jsonl")
           if (QD / "parts" / kind / f"{i['run']}.json").exists() and i["run"] not in have]
    print(f"{len(its)} runs to score ({kind})", flush=True)
    with Pool(4, maxtasksperchild=4) as p, f.open("a") as fh:
        for r in p.imap_unordered(_score_one, its):
            fh.write(H.dump(r) + "\n")
            fh.flush()


NAMES = {"v2": "ours (grouping v2, S)", "hdb_main": "HDBSCAN marks only (trial main)",
         "hdb_single": "HDBSCAN marks only, allow_single_cluster", "hdb_q1": "Q1: marks + delay, defaults",
         "hdb_q2": "Q2: marks + delay, allow_single_cluster", "hdb_q3": "Q3: delay only, defaults"}
ORDER = ("v2", "hdb_main", "hdb_single", "hdb_q1", "hdb_q2", "hdb_q3")
TARGET = (("hconc f100 (congested together)", "-hconc-f100-"), ("sbnsb (congested together)", "-sbnsb-"),
          ("join", "-hjoin-"), ("churn", "-hchurn-"), ("teacup", "-hytb-"), ("FQ-CoDel (all)", "fq_codel"))


def rows_all(kind):
    sys.path[:0] = [str(HERE), str(HERE.parent)]
    import hdb as H
    base = {r["run"]: r for r in H.merged(kind)}
    out = []
    for r in jl(QD / f"rows-{kind}.jsonl"):
        if "error" in r or r["run"] not in base:
            continue
        b = dict(base[r["run"]])
        b["methods"] = {**b["methods"], **r["methods"]}
        out.append(b)
    return out


def per_run(rows, m):
    import cfg as CF
    out = {}
    for r in rows:
        es = CF.entries(r, m, None)
        if es:
            out[r["run"]] = (sum(bool(e[0]) for _, e in es) / len(es), sum(z * e[6] for z, e in es) / sum(z for z, _ in es))
    return out


def report():
    sys.path[:0] = [str(HERE), str(HERE.parent)]
    import gco_report as G
    GK = ["F1", "ARI", "exact", "ex1", "ex3", "ex5", "ex10", "end_exact", "ungrouped_end"]
    T = ["# HDBSCAN with queueing delay", "", "Generated by R/hdb/hdbq.py (spec R/hdb/hdbq-spec.md, constants fixed before any "
         "result: tick 33 ms, base = running minimum OWD before the event, window = ACKs received in the event, Q0 = 2 ms, "
         "d = (d_J + d_Q) / 2, HDBSCAN min_cluster_size 2). Same runs, event lists and scorer as R/hdb/hdb.md.", ""]
    for kind, title in (("emu", "Emulation"), ("sim", "Simulation (old frozen detector event lists)")):
        rows = rows_all(kind)
        if not rows:
            continue
        T += [f"## {title}: {len(rows)} runs", "", "| method | configurations | " + " | ".join(GK) + " |",
              "|---|---|" + "---|" * len(GK)]
        for m in ORDER:
            p = G.grp(rows, m)
            T.append(f"| {NAMES[m]} | {len(p)} | " + " | ".join(G.f3(G.mean_of(p, k)[0]) for k in GK) + " |")
        T += ["", "Per run (exact share at the last own event; ARI): runs below the thresholds", "",
              "| method | exact < 0.80 | ARI < 0.70 | mean run ARI |", "|---|---|---|---|"]
        pr = {m: per_run(rows, m) for m in ORDER}
        for m in ORDER:
            v = pr[m].values()
            T.append(f"| {NAMES[m]} | {sum(1 for e, a in v if e < 0.8)} | {sum(1 for e, a in v if a < 0.7)} | "
                     f"{np.mean([a for e, a in v]):.3f} |")
        if kind == "emu":
            T += ["", "Target cases (configuration means over the runs of the case):", "",
                  "| case | runs | " + " | ".join(f"{NAMES[m]} exact / ARI" for m in ORDER) + " |", "|---|---|" + "---|" * len(ORDER)]
            for name, key in TARGET:
                rr = [r for r in rows if key in r["run"]]
                cells = []
                for m in ORDER:
                    p = G.grp(rr, m)
                    cells.append(f"{G.f3(G.mean_of(p, 'exact')[0])} / {G.f3(G.mean_of(p, 'ARI')[0])}")
                T.append(f"| {name} | {len(rr)} | " + " | ".join(cells) + " |")
            T.append("")
            T += ["Runs where Q1 and the marks-only HDBSCAN differ (exact / ARI):", "",
                  "| run | ours | HDB marks | Q1 | Q2 | Q3 |", "|---|---|---|---|---|---|"]
            for run in sorted(pr["hdb_q1"]):
                if abs(pr["hdb_q1"][run][0] - pr["hdb_main"][run][0]) > 1e-9 or abs(pr["hdb_q1"][run][1] - pr["hdb_main"][run][1]) > 0.02:
                    T.append(f"| {run} | " + " | ".join(f"{pr[m][run][0]:.2f} / {pr[m][run][1]:.3f}" for m in ("v2", "hdb_main", "hdb_q1", "hdb_q2", "hdb_q3")) + " |")
            T.append("")
        # cost
        cr = []
        for f in sorted((QD / "parts" / kind).glob("*.json")):
            p = json.loads(f.read_text())
            fe = json.loads((QD / "feat" / kind / f.name).read_text())
            cr.append((len(p["clients"]), p["cost"], fe["feature_s"], fe["load_s"], p["peak_rss_mb"], p["n_events"]))
        T += [f"Cost, {title.split(' ')[0].lower()} (measured; one thread per process, 4 in parallel):", "",
              "| clients | runs | per event: distances ms (mean / p50 / p99) | per event: one HDBSCAN fit (Q1) ms (mean / p50 / p99) | "
              "per event total, one setting ms (mean / p99) | feature per run s (mean; file loading excluded) | file loading per run s | peak RSS MB |",
              "|---|---|---|---|---|---|---|---|"]
        for n in sorted({c[0] for c in cr}):
            xs = [c for c in cr if c[0] == n]
            dd = np.array([e["dist_ms"] for c in xs for e in c[1]])
            ff = np.array([e["q1_ms"] for c in xs for e in c[1]])
            tt = dd + ff
            T.append(f"| {n} | {len(xs)} | {dd.mean():.3g} / {np.median(dd):.3g} / {np.percentile(dd, 99):.3g} | "
                     f"{ff.mean():.3g} / {np.median(ff):.3g} / {np.percentile(ff, 99):.3g} | {tt.mean():.3g} / {np.percentile(tt, 99):.3g} | "
                     f"{np.mean([c[2] for c in xs]):.3g} | {np.mean([c[3] for c in xs]):.3g} | {np.median([c[4] for c in xs]):.0f} |")
        T.append("")
    T += ["## Reading (mine; measured unless marked)", "",
          "- Emulation: adding the queueing delay raises the last-own-event values (Q1 exact 0.897, ARI 0.916 against marks-only "
          "0.885 / 0.905 and ours 0.838 / 0.870) and fixes sbnsb (1.000) and the HDBSCAN splits of clean groups (huneven, "
          "hhier s065, bgbursty); hconc f100 stays mostly wrong: the two leaves have the same queueing delay (41.4 against "
          "41.3 ms, feature check), so neither marks nor delay separate them. Early values drop (ex1 0.408 against 0.444 "
          "marks-only and 0.681 ours). FQ-CoDel is not helped.",
          "- Simulation: worse with the delay (Q1 exact 0.678 against 0.772 marks-only and 0.952 ours; ex1 0.067). Every leaf "
          "has about the same queueing delay (marked cells p50 about 41 ms in every leaf), so the delay carries no between-"
          "group signal but adds within-group spread (p10 27-40 ms): HDBSCAN cuts the leaves into many small clusters (C1 L50 "
          "100 clients: 23 clusters of 5-7 at event 6; C3 L50 1,000 clients: 219 clusters at event 31).",
          "- allow_single_cluster with the delay (Q2) does not recover the single-leaf L100 configuration (exact 0).", ""]
    (HERE / "hdbq.md").write_text("\n".join(T) + "\n")
    print("\n".join(T))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 4
    if a[0] == "feat":
        feat(a[1], jobs)
    elif a[0] == "check":
        check()
    elif a[0] == "part":
        part(a[1], jobs)
    elif a[0] == "score":
        score(a[1])
    elif a[0] == "report":
        report()
