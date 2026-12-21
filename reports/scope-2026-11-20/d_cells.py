#!/usr/bin/env python3
"""Part D (user 2026-11-20, POST-HOC): the two cells the factors do not explain, X3 hdepth-tree16 and M m8-mixab.
From factor/rows.jsonl (frozen-equal read traces and per-event groups; no re-run). Do the low scores come from false
merges, false splits or untested-root output?

    d_cells.py   -> d-cells.md

Per read and candidate, pair counts at that read (frozen rule): TP same leaf / same group, FP different leaf / same
group (false merge), FN same leaf / different groups (false split). "Root not accepted" read (NPR): the root test was
not accepted, so the output is the whole set of clients as one group (or the root test was not run). Worked trace:
every read of one run per cell: event time, episode target, clients with 1 / 0 / NA per leaf, NPR-B root log E and
accepted, the groups NPR-B / SETS output (as leaf mixes) and that read's FP / FN pairs.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402

CELLS = ("-X3-hdepth-tree16-", "-M-hhier-m8-mixab-")
CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
WORKED = ("v4-M-hhier-m8-mixab-mixab-r1", "v4-X3-hdepth-tree16-pfifo-r3")


def mix(groups, leaf_of):
    out = []
    for g in groups:
        c = Counter(leaf_of.get(x, "~") for x in g)
        out.append("+".join(f"{k}{v}" for k, v in sorted(c.items())))
    return " ; ".join(sorted(out))


def main():
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and any(k in r["run"] for k in CELLS)]
    L = ["# D: X3 hdepth-tree16 and M m8-mixab: false merges, false splits or untested-root output? (POST-HOC; "
         "existing traces)\n", "Client disconnects: none of these runs is in the disconnect list. Few runs: "
         f"{len(R)} runs ({', '.join(sorted({F.cell_of(r['run']) for r in R}))}).\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    L.append("## Error split per run and candidate\n")
    L.append("| run | candidate | reads | pair P | false-merge pairs (FP) | false-split pairs (FN) | reads with FP > 0 | "
             "reads with FN > 0 | reads root not accepted (NPR) | FP pairs in those reads | groups per read p50 |")
    L.append("|---" * 11 + "|")
    for r in sorted(R, key=lambda r: r["run"]):
        leaf_of = {c: n for n, v in r["truth"].items() if v["level"] == "leaf" for c in v["members"]}
        for name in CANDS:
            pe = r["cands"][name]["per_event"]
            P = np.array([x["P"] for x in pe]) if pe else np.zeros((0, 5))
            tot = P.sum(0) if len(P) else np.zeros(5)
            na = "-"
            fp_na = "-"
            if name.startswith("NPR"):
                tr = r["readers"][name]["trace"]
                notacc = [i for i, t in enumerate(tr) if not t["tests"] or not t["tests"][0]["accepted"]]
                na = f"{len(notacc)}"
                fp_na = f"{int(sum(P[i][1] for i in notacc if i < len(P)))}"
            L.append(f"| {r['run']} | {name} | {len(pe)} | {F.f3(tot[0] / (tot[0] + tot[1]) if tot[0] + tot[1] else None)}"
                     f" | {int(tot[1])} | {int(tot[2])} | {int((P[:, 1] > 0).sum()) if len(P) else 0} | "
                     f"{int((P[:, 2] > 0).sum()) if len(P) else 0} | {na} | {fp_na} | "
                     f"{int(np.median([x['n_groups'] for x in pe])) if pe else '-'} |")
    L.append("")
    for run in WORKED:
        r = next((x for x in R if x["run"] == run), None)
        if r is None:
            continue
        leaf_of = {c: n for n, v in r["truth"].items() if v["level"] == "leaf" for c in v["members"]}
        eps = F.episodes(r["stim"], r["truth"])
        L.append(f"## Worked trace: {run}\n")
        L.append(f"Truth: " + "; ".join(f"{n} ({v['level']}): {', '.join(sorted(v['members']))}"
                                         for n, v in r["truth"].items()) + "\n")
        L.append("| read | t0 s | episode targets | 1 / 0 / NA (own leaves) | 1 / 0 / NA (other) | NPR-B root log E (acc) "
                 "| NPR-B groups (leaf mix) | NPR-B FP / FN | SETS groups | SETS FP / FN |")
        L.append("|---" * 10 + "|")
        ev = r["events"]["E1-0.5"]
        tr = r["readers"]["NPR-B"]["trace"]
        peB = r["cands"]["NPR-B"]["per_event"]
        e0 = r["events"]["E0"]
        peS = r["cands"]["SETS-v1.1"]["per_event"]
        for i, (e, t, pb, m) in enumerate(zip(ev, tr, peB, r["matrix"])):
            k = next((j for j, x in enumerate(eps) if x["start"] <= e["t0"] <= x["end"]), None)
            tg = "+".join(eps[k]["targets"]) if k is not None else "between"
            js = max((j for j, x in enumerate(e0) if x["t0"] <= e["t0"] + 1e-9), default=None)
            sg = mix(peS[js]["groups"], leaf_of) if js is not None and peS[js].get("groups") else "-"
            sp = f"{int(peS[js]['P'][1])} / {int(peS[js]['P'][2])}" if js is not None else "-"
            own = "/".join(str(m["own"].get(x, 0)) for x in ("1", "0")) + "/" + str(sum(v for k_, v in m["own"].items()
                                                                                   if k_.startswith("NA")))
            oth = "/".join(str(m["other"].get(x, 0)) for x in ("1", "0")) + "/" + str(sum(v for k_, v in
                                                                                     m["other"].items()
                                                                                     if k_.startswith("NA")))
            le = f"{t['tests'][0]['logE']:.1f} ({'y' if t['tests'][0]['accepted'] else 'n'})" if t["tests"] else "untested"
            L.append(f"| {i + 1} | {e['t0']:.1f} | {tg} | {own} | {oth} | {le} | {mix(pb['groups'], leaf_of)} | "
                     f"{int(pb['P'][1])} / {int(pb['P'][2])} | {sg} | {sp} |")
        L.append("")
    (HERE / "d-cells.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:30]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
