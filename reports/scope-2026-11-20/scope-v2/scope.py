#!/usr/bin/env python3
"""Scope classification (user decision 2026-11-20, made after the A.4 result): in scope = every planned stimulus has
d <= 10 s and u <= 1.3. From the scenario plan only (v3-stimuli.csv per run, scenario.yaml); no run output read.

    scope.py classify   -> runs.jsonl, cells.md

v2 (user 2026-11-20, decisions on what the rule did not decide; made without seeing those cells' scores):
  - tcp stimuli: in when d <= 10 s, else out; no u level, so the achieved load is reported next to them
    (total_load of v3-stimuli.csv = mean arriving load / C over the stimulus window; a peak is not in the rows).
  - short-TCP salvos (L11 sshortrfc, scenario.yaml "salvo", no csv rows): each file lasts milliseconds -> in;
    the salvo envelope is the whole run (300 s); this reading of "the stimulus lasts" is noted, not hidden.
  - loss stimuli: own category "impairment" (impairment without congestion), neither in nor out.
  - join stimuli: in (the 40 s is the joined client's stay).
  - u > 1.3 bursts of any length (sstress u = 2.0, 0.2-0.5 / 2 / 5 s): out by the rule; tagged "stress".
  - smild episodes with d in (10, 20]: out by the rule; tagged "smild-long" (no stretch of the 10 s limit).
  - no stimulus: "calm" (false-alarm rates).
Per run: in / out / mixed (in and out stimuli) / impairment / calm. Each stimulus is kept in runs.jsonl with its
window and status so mixed runs can be split by episode where rows allow.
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
D_MAX, U_MAX = 10.0, 1.3        # (P) user 2026-11-20
NOT_LOAD = {"bg", "join", "leave", "pause"}          # background and client events: not stimuli
# "bursts" / "link" / "flow" are how plans write surges, capacity drops and tcp stimuli (the csv rows); "ppbp" is
# background (bgbursty) traffic
WITHHELD = ("L3", "L4", "L5", "L6")
VALSET = ROOT / "reports" / "npr-2026-11-17" / "valset.json"
STATUSES = ("in", "out", "mixed", "impairment", "calm")


def stim_status(r, rtype):
    """-> (status, tags, text) for one planned stimulus."""
    kind = r["kind"]
    d = float(r["d"]) if r["d"] else None
    u = float(r["u_nominal"]) if r["u_nominal"] else None
    load = r.get("total_load") or None
    if kind == "loss":
        return "impairment", [], f"loss d {d}"
    if kind == "tcp" or (u is None and kind != "join"):
        s = "in" if d is not None and d <= D_MAX else "out"
        return s, ["tcp"], f"tcp d {d} achieved load {load}"
    if kind == "join":
        return "in", ["join"], f"join u {u} stay {d}"
    tags = []
    if u > U_MAX:
        tags.append("stress")
    if rtype == "smild" and d is not None and d > D_MAX:
        tags.append("smild-long")
    s = "out" if (d is not None and d > D_MAX) or u > U_MAX else "in"
    return s, tags, f"{kind} u {u} d {d}"


def cell_of(name):
    return name.rsplit("-r", 1)[0]


def classify():
    val = {}
    if VALSET.exists():
        for r in json.load(open(VALSET)):
            val[r["run"].replace("ip1.2", "ip1p2")] = r["table"]
    rows = []
    for short, camp in CAMPAIGNS.items():
        d = RUNS / camp
        for rd in sorted(p for p in d.iterdir() if p.is_dir() and (p / "v3-checks.json").exists()):
            rtype = rd.name.split("-")[2]
            f = rd / "v3-stimuli.csv"
            st = list(csv.DictReader(open(f))) if f.exists() else []
            stims = []
            for x in st:
                s, tags, w = stim_status(x, rtype)
                stims.append({"start": float(x["start"]), "end": float(x["end"]), "kind": x["kind"],
                              "target": x["target"], "u": x["u_nominal"], "d": x["d"],
                              "total_load": x["total_load"], "status": s, "tags": tags, "text": w})
            ev = yaml.safe_load(open(rd / "scenario.yaml")).get("events") or []
            for e in ev:
                if e.get("type") == "salvo":
                    stims.append({"start": e["at_s"], "end": e["at_s"] + e["duration_s"], "kind": "salvo",
                                  "target": e.get("route"), "u": "", "d": "", "total_load": None, "status": "in",
                                  "tags": ["salvo"], "text": f"salvo: {len(e['flows'])} files of ms each, envelope "
                                                            f"{e['duration_s']} s"})
            extra = sorted({e.get("type") for e in ev} - NOT_LOAD - {"surge", "persist", "salvo", "bursts", "link", "flow", "ppbp"})
            c = Counter(s["status"] for s in stims)
            status = ("calm" if not stims else "mixed" if c["in"] and c["out"] else "in" if c["in"] else
                      "out" if c["out"] else "impairment")
            rows.append({"campaign": short, "run": rd.name, "cell": cell_of(rd.name), "block": rd.name.split("-")[1],
                         "status": status, "n_in": c["in"], "n_out": c["out"], "n_impairment": c["impairment"],
                         "tags": sorted({t for s in stims for t in s["tags"]}),
                         "also_impairment": bool(c["impairment"] and status != "impairment"),
                         "unlisted_events": extra, "stimuli": stims,
                         "valset": val.get(rd.name) if short != "v3" else None})
    (HERE / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    by = defaultdict(list)
    for r in rows:
        by[(r["campaign"], r["cell"])].append(r)
    L = ["# Scope classification v2 (user 2026-11-20, decided after the A.4 result; plan only)\n",
         f"Rule: in scope = d <= {D_MAX:g} s and u <= {U_MAX:g} for the stimulus. v2 adds the user's decisions on the "
         "stimuli the rule did not decide (scope.py docstring): tcp in when d <= 10 s; salvo files in; join in; loss = "
         "impairment (own column); u > 1.3 out (tag stress); smild d > 10 s out (tag smild-long); no stimulus = calm.\n"]
    tot = Counter((r["campaign"], r["status"]) for r in rows)
    L.append("| campaign | runs | " + " | ".join(STATUSES) + " | runs with tcp / salvo / join / stress / smild-long |")
    L.append("|---" * (len(STATUSES) + 3) + "|")
    for short in CAMPAIGNS:
        R = [r for r in rows if r["campaign"] == short]
        tg = [sum(1 for r in R if t in r["tags"]) for t in ("tcp", "salvo", "join", "stress", "smild-long")]
        L.append(f"| {short} | {len(R)} | " + " | ".join(str(tot[(short, s)]) for s in STATUSES)
                 + " | " + " / ".join(map(str, tg)) + " |")
    R = rows
    L.append(f"| all | {len(R)} | " + " | ".join(str(sum(1 for r in R if r['status'] == s)) for s in STATUSES)
             + " | " + " / ".join(str(sum(1 for r in R if t in r["tags"])) for t in
                                  ("tcp", "salvo", "join", "stress", "smild-long")) + " |")
    L.append("")
    both = [r["run"] for r in rows if r["also_impairment"]]
    L.append(f"Runs with a loss stimulus next to other stimuli: {both or 'none'}.\n")
    unl = sorted({(r["run"], tuple(r["unlisted_events"])) for r in rows if r["unlisted_events"]})
    if unl:
        L.append(f"Runs with other scenario.yaml load events not in v3-stimuli.csv (not classified): {unl}\n")
    L.append("Salvo note: L11 sshortrfc is classified in because each file lasts milliseconds (the plan scores it like "
             "CALM, no stimulus window); its envelope is the whole 300 s run. The achieved load of a salvo is not in "
             "the rows. tcp: the achieved load is the window mean (total_load), not a peak.\n")
    for title, keep in (("Out-of-scope and mixed cells", lambda S: any(r["status"] in ("out", "mixed") for r in S)),
                        ("Impairment cells (loss, own column)", lambda S: any(r["status"] == "impairment" for r in S)),
                        ("Cells decided by the v2 notes (tcp, salvo, join)",
                         lambda S: any(t in S[0]["tags"] for t in ("tcp", "salvo", "join"))),
                        ("Calm cells", lambda S: all(r["status"] == "calm" for r in S))):
        L.append(f"## {title}\n")
        L.append("| campaign | cell | runs | status of runs | validation table | in / out / impairment stimuli (first "
                 "run) | tags | out stimuli / notes |")
        L.append("|---|---|---|---|---|---|---|---|")
        for (short, c), S in sorted(by.items()):
            if not keep(S):
                continue
            tabs = Counter(r["valset"] for r in S if r["valset"])
            what = sorted({s["text"] for r in S for s in r["stimuli"]
                           if s["status"] == "out" or set(s["tags"]) & {"tcp", "salvo", "join"}})
            if any("tcp" in r["tags"] for r in S):
                ld = [float(s["total_load"]) for r in S for s in r["stimuli"] if "tcp" in s["tags"] and s["total_load"]]
                what = [f"tcp achieved load (window mean) {min(ld):.3f}-{max(ld):.3f}, d 5 / 10 s"] if ld else what
            L.append(f"| {short} | {c}{' (unseen L3-L6)' if S[0]['block'] in WITHHELD else ''} | {len(S)} | "
                     f"{dict(Counter(r['status'] for r in S))} | {dict(tabs) if tabs else '-'} | "
                     f"{S[0]['n_in']} / {S[0]['n_out']} / {S[0]['n_impairment']} | {', '.join(S[0]['tags']) or '-'} | "
                     f"{'; '.join(what[:5])}{' ...' if len(what) > 5 else ''} |")
        L.append("")
    n_in_cells = sum(1 for S in by.values() if all(r["status"] == "in" for r in S))
    L.append(f"In-scope cells (every run in): {n_in_cells} of {len(by)} campaign x cell entries; full list in "
             "runs.jsonl (per stimulus: window, status, tags).\n")
    (HERE / "cells.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:14]))
    return 0


if __name__ == "__main__":
    sys.exit(classify() if sys.argv[1:2] == ["classify"] else (print(__doc__) or 2))
