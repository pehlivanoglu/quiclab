#!/usr/bin/env python3
"""S2-E: grouping quality against the number of own events of a leaf. Reading of existing outputs only (the S2-C rows,
scratchpad s2c/rows-*.jsonl, and the event lists for the event times). One core, seconds.

    s2e.py  -> S2E/by-k.md, S2E/by-k.csv, S2E/time-to-exact.md, S2E/time-to-exact.csv

Snapshots (gscore.Track, unchanged): for every true leaf with >= 2 present clients, right after each of its own events
(own event = plan rule), the state of every method's reported grouping at the close of that event of ours: for methods
that run on their own windows (FlowBot, the RFC 8382 family, DCW) the latest window that has ended by our close (B2's
rule); for our method its output after that event. Stored per leaf and k: exact, FlowBot recall part, precision part,
event index, ..., ARI (a) (S2-C).
Column k (1, 2, 3, 5, 7, 10): the leaves with at least k own events, each at its k-th own event; pooled weighted by leaf
size: F1 from the pooled parts (as end F1), ARI (a) weighted mean, exact = size-weighted share of exact leaves (count
also given). 'end': each leaf's last own event (= end F1 / ARI of S2-C).
Time to exact: seconds from the close of the leaf's first own event to the close of the own event from which the leaf is
exact at every later own event (exactness is sampled at own events only); 'never' = not exact at its last own event or
not staying so.
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2D")]
import s2b  # noqa: E402
import s2breport as R  # noqa: E402
import tables as TD  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2c")
KS = (1, 2, 3, 5, 7, 10)
MAIN = [m for m in TD.NAMES if m[0] not in ("rmcat_sbd", "dc_sbd", "fbnn04", "fb04")]
SIM = {"v2", "unmerged", "notol", "fb02", "fbnn02", "one", "alone"}


def cells(rs, m, k):
    """pooled over leaves with >= k own events (k int) or at the end (k = None)"""
    p = rr = w = a = ex = 0.0
    n = nex = 0
    for r in rs:
        if m not in r["methods"]:
            continue
        for leaf, snap in r["methods"][m]["ownsnap"].items():
            if not snap:
                continue
            kk = str(max(int(x) for x in snap)) if k is None else str(k)
            if kk not in snap:
                continue
            e = snap[kk]
            sz = r["leaves"][leaf]
            p += sz * e[2]
            rr += sz * e[1]
            w += sz
            a += sz * (e[6] if len(e) > 6 else 0.0)
            ex += sz * bool(e[0])
            n += 1
            nex += bool(e[0])
    if not w:
        return None
    P, Rc = p / w, rr / w
    return {"F1": 2 * P * Rc / (P + Rc) if P + Rc else 0.0, "ARI": a / w, "exact_share": ex / w, "exact": nex, "leaves": n}


def time_to_exact(rs, m, closes):
    t, never = [], 0
    for r in rs:
        if m not in r["methods"]:
            continue
        cl = closes[r["run"]]
        for leaf, snap in r["methods"][m]["ownsnap"].items():
            if not snap:
                continue
            ks = sorted(snap, key=int)
            first = None
            for k in ks:
                if snap[k][0]:
                    if first is None:
                        first = k
                else:
                    first = None
            if first is None:
                never += 1
                continue
            i0 = snap[ks[0]][3] - 1
            i1 = snap[first][3] - 1
            t.append(cl[i1] - cl[i0])
    return t, never


def main():
    rows = []
    for f in ("rows-emu.jsonl", "rows-sim.jsonl"):
        p = SCR / f
        rows += [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
    rows = [r for r in rows if "error" not in r]
    caches = {it[2]: it[3] for _, it in s2b.items()}
    closes = {}
    for r in rows:
        d = pickle.loads(Path(caches[r["run"]]).read_bytes())
        closes[r["run"]] = [float(c) for _t0, c, _n in d["events"]]
    sets = [("emulation pooled 184", lambda r: r["set"] in ("emulation", "emulation, held-out")),
            ("list 77 (v4-K1 44, v3 33)", lambda r: r["set"] == "emulation"),
            ("list 107 (v4-K2 69, v4-K3 28, v4-K1 10)", lambda r: r["set"] == "emulation, held-out"),
            ("simulation 100 clients (preliminary)", lambda r: r["set"] == "simulation, 100 clients"),
            ("simulation 300 clients, dense (preliminary)", lambda r: r["set"] == "simulation, 300 clients"),
            ("simulation C5, 1000 clients (preliminary)", lambda r: r["set"].startswith("simulation, C5")),
            ("simulation 1000 clients, B6 + uneven (preliminary)", lambda r: "1000 clients" in r["set"])]
    hdr = " | ".join([f"after {k}" for k in KS] + ["end"])
    L = ["Cell: F1 / ARI (a) / exact share (exact leaves) [leaves with >= k own events]. Event closes: detector v3 at "
         "n = 6 (emulation); frozen detector (simulation, preliminary). Own events by the plan rule.", "",
         f"| set | method | runs | {hdr} |", "|---|---|---|" + "---|" * (len(KS) + 1)]
    T = ["Seconds from the close of a leaf's first own event to the close of the own event from which it stays exact.", "",
         "| set | method | leaves | exact and staying | p50 s | p90 s | never exact-and-staying |", "|---|---|---|---|---|---|---|"]
    C1, C2 = [], []
    for name, pred in sets:
        rs = [r for r in rows if pred(r)]
        if not rs:
            continue
        sim = name.startswith("simulation")
        for m, lab in MAIN:
            if sim and m not in SIM:
                continue
            runs = sum(1 for r in rs if m in r["methods"])
            cs = []
            for k in list(KS) + [None]:
                x = cells(rs, m, k)
                if x is None:
                    cs.append("-")
                    continue
                cs.append(f"{x['F1']:.3f} / {x['ARI']:.3f} / {x['exact_share']:.3f} ({x['exact']}) [{x['leaves']}]")
                C1.append([name, m, lab, runs, "end" if k is None else k, x["F1"], x["ARI"], x["exact_share"], x["exact"], x["leaves"]])
            L.append(f"| {name}{R.few(runs)} | {lab} | {runs} | " + " | ".join(cs) + " |")
            t, never = time_to_exact(rs, m, closes)
            tot = len(t) + never
            q = (lambda v, p: f"{np.percentile(v, p):.1f}") if t else (lambda v, p: "-")
            T.append(f"| {name}{R.few(runs)} | {lab} | {tot} | {len(t)} | {q(t, 50)} | {q(t, 90)} | {never} |")
            C2.append([name, m, lab, tot, len(t), np.percentile(t, 50) if t else None, np.percentile(t, 90) if t else None, never])
        L.append("|" + " |" * (len(KS) + 4))
        T.append("| | | | | | | |")
    (HERE / "by-k.md").write_text("\n".join(L) + "\n")
    (HERE / "time-to-exact.md").write_text("\n".join(T) + "\n")
    with open(HERE / "by-k.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "key", "method", "runs", "k", "F1", "ARI a", "exact share (size-weighted)", "exact leaves", "leaves with >= k"])
        w.writerows(C1)
    with open(HERE / "time-to-exact.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "key", "method", "leaves", "exact and staying", "p50 s", "p90 s", "never"])
        w.writerows(C2)
    print("\n".join(L[:20]))
    print("\n".join(T[:20]))


if __name__ == "__main__":
    main()
