#!/usr/bin/env python3
"""5a report: frozen detector (v2-owd) weak spots over the in-scope v3 / K1 / K2 / K3 runs (a5/rows.jsonl, a5.py).

    a5_report.py   -> a5-report.md, a5-cells.jsonl

Per run (frozen rules, no change): GT-L (GT3 source B, 2 s window, gt_score_v2) precision = TP / (TP + FP), recall =
detected / episodes, alarm-on recall = alarm_on / episodes; false alarms per minute = FP / clear minutes (GT-L CLEAR
time summed over flows, after warm-up); detection delay p50 / p90 = GT-L TP latencies; GT-Q precision = matched alarm
starts / alarm starts (gtq_score, forward queue truth, flows except sub-ctrl); alarm on at harm = share of harmful
(GT-H 600 ms) episode onsets at which the alarm is on (r2.on_at_harm).
Per cell (run name without the seed), pooled over seeds: counts summed, delays pooled; seeds side by side. "Seeds
disagree" (proposed marker): the per-seed values of a metric span more than 0.20 (shares) or a factor 2 (false alarms
per minute, delay p50; only when the larger value is above 0.1 / min resp. 50 ms).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402

CTRL = "sub-ctrl"
SHARES = (("P", "GT-L precision"), ("R", "GT-L recall"), ("AON", "alarm-on recall"), ("QP", "GT-Q precision"),
          ("HARM", "alarm on at harm"))


def run_metrics(r):
    g = r["gtl2"]
    q = [x for x in (r["gtq"] or []) if x["flow"] != CTRL]
    h = (r["harm"] or {}).get("v2-owd", [0, 0])
    return {"tp": g["tp"], "fp": g["fp"], "ep": g["episodes"], "det": g["detected"], "aon": g.get("alarm_on", 0),
            "clear_min": g["clear_s"] / 60, "lat": list(g["latency"]),
            "qa": sum(x["alarms"] for x in q), "qm": sum(x["alarms_matched"] for x in q),
            "hon": h[0], "hn": h[1]}


def summarize(ms):
    s = defaultdict(float)
    lat = []
    for m in ms:
        for k, v in m.items():
            if k == "lat":
                lat += v
            else:
                s[k] += v
    div = lambda a, b: a / b if b else np.nan  # noqa: E731
    return {"P": div(s["tp"], s["tp"] + s["fp"]), "R": div(s["det"], s["ep"]), "AON": div(s["aon"], s["ep"]),
            "QP": div(s["qm"], s["qa"]), "HARM": div(s["hon"], s["hn"]), "FA": div(s["fp"], s["clear_min"]),
            "D50": float(np.percentile(lat, 50)) * 1e3 if lat else np.nan,
            "D90": float(np.percentile(lat, 90)) * 1e3 if lat else np.nan,
            "ep": int(s["ep"]), "hn": int(s["hn"]), "qa": int(s["qa"])}


def f(v, d=3):
    return "-" if v is None or not np.isfinite(v) else f"{v:.{d}f}"


def main():
    sc = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()}
    R = [json.loads(x) for x in (HERE / "a5" / "rows.jsonl").read_text().splitlines() if x.strip()]
    err = [r for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    seen = {}
    for r in R:                          # the two timing runs were scored twice (same code): keep one
        seen[r["run"]] = r
    R = list(seen.values())
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    cells = defaultdict(list)
    for r in R:
        m = run_metrics(r)
        cells[r["run"].rsplit("-r", 1)[0]].append((int(r["run"].rsplit("-r", 1)[1]), r, m))
    out = []
    for c, S in sorted(cells.items()):
        S.sort(key=lambda x: x[0])
        pool = summarize([m for _, _, m in S])
        per = {rep: summarize([m]) for rep, _, m in S}
        dis = []
        for k, lab in SHARES:
            v = [p[k] for p in per.values() if np.isfinite(p[k])]
            if len(v) >= 2 and max(v) - min(v) > 0.20:
                dis.append(lab)
        for k, lab, floor in (("FA", "false alarms / min", 0.1), ("D50", "delay p50", 50.0)):
            v = [p[k] for p in per.values() if np.isfinite(p[k])]
            if len(v) >= 2 and max(v) > floor and max(v) > 2 * max(min(v), 1e-9):
                dis.append(lab)
        st = sc.get(S[0][1]["run"], {})
        out.append({"cell": c, "campaign": st.get("campaign"), "aqm": S[0][1]["run"].rsplit("-", 2)[1]
                    if False else c.rsplit("-", 1)[1], "runs": len(S), "pool": pool, "per": per, "disagree": dis})
    (HERE / "a5-cells.jsonl").write_text("".join(json.dumps(x, default=float) + "\n" for x in out))
    allp = summarize([m for c in cells.values() for _, _, m in c])
    L = ["# 5a: frozen detector weak spots, in-scope v3 / K1 / K2 / K3 runs (POST-HOC scope v3; frozen detector, "
         "frozen scoring)\n",
         f"Client disconnects (standing rule): {len({r['run'] for r in R} & lost)} of {len(R)} runs had a client whose "
         "connection ended early.\n",
         f"Runs: {len(R)} scored, {len(err)} errors; cells: {len(out)}. Few-runs notice: most cells have 2 seeds (K2 / "
         "K3), K1 cells 5, v3 2; 1-run cells have no seed spread. GT-Q / harm need the router trace: cells without it "
         "show '-'.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n",
         "## All in-scope runs pooled\n",
         f"GT-L precision {f(allp['P'])}, recall {f(allp['R'])}, alarm-on recall {f(allp['AON'])}, GT-Q precision "
         f"{f(allp['QP'])}, alarm on at harm {f(allp['HARM'])}, false alarms / min {f(allp['FA'])}, delay p50 / p90 "
         f"{f(allp['D50'], 0)} / {f(allp['D90'], 0)} ms ({allp['ep']} GT-L episodes, {allp['hn']} harm onsets).\n"]
    by = defaultdict(list)
    for r in R:
        by[(sc.get(r["run"], {}).get("campaign"), r["run"].rsplit("-r", 1)[0].rsplit("-", 1)[1])].append(run_metrics(r))
    L.append("## By campaign and AQM (pooled)\n")
    L.append("| campaign | AQM | runs | GT-L P | GT-L R | alarm-on R | GT-Q P | on at harm | FA / min | delay p50 / p90 "
             "ms |")
    L.append("|---" * 10 + "|")
    for (camp, aqm), ms in sorted(by.items(), key=lambda x: (str(x[0][0]), x[0][1])):
        p = summarize(ms)
        L.append(f"| {camp} | {aqm} | {len(ms)} | {f(p['P'])} | {f(p['R'])} | {f(p['AON'])} | {f(p['QP'])} | "
                 f"{f(p['HARM'])} | {f(p['FA'])} | {f(p['D50'], 0)} / {f(p['D90'], 0)} |")
    L.append("")

    def seeds(x, k, d=3):
        return " / ".join(f"r{rep} {f(v[k], d)}" for rep, v in sorted(x["per"].items()))
    worst = [("P", "GT-L precision", False, 3), ("R", "GT-L recall", False, 3), ("AON", "alarm-on recall", False, 3),
             ("QP", "GT-Q precision", False, 3), ("HARM", "alarm on at harm", False, 3),
             ("FA", "false alarms per minute", True, 3), ("D90", "delay p90 (ms)", True, 0),
             ("D50", "delay p50 (ms)", True, 0)]
    for k, lab, high, d in worst:
        X = [x for x in out if np.isfinite(x["pool"][k]) and (k not in ("R", "AON", "D50", "D90") or x["pool"]["ep"] >= 5)
             and (k != "HARM" or x["pool"]["hn"] >= 5) and (k != "QP" or x["pool"]["qa"] >= 5)]
        X.sort(key=lambda x: -x["pool"][k] if high else x["pool"][k])
        L.append(f"## 10 worst cells: {lab}\n")
        L.append("| cell | campaign | runs | pooled | per seed | seeds disagree on |")
        L.append("|---|---|---|---|---|---|")
        for x in X[:10]:
            L.append(f"| {x['cell']} | {x['campaign']} | {x['runs']} | {f(x['pool'][k], d)} | {seeds(x, k, d)} | "
                     f"{', '.join(x['disagree']) or '-'} |")
        L.append("")
    L.append("## Every in-scope cell (pooled; seeds disagree)\n")
    L.append("| cell | campaign | runs | GT-L P | GT-L R | alarm-on R | GT-Q P | on at harm | FA / min | delay p50 / p90 ms "
             "| seeds disagree on |")
    L.append("|---" * 11 + "|")
    for x in out:
        p = x["pool"]
        L.append(f"| {x['cell']} | {x['campaign']} | {x['runs']} | {f(p['P'])} | {f(p['R'])} | {f(p['AON'])} | "
                 f"{f(p['QP'])} | {f(p['HARM'])} | {f(p['FA'])} | {f(p['D50'], 0)} / {f(p['D90'], 0)} | "
                 f"{', '.join(x['disagree']) or '-'} |")
    L.append("")
    (HERE / "a5-report.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
