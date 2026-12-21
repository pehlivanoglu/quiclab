#!/usr/bin/env python3
"""Report of chosen.py (user decisions 2026-11-23c). -> refine/chosen/chosen.md, sensitivity.csv, closing.md
    chosen_report.py [--chat]   (--chat: compact print, F1 per k)"""
import csv
import json
import pickle
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

import chosen as C
import evwin_report as EVR
import refine as RF
import errread2 as E2
import evwin as EV  # noqa: F401

OUT = C.OUT
B = [json.loads(x) for x in (OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
R = [json.loads(x) for x in (OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
PAIRS = json.loads((OUT / "pairs.json").read_text())
SETS = ["emulation", "emulation, held-out"] + list(EVR.SETS[1:])
by = defaultdict(list)
for p in R:
    by[(p["set"], p["cfg"])].append(p)
sets = [s for s in SETS if any(k[0] == s for k in by)] + sorted({k[0] for k in by} - set(SETS))
CFGL = {"W0.5": "E1 0.5 s (FROZEN)", "W1": "E1 1.0 s (chosen)"}


def cfgl(c):
    return CFGL.get(c, c.replace("g", "gap ").replace("-c", " s, cap ") + " s")


def items(s, cfg, reader):
    return [(p, x) for p in by[(s, cfg)] for x in p["rows"] if x["reader"] == reader]


def cost(it):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in it])
    return f"{1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f}"


def fbline(lab, it):
    return f"| {lab} | {EVR.fb_row(it)} | {cost(it)} |"


dm, df = PAIRS["dev"]
om, of = PAIRS["old"]
loo = np.array(list(PAIRS["loo"].values()))
L = ["# Chosen setting and comparison rows (user decisions 2026-11-23c; measurement only)\n", C.__doc__.strip() + "\n",
     "## Pairs\n",
     f"- DEV (chosen): p_miss {dm:.4f}, p_fa {df:.4f}: detector per-event rates at E1 1.0 s with b marks, pooled over the "
     f"{len(PAIRS['dev_runs'])} emulation development runs (list in pairs.json; members from the truth, as errw.py).",
     f"- OLD (used so far): p_miss {om:.4f}, p_fa {of:.4f} (emulation development runs, E1 0.5 s).",
     f"- LOO (emulation development rows only, the run itself left out): p_miss {loo[:, 0].min():.4f}-{loo[:, 0].max():.4f}, "
     f"p_fa {loo[:, 1].min():.4f}-{loo[:, 1].max():.4f}.",
     "- TRUTH (upper limit only; the data set's own pooled rates at 1.0 s): " + "; ".join(
         f"{k.split('|')[0]} {v[0]:.4f} / {v[1]:.4f}" for k, v in sorted(PAIRS["truth"].items())) + ".",
     "- The DEV pair is computed on the emulation development runs, so on the 'emulation' rows it is in-sample (LOO row "
     "given there); on the held-out emulation and all simulation rows it is not.\n",
     "## Tables (item 5)\n",
     "Columns: FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 own events | end | mean | groups : true leaves | not placed | "
     "µs per event (reader add; mean / p90; shared machine, noisy). Own-event rule 'now'.\n"]
ROWS = [("W0.5", "hard", "hard b, 0.5 s (FROZEN, reference)"), ("W1", "hard", "hard b, 1.0 s (comparison)"),
        ("W1", "dev x1 99", "CHOSEN: error-rate b, 1.0 s, DEV pair, 99 %"), ("W1", "loo 99", "error-rate, LOO pair, 99 %"),
        ("W1", "old 99", "error-rate, OLD pair, 99 %"), ("W1", "truth 99", "error-rate, TRUTH pair, 99 % (upper limit)")]
for s in sets:
    n = len(by[(s, "W1")])
    L += [f"### {s} ({n} runs)\n", "| row | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event |",
          "|---|---|---|---|---|---|---|"]
    for cfg, rd, lab in ROWS:
        it = items(s, cfg, rd)
        if it:
            L.append(fbline(lab, it))
    L.append("")
# sensitivity
S = []
for s in sets:
    for lv in C.LEVELS:
        for f in C.FACTORS:
            it = items(s, "W1", f"dev x{f:g} {lv * 100:g}")
            if it:
                import fb_report as FB
                fb = FB.own_fb(it)
                S.append({"data_set": s, "level": lv, "factor": f, "p_miss": round(dm * f, 5), "p_fa": round(df * f, 5),
                          "mean_P": round(fb["mean"][0], 4), "mean_R": round(fb["mean"][1], 4), "mean_F1": round(fb["mean"][2], 4),
                          "end_P": round(fb["end"][0], 4), "end_R": round(fb["end"][1], 4), "end_F1": round(fb["end"][2], 4)})
with (OUT / "sensitivity.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(S[0]))
    w.writeheader()
    w.writerows(S)
L += ["## Sensitivity (item 3): DEV pair x 0.5 / 1 / 2, levels 90 / 95 / 99 / 99.9 %, E1 1.0 s, b marks (sensitivity.csv)\n",
      "| data set | level | mean F1 x0.5 / x1 / x2 | end F1 x0.5 / x1 / x2 |", "|---|---|---|---|"]
for s in sets:
    for lv in C.LEVELS:
        r = {x["factor"]: x for x in S if x["data_set"] == s and x["level"] == lv}
        if r:
            L.append(f"| {s} | {lv * 100:g} % | " + " / ".join(f"{r[f]['mean_F1']:.2f}" for f in C.FACTORS) + " | "
                     + " / ".join(f"{r[f]['end_F1']:.2f}" for f in C.FACTORS) + " |")
L.append("")

# closing rule (item 4)
K = ["# Event closing rule (item 4; measurement only, the chosen setting does not change)\n",
     "Closing rule: see chosen.py (gap g, cap C). Statistics as evwin.py item 2 (planned event = plan windows starting "
     "within 0.5 s; split = planned event with >= 2 events; joins = events holding onsets of >= 2 planned events). "
     "Event length = close - t0; onset span = last onset - t0. W0.5 rows of the emulation development and simulation "
     "sets reuse errw.py's marks and have no statistics here (see evwin.md).\n",
     "| data set | rule | events : planned | planned split | planned with no event | events joining separate congestion | length s p50 / p90 / max | onset span s p50 / p90 / max |",
     "|---|---|---|---|---|---|---|---|"]
bb = defaultdict(list)
for m in B:
    bb[(m["set"], m["cfg"])].append(m)
for s in sets:
    for cfg in C.CFGS:
        ms = [m for m in bb[(s, cfg)] if m["stats"]]
        if not ms:
            continue
        t = {k: sum(m["stats"][k] for m in ms) for k in ms[0]["stats"]}
        ln = np.concatenate([m["len"] for m in ms])
        sp = np.concatenate([m["span"] for m in ms])
        K.append(f"| {s} | {cfgl(cfg)} | {t['events']} : {t['planned']} | {t['planned_split']} | {t['planned_none']} | {t['joins']} | "
                 f"{np.percentile(ln, 50):.2f} / {np.percentile(ln, 90):.2f} / {ln.max():.2f} | "
                 f"{np.percentile(sp, 50):.2f} / {np.percentile(sp, 90):.2f} / {sp.max():.2f} |")
K += ["", "## Reader tables by closing rule (hard b and the chosen error-rate reader, DEV pair, 99 %)\n"]
for s in sets:
    K += [f"### {s}\n", "| rule | reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event |",
          "|---|---|---|---|---|---|---|---|"]
    for cfg in C.CFGS:
        for rd, lab in (("hard", "hard b"), ("dev x1 99", "error-rate DEV 99")):
            it = items(s, cfg, rd)
            if it:
                K.append(f"| {cfgl(cfg)} | {lab} | {EVR.fb_row(it)} | {cost(it)} |")
    K.append("")


# the two cases
def case(run_sub, leaf, t_lo, t_hi):
    out = []
    for cfg in C.CFGS:
        m = next((m for m in B if run_sub in m["run"] and m["cfg"] == cfg), None)
        if not m:
            continue
        d = pickle.loads(Path(m["cache"]).read_bytes())
        lv = d["leaves"][leaf]
        evs = d.get("events")
        near = []
        if evs:
            for (t0, cl, n), (ins, o, na) in zip(evs, d["marks"]):
                if t_lo <= t0 <= t_hi or t_lo <= cl <= t_hi:
                    near.append(f"t0 {t0:.2f} close {cl:.2f}: {leaf} 1s {len(ins & lv)}, 0s {len(o & lv)}, NA {len(na & lv)}")
        Rh = RF.Refine(d["clients"])
        for i, x in enumerate(d["marks"]):
            before = max((len(b & lv) for b in Rh.block.values() if b), default=0)
            Rh.add(*x)
            after = max((len(b & lv) for b in Rh.block.values() if b), default=0)
            if after < before - 2 and evs:
                t0, cl, n = evs[i]
                near.append(f"hard cuts {leaf} at t0 {t0:.2f} close {cl:.2f} ({before} -> {after}; 1s {len(x[0] & lv)}, 0s {len(x[1] & lv)}, NA {len(x[2] & lv)})")
        fin = []
        P = json.loads((OUT / "pairs.json").read_text())["dev"]
        for lab, Rd in (("hard", RF.Refine(d["clients"])), ("chosen", E2.RefineFixed(d["clients"], P[0], P[1], 0.99))):
            for x in d["marks"]:
                Rd.add(*x)
            bl = [b for b in Rd.block.values() if b & lv]
            fin.append(f"{lab}: largest {max(len(b & lv) for b in bl)}/{len(lv)} in {len(bl)} blocks")
        out.append(f"- {cfgl(cfg)}: " + ("; ".join(near) if near else "no listed event and no hard cut of the leaf by more than 2 members") + ". End: " + "; ".join(fin))
    return out


K += ["## T3u r1 near 43.0 s (leaf l03) and T4 r1 leaf l03\n", "T3u r1, events with t0 or close in 42.5-46.5 s:"]
K += case("T3u-n1000-pfifo-r1", "l03", 42.5, 46.5)
K += ["", "T4 r1, leaf l03:"]
K += case("T4-n1000-pfifo-r1", "l03", -1, -1)
(OUT / "chosen.md").write_text("\n".join(L) + "\n")
(OUT / "closing.md").write_text("\n".join(K) + "\n")
if "--chat" in sys.argv:
    for x in L + K:
        if x.startswith("| ") and not x.startswith("|---") and "FlowBot" not in x and "events : planned" not in x and "level |" not in x:
            c = [y.strip() for y in x.strip("|").split("|")]
            j = next((i for i, y in enumerate(c) if y.count(" / ") >= 5 and y.count("/") >= 10), None)
            if j is not None:
                ks = re.split(r" / (?=[0-9-])", c[j])
                c[j] = " ".join(k.split("/")[-1] if k.count("/") == 2 else "-" for k in ks)
                c[j + 2] = c[j + 2].split("/")[-1] if c[j + 2].count("/") == 2 else c[j + 2]
            print("| " + " | ".join(c) + " |")
        else:
            print(x)
else:
    print("\n".join(L + K))
