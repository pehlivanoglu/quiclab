#!/usr/bin/env python3
"""Tables for L/REPORT.md from L/rows.jsonl (dettab unchanged)."""
import json, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "B3")]
import b3  # noqa
import dettab as T  # noqa
R = [json.loads(x) for x in (HERE / "rows.jsonl").read_text().splitlines() if x.strip()]
S = {r["run"]: r for r in b3.stepb_rows()}
V = ("v0", "v1", "v2", "v3")
LAB = {"v0": "V0 frozen", "v1": "V1 loss as 2L, no norm / gate / cap", "v2": "V2 no loss", "v3": "V3 paper scale (z - 1), levels halved"}


def score(rows, v):
    acc = {}
    for x in rows:
        sp = x["spans"][v]
        T.merge(acc, T.score_run(S[x["run"]], lambda d, s: None if sp.get(s) is None else [tuple(z) for z in sp[s]], [v], ["g"]))
    return T.summary(acc[(v, "g")])


def compare(rows, v):
    same = earlier = later = gone = new = 0
    shifts = []
    for x in rows:
        for s, a0 in x["spans"]["v0"].items():
            a1 = x["spans"][v].get(s, [])
            used = set()
            for (st, en) in a0:
                if any(abs(st - b[0]) < 1e-9 for b in a1):
                    same += 1; used.add(min(range(len(a1)), key=lambda i: abs(a1[i][0] - st))); continue
                ov = [i for i, b in enumerate(a1) if i not in used and b[0] < en and b[1] > st]
                if ov:
                    i = min(ov, key=lambda i: abs(a1[i][0] - st)); used.add(i); d = a1[i][0] - st
                    shifts.append(d); earlier += d < 0; later += d > 0
                else:
                    gone += 1
            new += len(a1) - len(used)
    ab = np.abs(shifts) * 1000 if shifts else np.array([0.0])
    return same, earlier, later, gone, new, float(np.median(ab)) if shifts else 0.0, float(ab.max()) if shifts else 0.0


def share(rows, v):
    lp = tp = 0.0
    for x in rows:
        for s, al in x["contrib"][v].items():
            for c in al:
                lp += max(0.0, c["pos"].get("loss", 0.0)); tp += sum(max(0.0, w) for w in c["pos"].values())
    return lp / tp if tp else float("nan")


def nal(rows, v):
    return sum(len(a) for x in rows for a in x["spans"][v].values())


def block(rows, title):
    L = [f"### {title}", "", "| variant | alarms | precision (GT-Q) | GT-L onset R | alarm-on R | on at harm 600 | delay L_obs p50 / p90 ms | "
         "FA per flow-hour | loss share in g at the alarm | vs V0: identical / earlier / later / disappear / appear | shift p50 / max ms |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in V:
        m = score(rows, v)
        c = compare(rows, v)
        L.append(f"| {LAB[v]} | {nal(rows, v)} | {m['P_Q']:.3f} | {m['R']:.3f} | {m['AON']:.3f} | {m['HARM']:.3f} | "
                 f"{1000 * m['LOBS50']:.0f} / {1000 * m['LOBS90']:.0f} | {60 * m['FA']:.2f} | {share(rows, v):.3f} | "
                 f"{c[0]} / {c[1]} / {c[2]} / {c[3]} / {c[4]} | {c[5]:.0f} / {c[6]:.0f} |")
    return L + [""]


L = []
chk = all(x["spans"]["v0"] == x["spans"]["frozen"] for x in R)
L.append(f"V0 (patched copy, all switches off) spans identical to the frozen detector in every flow of all 5 runs: {chk}")
L.append("")
L += ["| run | loss rate in GT-L episodes (lost / sent, ticks) | V0 alarms | V0: loss term positive before the alarm | of those: would not have turned on at that tick without it |",
      "|---|---|---|---|---|"]
tot = [0, 0, 0]
for x in sorted(R, key=lambda x: x["run"]):
    lo = sum(a for a, _ in x["lossrate"].values()); se = sum(b for _, b in x["lossrate"].values())
    rows = [r for a in x["v0loss"].values() for r in a]
    n, p, nd = len(rows), sum(r["loss_pos"] > 0 for r in rows), sum(r["needed"] for r in rows)
    tot = [tot[0] + n, tot[1] + p, tot[2] + nd]
    L.append(f"| {x['run']} | {lo / se:.2%} | {n} | {p} | {nd} |")
L.append(f"| pooled | | {tot[0]} | {tot[1]} | {tot[2]} |")
L.append("")
L += block(R, "Pooled over the 5 runs")
for x in sorted(R, key=lambda x: x["run"]):
    L += block([x], x["run"])
(HERE / "tables.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
