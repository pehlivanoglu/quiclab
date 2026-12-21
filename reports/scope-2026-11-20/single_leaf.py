#!/usr/bin/env python3
"""Single-leaf check of the grouping numbers (user 2026-11-20; POST-HOC; numbers only, no rule changed). From
factor/rows.jsonl (frozen-equal per-read pair counts and groups of NPR-B / NPR-A / SETS-v1.1 for the A.4 validation
runs of the seen blocks and 4 development runs; no re-run).

    single_leaf.py   -> single-leaf.md

Truth kind per run: frozen truth (grouping_score.truth_sets) leaves: "single leaf" (1), "multi-leaf" (>= 2), "no leaf"
(0: A2 cake; no pair has a truth, left out of the metrics, counted in the composition).
Metrics per read, summed / averaged over the reads of a group of runs (frozen Score rule):
  pair P = TP / (TP + FP); pair recall = TP / all same-leaf pairs of the run's clients (unclaimed same-leaf pairs count
  as missed); leaf F1 = mean over reads of the mean over truth leaves of the best F1 over the output groups (no group:
  0); false-split rate = FN / (TP + FN) over claimed same-leaf pairs; runs with a false split = runs with FN > 0 at some
  read; time to the first fully correct grouping = the first read with leaf F1 = 1.000 (events = reads; seconds from
  the first planned stimulus). Intervals: 95 % percentile bootstrap over runs (1000 draws, seed 0).
Baselines, scored with the same pair loop (diag.pair_loop) on NPR-B's reads (E1-0.5 events); "alarmed so far" = the
clients in NPR-B's output at that read (every client that has been in an event):
  all in one  = one group of all alarmed clients, never split;
  all alone   = every alarmed client a group of its own (claims "alone"; listed as one-member groups);
  random      = per run 20 draws (seed from the run name): the run's clients shuffled into blocks of the true leaf sizes
                (clients without a leaf alone), restricted at each read to the alarmed clients; pair counts summed over
                the draws (weight 1/20), leaf F1 averaged.
What-if "no root": NPR-B / NPR-A with the untested / not accepted root reported as no group (noroot.py rule).
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402
from factor_report import diag  # noqa: E402
from threestate import pairs  # noqa: E402

WITHHELD = ("L3", "L4", "L5", "L6")
METHODS = ("NPR-B", "NPR-A", "SETS-v1.1", "NPR-B no-root", "NPR-A no-root", "all in one", "all alone", "random")
NDRAW = 20
B = 1000


def same_pairs(clients, leaf_of):
    return sum(1 for i, a in enumerate(clients) for b in clients[i + 1:]
               if leaf_of.get(a) is not None and leaf_of.get(a) == leaf_of.get(b))


def run_series(r):
    """-> {method: [(P vector, leaf F1 or None, t0)]}, kind, n same-leaf pairs."""
    leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
    leaf_of = {c: n for n, s in leaves.items() for c in s}
    per, eps, _ = F.run_events(r)
    t_first = eps[0]["start"] if eps else 0.0
    out = {}
    for name in ("NPR-B", "NPR-A", "SETS-v1.1"):
        out[name] = [(np.array(x["P"]), x["F"], x["t0"] - t_first) for x in per[name]]
    for name in ("NPR-B", "NPR-A"):
        s = []
        for i, x in enumerate(r["cands"][name]["per_event"]):
            t = r["readers"][name]["trace"][i]
            acc = any(z["depth"] == 0 and z["accepted"] for z in t["tests"])
            G = [frozenset(g) for g in (x.get("groups") or [])]
            if acc:
                _, _, small, _ = diag.pair_loop(r["clients"], leaves, G, set())
                root = max(G, key=len)
                claim = {c: (g if g != root else ("alone", c)) for c, g in small.items()}
                Gw = [g for g in G if g != root]
            else:
                claim, Gw = {}, []
            s.append((pairs(r["clients"], leaf_of, claim), F.leaf_f1_groups(Gw, leaves) if leaves else None,
                      per[name][i]["t0"] - t_first))
        out[name + " no-root"] = s
    rng = random.Random(int(hashlib.sha1(r["run"].encode()).hexdigest()[:8], 16))
    draws = []
    for _ in range(NDRAW):
        cl = list(r["clients"])
        rng.shuffle(cl)
        blocks, k = [], 0
        for n in sorted(leaves):
            blocks.append(set(cl[k:k + len(leaves[n])]))
            k += len(leaves[n])
        blocks += [{c} for c in cl[k:]]
        draws.append(blocks)
    one, alone, rnd = [], [], []
    for i, x in enumerate(r["cands"]["NPR-B"]["per_event"]):
        seen = set().union(*[set(g) for g in (x.get("groups") or [])]) if x.get("groups") else set()
        t0 = per["NPR-B"][i]["t0"] - t_first
        G1 = [frozenset(seen)] if seen else []
        one.append((diag.pair_loop(r["clients"], leaves, G1, set())[0],
                    F.leaf_f1_groups(G1, leaves) if leaves else None, t0))
        Ga = [frozenset({c}) for c in seen]
        alone.append((diag.pair_loop(r["clients"], leaves, Ga, set())[0],
                      F.leaf_f1_groups(Ga, leaves) if leaves else None, t0))
        Ps, Fs = np.zeros(5), []
        for blocks in draws:
            Gr = [frozenset(b & seen) for b in blocks if b & seen]
            Ps += diag.pair_loop(r["clients"], leaves, Gr, set())[0] / NDRAW
            if leaves:
                Fs.append(F.leaf_f1_groups(Gr, leaves))
        rnd.append((Ps, float(np.mean(Fs)) if Fs else None, t0))
    out["all in one"], out["all alone"], out["random"] = one, alone, rnd
    kind = "no leaf" if not leaves else "single leaf" if len(leaves) == 1 else "multi-leaf"
    return out, kind, same_pairs(r["clients"], leaf_of)


def agg(rows):
    """rows: list of per-run dicts {TP, FP, FN, TN, same, Fsum, nF, ...}; -> metrics."""
    TP = sum(x["P"][0] for x in rows)
    FP = sum(x["P"][1] for x in rows)
    FN = sum(x["P"][2] for x in rows)
    same = sum(x["same"] for x in rows)
    nF = sum(x["nF"] for x in rows)
    return {"P": TP / (TP + FP) if TP + FP else np.nan, "R": TP / same if same else np.nan,
            "F": sum(x["Fsum"] for x in rows) / nF if nF else np.nan, "FS": FN / (TP + FN) if TP + FN else np.nan}


def boot(rows, seed=0):
    if not rows:
        return {}
    rng = np.random.default_rng(seed)
    pt = agg(rows)
    bs = defaultdict(list)
    for _ in range(B):
        s = [rows[j] for j in rng.integers(0, len(rows), len(rows))]
        for k, v in agg(s).items():
            bs[k].append(v)
    return {k: (pt[k], np.nanpercentile(bs[k], 2.5) if np.isfinite(bs[k]).any() else np.nan,
                np.nanpercentile(bs[k], 97.5) if np.isfinite(bs[k]).any() else np.nan) for k in pt}


def fmt(m, k):
    v, lo, hi = m[k]
    return "-" if not np.isfinite(v) else f"{v:.3f} [{lo:.2f}, {hi:.2f}]"


def q(a):
    return "-" if not a else f"{np.percentile(a, 50):.0f} / {np.percentile(a, 90):.0f}"


def main():
    sc = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()}
    st = lambda run: sc.get(run) or sc.get(run.replace("ip1.2", "ip1p2")) or {}  # noqa: E731
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["block"] not in WITHHELD]
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    runs = []
    for r in R:
        ser, kind, same = run_series(r)
        rec = {"run": r["run"], "table": r["table"], "campaign": r["campaign"] if r["table"] != "dev" else "v3",
               "col": F.seed_col(r["rep"]), "kind": kind, "status": st(r["run"]).get("status"),
               "topology": st(r["run"]).get("topology", "?"), "m": {}}
        for name, s in ser.items():
            P = sum((x[0] for x in s), np.zeros(5))
            Fs = [x[1] for x in s if x[1] is not None]
            corr = next(((i + 1, x[2]) for i, x in enumerate(s) if x[1] is not None and x[1] >= 1 - 1e-9), None)
            wrong = next(((i + 1, x[2]) for i, x in enumerate(s) if x[0][2] > 0), None)
            rec["m"][name] = {"P": P, "same": same * len(s), "Fsum": float(sum(Fs)), "nF": len(Fs), "reads": len(s),
                              "scored": float(P[:4].sum()), "corr": corr, "wrong": wrong,
                              "noclaim": all(x[0][:4].sum() == 0 for x in s)}
        runs.append(rec)

    TABLES = [("development (4 v3 C13 runs with per-read rows)", lambda x: x["table"] == "dev"),
              ("A.4 main (seen blocks)", lambda x: x["table"] == "main"),
              ("A.4 robustness (seen blocks)", lambda x: x["table"] == "robustness"),
              ("in-scope main", lambda x: x["table"] == "main" and x["status"] == "in"),
              ("in-scope robustness", lambda x: x["table"] == "robustness" and x["status"] == "in")]
    L = []
    # ------------------------------------------------------------------ headline (filled below)
    head_idx = len(L)
    L.append("")
    L.append(f"Client disconnects (standing rule): {len({x['run'] for x in runs} & lost)} of {len(runs)} runs had a "
             "client whose connection ended early.\n")
    L.append("Few-runs notice: split columns can rest on few runs (run counts given); 1-run cells have no interval.\n")
    L.append("Scope of the rows: per-read groups exist for the A.4 validation runs of the seen blocks (L3-L6 unseen "
             "are left out, as everywhere) and for 4 development runs (v3 C13 llong). The A.4 development table's "
             "263 runs have run-level scores only (a4/dev/rows.jsonl, 16 test runs); its single / multi split, "
             "baselines and what-if need the readers re-run with per-read output (the factor batch did 291 runs in "
             "3.3 h wall at 2 cores, about 5 core-hours, < 1 GB; not started).\n")
    L.append(__doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n")

    L.append("## 1. Composition: single-leaf vs multi-leaf runs, reads and scored pairs (NPR-B's reads)\n")
    L.append("Share of pair P = share of the claimed pairs TP + FP (pair P's denominator) that come from that kind; "
             "share of leaf F1 = share of the reads that enter leaf F1's mean.\n")
    L.append("| table | campaign | seeds | runs single / multi / no leaf | reads single / multi | scored pairs single / "
             "multi | share of pair P from single | share of leaf F1 from single |")
    L.append("|---" * 8 + "|")
    for lab, sel in TABLES:
        X = [x for x in runs if sel(x)]
        for camp in sorted({x["campaign"] for x in X}) + ["all"]:
            for col in ("r1", "r2", "r3+", "all"):
                Y = [x for x in X if (camp == "all" or x["campaign"] == camp) and (col == "all" or x["col"] == col)]
                if not Y:
                    continue
                c = Counter(x["kind"] for x in Y)
                m = lambda k, f: sum(f(x["m"]["NPR-B"]) for x in Y if x["kind"] == k)  # noqa: E731
                d1 = m("single leaf", lambda z: z["P"][0] + z["P"][1])
                d2 = m("multi-leaf", lambda z: z["P"][0] + z["P"][1])
                f1, f2 = m("single leaf", lambda z: z["nF"]), m("multi-leaf", lambda z: z["nF"])
                L.append(f"| {lab} | {camp} | {col} | {c['single leaf']} / {c['multi-leaf']} / {c['no leaf']} | "
                         f"{m('single leaf', lambda z: z['reads'])} / {m('multi-leaf', lambda z: z['reads'])} | "
                         f"{int(m('single leaf', lambda z: z['scored']))} / {int(m('multi-leaf', lambda z: z['scored']))}"
                         f" | {d1 / (d1 + d2) if d1 + d2 else 0:.2f} | {f1 / (f1 + f2) if f1 + f2 else 0:.2f} |")
    L.append("")
    L.append("### By factor class (run topology of the plan; all validation runs of the seen blocks)\n")
    L.append("| topology | runs single / multi / no leaf | reads single / multi | share of pair P from single |")
    L.append("|---|---|---|---|")
    X = [x for x in runs if x["table"] in ("main", "robustness")]
    for topo in sorted({x["topology"] for x in X}):
        Y = [x for x in X if x["topology"] == topo]
        c = Counter(x["kind"] for x in Y)
        d = {k: sum(x["m"]["NPR-B"]["P"][0] + x["m"]["NPR-B"]["P"][1] for x in Y if x["kind"] == k)
             for k in ("single leaf", "multi-leaf")}
        rd = {k: sum(x["m"]["NPR-B"]["reads"] for x in Y if x["kind"] == k) for k in ("single leaf", "multi-leaf")}
        tot = d["single leaf"] + d["multi-leaf"]
        L.append(f"| {topo} | {c['single leaf']} / {c['multi-leaf']} / {c['no leaf']} | {rd['single leaf']} / "
                 f"{rd['multi-leaf']} | {d['single leaf'] / tot if tot else 0:.2f} |")
    L.append("")

    L.append("## 2-4. Split by truth kind, with trivial baselines and the no-root what-if\n")
    L.append("For single-leaf runs the starting output (one group) is already right: pair P, recall and leaf F1 there "
             "say nothing about evidence. **The informative single-leaf numbers are the false-split rate, the share of "
             "runs with a false split and when it first appears.** Cells: value [95 % bootstrap over runs]. "
             "\"never\" = runs that never reach a fully correct grouping; \"no claim\" = runs with no claimed pair at "
             "any read.\n")
    summary = {}
    for lab, sel in TABLES[1:]:
        L.append(f"### {lab}\n")
        for kind in ("multi-leaf", "single leaf"):
            L.append(f"#### {kind} runs\n")
            if kind == "multi-leaf":
                L.append("| method | seeds | runs | pair P | pair recall | leaf F1 | false-split rate | first fully "
                         "correct: events p50 / p90 (never) | s p50 / p90 | no claim |")
            else:
                L.append("| method | seeds | runs | false-split rate | runs with a false split | first false split: "
                         "read p50 / p90 | s p50 / p90 | pair P | pair recall | leaf F1 | no claim |")
            L.append("|---" * (10 if kind == "multi-leaf" else 11) + "|")
            for name in METHODS:
                for col in ("r1", "r2", "r3+"):
                    Y = [x for x in runs if sel(x) and x["kind"] == kind and x["col"] == col]
                    if not Y:
                        continue
                    rows = [x["m"][name] for x in Y]
                    m = boot(rows)
                    summary[(lab, kind, name, col)] = m
                    nc = sum(1 for z in rows if z["noclaim"])
                    if kind == "multi-leaf":
                        ev = [z["corr"][0] for z in rows if z["corr"]]
                        ss = [z["corr"][1] for z in rows if z["corr"]]
                        L.append(f"| {name} | {col} | {len(Y)} | {fmt(m, 'P')} | {fmt(m, 'R')} | {fmt(m, 'F')} | "
                                 f"{fmt(m, 'FS')} | {q(ev)} ({sum(1 for z in rows if not z['corr'])}) | {q(ss)} | "
                                 f"{nc} |")
                    else:
                        w = [z["wrong"] for z in rows if z["wrong"]]
                        L.append(f"| {name} | {col} | {len(Y)} | {fmt(m, 'FS')} | {len(w)} ({len(w) / len(Y):.2f}) | "
                                 f"{q([a for a, _ in w])} | {q([b for _, b in w])} | {fmt(m, 'P')} | {fmt(m, 'R')} | "
                                 f"{fmt(m, 'F')} | {nc} |")
            L.append("")
    L.append("### No-root what-if: share of runs and of client-reads with no group ever claimed\n")
    L.append("| table | kind | method | runs with no claim at any read (share) |")
    L.append("|---|---|---|---|")
    for lab, sel in TABLES[1:]:
        for kind in ("single leaf", "multi-leaf"):
            for name in ("NPR-B no-root", "NPR-A no-root"):
                Y = [x for x in runs if sel(x) and x["kind"] == kind]
                if Y:
                    n = sum(1 for x in Y if x["m"][name]["noclaim"])
                    L.append(f"| {lab} | {kind} | {name} | {n} ({n / len(Y):.2f}) |")
    L.append("(Client-read shares with no claim: noroot.md.)\n")

    # ------------------------------------------------------------------ headline
    def g(lab, kind, name, col, k):
        m = summary.get((lab, kind, name, col))
        return m[k][0] if m else np.nan
    parts = []
    for lab in ("in-scope main", "in-scope robustness"):
        for col in ("r1", "r2", "r3+"):
            vals = {n: (g(lab, "multi-leaf", n, col, "P"), g(lab, "multi-leaf", n, col, "F"))
                    for n in ("NPR-B", "SETS-v1.1", "all in one", "random")}
            parts.append(f"{lab} {col}: NPR-B {vals['NPR-B'][0]:.3f} / {vals['NPR-B'][1]:.3f}, SETS "
                         f"{vals['SETS-v1.1'][0]:.3f} / {vals['SETS-v1.1'][1]:.3f}, all-in-one "
                         f"{vals['all in one'][0]:.3f} / {vals['all in one'][1]:.3f}, random "
                         f"{vals['random'][0]:.3f} / {vals['random'][1]:.3f}")
    L[head_idx] = ("# Single-leaf check of the grouping numbers (POST-HOC; numbers only; no rule changed)\n\n"
                   "**First line: multi-leaf runs only (single-leaf runs taken out), pair P / leaf F1, methods next to "
                   "the trivial baselines:** " + "; ".join(parts) + ". Details, intervals, recall, false splits and "
                   "the single-leaf rows below.\n")
    (HERE / "single-leaf.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
