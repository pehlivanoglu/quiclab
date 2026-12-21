#!/usr/bin/env python3
"""Scorer for the Hayes et al. simulation topology (T-HAYES, block L7 hycombo; Hayes et al. ToN 2020 Fig. 3 / LCN 2014
Fig. 4). The true groups overlap (each client crosses several links), so the partition scorer does not apply.

Truth per event (the plan rule of the grouping rows): the planned stimulus whose window covers the event start
(start <= t0 <= end + 0.5 s, v3-stimuli.csv) names one link; S = the clients whose path crosses that link
(v3-plan.json egress). Events covered by no stimulus have no shared bottleneck (S empty).
Read at every event close (the partition each method reports after that event):
  (a) Hayes et al. pairwise decision measures (ToN 2020, section VI-B): over all client pairs and events,
      positive = pair in S and grouped; false negative = pair in S, not grouped; negative = pair not both in S, not
      grouped; false positive = pair not both in S, grouped. recall = P / (P + FN), specificity = N / (N + FP),
      F1 = 2P / (2P + FP + FN). Reported for the events with a stimulus and for all events.
  (b) set held: share of the stimulus events at which the method has a group equal to S exactly.
  (c) links held: of the 7 link sets, how many the method holds exactly at least once (V4:229).
  (d) source pairs: share of events at which each source's two flows (gXa, gXb; they share every link) are in one
      group, averaged over the 4 sources.
Methods: ours (grouping v2 S on the event list), HDBSCAN marks (main, single), HDBSCAN + delay (Q1, Q2, Q3).
Reading only.
"""
from __future__ import annotations

import csv
import json
import pickle
import sys
from itertools import combinations
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent), str(P1)]
A = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/hdb")
NAMES = {"v2": "ours (grouping v2, S)", "hdb_main": "HDBSCAN marks", "hdb_single": "HDBSCAN marks, single",
         "hdb_q1": "Q1 marks + delay", "hdb_q2": "Q2 marks + delay, single", "hdb_q3": "Q3 delay only"}


def partitions(it):
    import grouping_v2s as V2S
    d = pickle.loads(Path(it["cache"]).read_bytes())
    res, _ = V2S.read_marks(d["clients"], d["marks"])
    out = {"v2": [[set(g) for g in gs if len(g) >= 2] for gs, _p in res]}
    for key, f, vs in (("hdb", A / "parts" / "lit" / f"{it['run']}.json", ("main", "single")),
                       ("hdb", A / "q" / "parts" / "lit" / f"{it['run']}.json", ("q1", "q2", "q3"))):
        if not f.exists():
            continue
        p = json.loads(f.read_text())
        for v in vs:
            per = []
            for part in p["parts"][v]:
                by = {}
                for c, l in part.items():
                    if l >= 0:
                        by.setdefault(l, set()).add(c)
                per.append([g for g in by.values() if len(g) >= 2])
            out[f"{key}_{v}"] = per
    return d, out


def truth(rd, events):
    plan = json.loads((rd / "v3-plan.json").read_text())
    link_cl = {k: frozenset(e["clients"]) for k, e in plan["egress"].items()}
    stim = [(float(r["start"]), float(r["end"]), r["target"]) for r in csv.DictReader(open(rd / "v3-stimuli.csv"))]
    S = []
    for t0, _t1, _n in events:
        hit = [tg for s, e, tg in stim if s <= t0 <= e + 0.5]
        S.append((hit[0], link_cl[hit[0]]) if hit else (None, frozenset()))
    return S, {k: v for k, v in link_cl.items() if not k.endswith("-out")}


def score_run(it):
    d, parts = partitions(it)
    return score_partitions(it, d, parts)


def score_partitions(it, d, parts):
    clients = d["clients"]
    S, links = truth(Path(it["path"]), d["events"])
    pairs = list(combinations(sorted(clients), 2))
    srcs = sorted({c[:-1] for c in clients})
    out = {"run": it["run"], "events": len(S), "stim_events": sum(1 for l, _ in S if l)}
    for m, per in parts.items():
        cnt = {"all": [0, 0, 0, 0], "stim": [0, 0, 0, 0]}          # P, FN, N, FP
        held, held_links, srcp = 0, set(), []
        for e, (link, s) in enumerate(S):
            gid = {c: k for k, g in enumerate(per[e]) for c in g}
            for a, b in pairs:
                together = a in gid and gid.get(a) == gid.get(b)
                pos = a in s and b in s
                k = (0 if together else 1) if pos else (3 if together else 2)
                cnt["all"][k] += 1
                if link:
                    cnt["stim"][k] += 1
            if link:
                if any(g == set(s) for g in per[e]):
                    held += 1
                    held_links.add(link)
            srcp.append(np.mean([1.0 if (f"{x}a" in gid and gid.get(f"{x}a") == gid.get(f"{x}b")) else 0.0 for x in srcs]))
        r = {}
        for k, (P, FN, N, FP) in cnt.items():
            r[k] = {"recall": P / max(P + FN, 1), "specificity": N / max(N + FP, 1), "F1": 2 * P / max(2 * P + FP + FN, 1)}
        r["set_held"] = held / max(out["stim_events"], 1)
        r["links_held"] = len(held_links)
        r["links"] = len(links)
        r["source_pairs"] = float(np.mean(srcp)) if srcp else None
        out[m] = r
    return out


def main():
    its = [json.loads(x) for x in (A / "items-lit.jsonl").read_text().splitlines() if "-L7-" in x]
    res = [score_run(it) for it in its]
    (A / "lit" / "hayes-scores.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))
    ms = [m for m in NAMES if m in res[0]]
    T = ["## Hayes et al. simulation topology (T-HAYES, block L7, 6 runs)", "",
         "Scorer R/hdb/hayes_score.py: truth per event = the clients crossing the planned stimulus link (overlapping sets); "
         "Hayes et al. pairwise measures at every event close; set held = the method has a group equal to that set.", "",
         "| method | recall (stim.) | specificity (stim.) | F1 (stim.) | F1 (all events) | set held | links held of 7 (mean per run) | source pairs together |",
         "|---|---|---|---|---|---|---|---|"]
    for m in ms:
        f = lambda k1, k2=None: np.mean([r[m][k1][k2] if k2 else r[m][k1] for r in res])  # noqa: E731
        T.append(f"| {NAMES[m]} | {f('stim', 'recall'):.3f} | {f('stim', 'specificity'):.3f} | {f('stim', 'F1'):.3f} | "
                 f"{f('all', 'F1'):.3f} | {f('set_held'):.3f} | {f('links_held'):.1f} | {f('source_pairs'):.3f} |")
    T += ["", "Per run (F1 stimulus events / set held):", "", "| run | events | " + " | ".join(NAMES[m] for m in ms) + " |",
          "|---|---|" + "---|" * len(ms)]
    for r in res:
        T.append(f"| {r['run']} | {r['events']} ({r['stim_events']}) | " +
                 " | ".join(f"{r[m]['stim']['F1']:.2f} / {r[m]['set_held']:.2f}" for m in ms) + " |")
    (A / "lit" / "hayes.md").write_text("\n".join(T) + "\n")
    print("\n".join(T))


if __name__ == "__main__":
    main()
