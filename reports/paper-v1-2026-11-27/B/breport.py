"""Part B tables (called from bpass.py: match / report). Scorer reports/dettab.py unchanged; truth = step-B rows
(546), B4 rows (microbenchmarks), K6 step-B rows; harm per budget = B5 rows; baselines and the frozen detector = the
detector pass rows. FA per flow-hour = dettab FA per minute of GT-L CLEAR time x 60."""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

import bpass as P
import b3

HERE = P.HERE
OLD = P.REP / "paper-v1-2026-11-26"
DETPASS = P.REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"
BASE = {"D2-gcc": "GCC overuse detector", "D3-10ms-200ms": "fixed threshold 10 ms / 200 ms", "D4-rfc8382": "RFC 8382 bottleneck test",
        "D1-bw": "BBR bandwidth drop"}
QS = ("pfifo", "codel", "pie", "fq_codel", "red")
F = lambda v, d=3: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{d}f}"  # noqa: E731
MS = lambda v: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{1000 * v:.0f}"  # noqa: E731


def jl(f):
    return [json.loads(x) for x in Path(f).read_text().splitlines() if x.strip() and '"error"' not in x[:300]] if Path(f).exists() else []


def spans_all():
    """{run: {det: {flow: [(a, b, ...)]}}} from B rows / rows2, D3 rows (noloss matched), detector pass (frozen, baselines)."""
    S = defaultdict(dict)
    for f in (HERE / "rows.jsonl", HERE / "rows2.jsonl"):
        for r in jl(f):
            S[r["run"]].update(r["spans"])
    for f in (OLD / "D3" / "rows2.jsonl",):
        for r in jl(f):
            if "VB-H1-match-b" in r["spans"]:
                S[r["run"]]["noloss-matched"] = r["spans"]["VB-H1-match-b"]
    with DETPASS.open() as fh:
        for line in fh:
            if line.strip() and '"error"' not in line[:300]:
                r = json.loads(line)
                if r["run"] in S:
                    S[r["run"]]["frozen"] = r["spans"]["v2-owd"]
                    for k in BASE:
                        S[r["run"]][k] = r["spans"].get(k, {})
    return S


def groups(r):
    return ["all", f"AQM {r['aqm']}", f"CC {'Copa' if 'copa' in r['run'] else 'BBR'}"]


def score(rows, S, dets, gfun=groups):
    import dettab as T
    acc = {}
    for r in rows:
        sp = S.get(r["run"])
        if not sp:
            continue
        T.merge(acc, T.score_run(r, lambda d, s: None if (sp.get(d) or {}).get(s) is None else [tuple(v[:2]) for v in sp[d][s]],
                                 [d for d in dets if d in sp], gfun(r)))
    return {k: T.summary(a) for k, a in acc.items()}


HEAD = ["| detector | runs | precision (GT-Q) | GT-L onset R | alarm-on R | on at harm 600 | delay L_obs p50 / p90 ms | FA per flow-hour | GT-L episodes |",
        "|---|---|---|---|---|---|---|---|---|"]


def row(lab, m):
    few = " **(FEW RUNS)**" if m["runs"] < 3 else ""
    return (f"| {lab}{few} | {m['runs']} | {F(m['P_Q'])} | {F(m['R'])} | {F(m['AON'])} | {F(m['HARM'])} | {MS(m['LOBS50'])} / {MS(m['LOBS90'])} | "
            f"{F(None if m['FA'] is None else 60 * m['FA'], 2)} | {int(m['ep'])} |")


def interp(levels, fa, target):
    pts = sorted((m, f) for m, f in zip(levels, fa) if f and f > 0)
    for (m0, f0), (m1, f1) in zip(pts, pts[1:]):
        if (f0 - target) * (f1 - target) <= 0 and f0 != f1:
            w = (math.log(target) - math.log(f0)) / (math.log(f1) - math.log(f0))
            return round(m0 + w * (m1 - m0), 4)
    return None


def cmd_match():
    rows = list(b3.stepb_rows())
    S = spans_all()
    dets = ["v3-x1"] + [f"const-x{m:g}" for m in P.CMULTS]
    sc = score(rows, S, dets, lambda r: ["all"])
    fa = {d: 60 * sc[(d, "all")]["FA"] for d in dets}
    m = interp(P.CMULTS, [fa[f"const-x{x:g}"] for x in P.CMULTS], fa["v3-x1"])
    out = {"fa": fa, "levels": {"const-matched": {"mult": m, "target_fa": fa["v3-x1"]}}}
    (HERE / "match.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


# ------------------------------------------------------------------------------------------------ harm / lead
def harm_rows(rows, S, det, budgets=(300, 600, 1000)):
    """Per budget: harmful forward GT-Q episodes; alarm on at t_harm; lead (a) collar start (gtq_score: t_harm - first
    alarm start in the collar) and (b) open alarm (v3-score harm.py: t_harm - start of the alarm span on at t_harm)."""
    B5 = {r["run"]: r for r in jl(OLD / "B5" / "rows.jsonl")}
    out = {b: {"n": 0, "on": 0, "lead_collar": [], "lead_open": []} for b in budgets}
    for r in rows:
        x, sp = B5.get(r["run"]), (S.get(r["run"]) or {}).get(det)
        if not x or not x["valid"] or sp is None:
            continue
        key = {(e["flow"], round(e["t0"], 6), round(e["t1"], 6)): e for e in x["episodes"]}
        for s, f in r["flows"].items():
            spans = [tuple(v[:2]) for v in sp.get(s, [])]
            for q in f["gtq"]:
                if q["dir"] != "forward":
                    continue
                e = key.get((s, round(q["t0"], 6), round(q["t1"], 6)))
                if e is None:
                    continue
                lo, hi = q["t0"] - q["W"], q["t1"] + (q["d_obs"] or 0.0) + q["W"]
                for b in budgets:
                    if not e.get(f"h{b}"):
                        continue
                    th = e[f"t{b}"]
                    o = out[b]
                    o["n"] += 1
                    cov = [a for a, z in spans if a <= th <= z]
                    if cov:
                        o["on"] += 1
                        o["lead_open"].append(th - cov[0])
                    st = sorted(a for a, _ in spans if lo <= a <= hi and a >= 5.0)
                    if st:
                        o["lead_collar"].append(th - st[0])
    return out


def pct(v, qs=(10, 50, 90)):
    return " / ".join(f"{np.percentile(v, q) * 1000:.0f}" for q in qs) if len(v) else "-"


# ------------------------------------------------------------------------------------------------ report
def cmd_report():
    import dettab as T
    rows = list(b3.stepb_rows())
    S = spans_all()
    mt = json.loads((HERE / "match.json").read_text()) if (HERE / "match.json").exists() else {"levels": {}}
    cm = mt["levels"].get("const-matched", {}).get("mult")
    dets = ["frozen", "v3-x1", *[f"v3-x{m:g}" for m in P.MULTS if m != 1.0], "noF2-x1", "noloss-x1", "noF1-x1", "const-x1",
            "noloss-matched", "const-matched", *BASE]
    sc = score(rows, S, dets)
    lab = {"frozen": "frozen detector (F1+F2+F3+loss)", "v3-x1": "**detector v3** (F1+F2+loss)", "noF2-x1": "v3 without slope",
           "noloss-x1": "v3 without loss (= D3 V-B H1)", "noF1-x1": "v3 without queueing delay", "const-x1": "v3, loss replaced by a constant -2 per tick",
           "noloss-matched": "v3 without loss, at the FA of v3 (D3 VB-H1-match-b, G x 1.42)",
           "const-matched": f"v3 with the constant, at the FA of v3 (G x {cm})", **BASE}
    for m in P.MULTS:
        lab.setdefault(f"v3-x{m:g}", f"detector v3, G x {m:g}")
    csvrows = []
    for (d, g), m in sc.items():
        csvrows.append({"detector": d, "label": lab.get(d, d).replace("*", ""), "group": g, "runs": m["runs"], "precision_gtq": m["P_Q"],
                        "onset_recall_gtl": m["R"], "alarm_on_recall": m["AON"], "on_at_harm_600": m["HARM"], "lobs_p50_ms": 1000 * m["LOBS50"] if m["LOBS50"] == m["LOBS50"] else None,
                        "lobs_p90_ms": 1000 * m["LOBS90"] if m["LOBS90"] == m["LOBS90"] else None, "fa_per_flow_hour": 60 * m["FA"] if m["FA"] is not None else None, "gtl_episodes": m["ep"]})
    with (HERE / "detector-tables.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csvrows[0]))
        w.writeheader()
        w.writerows(csvrows)
    gs = ["all"] + [f"AQM {q}" for q in QS] + ["CC BBR", "CC Copa"]
    L = ["# Part B: detector tables with detector v3 (note 2026-11-27 12:00)", "",
         "Detector v3 = `scripts/shadow_v3.py`: the frozen detector without the backlog-growth signal F3; hold rule, statistics and "
         "level (G = 67.7) unchanged (= D3 V-A H1; spans identical, checked). The frozen detector's code and result files are unchanged. "
         "All values measured (M) unless marked. Scorer `reports/dettab.py` unchanged; FA per flow-hour = FA per minute of GT-L CLEAR "
         "time x 60. Raw numbers: `B/detector-tables.csv`, `B/sensitivity.csv`, `B/calm-tables.csv`.", ""]
    # B1
    L += ["## B1. The 546-run list", ""]
    for g in gs:
        L += [f"### {g}", "", *HEAD]
        for d in ("v3-x1", "frozen", *BASE):
            if (d, g) in sc:
                L.append(row(lab[d], sc[(d, g)]))
        L.append("")
    H = {d: harm_rows(rows, S, d) for d in ("v3-x1", "frozen")}
    L += ["### Lead before harm (GT-H, harmful forward GT-Q episodes)", "",
          "Two definitions, both measured: (a) **collar start** (gtq_score, used in B5 of 2026-11-26): t_harm - the first alarm start "
          "inside the episode's collar, over harmful episodes that have one; (b) **open alarm** (`v3-score/harm.py`, the "
          "\"1.7 s\" of `v3-score/REPORT.md`): t_harm - the start of the alarm span that is on at t_harm, including alarms opened "
          "in an earlier episode and held. The older 1.7 s was (b) on the 201 v3-campaign runs with the frozen detector; the 1.10 s of "
          "B5 was (a) on the 546 runs. Both are right for their definition; they measure different things.", "",
          "| detector | budget ms | harmful episodes | alarm on at t_harm | alarm off at t_harm | lead (a) collar start p10 / p50 / p90 ms (n) | lead (b) open alarm p10 / p50 / p90 ms |",
          "|---|---|---|---|---|---|---|"]
    for d, h in H.items():
        for b, o in h.items():
            L.append(f"| {lab[d]} | {b} | {o['n']} | {o['on']} ({o['on'] / max(1, o['n']):.3f}) | {o['n'] - o['on']} | "
                     f"{pct(o['lead_collar'])} ({len(o['lead_collar'])}) | {pct(o['lead_open'])} |")
    L += ["", "B6 (client buffer 300 / 600 / 1000 ms) is the budget column of this table for detector v3.", ""]
    # B2 calm
    L += calm_tables(lab)
    # B3
    L += ["## B3. Signal contributions relative to detector v3 (546 runs)", ""]
    for g in gs:
        L += [f"### {g}", "", *HEAD]
        for d in ("v3-x1", "noF2-x1", "noloss-x1", "noF1-x1", "const-x1", "noloss-matched", "const-matched"):
            if (d, g) in sc:
                L.append(row(lab[d], sc[(d, g)]))
        L.append("")
    v = sc[("v3-x1", "all")]
    for d, name in (("noloss-matched", "without loss"), ("const-matched", "with the constant instead of loss")):
        if (d, "all") in sc:
            a = sc[(d, "all")]
            word = "slower" if a["LOBS50"] > v["LOBS50"] else "faster" if a["LOBS50"] < v["LOBS50"] else "equal"
            L.append(f"- At (nearly) equal false alarms (v3 {60 * v['FA']:.2f}, {name} {60 * a['FA']:.2f} per flow-hour) the detector {name} is "
                     f"**{word}** than v3: delay p50 {1000 * (a['LOBS50'] - v['LOBS50']):+.0f} ms, p90 {1000 * (a['LOBS90'] - v['LOBS90']):+.0f} ms; "
                     f"precision {a['P_Q'] - v['P_Q']:+.3f}, onset R {a['R'] - v['R']:+.3f}, on at harm {a['HARM'] - v['HARM']:+.3f}.")
    L += ["", *share_tables(rows), ""]
    # B4 sensitivity
    L += ["## B4. Sensitivity of the level (detector v3; cap 2G, loss cap G/4 and the on / off levels follow G)", "", *HEAD]
    sens = []
    for m in P.MULTS:
        d = f"v3-x{m:g}"
        if (d, "all") in sc:
            x = sc[(d, "all")]
            L.append(row(f"G x {m:g} (G = {m * 67.7:.1f})", x))
            sens.append({"mult": m, "G": round(m * 67.7, 3), "precision_gtq": x["P_Q"], "onset_recall_gtl": x["R"], "alarm_on_recall": x["AON"],
                         "on_at_harm_600": x["HARM"], "lobs_p50_ms": 1000 * x["LOBS50"], "lobs_p90_ms": 1000 * x["LOBS90"],
                         "fa_per_flow_hour": 60 * x["FA"], "gtl_episodes": x["ep"]})
    with (HERE / "sensitivity.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sens[0]))
        w.writeheader()
        w.writerows(sens)
    L += ["", "Calm runs at each level: section B2 (rows G x ...).", ""]
    # B5 microbenchmarks
    L += micro_tables(S)
    # B7 K6
    L += k6_tables(S, rows)
    (HERE.parent / "B-detector-v3.md").write_text("\n".join(L) + "\n")
    print("written")


def calm_tables(lab):
    R = jl(HERE / "calm.jsonl") + []
    R2 = {r["run"]: r for r in jl(HERE / "calm2.jsonl")}
    D3c = {r["run"]: r for r in jl(OLD / "D3" / "calm.jsonl")}
    for r in R:
        for s, x in r["flows"].items():
            if r["run"] in R2 and s in R2[r["run"]]["flows"]:
                x.update({k: v for k, v in R2[r["run"]]["flows"][s].items() if k.startswith("const-matched")})
            if r["run"] in D3c and s in D3c[r["run"]]["flows"]:
                x["frozen"] = D3c[r["run"]]["flows"][s]["frozen"]
    sets = [("emulation calm (92 runs)", lambda r, x: r["src"] == "emulation")]
    sets += [(f"emulation {b} kb/s", lambda r, x, b=b: r["src"] == "emulation" and not x["ctrl"] and x["rate"] == b) for b in (500, 1000, 2500, 5000)]
    sets += [("simulation QUIC calm (17 runs)", lambda r, x: r["src"] == "simulation QUIC"),
             ("K6 gate CALM (10 runs)", lambda r, x: r["src"] == "K6 gate calm")]
    keys = ["frozen", "v3-x1", *[f"v3-x{m:g}" for m in P.MULTS if m != 1.0], "noF2-x1", "noloss-x1", "noF1-x1", "const-x1", "const-matched"]
    L = ["## B2. Calm runs: alarms / alarms per wall flow-hour / false alarms per CLEAR flow-hour", "",
         "FA per CLEAR flow-hour = alarms in GT3 CLEAR cells (the fitting rule's count, G report §1c). The frozen row is from D3 "
         "(not recomputed on the K6 gate runs).", "", "| detector | " + " | ".join(n for n, _ in sets) + " |", "|---|" + "---|" * len(sets)]
    out = []
    for k in keys:
        cells = []
        for n, sel in sets:
            w = c = a = fa = 0.0
            have = False
            for r in R:
                for s, x in r["flows"].items():
                    if sel(r, x):
                        w += x["wall_s"]
                        c += x["clear_s"]
                        if k in x:
                            have = True
                            a += x[k][0]
                            fa += x[k][1]
            cells.append(f"{a:.0f} / {a / (w / 3600):.2f} / {fa / (c / 3600):.2f}" if have and w and c else "-")
            out.append({"detector": k, "set": n, "alarms": a if have else None, "wall_h": w / 3600, "clear_h": c / 3600})
        L.append(f"| {lab.get(k, k)} | " + " | ".join(cells) + " |")
    wh = {n: sum(x["wall_s"] for r in R for x in r["flows"].values() if sel(r, x)) / 3600 for n, sel in sets}
    L += ["", "Wall flow-hours: " + ", ".join(f"{n} {v:.2f}" for n, v in wh.items()) + ".", ""]
    if out:
        with (HERE / "calm-tables.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)
    return L


def share_tables(rows):
    R = {r["run"]: r for r in jl(HERE / "rows.jsonl")}
    aqm = {r["run"]: r["aqm"] for r in rows}
    cc = {r["run"]: ("Copa" if "copa" in r["run"] else "BBR") for r in rows}
    acc = defaultdict(lambda: defaultdict(float))
    nb = defaultdict(lambda: [0, 0])
    for run, x in R.items():
        if run not in aqm:
            continue
        for g in ("all", f"AQM {aqm[run]}", f"CC {cc[run]}"):
            for s, al in x["shares"].items():
                for p in al:
                    for f, v in p.items():
                        acc[g][f] += v
                    acc[g]["_n"] += 1
            for s, (n, k) in x["noloss_before"].items():
                nb[g][0] += n
                nb[g][1] += k
    L = ["### Share of each signal in g at the alarm, and alarms that turn on before any loss (detector v3)", "",
         "Share = the signal's positive contribution in the excursion before the alarm / the sum of all positive contributions, pooled "
         "over alarms (R2 / k5_contrib definition; loss = step - fused signals). 'Before any loss' = per GT-L episode with an alarm "
         "start in dettab's window, no newly_lost in the flow's ticks between the onset and that alarm.", "",
         "| group | alarms | share F1 queueing delay | share F2 slope | share loss | GT-L episodes with an alarm | alarm before any loss |",
         "|---|---|---|---|---|---|---|"]
    for g in ["all"] + [f"AQM {q}" for q in QS] + ["CC BBR", "CC Copa"]:
        a = acc.get(g)
        if not a:
            continue
        tot = a["F1"] + a["F2"] + a["loss"]
        n, k = nb[g]
        L.append(f"| {g} | {int(a['_n'])} | {a['F1'] / tot:.3f} | {a['F2'] / tot:.3f} | {a['loss'] / tot:.3f} | {n} | {k} ({k / max(1, n):.3f}) |")
    return L


def micro_tables(S):
    import sys
    sys.path.insert(0, str(OLD / "B4"))
    import b4
    import dettab as T
    meta = b4._meta()
    new = jl(OLD / "B4" / "rows.jsonl")
    old = list(b3.stepb_rows())
    L = ["## B5. Microbenchmark side tables with detector v3 (the variations of B4, 2026-11-26; CAKE and the keyframe-phase "
         "variation left out)", "", "Rows: the variation's runs (outside the 546 list; truth = their step-B rows built in B4); "
         "comparison rows: the default value on comparable 546-list runs. Same cells as B4 2026-11-26.", ""]

    def sc_rows(rows):
        acc = {}
        for r in rows:
            sp = (S.get(r["run"]) or {}).get("v3-x1")
            if sp is None:
                continue
            T.merge(acc, T.score_run(r, lambda d, s: None if sp.get(s) is None else [tuple(v[:2]) for v in sp[s]], ["v3"], ["g"]))
        return T.summary(acc[("v3", "g")]) if acc else None

    for fam, (rws, comp, note) in b4.families(meta).items():
        mine = [r for r in new if r["family"] == fam or (fam == "RED (K5)" and r["family"].startswith("K5"))]
        L += [f"### {fam}", "", note, "", *HEAD]
        for lb, pred in rws:
            m = sc_rows([r for r in mine if pred(meta[(r["campaign"], r["run"])])])
            if m:
                L.append(row(lb, m))
        for lb, pred in comp:
            m = sc_rows([r for r in old if (r["campaign"], r["run"]) in meta and pred(meta[(r["campaign"], r["run"])])])
            if m:
                L.append(row(lb, m))
        L.append("")
    return L


def k6_tables(S, rows):
    import dettab as T
    K = jl(HERE / "k6-stepb.jsonl")
    meta = {r["run"]: r for r in rows}

    def sc(rs):
        acc = {}
        for r in rs:
            sp = (S.get(r["run"]) or {}).get("v3-x1")
            if sp is None:
                continue
            T.merge(acc, T.score_run(r, lambda d, s: None if sp.get(s) is None else [tuple(v[:2]) for v in sp[s]], ["v3"], ["g"]))
        return T.summary(acc[("v3", "g")]) if acc else None

    def cell(rs, lb, L):
        m = sc(rs)
        if m:
            L.append(row(lb, m))
    L = ["## B7. K6 with detector v3", "", "K6 rows: seeds 201-203; truth = their step-B rows (built here, B/k6-stepb.jsonl). Default "
         "rows: the existing 546-list runs of the same cell at GOP 1000 / single bottleneck.", ""]
    L += ["### E1: GOP length on T-BASE (sburst)", "", *HEAD]
    for q in ("pfifo", "codel", "pie", "red"):
        cell([r for r in K if r["run"].startswith(f"v4-E1-sburst-gop500-{q}-")], f"GOP 500, {q}", L)
        cell([r for r in rows if r["run"].startswith(f"v4-A2-sburst-def-{q}-")], f"GOP 1000 (K1 A2 default), {q}", L)
        cell([r for r in K if r["run"].startswith(f"v4-E1-sburst-gop2000-{q}-")], f"GOP 2000, {q}", L)
    L += ["", "### E4: router chain (sburst), per bottleneck position", "", *HEAD]
    for q in ("pfifo", "codel"):
        for p in ("first", "mid", "last"):
            cell([r for r in K if r["run"].startswith(f"v4-E4-sburst-chain-{p}-{q}-")], f"chain, bottleneck {p}, {q}", L)
        cell([r for r in rows if r["run"].startswith(f"v4-A2-sburst-def-{q}-")], f"single bottleneck (K1 A2), {q}", L)
    L += ["", "### E2: hhier on T-SPLIT4L, GOP", "", *HEAD]
    for q in ("pfifo", "codel"):
        for gp in (500, 2000):
            cell([r for r in K if r["run"].startswith(f"v4-E2-hhier-gop{gp}-{q}-")], f"GOP {gp}, {q}", L)
        cell([r for r in rows if r["run"].startswith(f"v4-A4-hhier-def-{q}-")], f"GOP 1000 (K1 A4), {q}", L)
    L += ["", "### E3: queue coverage of grouping scenarios", "", *HEAD]
    for pre, lb in (("v4-E3-hconc-f050-codel-", "hconc f050, CoDel"), ("v4-E3-hconc-f050-fq_codel-", "hconc f050, fq_codel"),
                    ("v4-N4-hconc-f050-pfifo-", "hconc f050, pfifo (K2 N4)"), ("v4-E3-gsize2-n8-codel-", "gsize2 n8, CoDel"),
                    ("v4-G2-gsize2-n8-pfifo-", "gsize2 n8, pfifo (K1 G2)"), ("v4-E3-huneven-def-fq_codel-", "huneven, fq_codel"),
                    ("v4-A6-huneven-def-pfifo-", "huneven, pfifo (K1 A6)"), ("v4-A6-huneven-def-codel-", "huneven, CoDel (K1 A6)")):
        src = K if pre.startswith("v4-E3") else rows
        cell([r for r in src if r["run"].startswith(pre)], lb, L)
    return L + [""]
