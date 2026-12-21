#!/usr/bin/env python3
"""Report of R/gco.py: our detector against GCC overuse + our hold, detection and grouping, emulation lists.
Reading only. Inputs: analysis-cache/.../gco/{det,build,rows,cost}.jsonl; ours for grouping:
rescore/{build-emu,rows-emu}.jsonl (same build and rows code, variant S). Outputs: R/gcc-ourhold-full/*.csv, *.png,
tables.md (R/gcc-ourhold-full.md is written by hand from these).

Matched activation: GT-L periods (a >= 5 s) of a flow that find NEITHER our alarm NOR the alternative's alarm on at
a - 0.5 s; activation = first alarm start in [a - 0.5 s, b] minus a, 'never' if none (counted, never dropped).
Configuration-weighted = per configuration (cfg_of) the share / median over its periods, then the mean (shares) or
the median (times) over configurations; pooled = over all periods.
"""
import csv
import json
import math
import os
import pickle
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402
import gccadapt as GA  # noqa: E402
import rnew as RN  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
VAR = os.environ.get("GCO_VARIANT", "")
GMODE = os.environ.get("GCO_GCC", "")
ACK = bool(GMODE)
HALF = os.environ.get("GCO_REPORT_HALF", "")   # "cal" / "eval": report only that half of the configurations (gco.half rule)
SUF = (f"-{VAR}" if VAR else "") + (f"-{GMODE}" if ACK else "")
W = Path(os.environ.get("GCO_DIR", CR / f"gco{SUF}"))
SUF += f"-{HALF}" if HALF else ""


def keep(run):
    import hashlib
    return not HALF or ("cal" if int(hashlib.md5(CF.cfg_of(run).encode()).hexdigest(), 16) % 2 == 0 else "eval") == HALF

OUT = HERE / f"gcc-ourhold-full{SUF}"
OURS, ALT, GCC = "f6:n6", (("gcc+ourhold-AF1-noF4" if VAR == "AF1nF4" else "gcc+ourhold-AF1-noF4-held" if VAR == "AF1nF4held"
                            else "gcc+indep-AF1" if VAR == "INDEP" else f"gcc+ourhold-A{VAR[1:]}") if VAR else "gcc+ourhold"), "D2-gcc"
ALT_NAME = ("C: independent GCC overuse + normalised F1 (own calm gate, no CUSUM)" if VAR == "INDEP" else
            "GCC overuse confirmed by z(F1), hold without z(F4)" if VAR == "AF1nF4" else
            "A-F1, hold without z(F4), hold-gated alarms" if VAR == "AF1nF4held" else
            f"GCC overuse confirmed by z({VAR[1:]}) + our hold" if VAR else "GCC overuse + our hold") + \
    (", GCC at ACK arrival" if ACK else "")
NAMES = {OURS: "our detector", ALT: ALT_NAME, GCC: "GCC overuse (reference)"}
KS = (1, 3, 5, 10)


def jl(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()] if Path(p).exists() else []


def lists():
    L = {(r["campaign"], r["run"]): r for r in csv.DictReader(open(HERE / "lists-final.csv"))}
    pc = {r["name"]: r for r in csv.DictReader(open(HERE / "pcfg.csv"))}
    return L, pc


def q(v, p):
    return float(np.percentile(v, p)) if len(v) else None


def matched(rows):
    """per configuration: activation of ours / alt / gcc on the periods where ours and alt are both off at a - 0.5 s"""
    per = defaultdict(lambda: defaultdict(list))
    inh = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in rows:
        c = CF.cfg_of(r["run"])
        for fo in r["flows"].values():
            P = {d: fo["det"][d]["x"]["per"] for d in (OURS, ALT, GCC) if d in fo["det"]}
            if OURS not in P or ALT not in P:
                continue
            for i, (a, io, xo) in enumerate(P[OURS]):
                _a, ia, xa = P[ALT][i]
                for d, ii in ((OURS, io), (ALT, ia)):
                    inh[c][d][0] += ii
                    inh[c][d][1] += 1
                if io or ia:
                    continue
                per[c][OURS].append(math.inf if xo is None else xo)
                per[c][ALT].append(math.inf if xa is None else xa)
                if GCC in P:
                    xg = P[GCC][i][2]
                    per[c][GCC].append(math.inf if (xg is None or P[GCC][i][1]) else xg)
    return per, inh


def act_stats(v):
    v = np.array(v, float)
    if not len(v):
        return None
    p50, p90 = q(v, 50), q(v, 90)
    return {"n": len(v), "w400": float((v <= 0.4).mean()), "w600": float((v <= 0.6).mean()), "w1000": float((v <= 1.0).mean()),
            "never": float(np.isinf(v).mean()), "p50_ms": 1000 * p50 if np.isfinite(p50) else math.inf,
            "p90_ms": 1000 * p90 if np.isfinite(p90) else math.inf}


def grp(rows, m):
    """configuration-weighted and pooled grouping measures of method m (R/cfg.py), plus end-of-run fields"""
    by = defaultdict(list)
    for r in rows:
        if m in r["methods"]:
            by[CF.cfg_of(r["run"])].append(r)
    per = {}
    for c, rs in by.items():
        a = CF.measure([x for r in rs for x in CF.entries(r, m, None)])
        if a is None:
            continue
        v = {"F1": a["F1"], "ARI": a["ARI"], "exact": a["exact"], "exact_n": a["exact_n"], "leaves": a["leaves"],
             "outside": a["outside"], "complete": a["exact_n"] == a["leaves"]}
        fr = [r["methods"][m]["frag"] for r in rs]
        v["ungrouped_end"] = sum(f["outside"] for f in fr) / max(1, sum(f["clients"] for f in fr))
        v["end_exact"] = sum(f["exact"] for f in fr) / max(1, sum(f["leaves"] for f in fr))
        v["split_end"] = sum(f["split"] for f in fr)
        v["mixed_end"] = sum(f["mixed"] for f in fr)
        for k in KS:
            e = CF.measure([x for r in rs for x in CF.entries(r, m, k)])
            v[f"ex{k}"] = None if e is None else e["exact"]
            v[f"ex{k}_n"] = 0 if e is None else e["exact_n"]
            v[f"ex{k}_N"] = 0 if e is None else e["leaves"]
        v["ms_per_event"] = float(np.median([r["methods"][m].get("ms_per_event") or np.nan for r in rs]))
        v["events"] = sum(r["events"] for r in rs)
        per[c] = v
    return per


def mean_of(per, k):
    v = [p[k] for p in per.values() if p.get(k) is not None and not (isinstance(p[k], float) and np.isnan(p[k]))]
    return (float(np.mean(v)), len(v)) if v else (None, 0)


def f3(x, d=3):
    if x is None:
        return "-"
    if isinstance(x, float) and math.isinf(x):
        return "never"
    return f"{x:.{d}f}"


def main():
    OUT.mkdir(exist_ok=True)
    L, pc = lists()
    M = RN.meta()
    det = [r for r in jl(W / "det.jsonl") if keep(r["run"])]
    bad = [(r["run"], r["error"][:150]) for r in det if "error" in r]
    det = [r for r in det if "error" not in r]
    D = {k for k, r in L.items() if r["D"] == "True" and keep(k[1])}
    G = {k for k, r in L.items() if r["G"] == "True" and keep(k[1])}
    got = {(r["campaign"], r["run"]) for r in det}
    noteq = [r["run"] for r in det if not r.get("ours_equal")]
    T = [f"# gco tables (generated)", "", f"Detection list D: {len(D)} runs, {len({CF.cfg_of(k[1]) for k in D})} configurations; scored "
         f"{len(got & D)}; errors {len(bad)} {bad[:5]}; missing {sorted(k[1] for k in D - got)[:10]}. Our recomputed spans equal "
         f"to rescore/spans.jsonl on {len(det) - len(noteq)} of {len(det)} runs; differing: {noteq[:10]}.", ""]
    # detection, configuration-weighted (rnew.measures) and pooled extras (gccadapt.cols)
    keys = ["P_C", "alarm_on", "on_400", "on_600", "on_1000", "ton_p50_ms", "on_at_harm", "cm_lead_on", "cm_lead_cleared", "FA_C_starts",
            "cm_fa_on_clear", "cm_fa_on_outside", "cm_inherited", "dur_p50", "dur_p90", "cm_clear_p50", "clear_n", "clear_cens",
            "lead_on", "lead_cleared", "fa_on_clear", "fa_on_outside", "inherited", "clear_p50", "clear_p90", "open_end"]
    S = {d: GA.cols(det, d, M) for d in (OURS, ALT, GCC)}
    T += ["## Detection, all runs (cm_ = mean over configurations; plain extra columns pooled)", "",
          "| detector | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
    for d in (OURS, ALT, GCC):
        T.append(f"| {NAMES[d]} | " + " | ".join(GA.fmt(S[d].get(k), k) for k in keys) + " |")
    with open(OUT / "detection-summary.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector"] + list(S[OURS]))
        for d in (OURS, ALT, GCC):
            w.writerow([NAMES[d]] + [S[d][k] for k in S[OURS]])
    # matched activation
    per, inh = matched(det)
    T += ["", "## Matched activation (periods where ours and the alternative are both off at a - 0.5 s)", ""]
    rowsA = []
    for d in (OURS, ALT, GCC):
        pooled = act_stats([x for c in per for x in per[c][d]])
        cfgs = {c: act_stats(per[c][d]) for c in per if per[c][d]}
        cw = {k: (float(np.mean([v[k] for v in cfgs.values()])) if not k.endswith("_ms") else
                  float(np.median([v[k] for v in cfgs.values()]))) for k in ("w400", "w600", "w1000", "never", "p50_ms", "p90_ms")}
        rowsA.append((d, pooled, cw, len(cfgs)))
    inh_c = {d: float(np.mean([inh[c][d][0] / inh[c][d][1] for c in inh if inh[c][d][1]])) for d in (OURS, ALT)}
    T += ["| detector | weighting | periods / configurations | within 400 ms | 600 ms | 1000 ms | never | p50 ms | p90 ms |",
          "|---|---|---|---|---|---|---|---|---|"]
    for d, pooled, cw, nc in rowsA:
        T.append(f"| {NAMES[d]} | configuration-weighted | {nc} cfg | " + " | ".join(f3(cw[k], 0 if k.endswith('_ms') else 3)
                                                                         for k in ("w400", "w600", "w1000", "never", "p50_ms", "p90_ms")) + " |")
        T.append(f"| {NAMES[d]} | pooled | {pooled['n'] if pooled else 0} periods | " + (" | ".join(
            f3(pooled[k], 0 if k.endswith('_ms') else 3) for k in ("w400", "w600", "w1000", "never", "p50_ms", "p90_ms")) if pooled else "-") + " |")
    T += ["", f"Inherited share (configuration mean): ours {inh_c[OURS]:.3f}, alternative {inh_c[ALT]:.3f}.", ""]
    # per family / queue, detection
    fam = defaultdict(list)
    for r in det:
        fam[L[(r["campaign"], r["run"])]["family"]].append(r)
    T += ["## Detection by scenario family (cm_ = mean over the family's configurations)", "",
          "| family | runs | detector | precision | alarm on | matched within 400 ms | matched p50 ms | on at harm | FA starts | FA-on CLEAR | clear p50 s |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    famrows = []
    for fm, rs in sorted(fam.items()):
        pf, _i = matched(rs)
        for d in (OURS, ALT):
            c = GA.cols(rs, d, M)
            st = act_stats([x for cc in pf for x in pf[cc][d]])
            T.append(f"| {fm} | {len(rs)} | {NAMES[d]} | {f3(c['P_C'])} | {f3(c['alarm_on'])} | {f3(st['w400']) if st else '-'} | "
                     f"{f3(st['p50_ms'], 0) if st else '-'} | {f3(c['on_at_harm'])} | {f3(c['FA_C_starts'], 2)} | {f3(c['cm_fa_on_clear'])} | "
                     f"{f3(c['cm_clear_p50'], 2)} |")
            famrows.append({"family": fm, "runs": len(rs), "detector": NAMES[d], **{k: c[k] for k in ("P_C", "alarm_on", "on_at_harm", "FA_C_starts", "cm_fa_on_clear", "cm_clear_p50")},
                            "matched_n": st["n"] if st else 0, "matched_w400": st["w400"] if st else None, "matched_p50_ms": st["p50_ms"] if st else None})
    with open(OUT / "detection-by-family.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(famrows[0]))
        w.writeheader()
        w.writerows(famrows)
    # paired per configuration, detection
    byc = defaultdict(list)
    for r in det:
        byc[CF.cfg_of(r["run"])].append(r)
    pair = []
    for c, rs in sorted(byc.items()):
        o, a = GA.cols(rs, OURS, M), GA.cols(rs, ALT, M)
        so = act_stats(per[c][OURS]) if c in per else None
        sa = act_stats(per[c][ALT]) if c in per else None
        meta = pc.get(c, {})
        row = {"config": c, "family": rs[0] and L[(rs[0]["campaign"], rs[0]["run"])]["family"], "queue": meta.get("queue"),
               "controller": meta.get("controller"), "topology": meta.get("topology"), "load_U": meta.get("load_U"), "runs": len(rs),
               "runs_ids": " ".join(r["run"] for r in rs), "matched_periods": so["n"] if so else 0}
        for k in ("P_C", "alarm_on", "on_at_harm", "FA_C_starts", "cm_fa_on_clear", "cm_fa_on_outside", "cm_clear_p50"):
            row[f"ours_{k}"], row[f"alt_{k}"] = o[k], a[k]
            row[f"diff_{k}"] = None if o[k] is None or a[k] is None else a[k] - o[k]
        for k in ("w400", "p50_ms", "never"):
            row[f"ours_act_{k}"] = so[k] if so else None
            row[f"alt_act_{k}"] = sa[k] if sa else None
        pair.append(row)
    with open(OUT / "detection-paired-config.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(pair[0]))
        w.writeheader()
        w.writerows(pair)
    # grouping
    rows_alt = [r for r in jl(W / "rows.jsonl") if "error" not in r and keep(r["run"])]
    gbad = [(r["run"], r["error"][:150]) for r in jl(W / "rows.jsonl") if "error" in r]
    names_alt = {r["run"] for r in rows_alt}
    rows_ours = [r for r in jl(CR / "rescore" / "rows-emu.jsonl") if "error" not in r and r["run"] in names_alt]
    T += ["", f"## Grouping (list G: {len(G)} runs; alternative rows {len(rows_alt)}, errors {len(gbad)} {gbad[:3]}; ours restricted to the same runs: {len(rows_ours)})", ""]
    gk = ["F1", "ARI", "exact", "outside", "ungrouped_end", "end_exact"] + [f"ex{k}" for k in KS] + ["ms_per_event"]
    GR = {}
    T += ["| events from | method | configurations | " + " | ".join(gk) + " | exact n / N | complete configurations | split / mixed at end | events |",
          "|---|---|---|" + "---|" * len(gk) + "---|---|---|---|"]
    for lab, rs in (("our detector", rows_ours), (ALT_NAME, rows_alt)):
        for m, mn in (("v2", "ours (variant S)"), ("unmerged", "reader R1 only (blocks)"), ("rfc8382", "RFC 8382 (corrected)"), ("hayes", "Hayes (corrected)"), ("dcw", "DCW")):
            p = grp(rs, m)
            GR[(lab, m)] = p
            T.append(f"| {lab} | {mn} | {len(p)} | " + " | ".join(f3(mean_of(p, k)[0], 4 if k == 'ms_per_event' else 3) for k in gk) +
                     f" | {sum(v['exact_n'] for v in p.values())} / {sum(v['leaves'] for v in p.values())} | {sum(v['complete'] for v in p.values())} | "
                     f"{sum(v['split_end'] for v in p.values())} / {sum(v['mixed_end'] for v in p.values())} | {sum(v['events'] for v in p.values())} |")
    T += ["", "Exact after k own events, pooled n / eligible:", "", "| events from | " + " | ".join(f"k = {k}" for k in KS) + " |", "|---|" + "---|" * len(KS)]
    for lab in ("our detector", ALT_NAME):
        p = GR[(lab, "v2")]
        T.append(f"| {lab} | " + " | ".join(f"{sum(v[f'ex{k}_n'] for v in p.values())} / {sum(v[f'ex{k}_N'] for v in p.values())}" for k in KS) + " |")
    # event construction
    bo = {r["run"]: r for r in jl(CR / "rescore" / "build-emu.jsonl") if "error" not in r and r["run"] in names_alt}
    ba = {r["run"]: r for r in jl(W / "build.jsonl") if "error" not in r and r["run"] in names_alt}
    ek = ("mem_obs", "miss", "non_obs", "fa")
    sk = ("events", "planned", "planned_none", "planned_split", "unmatched", "multi_alarm")
    T += ["", "## Event construction (summed over the same grouping runs)", "",
          "| events from | " + " | ".join(ek + sk) + " | late alarms |", "|---|" + "---|" * (len(ek) + len(sk) + 1)]
    for lab, B in (("our detector", bo), (ALT_NAME, ba)):
        T.append(f"| {lab} | " + " | ".join(str(sum(r["counts"][k] for r in B.values())) for k in ek) + " | " +
                 " | ".join(str(sum(r["stats"].get(k, 0) for r in B.values())) for k in sk) +
                 f" | {sum(len(r['split'].get('late', [])) for r in B.values())} |")
    # onset spread (approximate): own events of a true leaf, marked members, alarm start nearest the event start
    sp_ours = {(r["campaign"], r["run"]): r["spans"]["n6"] for r in jl(CR / "rescore" / "spans.jsonl")}
    sp_alt = {(r["campaign"], r["run"]): r["alt_spans"] for r in det}
    spread = {"our detector": [], ALT_NAME: []}
    for lab, B, SP, idx in (("our detector", bo, sp_ours, 2), (ALT_NAME, ba, sp_alt, 0)):
        for run, r in B.items():
            k = (r["campaign"], run)
            if k not in SP or not Path(r["cache"]).exists():
                continue
            ev = pickle.load(open(r["cache"], "rb"))
            for (t0, t1, _n), own, mk in zip(ev["events"], ev["own"], ev["marks"]):
                for leaf in own:
                    mem = ev["leaves"][leaf] & mk[0]
                    on = []
                    for c in mem:
                        cand = [(v[idx] if v[idx] is not None else v[0]) for v in SP[k].get(c, []) if t0 - 2.0 <= v[0] <= t1]
                        if cand:
                            on.append(min(cand, key=lambda x: abs(x - t0)))
                    if len(on) >= 2:
                        spread[lab].append(max(on) - min(on))
    T += ["", "Onset spread among the marked members of an event's own true leaf (approximate: the alarm start, or our onset "
          "field, nearest the event start within [start - 2 s, close]; s):", "",
          "| events from | spreads | p50 | p90 | p99 |", "|---|---|---|---|---|"]
    for lab, v in spread.items():
        T.append(f"| {lab} | {len(v)} | {f3(q(v, 50))} | {f3(q(v, 90))} | {f3(q(v, 99))} |")
    # grouping by family, paired per configuration
    T += ["", "## Grouping by scenario family (ours variant S; mean over configurations)", "",
          "| family | configurations | events from | F1 | ARI | exact | ex1 | ex10 | split / mixed at end |", "|---|---|---|---|---|---|---|---|---|"]
    famg = defaultdict(set)
    for r in rows_alt:
        famg[L.get((r["campaign"], r["run"]), {}).get("family", "?")].add(CF.cfg_of(r["run"]))
    for fm, cs in sorted(famg.items()):
        for lab in ("our detector", ALT_NAME):
            p = {c: v for c, v in GR[(lab, "v2")].items() if c in cs}
            T.append(f"| {fm} | {len(cs)} | {lab} | {f3(mean_of(p, 'F1')[0])} | {f3(mean_of(p, 'ARI')[0])} | {f3(mean_of(p, 'exact')[0])} | "
                     f"{f3(mean_of(p, 'ex1')[0])} | {f3(mean_of(p, 'ex10')[0])} | {sum(v['split_end'] for v in p.values())} / {sum(v['mixed_end'] for v in p.values())} |")
    gp = []
    for c in sorted(GR[("our detector", "v2")]):
        o, a = GR[("our detector", "v2")][c], GR[(ALT_NAME, "v2")].get(c)
        if a is None:
            continue
        meta = pc.get(c, {})
        row = {"config": c, "family": meta.get("family"), "queue": meta.get("queue"), "controller": meta.get("controller"),
               "true_groups": o["leaves"]}
        for k in ("F1", "ARI", "exact", "ungrouped_end", "end_exact", "ex1", "ex3", "ex5", "ex10", "split_end", "mixed_end", "events", "ms_per_event"):
            row[f"ours_{k}"], row[f"alt_{k}"] = o[k], a[k]
            row[f"diff_{k}"] = None if o[k] is None or a[k] is None else a[k] - o[k]
        for lab, key in (("our detector", "ours"), (ALT_NAME, "alt")):
            u = GR[(lab, "unmerged")].get(c)
            row[f"{key}_R1_groups_end"] = None if u is None else u["leaves"]
        gp.append(row)
    if gp:
        with open(OUT / "grouping-paired-config.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(gp[0]))
            w.writeheader()
            w.writerows(gp)
    # cost
    cost = [r for r in jl(W / "cost.jsonl") if "error" not in r]
    acks = sum(f["acks"] for r in cost for f in r["flows"].values())
    tg = sum(f["gcc_detect_s"] for r in cost for f in r["flows"].values())
    cpu = [r["cpu_s"] for r in det if "cpu_s" in r]
    T += ["", "## Cost", "", f"gcc.detect (Python replay): {tg:.1f} s for {acks} ACKs on {len(cost)} runs = "
          f"{(1e6 * tg / acks) if acks else float('nan'):.2f} us per ACK. Alternative per run (fresh ticks + our run_cusum for every flow "
          f"+ hold post-processing; the CUSUM is required for z(F1), z(F4)): process CPU p50 {q(cpu, 50) or 0:.1f} s, p90 {q(cpu, 90) or 0:.1f} s "
          f"over {len(cpu)} runs. Grouping ms per event: in the table above (median of runs, then mean over configurations)."]
    (OUT / "tables.md").write_text("\n".join(T) + "\n")
    figures(rowsA, S, pair, gp, GR)
    print("\n".join(T[:40]))


def figures(rowsA, S, pair, gp, GR):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    col = {OURS: "#c0504d", ALT: "#b07d2b", GCC: "#7f7f7f"}
    # matched activation (pooled shares within budgets)
    fig, ax = plt.subplots(figsize=(5, 3.4))
    xs = [0.4, 0.6, 1.0]
    for d, pooled, cw, _n in rowsA:
        if cw:
            ax.plot(xs, [cw["w400"], cw["w600"], cw["w1000"]], "o-", color=col[d], label=NAMES[d])
    ax.set_xlabel("budget after onset (s)")
    ax.set_ylabel("share of matched periods activated\n(mean over configurations)", fontsize=8)
    ax.set_ylim(0, 1.02)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "matched-activation.png", dpi=150)
    plt.close(fig)
    # timeliness vs unnecessary alarm-on time, per configuration (paired)
    fig, ax = plt.subplots(figsize=(5.2, 3.6))
    for key, d in (("ours", OURS), ("alt", ALT)):
        x = [p[f"{key}_cm_fa_on_clear"] for p in pair if p[f"{key}_cm_fa_on_clear"] is not None and p[f"{key}_act_w400"] is not None]
        y = [p[f"{key}_act_w400"] for p in pair if p[f"{key}_cm_fa_on_clear"] is not None and p[f"{key}_act_w400"] is not None]
        ax.scatter(x, y, s=8, alpha=0.4, color=col[d], label=f"{NAMES[d]} (configurations)")
        ax.plot([S[d]["cm_fa_on_clear"]], [np.mean(y) if y else np.nan], "*", ms=14, color=col[d], mec="k")
    ax.set_xlabel("share of CLEAR time with the alarm on")
    ax.set_ylabel("matched activation within 400 ms", fontsize=8)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "timeliness-vs-fa-on.png", dpi=150)
    plt.close(fig)
    if gp:
        fig, axs = plt.subplots(1, 2, figsize=(7.6, 3.5))
        for ax, k in zip(axs, ("exact", "ARI")):
            x = [g[f"ours_{k}"] for g in gp]
            y = [g[f"alt_{k}"] for g in gp]
            ax.scatter(x, y, s=10, alpha=0.5, color="#4a6fa5")
            ax.plot([0, 1], [0, 1], "k--", lw=0.8)
            ax.set_xlabel(f"{k}, events from our detector")
            ax.set_ylabel(f"{k}, events from GCC + our hold")
            ax.set_xlim(-0.02, 1.02)
            ax.set_ylim(-0.02, 1.02)
            ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(OUT / "grouping-paired.png", dpi=150)
        plt.close(fig)
        fig, ax = plt.subplots(figsize=(5, 3.4))
        for lab, c in (("our detector", OURS), (ALT_NAME, ALT)):
            p = GR[(lab, "v2")]
            ax.plot(KS, [mean_of(p, f"ex{k}")[0] for k in KS], "o-", color=col[c], label=f"events from {lab}")
        ax.set_xlabel("own congestion events of the group")
        ax.set_ylabel("exact groups (mean over configurations)", fontsize=8)
        ax.set_ylim(0, 1.02)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(OUT / "grouping-convergence.png", dpi=150)
        plt.close(fig)


if __name__ == "__main__":
    main()
