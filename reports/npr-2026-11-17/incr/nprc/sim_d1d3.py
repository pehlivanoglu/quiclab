#!/usr/bin/env python3
"""B2(c): what D3 marks differently from D1 in L10 and uneven (stage C; input: the detector's F1 from qdelay-ticks.npz).
Labels for scoring: a client is 'member-hot' when a plan window of its leaf contains the event's t0 (+ 0.5 s);
split by whether its leaf has an alarming client in the event; 'upstream hot only' when only an 'up' window
contains t0 (every client is behind the up link); otherwise 'calm'."""
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import dm_sim as DS  # noqa: E402
import sim_groups as SG  # noqa: E402

ROOT = HERE.parents[3]
LABS = ("member-hot, leaf alarming", "member-hot, leaf not alarming", "upstream ('up') hot only", "calm")
L = ["# B2(c): D1 against D3 marks in L10 and uneven (2026-11-22, PROVISIONAL)\n", __doc__.split("\n", 1)[1] + "\n"]
for rd in sorted(p.parent for p in (ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz")):
    rd = rd.parent
    if not ("L10" in rd.name or "uneven" in rd.name):
        continue
    clients, events, leaves = SG.setup(rd)
    names, T, Q, spans = DS.load(rd)
    mats, _ = DS.build_matrix(names, T, Q, spans, events, clients, DS.gop_of(rd), ("D1", "D3"))
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    n_lab, marks, multi = Counter(), Counter(), 0
    for i, e in enumerate(events):
        hot = {x["target"] for x in w if x["start"] <= e["t0"] <= x["end"] + 0.5}
        multi += len(hot) >= 2
        al = {leaf_of.get(c) for c in e["ones"]}
        for c in clients:
            if leaf_of.get(c) in hot:
                lab = LABS[0] if leaf_of.get(c) in al else LABS[1]
            else:
                lab = LABS[2] if "up" in hot else LABS[3]   # an 'up' window congests every client
            n_lab[lab] += 1
            for s in ("D1", "D3"):
                E = mats[s][i]
                marks[(lab, s, 1 if c in E["ones"] else ("NA" if c in E["na"] else 0))] += 1
    L.append(f"## {rd.name}: {len(events)} events, {multi} with two or more hot leaves ({multi / len(events):.2f})\n")
    L.append("| label | n | D1 marked 1 / 0 / NA | D3 marked 1 / 0 / NA |")
    L.append("|---|---|---|---|")
    for lab in LABS:
        n = n_lab[lab] or 1
        f = lambda s: " / ".join(f"{marks[(lab, s, v)] / n:.2f}" for v in (1, 0, "NA"))  # noqa: E731
        L.append(f"| {lab} | {n_lab[lab]} | {f('D1')} | {f('D3')} |")
    L.append("")
(HERE / "sim-d1d3.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
