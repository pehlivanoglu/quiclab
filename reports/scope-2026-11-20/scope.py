#!/usr/bin/env python3
"""Scope classification v3 (user decision 2026-11-20, POST-HOC: made after the A.4 result and the factor table, which
is its stated reason). From the scenario plan only (v3-plan.json, v3-stimuli.csv, scenario.yaml); no run output read.

    scope.py classify   -> runs.jsonl, cells.md        (v1 / v2 outputs: scratchpad, scope-v2/)

Rule (replaces the d <= 10 s rule of v1 / v2):
  - duration: no limit;
  - level: u <= 1.3 in scope; 1.3 < u <= 1.5 "stress"; u > 1.5 "beyond range" (2.0, 2.5); both "over level";
  - "always congested together": the run has >= 2 leaves with no shared upstream bottleneck (no non-leaf egress
    whose link is shaped, i.e. C_e < 1000 Mb/s) and every episode of its plan hits every leaf (episode = planned
    windows that overlap); not part of the main tests (a stated limitation, reported with its numbers). Flagged
    (not decided) when every episode hits every leaf but some leaves' windows only partly overlap (start or end more
    than LAG_TOL_S apart);
  - kept from v2: loss stimuli = "impairment"; no stimulus = "calm"; tcp, join and the L11 salvo files in scope
    (tcp has no u level: in scope; its achieved window-mean load is kept).
Per run, first match: calm / impairment / always together / over level (every stimulus over level) / mixed (in-level
and over-level stimuli) / in. runs.jsonl keeps every stimulus (window, status, tags) and the run's episodes.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNS = ROOT / ".runs"
CAMPAIGNS = {"v3": "2026-11-14_1818_v3", "K1": "2026-11-16_0105_v4-K1", "K2": "2026-11-16_0105_v4-K2",
             "K3": "2026-11-16_0105_v4-K3", "rerun": "2026-11-19_2030_v4-rerun"}
U_IN, U_STRESS = 1.3, 1.5        # (P) user 2026-11-20 (revised rule)
UNSHAPED_MBPS = 1000.0           # plan value of an unshaped (non-bottleneck) link
LAG_TOL_S = 1.0                  # (proposed) windows of one episode starting / ending further apart: flagged
NOT_LOAD = {"bg", "join", "leave", "pause"}          # background and client events: not stimuli
# "bursts" / "link" / "flow" are how plans write surges, capacity drops and tcp stimuli (the csv rows); "ppbp" is
# background (bgbursty) traffic; "salvo" is L11's short-TCP files
IMPL = {"surge", "persist", "salvo", "bursts", "link", "flow", "ppbp"}
WITHHELD = ("L3", "L4", "L5", "L6")
VALSET = ROOT / "reports" / "npr-2026-11-17" / "valset.json"
STATUSES = ("in", "together", "over", "mixed", "impairment", "calm")
LABEL = {"in": "in scope", "together": "always congested together", "over": "over level", "mixed": "mixed",
         "impairment": "impairment", "calm": "calm"}


def stim_status(r):
    kind = r["kind"]
    u = float(r["u_nominal"]) if r["u_nominal"] else None
    if kind == "loss":
        return "impairment", []
    if u is None:
        return "in", ["tcp" if kind == "tcp" else kind]
    tags = ["join"] if kind == "join" else []
    if u > U_STRESS:
        return "over", tags + ["beyond"]
    if u > U_IN:
        return "over", tags + ["stress"]
    return "in", tags


def cell_of(name):
    return name.rsplit("-r", 1)[0]


def structure(plan):
    eg = plan["egress"]
    sets = {n: frozenset(e["clients"]) for n, e in eg.items()}
    leaves = {n: s for n, s in sets.items() if not any(o < s for m, o in sets.items() if m != n)}
    shared = any(eg[n]["C_e_mbps"] < UNSHAPED_MBPS for n in sets if n not in leaves)
    return leaves, sets, shared


def episodes(stims, leaves, sets):
    S = sorted((s for s in stims if s["status"] != "impairment" and s["kind"] != "salvo"), key=lambda s: s["start"])
    eps = []
    for s in S:
        if eps and s["start"] < eps[-1]["end"] - 1e-6:
            eps[-1]["end"] = max(eps[-1]["end"], s["end"])
            eps[-1]["rows"].append(s)
        else:
            eps.append({"start": s["start"], "end": s["end"], "rows": [s]})
    out = []
    for e in eps:
        on = set()
        for s in e["rows"]:
            t = s["target"]
            mem = sets.get(t) if t in sets else frozenset().union(*leaves.values())
            on |= {n for n, m in leaves.items() if m <= mem}
        st = [s["start"] for s in e["rows"]]
        en = [s["end"] for s in e["rows"]]
        out.append({"start": e["start"], "end": e["end"], "leaves_on": sorted(on), "all": on == set(leaves),
                    "staggered": (max(st) - min(st) > LAG_TOL_S or max(en) - min(en) > LAG_TOL_S)
                    and len(e["rows"]) > 1})
    return out


def classify():
    val = {}
    if VALSET.exists():
        for r in json.load(open(VALSET)):
            val[r["run"].replace("ip1.2", "ip1p2")] = r["table"]
    rows = []
    for short, camp in CAMPAIGNS.items():
        d = RUNS / camp
        for rd in sorted(p for p in d.iterdir() if p.is_dir() and (p / "v3-checks.json").exists()):
            plan = json.loads((rd / "v3-plan.json").read_text())
            leaves, sets, shared = structure(plan)
            f = rd / "v3-stimuli.csv"
            st = list(csv.DictReader(open(f))) if f.exists() else []
            stims = []
            for x in st:
                s, tags = stim_status(x)
                stims.append({"start": float(x["start"]), "end": float(x["end"]), "kind": x["kind"],
                              "target": x["target"], "u": x["u_nominal"], "d": x["d"],
                              "total_load": x["total_load"], "status": s, "tags": tags})
            ev = yaml.safe_load(open(rd / "scenario.yaml")).get("events") or []
            for e in ev:
                if e.get("type") == "salvo":
                    stims.append({"start": e["at_s"], "end": e["at_s"] + e["duration_s"], "kind": "salvo",
                                  "target": e.get("route"), "u": "", "d": "", "total_load": None, "status": "in",
                                  "tags": ["salvo"]})
            extra = sorted({e.get("type") for e in ev} - NOT_LOAD - IMPL)
            eps = episodes(stims, leaves, sets)
            c = Counter(s["status"] for s in stims)
            together = len(leaves) >= 2 and not shared and bool(eps) and all(e["all"] for e in eps)
            flag = []
            if together and any(e["staggered"] for e in eps):
                flag.append(f"every episode hits every leaf, but some windows start / end > {LAG_TOL_S:g} s apart")
            status = ("calm" if not stims else "impairment" if c["impairment"] and not (c["in"] or c["over"]) else
                      "together" if together else "over" if c["over"] and not c["in"] else
                      "mixed" if c["over"] and c["in"] else "in")
            joint = sum(1 for e in eps if e["all"] and len(e["leaves_on"]) >= 2)
            rows.append({"campaign": short, "run": rd.name, "cell": cell_of(rd.name), "block": rd.name.split("-")[1],
                         "status": status, "topology": plan["topology"], "n_leaves": len(leaves),
                         "shared_upstream": shared, "n_episodes": len(eps), "n_joint_all_leaves": joint,
                         "n_in": c["in"], "n_over": c["over"], "n_impairment": c["impairment"],
                         "tags": sorted({t for s in stims for t in s["tags"]}), "flag": flag,
                         "unlisted_events": extra, "stimuli": stims,
                         "episodes": [{k: e[k] for k in ("start", "end", "leaves_on", "staggered")} for e in eps],
                         "valset": val.get(rd.name) if short != "v3" else None})
    (HERE / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    by = defaultdict(list)
    for r in rows:
        by[(r["campaign"], r["cell"])].append(r)
    L = ["# Scope classification v3 (user 2026-11-20, POST-HOC: decided after the A.4 result and the factor table, "
         "the stated reason; plan only)\n",
         "Rule: scope.py docstring. Duration free; u <= 1.3 in, 1.3 < u <= 1.5 stress, > 1.5 beyond range (both "
         "\"over level\"); \"always congested together\" = >= 2 leaves, no shaped upstream link, every planned episode "
         "hits every leaf (a stated limitation, not in the main tests); impairment (loss) and calm their own "
         "categories; tcp / join / salvo in scope.\n"]
    tot = Counter((r["campaign"], r["status"]) for r in rows)
    L.append("| campaign | runs | " + " | ".join(LABEL[s] for s in STATUSES) + " | flagged |")
    L.append("|---" * (len(STATUSES) + 3) + "|")
    for short in CAMPAIGNS:
        R = [r for r in rows if r["campaign"] == short]
        L.append(f"| {short} | {len(R)} | " + " | ".join(str(tot[(short, s)]) for s in STATUSES)
                 + f" | {sum(1 for r in R if r['flag'])} |")
    L.append(f"| all | {len(rows)} | " + " | ".join(str(sum(1 for r in rows if r['status'] == s)) for s in STATUSES)
             + f" | {sum(1 for r in rows if r['flag'])} |")
    L.append("")
    fl = [r for r in rows if r["flag"]]
    L.append("## Flagged (\"always congested together\" ambiguous from the plan; not decided)\n")
    L.append("\n".join(f"- {r['campaign']} {r['run']}{' (unseen L3-L6)' if r['block'] in WITHHELD else ''}: "
                       f"{'; '.join(r['flag'])}" for r in fl) if fl else "none")
    L.append("")
    unl = sorted({(r["run"], tuple(r["unlisted_events"])) for r in rows if r["unlisted_events"]})
    if unl:
        L.append(f"Runs with other scenario.yaml load events (not classified): {unl}\n")
    for st_ in ("together", "over", "mixed", "impairment"):
        L.append(f"## {LABEL[st_]} cells\n")
        L.append("| campaign | cell | runs | status of runs | validation table | topology | leaves | shared upstream | "
                 "episodes (all leaves) | tags |")
        L.append("|---" * 10 + "|")
        for (short, c), S in sorted(by.items()):
            if not any(r["status"] == st_ for r in S):
                continue
            tabs = Counter(r["valset"] for r in S if r["valset"])
            L.append(f"| {short} | {c}{' (unseen L3-L6)' if S[0]['block'] in WITHHELD else ''} | {len(S)} | "
                     f"{dict(Counter(r['status'] for r in S))} | {dict(tabs) if tabs else '-'} | {S[0]['topology']} | "
                     f"{S[0]['n_leaves']} | {'yes' if S[0]['shared_upstream'] else 'no'} | {S[0]['n_episodes']} "
                     f"({S[0]['n_joint_all_leaves']}) | {', '.join(S[0]['tags']) or '-'} |")
        L.append("")
    L.append("## Parallel-leaf cells (no shaped upstream link, >= 2 leaves) by share of episodes hitting every leaf\n")
    L.append("| campaign | cell | runs | status | episodes | all-leaf episodes (share) |")
    L.append("|---|---|---|---|---|---|")
    for (short, c), S in sorted(by.items()):
        r = S[0]
        if r["n_leaves"] >= 2 and not r["shared_upstream"] and r["n_episodes"]:
            L.append(f"| {short} | {c}{' (unseen L3-L6)' if r['block'] in WITHHELD else ''} | {len(S)} | "
                     f"{dict(Counter(x['status'] for x in S))} | {r['n_episodes']} | {r['n_joint_all_leaves']} "
                     f"({r['n_joint_all_leaves'] / r['n_episodes']:.2f}) |")
    L.append("")
    (HERE / "cells.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(classify() if sys.argv[1:2] == ["classify"] else (print(__doc__) or 2))
