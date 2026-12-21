#!/usr/bin/env python3
"""T1b tables from scratchpad/t1b/rows.jsonl and calm.jsonl (t1b.py) -> T1b/t1b-*.csv, T1b/tables.md."""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import t1b  # noqa: E402
import stepb_report as S  # noqa: E402

LAB = {"v3-x1": "detector v3", "frozen": "frozen detector", "D2-gcc": "GCC overuse", "D3-10ms-200ms": "fixed 10 ms / 200 ms",
       "D4-rfc8382": "RFC 8382 test", "D1-bw": "BBR bandwidth drop"}
QS = ("pfifo", "codel", "pie", "fq_codel", "red", "cake")


def F(v, d=3):
    return "-" if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else f"{v:.{d}f}"


def div(a, b):
    return a / b if b else math.nan


def fam(r):
    if r["aqm"] == "cake":
        return "cake"
    if r["aqm"] == "fq_codel":
        return "fq_codel"
    if r["topology"] == "access":
        return "access"
    if r["topology"] == "rev":
        return "reverse"
    if str(r["type"]).startswith(("calm", "neg")):
        return "calm / negative"
    return "other"


def pvec(c, pl):
    """GT-Q current (gray starts in the denominator, as gtq_score), GT-Q keep-overlapping with other collars false,
    same with other collars ignored (removed from the denominator), GT-L, GT-H (views.py: gray-only starts left out),
    GT1 (all merged starts)."""
    gray_only = c["n"] - c["q_tp"] - c["q_fp"]
    return [div(c["q_tp"], c["n"]), div(c["k_tp"], c["n"]), div(c["k_tp"], c["k_tp"] + c["i_fp"] + gray_only),
            pl, div(c["h_tp"], c["h_den"]), div(c["g1_tp"], c["n"])]


def pct(v, qs=(10, 50, 90)):
    return " / ".join(f"{np.percentile(v, q):.3f}" for q in qs) if len(v) else "-"


def main():
    rows = [json.loads(x) for x in (t1b.SCR / "rows.jsonl").read_text().splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    groups = {"all": lambda r: True, "all without CAKE": lambda r: not r["cake"]}
    for q in QS:
        groups[f"AQM {q}"] = (lambda q: lambda r: r["aqm"] == q)(q)
    L = [f"Rows {len(rows)} (errors {len(bad)}: {[b['run'] for b in bad]}). fb* runs in the 546 list: "
         f"{sum(r['fb'] for r in rows)}; CAKE runs: {sum(r['cake'] for r in rows)} (marked; 'all without CAKE' rows).", ""]

    def agg(pred, det):
        T, Q, T0, TW, acc, lab = [], [], [], [], Counter(), Counter()
        for r in rows:
            if not pred(r) or det not in r["det"]:
                continue
            x = r["det"][det]
            T += x["T"]
            Q += x["Q"]
            T0 += x["T0"]
            TW += x["TW"]
            acc.update(x["acc"])
            lab.update(x["lab"])
        return T, Q, T0, TW, acc, lab

    # ---------------- Q1
    L += ["## Q1. Flows without a forward GT-Q episode", ""]
    fl = Counter()
    for r in rows:
        for s, f in r["flows"].items():
            if f["noq"]:
                fl[("sub-ctrl" if f["sub_ctrl"] else "video", fam(r))] += 1
    tot_fl = sum(len(r["flows"]) for r in rows)
    L += [f"Flows: {tot_fl}; without a forward GT-Q episode: {sum(fl.values())} (" + ", ".join(f"{a} {b}: {n}" for (a, b), n in sorted(fl.items())) + ").", ""]
    st = Counter()
    for r in rows:
        x = r["det"].get("v3-x1")
        if not x:
            continue
        for s, f in r["flows"].items():
            pass
    L += ["| detector | starts in these flows (sub-ctrl / video) | by GT-L class: TP / in-episode / CLEAR / AMBIGUOUS / NO_DATA | inside a GT1 episode on the path | GT-Q precision current / with them false | GT-L precision all flows / without these flows |",
          "|---|---|---|---|---|---|"]
    q1csv = []
    for det in t1b.DETS:
        T, Q, T0, TW, acc, lab = agg(groups["all"], det)
        m = S.summarize(T, Q)
        n = acc["noq_starts"]
        pq = div(acc["q_tp"], acc["n"])            # as gtq_score: gray starts stay in the denominator (SB:163-170, :240)
        pq2 = div(acc["q_tp"], acc["n"] + n)
        tp, fp = sum(t.get("tp", 0) for t in T), sum(t.get("fp", 0) for t in T)
        pl2 = div(tp - acc["noq_l_tp"], tp + fp - acc["noq_l_tp"] - acc["noq_l_fp"])
        cl = [acc[f"noq_{k}"] for k in ("TP", "in-episode", "CLEAR", "AMBIGUOUS", "NO_DATA")]
        L.append(f"| {LAB[det]} | {n} ({acc['noq_starts|sub-ctrl']} / {acc['noq_starts|video']}) | {' / '.join(map(str, cl))} | {acc['noq_in_gt1']} | "
                 f"{F(pq)} (check {F(m['P_Q'])}) / {F(pq2)} | {F(m['P_L'])} / {F(pl2)} |")
        q1csv.append([LAB[det], n, acc["noq_starts|sub-ctrl"], acc["noq_starts|video"], *cl, acc["noq_in_gt1"], pq, m["P_Q"], pq2, m["P_L"], pl2])
    by_fam = defaultdict(Counter)
    for r in rows:
        x = r["det"].get("v3-x1")
        if x:
            by_fam[fam(r)]["starts"] += x["acc"].get("noq_starts", 0)
            by_fam[fam(r)]["runs"] += 1
            by_fam[fam(r)]["noq flows"] += sum(1 for f in r["flows"].values() if f["noq"])
    L += ["", "Detector v3 starts in these flows by run family: " + "; ".join(f"{k}: {v['starts']} starts, {v['noq flows']} flows, {v['runs']} runs" for k, v in sorted(by_fam.items())), ""]
    with open(HERE / "t1b-q1.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector", "starts", "sub-ctrl", "video", "TP", "in-episode", "CLEAR", "AMBIGUOUS", "NO_DATA", "in GT1", "P_Q", "P_Q check", "P_Q with them false", "P_L all", "P_L without"])
        w.writerows(q1csv)
    # ---------------- Q2
    nd = sum(f["np_drop_n"] for r in rows for f in r["flows"].values())
    na = sum(f["np_all_n"] for r in rows for f in r["flows"].values())
    ds = sum(f["np_drop_s"] for r in rows for f in r["flows"].values())
    ta = sum(f["t_all"] for r in rows for f in r["flows"].values())
    L += ["## Q2. need_path filter of GT-L", "",
          f"GT3 source B episodes (after warm-up): {na}; turned into AMBIGUOUS by the filter: {nd} ({div(nd, na):.3f}), {ds / 3600:.1f} h "
          f"({div(ds, ta):.3f} of all flow time).", "",
          "| detector | group | onset R on / off | alarm-on R on / off | FA per CLEAR flow-hour on / off | GT-L precision on / off | GT-L episodes on / off |", "|---|---|---|---|---|---|---|"]
    q2csv = []
    for det in t1b.DETS:
        for g in ("all", "all without CAKE", "AQM pfifo", "AQM codel", "AQM pie", "AQM fq_codel", "AQM red", "AQM cake"):
            T, Q, T0, TW, acc, lab = agg(groups[g], det)
            if not T:
                continue
            a, b = S.summarize(T, Q), S.summarize(T0, Q)
            if det == "v3-x1" or g == "all":
                L.append(f"| {LAB[det]} | {g} | {F(a['R'])} / {F(b['R'])} | {F(a['AON'])} / {F(b['AON'])} | {F(60 * a['FA'], 2)} / {F(60 * b['FA'], 2)} | "
                         f"{F(a['P_L'])} / {F(b['P_L'])} | {a['ep']} / {b['ep']} |")
            q2csv.append([LAB[det], g, a["R"], b["R"], a["AON"], b["AON"], 60 * a["FA"], 60 * b["FA"], a["P_L"], b["P_L"], a["ep"], b["ep"]])
    with open(HERE / "t1b-q2.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector", "group", "R on", "R off", "AON on", "AON off", "FA/h on", "FA/h off", "P_L on", "P_L off", "episodes on", "episodes off"])
        w.writerows(q2csv)
    # ---------------- Q3
    L += ["", "## Q3. Time and alarms per GT-L label", "", "| group | flow-hours | CLEAR | AMBIGUOUS | NO_DATA | inside an episode |", "|---|---|---|---|---|---|"]
    q3csv = []
    for g, pred in groups.items():
        fs = [f for r in rows if pred(r) for f in r["flows"].values()]
        if not fs:
            continue
        t = sum(f["t_all"] for f in fs)
        v = [sum(f[k] for f in fs) / t for k in ("t_clear", "t_amb", "t_nodata", "t_ep")]
        L.append(f"| {g} | {t / 3600:.1f} | " + " | ".join(F(x) for x in v) + " |")
        q3csv.append([g, t / 3600, *v])
    calm = [json.loads(x) for x in (t1b.SCR / "calm.jsonl").read_text().splitlines() if x.strip()] if (t1b.SCR / "calm.jsonl").exists() else []
    cb = [c for c in calm if "error" not in c]
    for g, pred in (("emulation calm runs (B2, 92)", lambda c: True), ("calm pfifo", lambda c: c["aqm"] == "pfifo"), ("calm codel", lambda c: c["aqm"] == "codel")):
        cs = [c for c in cb if pred(c)]
        t = sum(c["t_all"] for c in cs)
        if t:
            v = [sum(c[k] for c in cs) / t for k in ("t_clear", "t_amb", "t_nodata", "t_ep")]
            L.append(f"| {g} ({len(cs)} runs, {sum(c['episodes'] for c in cs)} GT-L episodes) | {t / 3600:.1f} | " + " | ".join(F(x) for x in v) + " |")
            q3csv.append([g, t / 3600, *v])
    with open(HERE / "t1b-q3-time.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "flow-hours", "CLEAR", "AMBIGUOUS", "NO_DATA", "in episode"])
        w.writerows(q3csv)
    # B2 calm alarm rates
    B2 = [json.loads(x) for x in (HERE.parent / "B" / "calm.jsonl").read_text().splitlines() if x.strip()]
    al = cl_al = w_s = c_s = 0
    for r in B2:
        if r["src"] != "emulation":
            continue
        for f in r["flows"].values():
            a, b = f.get("v3-x1", [0, 0])
            al += a
            cl_al += b
            w_s += f["wall_s"]
            c_s += f["clear_s"]
    L += ["", f"Calm runs (B2 rows, detector v3; spans not stored there, counts only): {al} alarms, {cl_al} in CLEAR cells; "
          f"{al / (w_s / 3600):.2f} alarms per wall flow-hour, {cl_al / (c_s / 3600):.2f} per CLEAR flow-hour.", ""]
    L += ["| detector | alarm starts: TP / in-episode / CLEAR / AMBIGUOUS / NO_DATA | FA per CLEAR flow-hour (current) | FA per wall-clock flow-hour (not TP, not in an episode / all time after warm-up) |", "|---|---|---|---|"]
    q3b = []
    for det in t1b.DETS:
        T, Q, T0, TW, acc, lab = agg(groups["all"], det)
        m = S.summarize(T, Q)
        fpw = sum(t.get("fp", 0) for t in TW)
        tt = acc["all_t"]
        cls = [lab.get(k, 0) for k in ("TP", "in-episode", "CLEAR", "AMBIGUOUS", "NO_DATA")]
        L.append(f"| {LAB[det]} | {' / '.join(map(str, cls))} | {F(60 * m['FA'], 2)} | {F(fpw / (tt / 3600), 2)} |")
        q3b.append([LAB[det], *cls, 60 * m["FA"], fpw / (tt / 3600)])
    with open(HERE / "t1b-q3-alarms.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector", "TP", "in-episode", "CLEAR", "AMBIGUOUS", "NO_DATA", "FA per CLEAR h", "FA per wall h"])
        w.writerows(q3b)
    # ---------------- Q4
    L += ["", "## Q4. Delay from the GT-L onset", "", "| detector | detected | negative (set to 0) | p50 / p90 clipped ms | p50 / p90 unclipped ms | unclipped p10 ms | in (1.9, 2.0] s |", "|---|---|---|---|---|---|---|"]
    q4 = []
    for det in t1b.DETS:
        T, *_ = agg(groups["all"], det)
        lat = np.array([v for t in T for v in t.get("lat", [])])
        lu = np.array([v for t in T for v in t.get("lat_u", [])])
        neg = int((lu < 0).sum())
        top = int(((lat > 1.9) & (lat <= 2.0)).sum())
        L.append(f"| {LAB[det]} | {len(lu)} | {neg} ({neg / len(lu):.3f}) | {1000 * np.percentile(lat, 50):.0f} / {1000 * np.percentile(lat, 90):.0f} | "
                 f"{1000 * np.percentile(lu, 50):.0f} / {1000 * np.percentile(lu, 90):.0f} | {1000 * np.percentile(lu, 10):.0f} | {top} ({top / len(lu):.3f}) |")
        q4.append([LAB[det], len(lu), neg, np.percentile(lat, 50), np.percentile(lat, 90), np.percentile(lu, 50), np.percentile(lu, 90), np.percentile(lu, 10), top])
    with open(HERE / "t1b-q4.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector", "detected", "negative", "p50 clipped s", "p90 clipped s", "p50 unclipped s", "p90 unclipped s", "p10 unclipped s", "in (1.9, 2.0]"])
        w.writerows(q4)
    # ---------------- Q6
    L += ["", "## Q6. How permissive each truth is", "", "| group | share of flow time in a GT-Q collar | in gray | in a GT-L 2 s window | GT-Q episodes | of these overlapping a GT-L episode |", "|---|---|---|---|---|---|"]
    q6 = []
    for g, pred in groups.items():
        fs = [f for r in rows if pred(r) for f in r["flows"].values()]
        if not fs:
            continue
        t = sum(f["t_all"] for f in fs)
        qn, qo = sum(f["q_n"] for f in fs), sum(f["q_ovl_gtl"] for f in fs)
        v = [sum(f[k] for f in fs) / t for k in ("t_collar", "t_gray", "t_gtlwin")]
        L.append(f"| {g} | " + " | ".join(F(x) for x in v) + f" | {qn} | {qo} ({div(qo, qn):.3f}) |")
        q6.append([g, *v, qn, qo])
    with open(HERE / "t1b-q6-time.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "collar share", "gray share", "GT-L window share", "GT-Q episodes", "overlapping GT-L"])
        w.writerows(q6)
    sh = Counter()
    for r in rows:
        sh.update(r["shift"])
    L += ["", "| alarms | GT-Q (current) | GT-Q, only collars of episodes overlapping GT-L (others false) | same, others ignored | GT-L | GT-H 600 | GT1 on the path |", "|---|---|---|---|---|---|---|"]
    q6b = []
    for det in t1b.DETS:
        T, Q, T0, TW, acc, lab = agg(groups["all"], det)
        m = S.summarize(T, Q)
        v = pvec(acc, m["P_L"])
        L.append(f"| {LAB[det]} | " + " | ".join(F(x) for x in v) + " |")
        q6b.append([LAB[det], *v])
    v = pvec(sh, div(sh["l_tp"], sh["l_tp"] + sh["l_fp"]))
    L.append("| *shifted detector v3 spans (100 shifts)* | " + " | ".join(F(x) for x in v) + " |")
    q6b.append(["shifted v3 spans", *v])
    with open(HERE / "t1b-q6-q7-precision.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["alarms", "P GT-Q", "P GT-Q keep-overlapping, others false", "P GT-Q keep-overlapping, others ignored", "P GT-L", "P GT-H 600", "P GT1"])
        w.writerows(q6b)
    # ---------------- Q7
    L += ["", "## Q7. GT1 as a precision truth", "", "Precision against GT1 on the client's path: column 'GT1 on the path' of the Q6 table (flows with a forward GT-Q episode, their W and median d_obs).", ""]
    T, Q, T0, TW, acc, lab = agg(groups["all"], "v3-x1")
    L.append(f"Detector v3 starts in flows without a forward GT-Q episode: {acc['noq_starts']}, of these inside a GT1 episode on the path: {acc['noq_in_gt1']}.")
    fs = [f for r in rows for f in r["flows"].values()]
    nf = len(fs)
    g1d = [x for f in fs for x in f["g1_dur"]]
    qd = [x for f in fs for x in f["q_dur"]]
    ld = [x for f in fs for x in f["l_dur"]]
    L += ["", "| truth | episodes | per flow | duration p10 / p50 / p90 s |", "|---|---|---|---|",
          f"| GT1 (on the client's path; an egress episode counts once per client behind it) | {len(g1d)} | {len(g1d) / nf:.1f} | {pct(g1d)} |",
          f"| GT-Q forward | {len(qd)} | {len(qd) / nf:.1f} | {pct(qd)} |", f"| GT-L | {len(ld)} | {len(ld) / nf:.1f} | {pct(ld)} |", ""]
    pk = defaultdict(list)
    for r in rows:
        for _h, q in r["gt1_peaks"]:
            if q == q:
                pk[r["aqm"]].append(q)
                pk["all"].append(q)
    L += ["Peak queueing delay per GT1 episode (q_max_ms of truth/gt1.csv; per egress episode; table only, no value chosen):", "",
          "| queue | episodes | p10 / p25 / p50 / p75 / p90 ms | share below 20 / 50 / 100 ms |", "|---|---|---|---|"]
    q7 = []
    for a in ["all", *QS, "mixab"]:
        v = np.array(pk.get(a, []))
        if not len(v):
            continue
        L.append(f"| {a} | {len(v)} | " + " / ".join(f"{np.percentile(v, q):.1f}" for q in (10, 25, 50, 75, 90)) + " | "
                 + " / ".join(f"{(v < x).mean():.3f}" for x in (20, 50, 100)) + " |")
        q7.append([a, len(v), *[np.percentile(v, q) for q in (10, 25, 50, 75, 90)], *[(v < x).mean() for x in (20, 50, 100)]])
    with open(HERE / "t1b-q7-gt1-peaks.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["queue", "episodes", "p10", "p25", "p50", "p75", "p90", "<20", "<50", "<100"])
        w.writerows(q7)
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print("ok", len(L))


if __name__ == "__main__":
    main()
