#!/usr/bin/env python3
"""Tables of C12 (c12.py rows) -> C12/*.csv and the numbers pasted into ../C12-delay-in-event.md (c12report.py).

    c12report.py            -> C12/c12-*.csv, C12/tables.md
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import c12  # noqa: E402

GROUPS = ("emulation dev 77", "second development set (no N1-N5)", "K6 E2 (GOP)", "K6 E3 (CoDel / fq_codel)",
          "together (no N4)", "simulation 100", "DENSE: simulation 300 (C2 L10)", "DENSE: simulation 1000 (C3 / C4)")
CLS = ("one link", "nested links", "different subtrees")
FNAME = {"x1_al": "x1 at own alarm", "x1_t0": "x1 at t0", "x1_cl": "x1 at close", "x1_mx": "x1 max in window",
         "x2_al": "x2 at own alarm", "x2_t0": "x2 at t0", "x2_cl": "x2 at close", "x2_mx": "x2 max in window",
         "rise_on": "rise: detector onset - t0", "rz": "rise: start of z1 >= 1 run - t0"}
KS = (0.5, 1.0, 2.0)


def few(n):
    return " **(FEW RUNS)**" if n < 3 else ""


def auc(neg, pos):
    """P(pos > neg) + 0.5 P(tie): different-leaf distance larger than same-leaf distance"""
    neg, pos = np.asarray([x for x in neg if x is not None]), np.asarray([x for x in pos if x is not None])
    if len(neg) < 20 or len(pos) < 20:
        return None
    allv = np.concatenate([neg, pos])
    order = allv.argsort(kind="mergesort")
    ranks = np.empty(len(allv))
    sv = allv[order]
    i = 0
    while i < len(sv):           # average ranks for ties
        j = i
        while j + 1 < len(sv) and sv[j + 1] == sv[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    rp = ranks[len(neg):].sum()
    return (rp - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def f2(x, d=2):
    return "-" if x is None else f"{x:.{d}f}"


def load():
    rows = [json.loads(x) for x in c12.ROWS.read_text().splitlines() if x.strip()]
    good = [r for r in rows if "error" not in r]
    bad = [r for r in rows if "error" in r]
    return good, bad


def main():
    rows, bad = load()
    out = []
    P = out.append
    by = defaultdict(list)
    for r in rows:
        by[r["group"]].append(r)
    P(f"rows {len(rows)}, errors {len(bad)}: " + ", ".join(f"{b['run']} {b['error'][:80]}" for b in bad))
    P("")
    P("| data set | runs | clients | events | queue types (runs) | GT1 | z1 |")
    P("|---|---|---|---|---|---|---|")
    for g in GROUPS:
        R = by[g]
        if not R:
            continue
        aq = defaultdict(int)
        for r in R:
            aq[r["aqm"]] += 1
        P(f"| {g}{few(len(R))} | {len(R)} | {sum(r['clients'] for r in R)} | {sum(r['events'] for r in R)} | "
          + ", ".join(f"{a} {n}" for a, n in sorted(aq.items(), key=lambda x: str(x[0]))) + f" | {sum(r['has_gt1'] for r in R)} / {len(R)} | "
          + ("GUESSED" if R[0]["z_guessed"] else "MEASURED") + " |")
    # ---------------- item 2: AUC + spreads
    acsv = []
    for src in ("plan", "gt1"):
        P("")
        P(f"### Item 2, truth {src}: AUC 'different leaf (no shared congested link)' against 'same leaf' (client-pair distance |a - b|), "
          f"per event class; n = sampled different-leaf pairs. Side: different leaves behind one shared congested link (AUC_shared).")
        for g in GROUPS:
            R = by[g]
            if not R:
                continue
            pool = defaultdict(list)
            for r in R:
                for k, v in r["auc"].items():
                    pool[k].extend(v)
            P("")
            P(f"**{g}**{few(len(R))}")
            P("")
            P("| value | " + " | ".join(f"{c}: AUC (n) / AUC_shared (n)" for c in CLS) + " |")
            P("|---|" + "---|" * len(CLS))
            for f in c12.FEATS:
                cells = []
                for c in CLS:
                    s0, s1, s2 = (pool.get(f"{src}|{c}|{f}|{j}", []) for j in (0, 1, 2))
                    a1, a2 = auc(s0, s1), auc(s0, s2)
                    acsv.append([src, g, c, f, len(s0), len(s1), a1, len(s2), a2])
                    cells.append(f"{f2(a1)} ({len(s1)}) / {f2(a2)} ({len(s2)})")
                P(f"| {FNAME[f]} | " + " | ".join(cells) + " |")
    with open(HERE / "c12-auc.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["truth", "data set", "event class", "value", "same-leaf pairs", "diff-leaf pairs", "AUC diff vs same",
                    "diff-leaf pairs shared link", "AUC shared vs same"])
        w.writerows(acsv)
    # per queue type, plan truth, all classes pooled
    P("")
    P("### Item 2 by queue type (plan truth, all event classes pooled): AUC different leaf (no shared link) vs same leaf")
    qcsv = []
    for g in GROUPS:
        R = by[g]
        if not R:
            continue
        aqs = sorted({r["aqm"] for r in R}, key=str)
        P("")
        P(f"**{g}**")
        P("")
        P("| value | " + " | ".join(f"{a} ({sum(1 for r in R if r['aqm'] == a)} runs)" for a in aqs) + " |")
        P("|---|" + "---|" * len(aqs))
        for f in c12.FEATS:
            cells = []
            for a in aqs:
                s0, s1 = [], []
                for r in R:
                    if r["aqm"] != a:
                        continue
                    for c in CLS:
                        s0 += r["auc"].get(f"plan|{c}|{f}|0", [])
                        s1 += r["auc"].get(f"plan|{c}|{f}|1", [])
                v = auc(s0, s1)
                qcsv.append([g, a, f, len(s0), len(s1), v])
                cells.append(f"{f2(v)} ({len(s1)})")
            P(f"| {FNAME[f]} | " + " | ".join(cells) + " |")
    with open(HERE / "c12-auc-queue.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "queue", "value", "same-leaf pairs", "diff-leaf pairs", "AUC"])
        w.writerows(qcsv)
    # spreads
    P("")
    P("### Item 2, spreads (plan truth): within one congested leaf, median over (leaf, event) of the p10-p90 width; between "
      "two congested leaves (no shared link), median |median A - median B|; units ms (x1), ms / 66 ms (x2), s (rise)")
    scsv = []
    for g in GROUPS:
        R = by[g]
        if not R:
            continue
        P("")
        P(f"**{g}**")
        P("")
        P("| value | " + " | ".join(f"{c}: within p50 (p90) / between p50 (n)" for c in CLS) + " |")
        P("|---|" + "---|" * len(CLS))
        for f in c12.FEATS:
            cells = []
            for c in CLS:
                ls = [x for r in R for x in r["leafstat"].get(f"plan|{c}|{f}", [])]
                wd = [x[3] - x[2] for x in ls if x[2] is not None and x[3] is not None]
                bt = [x[0] for r in R for x in r["sep"].get(f"plan|{c}|{f}|different leaves", []) if x[0] is not None]
                med = lambda v, p=50: float(np.percentile(v, p)) if v else None  # noqa: E731
                scsv.append([g, c, f, len(wd), med(wd), med(wd, 90), len(bt), med(bt), med(bt, 90)])
                cells.append(f"{f2(med(wd))} ({f2(med(wd, 90))}) / {f2(med(bt))} ({len(bt)})")
            P(f"| {FNAME[f]} | " + " | ".join(cells) + " |")
    with open(HERE / "c12-spread.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "event class", "value", "leaf-events", "within p10-p90 width p50", "p90",
                    "leaf pairs", "between |dmed| p50", "p90"])
        w.writerows(scsv)
    # ---------------- item 3: late mates
    P("")
    P("### Item 3: mates of 'mates missed' cuts (R1, C7 Part 2a / C8 item 5), judged not alarmed in the event; z1 / x1 = max "
      "over [t0, close]. Others = clients of other leaves not alarmed in that event (calm = leaf not congested by the plan).")
    P("")
    P("| data set | mates (events) | late <= 1 / 2 / 5 s / never | z1 p50 | share z1 >= 1 / 2 / 3 | x1 ms p50 | in-time mates z1 p50 / x1 p50 | "
      "other calm: share z1 >= 1 / 2 / 3 (n) | other congested: share >= 1 / 2 / 3 (n) |")
    P("|---|---|---|---|---|---|---|---|---|")
    lcsv = []
    for g in GROUPS:
        R = by[g]
        L = [x for r in R for x in r["late"]]
        if not R:
            continue
        if not L:
            P(f"| {g} | 0 | - | - | - | - | - | - | - |")
            continue
        z = np.array([x["z1"] for x in L], float)
        xx = np.array([x["x1"] for x in L], float)
        ls = [x["late_s"] for x in L]
        lt = [sum(1 for v in ls if v is not None and v <= s) for s in (1, 2, 5)] + [sum(1 for v in ls if v is None)]
        sh = [float(np.mean(z[np.isfinite(z)] >= t)) if np.isfinite(z).any() else None for t in c12.THR]
        iz = [x["intime_z1_med"] for x in L if x["intime_z1_med"] is not None]
        ix = [x["intime_x1_med"] for x in L if x["intime_x1_med"] is not None]
        ev = len({(x["ev"], r["run"]) for r in R for x in r["late"]})
        # others: one count per (event, leaf) case to avoid repeating the same event's others per mate
        seen, cn, cg, on_, og = set(), 0, [0, 0, 0], 0, [0, 0, 0]
        for r in R:
            for x in r["late"]:
                k = (r["run"], x["ev"], x["leaf"])
                if k in seen:
                    continue
                seen.add(k)
                cn += x["oth_calm_n"]
                on_ += x["oth_cong_n"]
                cg = [a + b for a, b in zip(cg, x["oth_calm_ge"])]
                og = [a + b for a, b in zip(og, x["oth_cong_ge"])]
        row = [g, len(L), ev, *lt, float(np.nanmedian(z)), *sh, float(np.nanmedian(xx)),
               float(np.median(iz)) if iz else None, float(np.median(ix)) if ix else None,
               cn, *[c / cn if cn else None for c in cg], on_, *[c / on_ if on_ else None for c in og]]
        lcsv.append(row)
        P(f"| {g}{few(len(R))} | {len(L)} ({ev}) | {' / '.join(map(str, lt))} | {f2(row[7])} | {' / '.join(f2(v) for v in sh)} | "
          f"{f2(row[11], 1)} | {f2(row[12])} / {f2(row[13], 1)} | {' / '.join(f2(c / cn if cn else None, 3) for c in cg)} ({cn}) | "
          f"{' / '.join(f2(c / on_ if on_ else None, 3) for c in og)} ({on_}) |")
    with open(HERE / "c12-late-mates.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "mates", "events", "late<=1", "late<=2", "late<=5", "never", "z1 p50", "z1>=1", "z1>=2", "z1>=3",
                    "x1 ms p50", "in-time z1 p50", "in-time x1 p50", "other calm n", "calm>=1", "calm>=2", "calm>=3",
                    "other congested n", "cong>=1", "cong>=2", "cong>=3"])
        w.writerows(lcsv)
    # all events
    P("")
    P("### Item 3, all events: share of clients with z1 max >= 1 / 2 / 3 in [t0, close], by plan truth (members of a congested "
      "leaf judged not alarmed / alarmed members / clients of calm leaves judged not alarmed). Emulation: measured z1 (side: "
      "the simulation's guessed formula on the same clients, and agreement)")
    P("")
    P("| data set | member judged out: n, >= 1 / 2 / 3 | alarmed member: n, >= 1 / 2 / 3 | calm judged out: n, >= 1 / 2 / 3 | "
      "guessed formula on emulation: member out / calm out >= 1 / 2 / 3 |")
    P("|---|---|---|---|---|")
    ecsv = []
    for g in GROUPS:
        R = by[g]
        if not R:
            continue
        tot = {}
        for lab in ("member judged out", "member alarmed", "calm judged out"):
            v = np.zeros(11)
            for r in R:
                for e in r["allev"]:
                    v += np.array(e[lab])
            tot[lab] = v
        cell = lambda v, off=2: f"{int(v[0])}, " + " / ".join(f2(v[off + j] / v[1], 3) if v[1] else "-" for j in range(3))  # noqa: E731
        gz = "-" if R[0]["z_guessed"] else (" / ".join(f2(tot['member judged out'][5 + j] / tot['member judged out'][1], 3) for j in range(3))
                                            + " ; " + " / ".join(f2(tot['calm judged out'][5 + j] / tot['calm judged out'][1], 3) for j in range(3)))
        P(f"| {g}{few(len(R))} | {cell(tot['member judged out'])} | {cell(tot['member alarmed'])} | {cell(tot['calm judged out'])} | {gz} |")
        ecsv.append([g] + [x for lab in ("member judged out", "member alarmed", "calm judged out") for x in tot[lab].tolist()])
    with open(HERE / "c12-allevents-z.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        hdr = ["n", "n_finite"] + [f"z>={t}" for t in (1, 2, 3)] + [f"guessed>={t}" for t in (1, 2, 3)] + [f"both>={t}" for t in (1, 2, 3)]
        w.writerow(["data set"] + [f"{lab}: {h}" for lab in ("member out", "member alarmed", "calm out") for h in hdr])
        w.writerows(ecsv)
    # measured vs guessed z (emulation)
    P("")
    P("### Measured z1 against the guessed formula (emulation; every client and event, z1 max in the window)")
    P("")
    P("| data set | n | median abs diff | agree at 1 / 2 / 3 | measured >= 1 / 2 / 3 | guessed >= 1 / 2 / 3 |")
    P("|---|---|---|---|---|---|")
    for g in GROUPS:
        R = [r for r in by[g] if r["zcmp"]]
        if not R:
            continue
        n = sum(r["zcmp"]["n"] for r in R)
        ag = [sum(r["zcmp"]["agree"][j] * r["zcmp"]["n"] for r in R if r["zcmp"]["agree"][j] is not None) / n for j in range(3)]
        me = [sum(r["zcmp"]["meas"][j] for r in R) for j in range(3)]
        gu = [sum(r["zcmp"]["gues"][j] for r in R) for j in range(3)]
        mad = float(np.median([r["zcmp"]["mad"] for r in R if r["zcmp"]["mad"] is not None]))
        P(f"| {g} | {n} | {mad:.3f} (median of runs) | {' / '.join(f2(a, 3) for a in ag)} | {' / '.join(map(str, me))} | {' / '.join(map(str, gu))} |")
    # ---------------- item 4a: splits avoided
    P("")
    P("### Item 4a: leaf-cutting splits of R1 (C7 Part 2a) that would not happen if every member of the cut leaf judged not alarmed "
      "in the split's event had z1 max >= value (upper estimate with the truth; knock-on effects not replayed). Wrong raises = clients "
      "of calm leaves judged not alarmed in those events with z1 max >= value.")
    P("")
    P("| data set | (split, leaf) | of which 'mates missed' | avoided at z1 >= 1 / 2 / 3 | 'mates missed' avoided at 1 / 2 / 3 | "
      "no judged-out member (cannot be avoided) | wrong raises in those events at 1 / 2 / 3 (calm judged out) |")
    P("|---|---|---|---|---|---|---|")
    scsv2 = []
    for g in GROUPS:
        R = by[g]
        if not R:
            continue
        S = [x for r in R for x in r["splits"]]
        mm = [x for x in S if any(c.startswith("mates missed") for c in x["class"])]
        av = lambda L, t: sum(1 for x in L if x["outs"] and x["zo_nan"] == 0 and x["zo_min"] is not None and x["zo_min"] >= t)  # noqa: E731
        no = sum(1 for x in S if not x["outs"])
        co = sum(x["calm_out"] for x in S)
        cr = [sum(x["calm_raised"][j] for x in S) for j in range(3)]
        row = [g, len(S), len(mm), *[av(S, t) for t in c12.THR], *[av(mm, t) for t in c12.THR], no, co, *cr]
        scsv2.append(row)
        P(f"| {g}{few(len(R))} | {len(S)} | {len(mm)} | {' / '.join(str(av(S, t)) for t in c12.THR)} | "
          f"{' / '.join(str(av(mm, t)) for t in c12.THR)} | {no} | "
          f"{' / '.join(f2(c / co, 3) if co else '-' for c in cr)} (n {co}) |")
    with open(HERE / "c12-splits-avoided.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "split-leaf units", "mates missed", "avoided z>=1", "z>=2", "z>=3", "mm avoided z>=1", "z>=2", "z>=3",
                    "no judged-out member", "calm judged out n", "raised>=1", ">=2", ">=3"])
        w.writerows(scsv2)
    # ---------------- item 4b: leaf pairs separated
    P("")
    P("### Item 4b: two congested leaves (plan truth, no shared congested link) separated when |median A - median B| > k x max(p10-p90 "
      "width A, B), k = 0.5 / 1 / 2; same rule on two random halves of one congested leaf = same-leaf clients separated wrongly. "
      "All event classes pooled. Side CSV: the IQR form.")
    sepcsv = []
    for g in GROUPS:
        R = by[g]
        if not R:
            continue
        P("")
        P(f"**{g}**{few(len(R))}")
        P("")
        P("| value | different leaves: separated at k 0.5 / 1 / 2 (pairs) | same leaf halves: separated at k 0.5 / 1 / 2 (halves) | "
          "different leaves, shared link: separated at 0.5 / 1 / 2 (pairs) |")
        P("|---|---|---|---|")
        for f in c12.FEATS:
            cells = []
            for kind in ("different leaves", "same leaf (halves)", "different leaves (shared congested link)"):
                v = [x for r in R for c in CLS for x in r["sep"].get(f"plan|{c}|{f}|{kind}", [])]
                v = [x for x in v if None not in x[:3]]
                sh = [sum(1 for d, wa, wb, *_ in v if d > k * max(wa, wb)) / len(v) if v else None for k in KS]
                vi = [x for x in v if None not in x[3:5]]
                shi = [sum(1 for d, _a, _b, ia, ib in vi if d > k * max(ia, ib)) / len(vi) if vi else None for k in KS]
                sepcsv.append([g, f, kind, len(v), *sh, len(vi), *shi])
                cells.append(f"{' / '.join(f2(s) for s in sh)} ({len(v)})")
            P(f"| {FNAME[f]} | " + " | ".join(cells) + " |")
    with open(HERE / "c12-separation.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["data set", "value", "kind", "n", "p10-p90 k0.5", "k1", "k2", "n iqr", "IQR k0.5", "k1", "k2"])
        w.writerows(sepcsv)
    # cost
    P("")
    P("### Wall time per run (read, s): " + ", ".join(f"{g}: p50 {np.median([r['wall_s'] for r in by[g]]):.1f}" for g in GROUPS if by[g]))
    (HERE / "tables.md").write_text("\n".join(out) + "\n")
    print("\n".join(out[:12]))


if __name__ == "__main__":
    main()
