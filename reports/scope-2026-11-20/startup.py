#!/usr/bin/env python3
"""Start-up versus steady state (user 2026-11-20, POST-HOC, existing rows only): "accuracy by events seen".

    startup.py   -> startup.md

In-scope runs (scope v3 status "in"; unseen L3-L6 left out) of the A.4 main and robustness tables, from
factor/rows.jsonl (frozen-equal read traces; per-event pair counts sum to the frozen run totals, checked by
factor_report.run_events). Per candidate (NPR-B, NPR-A, SETS-v1.1) and seed column (r1 / r2 / r3+):
  (a) pair P and leaf F1 over all reads (as A.4: pair P over summed pair counts, leaf F1 mean over reads);
  (b) over the reads before the first accepted split; (c) over the reads from it on.
First accepted split: NPR-B / NPR-A, the first read whose root test is accepted (read trace); SETS-v1.1, the first
read with two or more groups (its own E0 events). Runs with one leaf have no split to wait for: all their reads are
"after" and they are left out of the time-to-split rows.
First fully correct leaf grouping: the first read whose leaf F1 is 1.000 (every truth leaf is exactly one output group;
clients with no leaf do not enter leaf F1).
Events = reads (the candidate's own events) up to and including that read. Seconds = that read's event time minus the
start of the first planned stimulus (the run's first episode). Runs where it never happens are counted, not timed.
m8-mixab extra column: pair P with the clients that belong to no truth leaf left out of the pair count (same pair loop,
diag.pair_loop, on the remaining clients; checked to reproduce the frozen per-read counts with all clients). Not a rule
change; the frozen value stays the reported one.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402
from factor_report import diag  # noqa: E402

CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
COLS = ("r1", "r2", "r3+")
WITHHELD = ("L3", "L4", "L5", "L6")


def q(xs):
    if not xs:
        return "-"
    a = np.array(xs, float)
    return f"{np.percentile(a, 50):.1f} / {np.percentile(a, 90):.1f} / {a.min():.1f}-{a.max():.1f}"


def main():
    sc = {}
    for x in (HERE / "runs.jsonl").read_text().splitlines():
        r = json.loads(x)
        sc[r["run"]] = r
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["table"] in ("main", "robustness") and r["block"] not in WITHHELD
         and sc[r["run"].replace("ip1.2", "ip1p2") if r["run"] not in sc else r["run"]]["status"] == "in"]
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    acc = defaultdict(lambda: [np.zeros(5), []])        # (table, col, cand, phase) -> P, F list
    runs_in = defaultdict(set)
    timing = []
    leafless = []
    for r in R:
        per, eps, leaves = F.run_events(r)
        col = F.seed_col(r["rep"])
        t_first = eps[0]["start"] if eps else 0.0
        nl, nc = len(leaves), len(r["clients"])
        for name in CANDS:
            ev = per[name]
            if name.startswith("NPR"):
                first = next((t["i"] for t in r["readers"][name]["trace"] if t["tests"] and t["tests"][0]["accepted"]),
                             None)
            else:
                first = next((i + 1 for i, pe in enumerate(r["cands"][name]["per_event"]) if pe["n_groups"] > 1), None)
            for i, x in enumerate(ev):
                ph = "post" if nl < 2 or (first is not None and i + 1 >= first) else "pre"
                for p in ("all", ph):
                    a = acc[(r["table"], col, name, p)]
                    a[0] += x["P"]
                    if x["F"] is not None:
                        a[1].append(x["F"])
                    runs_in[(r["table"], col, name, p)].add(r["run"])
            corr = next((i + 1 for i, x in enumerate(ev) if x["F"] is not None and x["F"] >= 1 - 1e-9), None)
            timing.append({"run": r["run"], "table": r["table"], "col": col, "cand": name, "nl": nl, "nc": nc,
                           "n_reads": len(ev),
                           "split": first if nl >= 2 else "n/a",
                           "split_s": (ev[first - 1]["t0"] - t_first) if nl >= 2 and first else None,
                           "corr": corr, "corr_s": (ev[corr - 1]["t0"] - t_first) if corr else None})
        # leafless clients (pair P without them)
        lf = {c for c in r["clients"] if not any(c in s for s in leaves.values())}
        if lf:
            keep = [c for c in r["clients"] if c not in lf]
            row = {"run": r["run"], "table": r["table"], "col": col, "leafless": sorted(lf), "nc": len(r["clients"])}
            for name in CANDS:
                Pf, Px = np.zeros(5), np.zeros(5)
                for pe in r["cands"][name]["per_event"]:
                    g = [frozenset(x) for x in (pe.get("groups") or [])]
                    P, _, _, _ = diag.pair_loop(r["clients"], leaves, g, set())
                    if not np.allclose(P, pe["P"]):
                        raise RuntimeError(f"{r['run']} {name}: pair loop does not reproduce the frozen counts")
                    Pf += P
                    gk = [s & frozenset(keep) for s in g]
                    Px += diag.pair_loop(keep, leaves, [s for s in gk if s], set())[0]
                row[name] = (F.pP(Pf), F.pP(Px))
            leafless.append(row)

    L = ["# Start-up versus steady state: accuracy by events seen (POST-HOC; scope v3 in-scope runs; existing rows)\n"]
    used = sorted({r["run"] for r in R})
    L.append(f"Client disconnects (standing rule): {len(set(used) & lost)} of {len(used)} runs had a client whose "
             f"connection ended early{': ' + ', '.join(sorted(set(used) & lost)) if set(used) & lost else ''}.\n")
    L.append("Few-runs notice: columns can rest on few runs (run counts in brackets).\n")
    L.append(__doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n")
    L.append("## Pair P / leaf F1: (a) all reads, (b) before the first accepted split, (c) from it on\n")
    L.append("Cell = pair P / leaf F1 (runs, reads). One-leaf runs count only in (a) and (c).\n")
    for tab in ("main", "robustness"):
        L.append(f"### {tab}\n")
        L.append("| candidate | seeds | (a) all | (b) before split | (c) after split | share of reads before |")
        L.append("|---|---|---|---|---|---|")
        for name in CANDS:
            for col in COLS:
                cells = []
                for p in ("all", "pre", "post"):
                    P, Fs = acc[(tab, col, name, p)]
                    n = len(runs_in[(tab, col, name, p)])
                    cells.append("-" if not n else f"{F.f3(F.pP(P))} / {F.f3(np.mean(Fs) if Fs else None)} "
                                                   f"({n}, {len(Fs)})")
                na, npre = len(acc[(tab, col, name, 'all')][1]), len(acc[(tab, col, name, 'pre')][1])
                L.append(f"| {name} | {col} | " + " | ".join(cells) + f" | {npre / na if na else 0:.2f} |")
        L.append("")

    L.append("## Events and seconds until the first accepted split / first fully correct leaf grouping\n")
    L.append("p50 / p90 / range over runs (main and robustness pooled, all seeds). Seconds from the first planned "
             "stimulus. \"never\" = runs where it does not happen within the run.\n")
    for key, lab in (("nc", "clients"), ("nl", "leaves")):
        L.append(f"### By number of {lab}\n")
        L.append(f"| candidate | {lab} | runs | split: events | split: s | split never | correct: events | "
                 "correct: s | correct never |")
        L.append("|---" * 9 + "|")
        for name in CANDS:
            for v in sorted({t[key] for t in timing}):
                T = [t for t in timing if t["cand"] == name and t[key] == v]
                Ts = [t for t in T if t["split"] != "n/a"]
                L.append(f"| {name} | {v} | {len(T)} | "
                         f"{q([t['split'] for t in Ts if t['split']]) if Ts else 'n/a'} | "
                         f"{q([t['split_s'] for t in Ts if t['split_s'] is not None]) if Ts else 'n/a'} | "
                         f"{sum(1 for t in Ts if not t['split']) if Ts else 'n/a'} | "
                         f"{q([t['corr'] for t in T if t['corr']])} | "
                         f"{q([t['corr_s'] for t in T if t['corr_s'] is not None])} | "
                         f"{sum(1 for t in T if not t['corr'])} |")
        L.append("")
    L.append("### By seed column (all in-scope runs with two or more leaves)\n")
    L.append("| candidate | seeds | runs | split: events | split: s | split never | correct: events | correct: s | "
             "correct never |")
    L.append("|---" * 9 + "|")
    for name in CANDS:
        for col in COLS:
            T = [t for t in timing if t["cand"] == name and t["col"] == col and t["nl"] >= 2]
            L.append(f"| {name} | {col} | {len(T)} | {q([t['split'] for t in T if t['split']])} | "
                     f"{q([t['split_s'] for t in T if t['split_s'] is not None])} | "
                     f"{sum(1 for t in T if not t['split'])} | {q([t['corr'] for t in T if t['corr']])} | "
                     f"{q([t['corr_s'] for t in T if t['corr_s'] is not None])} | "
                     f"{sum(1 for t in T if not t['corr'])} |")
    L.append("")

    L.append("## Clients with no truth leaf: pair P without them (extra column; no rule change)\n")
    cells = sorted({F.cell_of(x["run"]) for x in leafless})
    L.append(f"In-scope runs with such clients: {len(leafless)} in {len(cells)} cell(s): {', '.join(cells) or '-'}; "
             f"clients per run: {dict(Counter(len(x['leafless']) for x in leafless))} "
             f"({', '.join(sorted({c for x in leafless for c in x['leafless']}))}).\n")
    if leafless:
        L.append("| run | table | leafless clients | " + " | ".join(f"{n} frozen / without" for n in CANDS) + " |")
        L.append("|---" * (3 + len(CANDS)) + "|")
        for x in sorted(leafless, key=lambda x: x["run"]):
            L.append(f"| {x['run']} | {x['table']} | {', '.join(x['leafless'])} of {x['nc']} | "
                     + " | ".join(f"{F.f3(x[n][0])} / {F.f3(x[n][1])}" for n in CANDS) + " |")
        L.append("")
    (HERE / "startup.md").write_text("\n".join(L) + "\n")
    (HERE / "startup-timing.jsonl").write_text("".join(json.dumps(t) + "\n" for t in timing))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
