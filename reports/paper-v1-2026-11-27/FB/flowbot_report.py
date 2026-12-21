"""FlowBot report: ../FB-flowbot.md and FB/fb-*.csv from FB/rows.jsonl (fb_score.py rows), next to the C10 / C11 rows of
the same runs (grouping v2, unmerged R1, RFC 8382 SBD, dcSBD, DCW) and detector v3."""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1), str(P1 / "C10"), str(P1 / "C11"), str(P1 / "C7"), str(P1 / "C"), str(P1 / "B")]
import c7report as R7  # noqa: E402
import creport as CR  # noqa: E402
import grouping_v2 as V2  # noqa: E402

MD = P1 / "FB-flowbot.md"
f3, few, fbm, fsum, fcells, FRAG_HEAD = R7.f3, R7.few, R7.fb_end_mean, R7.frag_sum, R7.frag_cells, R7.FRAG_HEAD
V2KEY = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
FBM = (("fb9", "FlowBot, released (9 voters)"), ("fb1", "FlowBot, nearest neighbour (side row)"))
BASE = (("rmcat_sbd", "RFC 8382 SBD"), ("dc_sbd", "dcSBD"), ("dcw", "DCW"))


def jl(f):
    return [json.loads(x) for x in Path(f).read_text().splitlines() if x.strip()] if Path(f).exists() else []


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


def dense(p):
    return p["set"] == "simulation, 300 clients" or (p["set"].startswith("simulation") and p["clients"] >= 1000 and "C5" not in p["set"])


def blocks(P):
    S = CR.dsets(P)
    S["scope-excluded: always congested together (60, own block)"] = lambda r: r["set"].startswith("scope-excluded")
    main, dn, tg = [], [], []
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        if name.startswith("scope-excluded"):
            tg.append((name, pred))
        elif all(dense(p) for p in rs):
            dn.append((name, pred))
        elif not any(p["set"].startswith("scope-excluded") for p in rs):
            main.append((name, pred))
    return [("Main data sets", main), ("Dense simulation sets (stated problem case)", dn),
            ("Runs outside the scope rule ('always congested together'; appendix)", tg)]


def grouping(P, ref, c):
    L = ["## 1. Grouping (same measures and reading rule as the other baselines)", "",
         "FlowBot's 1.5 s window labels read with B2's rule at the same event closes as the readers (emulation: detector "
         "v3 events; simulation: frozen-detector events). Other rows from C10 / C11 on the same runs. Columns as C10 "
         "Part 3a. M.", "", f"| data set | method | runs | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for title, sets in blocks(P):
        L += [f"### {title}", ""] if sets else []
        for name, pred in sets:
            rs = [p for p in P if pred(p)]
            rows = [(lab, [(p, p["fb"][m]) for p in rs if p.get("fb") and p["fb"].get(m)]) for m, lab in FBM]
            rr = [(p, ref[p["run"]]) for p in rs if p["run"] in ref]
            rows += [("grouping v2", [(p, x["merge"][V2KEY]) for p, x in rr]), ("unmerged R1", [(p, x["readers"]["R1"]) for p, x in rr])]
            rows += [(lab, [(p, x["baselines"][m]) for p, x in rr if x.get("baselines") and x["baselines"].get(m)]) for m, lab in BASE]
            for lab, it in rows:
                if not it:
                    continue
                e, m = fbm(it)
                s = fsum([x["frag"] for _, x in it])
                L.append(f"| {name}{few([p for p, _ in it])} | {lab} | {len(it)} | {f3(e)} | {f3(m)} | {fcells(s)} |")
                c.append({"block": title, "data set": name, "method": lab, "runs": len(it), "end_f1": e, "mean_f1": m, **s})
        L.append("")
    tg = [p for p in P if p.get("fb_merged")]
    if tg:
        L += ["### 'together' runs against the merged-leaf truth (C11 definition)", "",
              f"| method | runs | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|"]
        for m, lab in FBM:
            it = [({**p, "leaves": p["merged_leaves"]}, p["fb_merged"][m]) for p in tg if p["fb_merged"].get(m)]
            e, mm = fbm(it)
            s = fsum([x["frag"] for _, x in it])
            L.append(f"| {lab} | {len(it)} | {f3(e)} | {f3(mm)} | {fcells(s)} |")
            c.append({"block": "together, merged-leaf truth", "data set": "together", "method": lab, "runs": len(it), "end_f1": e, "mean_f1": mm, **s})
        L.append("")
    return L


def detector(P, c):
    import breport as BR        # imports bpass, which puts B3 (b3) and the scorer on sys.path
    import b3
    import dettab as T
    bare = lambda r: r.split("-", 2)[2] if r.startswith("HO-") else r.split("@")[0]  # noqa: E731
    truth = {r["run"]: r for r in b3.stepb_rows()}
    for f in (P1 / "B" / "k6-stepb.jsonl", BR.OLD / "B4" / "rows.jsonl", P1 / "C11" / "stepb-extra.jsonl"):
        for r in jl(f):
            if "error" not in r:
                truth.setdefault(r["run"], r)
    S = BR.spans_all()
    for v in jl(P1 / "C11" / "v3-extra.jsonl"):
        if "error" not in v:
            S.setdefault(v["run"], {}).update(v["spans"])
    groups = [("emulation dev 77", lambda p: p["set"] == "emulation"), ("emulation held-out 107", lambda p: p["set"] == "emulation, held-out"),
              ("K6", lambda p: p["set"].startswith("K6")), ("scope-excluded 'together'", lambda p: p["set"].startswith("scope-excluded")
                                                                 and "@" not in p["run"])]
    L = ["## 2. Detector: FlowBot's stage 1 against detector v3", "",
         "FlowBot's stage-1 classifier (random forest on 6 per-window statistics) decides per 1.5 s window whether a flow is "
         "bottlenecked; consecutive flagged windows form one alarm span. Scored with reports/dettab.py unchanged against "
         "the step-B truth rows (as B-detector-v3.md): precision against GT-Q, onset recall against GT-L, alarm-on recall, "
         "delay L_obs, false alarms per flow-hour of GT-L CLEAR time. Detector v3 on the same runs. Simulation: no step-B "
         "truth rows, no detector rows. M.", "", *BR.HEAD]
    for g, pred in groups:
        rs = [p for p in P if pred(p) and bare(p["run"]) in truth]
        for lab, get in (("FlowBot stage 1", lambda p: p["spans"]), ("detector v3", lambda p: {s: [tuple(x[:2]) for x in v] for s, v in
                                                                                            (S.get(bare(p["run"])) or {}).get("v3-x1", {}).items()})):
            acc = {}
            for p in rs:
                sp = get(p)
                if not sp:
                    continue
                T.merge(acc, T.score_run(truth[bare(p["run"])], lambda d, s, sp=sp: None if sp.get(s) is None else [tuple(x) for x in sp[s]],
                                         ["x"], ["g"]))
            if acc:
                m = T.summary(acc[("x", "g")])
                L.append(BR.row(f"{g}: {lab}", m))
                c.append({"group": g, "detector": lab, "runs": m["runs"], "precision_gtq": m["P_Q"], "onset_recall_gtl": m["R"],
                          "alarm_on_recall": m["AON"], "lobs_p50_ms": 1000 * m["LOBS50"] if m["LOBS50"] == m["LOBS50"] else None,
                          "lobs_p90_ms": 1000 * m["LOBS90"] if m["LOBS90"] == m["LOBS90"] else None,
                          "fa_per_flow_hour": 60 * m["FA"] if m["FA"] is not None else None})
    L.append("")
    return L


def cost(c):
    B = [r for r in jl(HERE / "batch.jsonl") if "error" not in r]
    L = ["## 3. Cost per run (M; this machine, one core per run, FlowBot's Python code on CPU)", "",
         "| clients | runs | export s med / max | FlowBot released s med / max | FlowBot nearest neighbour s med / max | s per minute of run, released (med) |",
         "|---|---|---|---|---|---|"]
    meta = {r["name"]: r for r in jl(HERE / "batch.jsonl")}
    for lab, kinds in (("8-20 (emulation)", ("emu", "together")), ("100", ("sim100",)), ("300", ("sim300",)), ("1000", ("sim1000",))):
        rs = [r for r in B if r["kind"] in kinds]
        if not rs:
            continue
        ex, v9, v1 = [r["export_s"] for r in rs], [r["v9_s"] for r in rs], [r["v1_s"] for r in rs]
        L.append(f"| {lab} | {len(rs)} | {np.median(ex):.0f} / {max(ex):.0f} | {np.median(v9):.0f} / {max(v9):.0f} | {np.median(v1):.0f} / {max(v1):.0f} | - |")
        c.append({"clients": lab, "runs": len(rs), "export_med": np.median(ex), "v9_med": np.median(v9), "v1_med": np.median(v1),
                  "v9_max": max(v9), "v1_max": max(v1)})
    errs = [r for r in jl(HERE / "batch.jsonl") if "error" in r]
    L += ["", f"Runs that failed: {len(errs)}" + (": " + ", ".join(r["name"] for r in errs[:20]) if errs else "."), ""]
    return L


def main():
    P = [p for p in jl(HERE / "rows.jsonl") if "error" not in p]
    ref = {r["run"]: r for r in jl(P1 / "C10" / "rows.jsonl") if "error" not in r}
    ref.update({r["run"]: r for r in jl(P1 / "C11" / "rows.jsonl") if "error" not in r})
    cg, cd, cc = [], [], []
    runs = Counter(p["set"] for p in P)
    L = ["# FlowBot as a baseline (user go 2026-11-27 / 28)", "",
         "Setting: the released code (github.com/PrinceS17/flowbot, commit a7a21fa, files unmodified), model "
         "`final_model.pt` (user), the code's defaults otherwise: model_th 0.2 (final_clean_pipeline.py:833), clustering "
         "predict_segment's 9-voter voting (siamese/pipeline.py:156) with r_voter 0.1 (chinese_whispers.py:164: a flow gets "
         "min(int(0.1 x n bottlenecked flows), 9) voters, so fewer than 10 bottlenecked flows are never grouped), stage-1 "
         "classifier random_forest_93_92.pkl (detector.py:142), 1.5 s windows. Side row: the same code with n_voter = 1 "
         "(nearest neighbour, Chinese Whispers; the path dcSBD uses). Random generators seeded (0) once per run.",
         "Input (fb_export.py): oracle per-client OWD and loss on 5 ms (the other baselines' input, sbd_baselines.flow_table "
         "rule, checked equal), RTT and cwnd from the sender's ACK log, slr by FlowBot's rule. Differences from FlowBot's own "
         "setting: application-limited video flows (not bulk TCP), 8-20 clients per emulation run (FlowBot's training runs "
         "hold up to 256 flows, median flow id 85), OWD bins filled 17-40 % (held), loss rates up to 0.65 (training max 0.02); "
         "FlowBot was not retrained. Paper text not available here: the values above are the code's.",
         "Runs read: " + ", ".join(f"{k}: {v}" for k, v in sorted(runs.items())) + ". M = measured.", ""]
    L += grouping(P, ref, cg)
    L += detector(P, cd)
    L += cost(cc)
    MD.write_text("\n".join(L) + "\n")
    wcsv("fb-grouping.csv", cg)
    wcsv("fb-detector.csv", cd)
    wcsv("fb-cost.csv", cc)
    print(MD, len(L))
