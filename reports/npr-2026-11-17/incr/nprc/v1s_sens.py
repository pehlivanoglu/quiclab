#!/usr/bin/env python3
"""v1s sensitivity to its constants (user note 2026-11-24d, item 2; measurement only). Quiet-time rule g 0.5 s / cap
1.5 s, b marks, chosen.py events/marks; no duplicate-record correction.
  A: miss tolerance p_miss 0.01 / 0.025 / 0.05 / 0.075 / 0.10 / 0.15 x level 90 / 95 / 99 %, single-client counter rate
     fixed at the GAP p_fa (FLAG);
  B: counter rate 0.02 / 0.05 / 0.075 / 0.10 / 0.15 x level 90 / 95 / 99 %, p_miss fixed at 0.05.
    v1s_sens.py --jobs N ; v1s_sens.py report   -> refine/v1s-sens/
"""
import csv
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cand as K  # noqa: E402
import chosen as C  # noqa: E402
import v3eval as VE  # noqa: E402

OUT = HERE / "refine" / "v1s-sens"
PMS = (0.01, 0.025, 0.05, 0.075, 0.10, 0.15)
PFS = (0.02, 0.05, 0.075, 0.10, 0.15)
LVS = (0.90, 0.95, 0.99)


def readers(pf0):
    R = []
    for lv in LVS:
        for pm in PMS:
            R.append((f"A pm{pm:g} pf{pf0:.4f} {lv * 100:g}", dict(p_miss=pm, p_fa=pf0, level=lv, mode="v1s")))
        for pf in PFS:
            R.append((f"B pm0.05 pf{pf:g} {lv * 100:g}", dict(p_miss=0.05, p_fa=pf, level=lv, mode="v1s")))
    return R


def main(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    pf0 = json.loads((K.OUT / "pairs.json").read_text())["GAP"][1]
    M = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    f = OUT / "read-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, readers(pf0)) for m in M if m["cfg"] == K.CFG and m["run"] not in done]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(VE.read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


def report():
    import evwin_report as EVR
    import fb_report as FB
    R = [json.loads(x) for x in (OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
    SETS = ["emulation", "emulation, held-out"] + list(EVR.SETS[1:])
    allsets = {p["set"] for p in R}
    sets = [s for s in SETS if s in allsets] + sorted(allsets - set(SETS))
    names = [x["reader"] for x in R[0]["rows"]]
    rows = []
    for s in sets:
        for rd in names:
            it = [(p, x) for p in R if p["set"] == s for x in p["rows"] if x["reader"] == rd]
            fb = FB.own_fb(it)
            e = [FB.at(x["scores"], "end") for _, x in it]
            vals, nv = [], 0
            for p, x in it:
                for n, sz in p["leaves"].items():
                    if 2 <= sz <= 9:
                        f = x["first"].get(n)
                        (vals.append(f[1]) if f else None)
                        nv += 0 if f else 1
            part, pm, pf, lv = rd.split()
            rows.append({"data_set": s, "sweep": part, "p_miss": float(pm[2:]), "counter_rate": float(pf[2:]), "level": float(lv),
                         "mean_F1": round(fb["mean"][2], 4), "end_F1": round(fb["end"][2], 4), "end_P": round(fb["end"][0], 4),
                         "groups": sum(z["groups"] for z in e), "true_leaves": sum(sum(1 for v in p["leaves"].values() if v >= 2) for p, _ in it),
                         "small_sep_median": float(np.median(vals)) if vals else None, "small_sep_p90": float(np.percentile(vals, 90)) if vals else None,
                         "small_never": nv, "small_leaves": len(vals) + nv})
    with (OUT / "v1s-sens.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    L = ["# v1s sensitivity (measured)\n", __doc__.split("    v1s_sens")[0].strip() + "\n",
         "Cells: mean F1 / end F1 / end P / groups : leaves / leaves < 10 clients first separated median / p90, never (n).\n"]
    for part, key, vals in (("A", "p_miss", PMS), ("B", "counter_rate", PFS)):
        L += [f"## {part}: {'miss tolerance' if part == 'A' else 'counter rate (p_miss 0.05)'}\n",
              "| data set | level | " + " | ".join(f"{v:g}" for v in vals) + " |", "|---|---|" + "---|" * len(vals)]
        for s in sets:
            for lv in (90, 95, 99):
                cells = []
                for v in vals:
                    x = next(r for r in rows if r["data_set"] == s and r["sweep"] == part and r["level"] == lv and abs(r[key] - v) < 1e-9)
                    sm = (f"{x['small_sep_median']:.0f}/{x['small_sep_p90']:.0f}" if x["small_sep_median"] is not None else "-") + (f", {x['small_never']}" if x["small_leaves"] else "")
                    cells.append(f"{x['mean_F1']:.2f}/{x['end_F1']:.2f}/{x['end_P']:.2f}/{x['groups']}:{x['true_leaves']}" + (f"/{sm}" if x["small_leaves"] else ""))
                L.append(f"| {s} | {lv} | " + " | ".join(cells) + " |")
        L.append("")
    (OUT / "v1s-sens.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "report":
        report()
    else:
        main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
