#!/usr/bin/env python3
"""Scope part 1: factor table (duration vs simultaneity vs parallel-leaf topology). POST-HOC (user 2026-11-20, after
the A.4 result). Reads factor/rows.jsonl (factor.py), a4-diag/fb + explain rows (FB-LOAD / FB-CROSS), runs.jsonl
(scope v2), valset.json (topology). No new computation of events or groups.

    factor_report.py   -> factor-table.md, factor-episodes.jsonl

Episode = a cluster of planned stimuli whose windows overlap (an "a+b" combo is two csv rows with one window). Per
episode, from the plan: d (longest), u (highest), leaves congested by the plan (a leaf target = that leaf; a non-leaf
target such as up / root / A = every leaf under it), "all leaves" = every leaf of the run, "upstream" = a non-leaf
target, "separate" = two or more leaf targets at once. An event belongs to the episode whose [start, end] holds its
t0 (else "between").
Per event and candidate: pair counts at that event's read (diag.pair_loop, frozen rule) and leaf F1 at that read
(mean over leaves of the best F1, grouping_score._f1; the frozen Score.close rule). Summing / averaging over the events
of a group of episodes is a split of the run's frozen totals (checked: the per-event sums equal the run totals).
Caveat: the read at an event carries every earlier event, so a split by episode is "reads made during these episodes",
not "what these episodes alone would give".
FB rows: per-event groups are kept for NPR-B / NPR-A (read trace leaf mix); SETS leaf F1 per level is not in the rows
(run-level value shown).
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NPRD = ROOT / "reports" / "npr-2026-11-17"
DIAG = NPRD / "a4-diag"
sys.path.insert(0, str(DIAG))
import diag  # noqa: E402
import grouping_score as gs  # noqa: E402  (frozen copy, via diag's path)

CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
D_MAX, U_MAX = 10.0, 1.3
DIS = ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl"
FEW = 3


def load(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]


def seed_col(rep):
    return "r1" if rep == 1 else "r2" if rep == 2 else "r3+"


def cell_of(run):
    return run.rsplit("-r", 1)[0]


def episodes(stim, truth):
    leaves = {n: set(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
    S = sorted(stim, key=lambda s: float(s["start"]))
    eps = []
    for s in S:
        a, b = float(s["start"]), float(s["end"])
        if eps and a < eps[-1]["end"] - 1e-6:
            e = eps[-1]
            e["end"] = max(e["end"], b)
            e["rows"].append(s)
        else:
            eps.append({"start": a, "end": b, "rows": [s]})
    out = []
    for e in eps:
        tg = sorted({s["target"] for s in e["rows"]})
        on, upstream = set(), False
        for t in tg:
            if t in leaves:
                on.add(t)
            elif t in truth:
                upstream = True
                mem = set(truth[t]["members"])
                on |= {n for n, m in leaves.items() if m <= mem}
            else:                        # "main" with no leaves under it (single bottleneck): all clients
                upstream = True
                on |= set(leaves)
        ds = [float(s["d"]) for s in e["rows"] if s.get("d")] or [e["end"] - e["start"]]
        us = [float(s["u_nominal"]) for s in e["rows"] if s.get("u_nominal")]
        nl = len(leaves)
        sim = ("all leaves, upstream" if upstream and len(on) == nl else "subset, upstream" if upstream else
               "all leaves, separate" if len(on) == nl and len(tg) >= 2 else
               "several leaves, separate" if len(tg) >= 2 else "one leaf")
        out.append({"start": e["start"], "end": e["end"], "targets": tg, "d": max(ds), "u": max(us) if us else None,
                    "leaves_on": sorted(on), "n_on": len(on), "n_leaves": nl, "sim": sim,
                    "dur": "d <= 10" if max(ds) <= D_MAX else "d > 10"})
    return out


def leaf_f1_groups(groups, leaves):
    G = [frozenset(g) for g in groups]
    f = []
    for t in leaves.values():
        f.append(max((gs._f1(g, frozenset(t))[2] for g in G), default=0.0))
    return float(np.mean(f)) if f else None


def leaf_f1_mix(mix_groups, leaves):
    """leaf F1 from the read trace's leaf mix ({leaf: count} per group; clients without a leaf counted as '~')."""
    size = {n: len(s) for n, s in leaves.items()}
    f = []
    for n in leaves:
        best = 0.0
        for g in mix_groups:
            inter, gl = g.get(n, 0), sum(g.values())
            if inter:
                p, r = inter / gl, inter / size[n]
                best = max(best, 2 * p * r / (p + r))
        f.append(best)
    return float(np.mean(f)) if f else None


def run_events(r, fbmix=None):
    """-> list of (t0, {cand: (P vector, leaf F1)}) per basis-aligned event, and episodes."""
    leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
    eps = episodes(r["stim"], r["truth"])
    per = {}
    for name in CANDS:
        c = r["cands"][name]
        evs = r["events"][c["basis"]]
        rows = []
        tot = np.zeros(5)
        for i, (e, pe) in enumerate(zip(evs, c["per_event"])):
            if pe.get("groups") is not None:
                lf = leaf_f1_groups(pe["groups"], leaves)
            elif fbmix and name in fbmix:
                lf = leaf_f1_mix(fbmix[name][i]["groups"], leaves)
            else:
                lf = None
            P = np.array(pe["P"])
            tot += P
            rows.append({"t0": e["t0"], "P": P, "F": lf, "ep": next((k for k, x in enumerate(eps)
                                                                      if x["start"] <= e["t0"] <= x["end"]), None)})
        if not np.allclose(tot, c["pairs"]):
            raise RuntimeError(f"{r['run']} {name}: per-event pairs do not sum to the frozen total")
        per[name] = rows
    return per, eps, leaves


def pP(P):
    return P[0] / (P[0] + P[1]) if P[0] + P[1] else None


def f3(x):
    return "-" if x is None else f"{x:.3f}"


def matrix_shares(r):
    c = Counter()
    for m in r.get("matrix", []):
        for part in ("own", "other"):
            for k, v in m[part].items():
                c[k] += v
    n = sum(c.values())
    return {k: (c[k] / n if n else None) for k in ("1", "0", "NA:no-ack", "NA:in-alarm", "NA:absent")}


def untested(r, name):
    tr = r["readers"][name]["trace"]
    return sum(1 for t in tr if not t["tests"] or not t["tests"][0].get("accepted")) / len(tr) if tr else None, \
        sum(1 for t in tr if not t["tests"]) / len(tr) if tr else None


def main():
    topo = {v["run"]: v.get("topology") for v in json.load(open(NPRD / "valset.json"))}
    sc = {}
    for r in load(HERE / "runs.jsonl"):
        sc[r["run"]] = r
        sc[r["run"].replace("ip1p2", "ip1.2")] = r
    lost = {r["run"] for r in load(DIS) if r.get("early")}
    R = [r for r in load(HERE / "factor" / "rows.jsonl") if "error" not in r]
    err = [r["run"] for r in load(HERE / "factor" / "rows.jsonl") if "error" in r]
    ex = {r["run"]: r for r in load(DIAG / "explain" / "rows.jsonl") if "error" not in r}
    FBR = []
    for r in load(DIAG / "fb" / "rows.jsonl"):
        if "error" in r:
            continue
        e = ex[r["run"]]
        r = dict(r, matrix=e["matrix"], readers=e["readers"])
        FBR.append(r)
    keys = ("-A8-llong2-", "-C13-llong-", "-N1-hshift-", "-L9-sbnsb-", "-N4-hconc-", "-X3-hdepth-", "-hhier-")
    R = [r for r in R if any(k in r["run"] for k in keys)]
    a4rows = {x["run"]: x for x in diag.a4_rows()}
    EP = []                       # per event rows for pooling
    cellrows = defaultdict(list)
    for r in R + FBR:
        fbmix = None
        if r in FBR:
            fbmix = {n: [{"groups": t["groups"]} for t in r["readers"][n]["trace"]] for n in ("NPR-B", "NPR-A")}
        per, eps, leaves = run_events(r, fbmix)
        tp = topo.get(r["run"]) or ("split4l" if "-C13-" in r["run"] else None)
        shared = any(v["level"] != "leaf" for v in r["truth"].values())
        info = {"run": r["run"], "cell": cell_of(r["run"]), "seed": seed_col(r["rep"]), "topology": tp,
                "shared_upstream": shared, "n_leaves": len(leaves), "eps": eps, "per": per,
                "shares": matrix_shares(r), "untested": {n: untested(r, n) for n in ("NPR-B", "NPR-A")},
                "lost": r["run"] in lost, "table": r.get("table"), "no_frozen_row": r.get("no_frozen_row", False),
                "a4": a4rows.get(r["run"]), "fb": r in FBR, "scope": sc.get(r["run"], {}).get("status")}
        cellrows[(info["cell"], info["seed"])].append(info)
        for name, rows in per.items():
            for x in rows:
                ep = eps[x["ep"]] if x["ep"] is not None else None
                EP.append({"run": r["run"], "cell": info["cell"], "seed": info["seed"], "cand": name,
                           "topology": tp, "par": tp == "par", "shared": shared, "fb": info["fb"],
                           "ep": x["ep"], "dur": ep["dur"] if ep else "between", "sim": ep["sim"] if ep else "between",
                           "u": ep["u"] if ep else None, "d": ep["d"] if ep else None, "P": x["P"].tolist(),
                           "F": x["F"]})
    (HERE / "factor-episodes.jsonl").write_text("".join(json.dumps(x) + "\n" for x in EP))

    L = ["# Factor table: duration vs simultaneity vs parallel-leaf topology (POST-HOC: scope rule set by the user "
         "after the A.4 result; frozen A.4 table unchanged)\n"]
    allruns = {i["run"] for v in cellrows.values() for i in v}
    lr = sorted(allruns & lost)
    L.append(f"Client disconnects (standing rule): {len(lr)} of {len(allruns)} runs here had a client whose connection "
             f"ended early: {lr or 'none'}.\n")
    L.append(f"Few-runs notice: cells have 2-5 runs, seed columns 1-3 runs each; every number below is from few runs "
             f"(columns with fewer than {FEW} runs are marked *). Not a test; a description.\n")
    if err:
        L.append(f"Rows with an error (left out): {err}\n")
    L.append(__doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n")
    rd_ = HERE / "factor-reading.md"            # the one-line reading (written by hand after the numbers)
    if rd_.exists():
        L.append(rd_.read_text().strip() + "\n")

    # ---- per cell x seed
    L.append("## A. Per cell and seed\n")
    L.append("pair P / leaf F1 per candidate (all reads of the run). Events per episode: E1-0.5 events with t0 inside an "
             "episode, median [min-max]. 1 / 0 / NA: shares of matrix cells (own + other leaves; NA split no-ack / "
             "in-alarm / absent). Root not accepted: share of NPR-B reads where the root split was not accepted "
             "(not tested in brackets).\n")
    L.append("| cell | seed (runs) | scope | topology | shared upstream | leaves | episodes: dur / sim | NPR-B | NPR-A "
             "| SETS | events per episode | 1 / 0 / NA (no-ack, in-alarm, absent) | NPR-B root not accepted (not tested) |")
    L.append("|---" * 13 + "|")
    for (cell, seed), I in sorted(cellrows.items()):
        cands = []
        for name in CANDS:
            P = sum((np.array(x["P"]) for i in I for x in i["per"][name]), np.zeros(5))
            if name == "SETS-v1.1" and I[0]["fb"]:
                F = [i["a4"]["cands"][name]["score"]["levels"].get("leaf", [None] * 3)[2] for i in I if i["a4"]]
                F = [f for f in F if f is not None]
                fv = float(np.mean(F)) if F else None
            else:
                fs = [x["F"] for i in I for x in i["per"][name] if x["F"] is not None]
                fv = float(np.mean(fs)) if fs else None
            cands.append(f"{f3(pP(P))} / {f3(fv)}")
        epc = Counter((e["dur"], e["sim"]) for i in I for e in i["eps"])
        nev = [sum(1 for x in i["per"]["NPR-B"] if x["ep"] == k) for i in I for k in range(len(i["eps"]))]
        sh = {k: np.mean([i["shares"][k] for i in I if i["shares"][k] is not None]) for k in I[0]["shares"]}
        un = [i["untested"]["NPR-B"] for i in I if i["untested"]["NPR-B"][0] is not None]
        L.append(f"| {cell} | {seed} ({len(I)}){'*' if len(I) < FEW else ''} | {I[0]['scope']} | {I[0]['topology']} | "
                 f"{'yes' if I[0]['shared_upstream'] else 'no'} | {I[0]['n_leaves']} | "
                 + "; ".join(f"{d}, {s} x{n}" for (d, s), n in sorted(epc.items())) + " | " + " | ".join(cands)
                 + f" | {int(np.median(nev)) if nev else '-'} [{min(nev) if nev else '-'}-{max(nev) if nev else '-'}] | "
                 f"{sh['1']:.2f} / {sh['0']:.2f} / {sh['NA:no-ack']:.2f}, {sh['NA:in-alarm']:.2f}, {sh['NA:absent']:.2f} | "
                 f"{np.mean([u[0] for u in un]):.2f} ({np.mean([u[1] for u in un]):.2f}) |")
    L.append("")

    # ---- pooled by factor
    def pooled(sel, title):
        L.append(f"## {title}\n")
        L.append("Reads (events) grouped by the episode they fall in; pair P over the summed pair counts, leaf F1 the "
                 "mean over reads. Runs / episodes counted per group.\n")
        L.append("| topology | shared upstream | duration | simultaneity | candidate | pair P | leaf F1 | reads | episodes "
                 "| runs | cells |")
        L.append("|---" * 11 + "|")
        G = defaultdict(list)
        for x in EP:
            if sel(x):
                G[("par" if x["par"] else "hier/other", "yes" if x["shared"] else "no", x["dur"], x["sim"],
                   x["cand"])].append(x)
        for k in sorted(G):
            X = G[k]
            P = sum((np.array(x["P"]) for x in X), np.zeros(5))
            F = [x["F"] for x in X if x["F"] is not None]
            runs = {x["run"] for x in X}
            epi = {(x["run"], x["ep"]) for x in X if x["ep"] is not None}
            cells = sorted({x["cell"] for x in X})
            L.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {k[4]} | {f3(pP(P))} | "
                     f"{f3(float(np.mean(F)) if F else None)} | {len(X)} | {len(epi)} | {len(runs)}"
                     f"{'*' if len(runs) < FEW else ''} | {', '.join(c.replace('v4-', '').replace('v3-', '') for c in cells[:6])}"
                     f"{' ...' if len(cells) > 6 else ''} |")
        L.append("")
    pooled(lambda x: True, "B. Pooled by topology x duration x simultaneity (all factor cells and FB cells)")
    pooled(lambda x: "-A8-" in x["run"] or "-C13-" in x["run"], "C. A8 llong2 and v3 C13 llong split by episode "
                                                               "duration (the user's check)")

    # ---- C': A8 / C13 by duration x u
    L.append("## D. A8 llong2 and v3 C13 llong by duration and u (NPR-B, NPR-A, SETS)\n")
    L.append("| cell | duration | u | candidate | pair P | leaf F1 | reads | episodes | runs |")
    L.append("|---" * 9 + "|")
    G = defaultdict(list)
    for x in EP:
        if ("-A8-" in x["run"] or "-C13-" in x["run"]) and x["ep"] is not None:
            G[(x["cell"], x["dur"], x["u"], x["cand"])].append(x)
    for k in sorted(G, key=lambda k: (k[0], k[1], k[2] or 0, k[3])):
        X = G[k]
        P = sum((np.array(x["P"]) for x in X), np.zeros(5))
        F = [x["F"] for x in X if x["F"] is not None]
        L.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {f3(pP(P))} | {f3(float(np.mean(F)) if F else None)} | "
                 f"{len(X)} | {len({(x['run'], x['ep']) for x in X})} | {len({x['run'] for x in X})} |")
    L.append("")

    # ---- E: FB by level
    L.append("## E. FB-LOAD by level and FB-CROSS (out of scope; d 30 s, all 4 leaves at once, par)\n")
    L.append("| cell | u | candidate | pair P | leaf F1 (NPR from the read trace) | reads | episodes | runs |")
    L.append("|---" * 8 + "|")
    G = defaultdict(list)
    for x in EP:
        if x["fb"] and x["ep"] is not None:
            G[(x["cell"].rsplit("-", 1)[0], x["u"], x["cand"])].append(x)
    for k in sorted(G, key=lambda k: (k[0], k[1] or 0, k[2])):
        X = G[k]
        P = sum((np.array(x["P"]) for x in X), np.zeros(5))
        F = [x["F"] for x in X if x["F"] is not None]
        L.append(f"| {k[0]} | {k[1]} | {k[2]} | {f3(pP(P))} | {f3(float(np.mean(F)) if F else None)} | {len(X)} | "
                 f"{len({(x['run'], x['ep']) for x in X})} | {len({x['run'] for x in X})} |")
    L.append("")
    (HERE / "factor-table.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
