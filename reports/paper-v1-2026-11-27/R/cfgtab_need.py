#!/usr/bin/env python3
"""What the per-configuration table (task 2026-12-01 'ADDITION') can take from existing scores, and what still needs
scoring. Reading only.

Runs: the proposed lists of part A (R/lists-proposal.csv: rule D, rule G) and the paper's simulation configurations
(the 34 simulation grouping lists, analysis-cache simgv/build.jsonl; plus the 6 C2 L50 / L100 / uneven 300-client
configurations if they enter).
Existing scores:
  detection ours, event runs   analysis-cache f6/rows.jsonl (F6/paper_score.py rows, frozen n = 6): main + K6 + B4
  detection ours, calm runs    F6/calm.jsonl
  detection baselines          detpass-2026-11-21/rows/rows.jsonl (GCC, BBR drop, RFC 8382 test spans; 546 list) ->
                               scored by paper_score only where both exist
  grouping, emulation          analysis-cache s2c/rows-emu-end.jsonl (ours, DCW, Hayes, RFC 8382, FlowBot, trivial rows;
                               184 + K6 E2 / E3)
  grouping, simulation         analysis-cache fbr/rows-simbase.jsonl (ours, FlowBot, trivial rows; 34 runs)

    cfgtab_need.py   -> R/cfgtab-need.md
"""
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = P1.parent
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402


def jl(p):
    return [json.loads(x) for x in open(p) if x.strip() and '"error"' not in x[:300]] if Path(p).exists() else []


def bare(n):
    return re.sub(r"^HO-K\d-", "", n)


def main():
    P = list(csv.DictReader(open(HERE / "lists-final.csv")))
    f6 = {(r["campaign"], r["run"]) for r in jl(CR / "f6" / "rows.jsonl")}
    calm = {(r["campaign"], r["run"]) for r in jl(P1 / "F6" / "calm.jsonl")}
    dp = {r["run"] for r in jl(REP / "detpass-2026-11-21" / "rows" / "rows.jsonl")}
    g_emu = {bare(r["run"]): set(r["methods"]) for r in jl(CR / "s2c" / "rows-emu-end.jsonl")}
    g_sim = {r["run"]: set(r["methods"]) for r in jl(CR / "fbr" / "rows-simbase.jsonl")}
    need = defaultdict(list)
    cfgs = defaultdict(lambda: defaultdict(set))
    for r in P:
        k, run, c = (r["campaign"], r["run"]), r["run"], CF.cfg_of(r["run"])
        if r["D"] == "True":
            calm_only = r["calm_row_only"] == "True" and k not in f6      # runs with event rows (e.g. random loss) use them
            if calm_only:
                if k not in calm:
                    need["detection ours, calm row (F6 calm pass)"].append(r)
            else:
                if k not in f6:
                    need["detection ours, event rows (step-B truth row + spans + paper_score)"].append(r)
                if run not in dp:
                    need["detection baselines GCC / BBR drop / RFC 8382 (detector pass + paper_score)"].append(r)
        if r["G"] == "True":
            m = g_emu.get(bare(run), set())
            if "v2" not in m:
                need["grouping ours, emulation (event list build + rows)"].append(r)
            if not {"dcw", "hayes", "rfc8382"} <= m:
                need["grouping baselines DCW / Hayes / RFC 8382, emulation (window labels + rows)"].append(r)
            if not {"fb02", "fb04"} & m:
                need["grouping FlowBot, emulation (export + stage 1 + clustering)"].append(r)
    sim = [json.loads(x) for x in open(CR / "simgv" / "build.jsonl") if '"error"' not in x]
    for m in sim:
        have = g_sim.get(m["run"], set())
        r = {"run": m["run"], "campaign": m["set"], "hours": 0, "family": m["set"]}
        if "v2" not in have:
            need["grouping ours, simulation"].append(r)
        need["grouping baselines DCW / Hayes / RFC 8382, simulation (not in any existing row; S2D: ours and FlowBot only at scale)"].append(r)
    c2 = ["sim-C-C2-L100-n300-codel", "sim-C-C2-L100-n300-pfifo", "sim-C-C2-L50-n300-codel", "sim-C-C2-L50-n300-pfifo",
          "sim-C-C2-uneven-n300-codel", "sim-C-C2-uneven-n300-pfifo"]
    for c in c2:
        for rep in (1, 2):
            need["simulation C2 L50 / L100 / uneven 300 (if in scope): event list build + rows, ours and FlowBot"].append(
                {"run": f"{c}-r{rep}", "campaign": "quic-C2", "hours": 0, "family": "simulation 300"})
    L = ["# Per-configuration table: what exists, what still needs scoring (reading only)", "",
         "Sources: R/cfgtab_need.py docstring. Runs of the proposed lists D and G (part A) and the paper's simulation lists.", "",
         "| item | runs | configurations | families (runs) |", "|---|---|---|---|"]
    for k, rs in need.items():
        fam = defaultdict(int)
        for r in rs:
            fam[r["family"]] += 1
        L.append(f"| {k} | {len(rs)} | {len({CF.cfg_of(r['run']) for r in rs})} | " +
                 ", ".join(f"{f} ({n})" for f, n in sorted(fam.items(), key=lambda kv: -kv[1])) + " |")
    (HERE / "cfgtab-need.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
