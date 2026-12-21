"""C11 report (Parts 1 and 3): ../C11-together-flowbot.md and C11/*.csv from C11/rows.jsonl (c11.py read)."""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1), str(P1 / "C10"), str(P1 / "C7"), str(P1 / "C"), str(P1 / "B")]
import c7  # noqa: E402
import c7report as R7  # noqa: E402
import grouping_v2 as V2  # noqa: E402

MD = P1 / "C11-together-flowbot.md"
f3, few, fbm, fsum, fcells, FRAG_HEAD = R7.f3, R7.few, R7.fb_end_mean, R7.frag_sum, R7.frag_cells, R7.FRAG_HEAD
V2KEY = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
FAM = {"L1": "L1 fbload", "L2": "L2 fbcross", "L3": "L3 fblag", "L4": "L4 fbscale", "L5": "L5 fbcold", "N4": "N4 hconc f100",
       "L9": "L9 sbnsb", "GATE": "GATE fbcold (gate run)"}


def jl(f):
    return [json.loads(x) for x in Path(f).read_text().splitlines() if x.strip()] if Path(f).exists() else []


def fam(p):
    return FAM.get(p["info"]["block"], p["info"]["block"])


def wcsv(name, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(HERE / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows(rows)


def sets(P):
    main = [p for p in P if p["info"]["valset"] != "excluded"]
    S = [("all 'together' runs (valset main + robustness)", lambda p: p["info"]["valset"] != "excluded")]
    for f_ in sorted({fam(p) for p in main}):
        S.append((f_, lambda p, f_=f_: fam(p) == f_ and p["info"]["valset"] != "excluded"))
    S.append(("valset 'excluded' (superseded K3 copy of fbcross x80 codel r2; gate run)", lambda p: p["info"]["valset"] == "excluded"))
    return S


def part11(R, c):
    L = ["## 1.1 The runs the scope rule left out", "",
         "Source: `reports/scope-2026-11-20/runs.jsonl` (scope.py v3, 2026-11-20), status **together** = 'always congested "
         "together': >= 2 leaves, no shaped upstream link, and every planned episode hits every leaf. All 60 are emulation "
         "runs in topology `par` (parallel leaves, no shared bottleneck), stored in quiclab (`.runs/`). The scope file also "
         "lists their validation set (main / robustness / excluded). M.", "",
         "| scenario (cell) | block | queue type | runs | campaign folder | valset | scored before (by name) |", "|---|---|---|---|---|---|---|"]
    by = defaultdict(list)
    for x in R:
        by[(x["cell"], x["campaign"])].append(x)
    for (cell, camp), xs in sorted(by.items()):
        folder = Path(xs[0]["path"]).parent.as_posix().split("/quiclab/")[-1]
        sb = sorted({s for x in xs for s in x["scored_before"]})
        L.append(f"| {cell} | {xs[0]['block']} | {xs[0]['aqm']} | {len(xs)} | `{folder}` | {', '.join(sorted({x['valset'] for x in xs}))} | "
                 f"{'; '.join(sb) if sb else 'none'} |")
        c.append({"cell": cell, "block": xs[0]["block"], "aqm": xs[0]["aqm"], "runs": len(xs), "folder": folder,
                  "valset": ";".join(sorted({x["valset"] for x in xs})), "scored_before": ";".join(sb),
                  "runs_list": ";".join(sorted(x["name"] for x in xs))})
    nd = [x["name"] for x in R if not any(s.startswith("detector v3") for s in x["scored_before"])]
    L += ["", f"Totals (M): {len(R)} runs; {sum(1 for x in R if x['scored_before'])} appear in at least one earlier result file. "
          f"Never scored with any detector before C11: {', '.join(nd) if nd else 'none'} (their truth rows and v3 alarms were "
          "built here, `C11/stepb-extra.jsonl`, `C11/v3-extra.jsonl`). No run was read with detector v3 + a grouping reader "
          "before (none is in C/build-rows.jsonl). `fbcross x80 codel r2` exists twice: the K3 copy (valset excluded, "
          "superseded) and the re-run (`.runs/2026-11-19_2030_v4-rerun`, valset main); both are read, the K3 copy as "
          "`…r2@K3`, only the re-run in the pooled rows.", ""]
    return L


def part13(P, c3a, ct, cs, c2t):
    L = ["## 1.3 Grouping on these runs (own block; never mixed into dev or held-out)", "",
         "Detector v3 events, the frozen grouping v2 (`grouping_v2.py`, unchanged), the unmerged R1, and the R1 side row with "
         "the remainder outside. Baselines (RFC 8382 SBD, dcSBD, DCW): window labels made for these runs with B2's worker "
         "unchanged (scope-2026-11-20/sbd8.worker; C11/b2labels.py -> C11/b2-labels.jsonl; user go 2026-11-27), read with "
         "B2's rule at the same (detector v3) event closes as the readers. Columns as C10 Part 3a. M.", "",
         f"| data set | method | runs | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in sets(P):
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        meths = [("grouping v2", lambda p: p["merge"][V2KEY]), ("unmerged R1", lambda p: p["readers"]["R1"]),
                 ("R1, remainder outside", lambda p: p["readers"]["R1"]["rem_out"])]
        meths += [(lab, lambda p, m_=m_: (p.get("baselines") or {}).get(m_)) for m_, lab in c7.METHODS]
        for lab, get in meths:
            it = [(p, get(p)) for p in rs if get(p)]
            if not it:
                continue
            e, m = fbm(it)
            s = fsum([x["frag"] for _, x in it])
            L.append(f"| {name}{few([p for p, _ in it])} | {lab} | {len(it)} | {f3(e)} | {f3(m)} | {fcells(s)} |")
            c3a.append({"data set": name, "method": lab, "runs": len(it), "end_f1": e, "mean_f1": m, **s})
    L.append("")
    # together measure
    L += ["### Pairs always congested together (C10 Part 5.2 measure)", "",
          "Pairs of true leaves whose congestion always comes together (every window / episode on an egress of one leaf's "
          "path overlaps one on the other's, both ways, +-0.5 s); plan windows and GT1 episodes side by side; closest pair "
          "per run = the largest min(share of A's episodes overlapping B's, share of B's overlapping A's) (median / max "
          "over runs). M.", "",
          "| data set | truth | runs | runs with such a pair | pairs | leaves involved | closest pair share med / max |", "|---|---|---|---|---|---|---|"]
    for name, pred in sets(P):
        for src in ("plan", "gt1"):
            rs = [p for p in P if pred(p) and src in p["meta"]["together"]]
            if not rs:
                continue
            pr = [(p, a, b) for p in rs for a, b, *_ in p["meta"]["together"][src]]
            lv = {(p["run"], x) for p, a, b in pr for x in (a, b)}
            bs = [p["meta"]["best_share"][src] for p in rs]
            L.append(f"| {name}{few(rs)} | {src} | {len(rs)} | {len({p['run'] for p, _, _ in pr})} | {len(pr)} | {len(lv)} | "
                     f"{np.median(bs):.2f} / {max(bs):.2f} |")
            ct.append({"data set": name, "truth": src, "runs": len(rs), "runs_with": len({p['run'] for p, _, _ in pr}),
                       "pairs": len(pr), "leaves": len(lv), "closest_med": float(np.median(bs)), "closest_max": max(bs)})
    L.append("")
    # pair states
    L += ["### What grouping v2 reports for such a pair", "",
          "For every plan pair above, after every event at which both leaves have placed members: **one group** (all placed "
          "members of both leaves in one reported group), **two groups** (each leaf in one group of its own), **other** "
          "(a leaf split, or mixed with a third). Per pair: 'one throughout' / 'two throughout' / 'changing' over the run, "
          "and its state at the last event; events counted per state. Same for the unmerged R1. M.", "",
          "| data set | method | pairs | one throughout | two throughout | changing | at the end: one / two / other | events one / two / other |",
          "|---|---|---|---|---|---|---|---|"]
    for name, pred in sets(P):
        rs = [p for p in P if pred(p)]
        for meth in ("v2", "R1"):
            seqs = [v[meth] for p in rs for v in p["pair_states"].values() if v[meth]]
            if not seqs:
                continue
            kinds = Counter("one throughout" if set(s) == {"one"} else "two throughout" if set(s) == {"two"} else "changing" for s in seqs)
            endc = Counter(s[-1] for s in seqs)
            evc = Counter(x for s in seqs for x in s)
            lab = "grouping v2" if meth == "v2" else "unmerged R1"
            L.append(f"| {name}{few(rs)} | {lab} | {len(seqs)} | {kinds['one throughout']} | {kinds['two throughout']} | {kinds['changing']} | "
                     f"{endc['one']} / {endc['two']} / {endc['other']} | {evc['one']} / {evc['two']} / {evc['other']} |")
            cs.append({"data set": name, "method": lab, "pairs": len(seqs), **{k.replace(" ", "_"): v for k, v in kinds.items()},
                       "end_one": endc["one"], "end_two": endc["two"], "end_other": endc["other"],
                       "ev_one": evc["one"], "ev_two": evc["two"], "ev_other": evc["other"]})
    L.append("")
    # second truth
    L += ["### The same scores against a second truth (**merged-leaf truth**, a different truth)", "",
          "**Definition.** The merged-leaf truth joins true leaves whose planned congestion always comes together (the plan "
          "pairs above, connected components) into one true group; every other leaf stays a group of its own. Own events of "
          "a joined group = events that are own events of any of its leaves. Everything else (events, groups, scoring) is "
          "unchanged. It describes what co-occurrence can see in these runs; it is not the network's topology truth. M.", "",
          f"| data set | method | runs | true groups (merged truth) | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in sets(P):
        rs = [p for p in P if pred(p)]
        for meth, lab in [("v2", "grouping v2"), ("R1", "unmerged R1")] + [(m_, l_) for m_, l_ in c7.METHODS]:
            get = (lambda p, meth=meth: p["second_truth"][meth]) if meth in ("v2", "R1") else \
                (lambda p, meth=meth: (p["second_truth"].get("baselines") or {}).get(meth))
            it = [({**p, "leaves": {k: len(v) for k, v in p["second_truth"]["leaves"].items()}}, get(p)) for p in rs if get(p)]
            if not it:
                continue
            e, m = fbm(it)
            s = fsum([x["frag"] for _, x in it])
            ng = sum(len(p["second_truth"]["leaves"]) for p in rs)
            L.append(f"| {name}{few(rs)} | {lab} | {len(rs)} | {ng} | {f3(e)} | {f3(m)} | {fcells(s)} |")
            c2t.append({"data set": name, "method": lab, "truth": "merged-leaf", "runs": len(rs), "true_groups": ng,
                        "end_f1": e, "mean_f1": m, **s})
    L.append("")
    return L


def part14(P, cd):
    import breport as BR
    import dettab as T
    rows_t = [r for r in jl(BR.OLD / "B4" / "rows.jsonl") if r["run"] in {p["info"]["run"] for p in P}]
    rows_t += [r for r in jl(HERE / "stepb-extra.jsonl") if "error" not in r]
    S = BR.spans_all()
    for v in jl(HERE / "v3-extra.jsonl"):
        if "error" not in v:
            S.setdefault(v["run"], {}).update(v["spans"])
    info = {p["info"]["run"]: p for p in P if p["info"]["valset"] != "excluded"}
    camp = {"K3": "v4-K3", "K2": "v4-K2", "rerun": "v4-rerun"}
    rows_u = {}
    for r in rows_t:       # one truth row per run, from the campaign folder of the run that is read (re-run over K3 copy)
        x = info.get(r["run"])
        if x is None:
            continue
        if r["run"] not in rows_u or r["campaign"].endswith(camp[x["info"]["campaign"]]):
            rows_u[r["run"]] = r
    rows_u = list(rows_u.values())
    dets = ["v3-x1", "frozen", *BR.BASE]
    sc = BR.score(rows_u, S, dets, gfun=lambda r: ["all", fam(info[r["run"]])])
    lab = {"v3-x1": "**detector v3**", "frozen": "frozen detector", **BR.BASE}
    L = ["## 1.4 Detector side table for these runs", "",
         "Same scorer and definitions as B-detector-v3.md (`reports/dettab.py` unchanged): precision against GT-Q, onset "
         "recall against GT-L, alarm-on recall, on at harm 600 ms, delay L_obs p50 / p90, false alarms per flow-hour of GT-L "
         "CLEAR time. Truth rows: B4's step-B rows (2026-11-26) for 56 runs, built here with B4's worker for the other 4. "
         "Alarms: detector v3 (B rows, built here for the 4), frozen detector and baselines where the detector pass holds "
         "them. Valset 'excluded' left out. M.", "", *BR.HEAD]
    for g in ["all"] + sorted({fam(p) for p in info.values()}):
        for d in dets:
            m = sc.get((d, g))
            if m:
                L.append(BR.row(f"{g}: {lab.get(d, d)}", m))
                cd.append({"group": g, "detector": d, "runs": m["runs"], "precision_gtq": m["P_Q"], "onset_recall_gtl": m["R"],
                           "alarm_on_recall": m["AON"], "on_at_harm_600": m["HARM"],
                           "lobs_p50_ms": 1000 * m["LOBS50"] if m["LOBS50"] == m["LOBS50"] else None,
                           "lobs_p90_ms": 1000 * m["LOBS90"] if m["LOBS90"] == m["LOBS90"] else None,
                           "fa_per_flow_hour": 60 * m["FA"] if m["FA"] is not None else None, "gtl_episodes": m["ep"]})
    miss = [lab.get(d, d) for d in dets if not any(k[0] == d for k in sc)]
    L += ["", f"No rows for: {', '.join(miss)}. The detector pass (`reports/detpass-2026-11-21`) that holds the frozen detector's "
          "and the baselines' alarms did not include these runs, so only detector v3 is scored here (M).", ""]
    return L


def main():
    R = json.loads((HERE / "runs.json").read_text())
    P = [p for p in jl(HERE / "rows.jsonl") if "error" not in p]
    errs = [p for p in jl(HERE / "rows.jsonl") if "error" in p]
    c1, c3a, ct, cs, c2t, cd = [], [], [], [], [], []
    L = ["# C11: runs outside the scope rule ('always congested together'), FlowBot, uncommitted files (user note 2026-11-27)", "",
         "**Parts 1 and 3 (this report); Part 2 (FlowBot) follows in its own report.** Re-reading of existing runs only; run "
         "folders read only (checked before / after each build). Detector v3, grouping v2 frozen as in GROUPING-V2.md (no "
         f"change). Read: {len(P)} of {len(R)} runs{'; errors: ' + ', '.join(p['run'] for p in errs) if errs else ''}. "
         "Compute (M from file times): 6 cores; build ~9 min wall (tick files rebuilt from the raw output into the scratchpad "
         "tick cache, 7.7 GB, outside quiclab), truth rows + v3 alarms for 4 runs ~1 min, read 50 s; < 12 GB memory (G: 6 workers, not measured per "
         "worker). Marks: M measured, G guess. **(FEW RUNS)** = fewer than 3 runs.", ""]
    L += part11(R, c1)
    L += part13(P, c3a, ct, cs, c2t)
    L += part14(P, cd)
    L += ["## Part 3. Uncommitted files", "", "In its own file: `C11-uncommitted-files.md` (C11/filelist.py).", ""]
    MD.write_text("\n".join(L) + "\n")
    for n, r in (("c11-runs.csv", c1), ("c11-grouping.csv", c3a), ("c11-together.csv", ct), ("c11-pair-states.csv", cs),
                 ("c11-second-truth.csv", c2t), ("c11-detector.csv", cd)):
        wcsv(n, r)
    print(MD, len(L), "lines")


if __name__ == "__main__":
    main()
