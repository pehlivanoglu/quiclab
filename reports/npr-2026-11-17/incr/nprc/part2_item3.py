#!/usr/bin/env python3
"""Item 3 (user note 2026-11-23, part 2): emulation, hard reader b, rule 'now': which runs / cells make the end F1 dip at
W 2.0 s (0.93) between 1.5 s and 2.5 s (0.95). Per run: size-weighted end recall (FlowBot, as fb_report.own_fb 'end')
at each W; contribution of a run to the pooled change = its (size x recall) change / all leaf sizes pooled.
-> refine/part2/item3.md"""
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import evwin_report as EVR  # noqa: E402
import fb_report as FB  # noqa: E402
import nprc_emu as NE  # noqa: E402

OUT = HERE / "refine" / "part2"
meta = {}
for x in NE.in_scope_multi():
    r = json.loads(x[0] if isinstance(x, tuple) else x)
    meta[r["run"]] = {k: r.get(k) for k in ("campaign", "block", "type", "variant", "aqm", "topology")}
P = [p for p in EVR.load() if p["set"] == "emulation"]
per = defaultdict(dict)
for p in P:
    x = next(x for x in p["rows"]["now"] if x["ver"] == "b")
    fb = FB.own_fb([(p, x)])
    sz = sum(p["leaves"][n] for n in x["ownsnap"] if x["ownsnap"][n])
    e = FB.at(x["scores"], "end")
    per[p["run"]][p["W"]] = {"P": fb["end"][0], "R": fb["end"][1], "F": fb["end"][2], "w": sz, "groups": e["groups"],
                             "leaves": sum(1 for v in p["leaves"].values() if v >= 2)}
tot = {W: sum(v[W]["w"] for v in per.values() if W in v) for W in EVR.WS}
L = [__doc__.split("->")[0].strip() + "\n", f"Runs: {len(per)}. Pooled leaf size (end): " + ", ".join(f"{W:g} s {tot[W]}" for W in EVR.WS) + ".\n",
     "## Runs whose end recall at 2.0 s is below both 1.5 s and 2.5 s, by contribution to the pooled 1.5 -> 2.0 s change\n",
     "| run | campaign | block / type / variant / aqm | end R 1.0 / 1.5 / 2.0 / 2.5 | groups : leaves 1.5 / 2.0 / 2.5 | contribution 1.5->2.0 | 2.0->2.5 |",
     "|---|---|---|---|---|---|---|"]
rows = []
for run, v in per.items():
    if all(W in v for W in (1.0, 1.5, 2.0, 2.5)):
        c1 = v[1.5]["w"] * v[1.5]["R"] / tot[1.5] - v[2.0]["w"] * v[2.0]["R"] / tot[2.0]
        c2 = v[2.5]["w"] * v[2.5]["R"] / tot[2.5] - v[2.0]["w"] * v[2.0]["R"] / tot[2.0]
        rows.append((c1, c2, run, v))
rows.sort(reverse=True)
dip = [r for r in rows if r[3][2.0]["R"] < r[3][1.5]["R"] and r[3][2.0]["R"] < r[3][2.5]["R"]]
for c1, c2, run, v in dip:
    m = meta.get(run, {})
    L.append(f"| {run} | {m.get('campaign')} | {m.get('block')} / {m.get('type')} / {m.get('variant')} / {m.get('aqm')} | "
             + " / ".join(f"{v[W]['R']:.2f}" for W in (1.0, 1.5, 2.0, 2.5)) + " | "
             + " / ".join(f"{v[W]['groups']}:{v[W]['leaves']}" for W in (1.5, 2.0, 2.5)) + f" | {c1:+.4f} | {c2:+.4f} |")
dR = sum(r[0] for r in rows)
L += ["", f"Pooled end recall change 1.5 -> 2.0 s (sum of all runs): {-dR:+.4f}; from the {len(dip)} dip runs above: "
      f"{-sum(r[0] for r in dip):+.4f}. Change 2.0 -> 2.5 s: {sum(r[1] for r in rows):+.4f}, from dip runs {sum(r[1] for r in dip):+.4f}.\n"]
cell = defaultdict(lambda: [0.0, 0])
for c1, c2, run, v in rows:
    m = meta.get(run, {})
    k = f"{m.get('block')} / {m.get('aqm')}"
    cell[k][0] += c1
    cell[k][1] += 1
L += ["## By block / aqm: contribution to the 1.5 -> 2.0 s drop (positive = recall lost at 2.0 s)\n", "| block / aqm | runs | contribution |", "|---|---|---|"]
for k, (c, n) in sorted(cell.items(), key=lambda z: -z[1][0]):
    L.append(f"| {k} | {n} | {c:+.4f} |")
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "item3.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
