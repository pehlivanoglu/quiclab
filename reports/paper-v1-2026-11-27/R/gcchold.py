#!/usr/bin/env python3
"""Quick diagnostic (user 2026-12-01): GCC overuse detector + a fixed post-processing hold H, against our detector.
Reading only on run folders; 12 existing testbed runs; no new traffic, no change to any detector.

GCC: the existing D2-gcc spans (reports/detector-r2-2026-11-16/r2.py:213-220: gcc.detect on the per-ACK OWD, then
gcc.episodes = spans from the update that enters "overusing" to the next update that leaves it; gcc.py:206-217), as
scored in the current tables (rnew.spans_new: detpass-2026-11-21 rows, then rescore/detbase.jsonl).
Hold (causal): each overuse span (a, b) becomes (a, b + H); spans that then overlap merge (a new overuse before the hold
expires extends the alarm from that overuse's end). b is the time GCC leaves "overusing", so b + H uses no future sample.
H = 0 is GCC unchanged. H in {0.5, 1, 3, 6} s are exploratory values, none chosen.
Ours: rescore/spans.jsonl n6 (detector of 2026-12-01), unchanged.

Scoring: Main(fork)'s rnew._run per run (same step-B truth, GT-L corrections, GT-H frames, confirmed rule PRE 0.5 s,
window to the end of the period) with the variants added as detectors; rnew.flow_tallies wrapped to add, per flow:
  on_clear  grid cells (5 ms) with the alarm on and the GT code CLEAR, in [WARM, duration - SHUT]
  on_out    grid cells with the alarm on outside every GT-L period (same range)
  dur       durations of the alarm spans starting after WARM (s)
Measures: rnew.measures unchanged (configuration means), plus pooled on_clear / CLEAR time, on_out / outside time,
alarm duration p50 / p90.

    gcchold.py   -> R/gcc-hold/rows.jsonl, R/gcc-hold/summary.csv, R/gcc-hold/perrun.csv, R/gcc-hold/fig.png, R/gcc-hold-quick.md
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402
import rnew as RN  # noqa: E402

OUT = HERE / "gcc-hold"
HOLDS = (0.5, 1.0, 3.0, 6.0)
RUNS = [("default sudden, drop-tail", "v4-A2-sburst-def-pfifo-r1"), ("default sudden, drop-tail", "v4-A2-sburst-def-pfifo-r2"),
        ("default sudden, CoDel", "v4-A2-sburst-def-codel-r1"), ("default sudden, CoDel", "v4-A2-sburst-def-codel-r2"),
        ("prolonged (persistent overload)", "v4-N2-spersist-def-pfifo-r1"), ("prolonged (long events)", "v3-C13-llong-s030-pfifo-r1"),
        ("gradual load (ramp)", "v4-A3-sramp-def-pfifo-r1"), ("viewers joining", "v4-A3-sjoin-def-codel-r1"),
        ("FQ-CoDel", "v4-A2-sburst-def-fq_codel-r1"), ("FQ-CoDel", "v4-A2-sburst-def-fq_codel-r2"),
        ("calm", "v4-A1-calm-base-pfifo-r1"), ("random loss", "v3-C15-nloss-s030u070-pfifo-r1")]
DETS = [("D2-gcc", "GCC (H = 0)")] + [(f"gcc+h{h:g}", f"GCC + {h:g} s hold") for h in HOLDS] + [("f6:n6", "our detector")]


def hold(spans, H):
    out = []
    for a, b in sorted((float(x[0]), float(x[1])) for x in spans):
        b = b + H
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


_orig = RN.flow_tallies


def tallies(f, sp, S, g1w, hl):
    d = _orig(f, sp, S, g1w, hl)
    code, inep = f["_code"], f["_inep"]
    n = len(code)
    lo, hi = int(S.WARM / S.GRID), min(n, n - int(S.SHUT / S.GRID))
    on = np.zeros(n, bool)
    for a, b in sp:
        on[max(0, int(a / S.GRID)):max(0, min(n, int(b / S.GRID) + 1))] = True
    seg = slice(lo, hi)
    d["x"] = {"on_clear": float((on[seg] & (code[seg] == S.CLEAR)).sum()) * S.GRID,
              "on_out": float((on[seg] & ~inep[seg]).sum()) * S.GRID,
              "dur": [round(b - a, 3) for a, b in sp if a >= S.WARM]}
    return d


def main():
    OUT.mkdir(exist_ok=True)
    lst = {r["run"]: r for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["D"] == "True"}
    RN.OUT = RN.W.OUT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")   # as rnew.py --out (outside quiclab)
    import d4score
    d4score.SCR = RN.OUT / "d4"
    RN._LINES = RN.stepb_lines()
    SP = RN.spans_new()
    RN._SP, RN._DETS = {}, tuple(d for d, _n in DETS)
    RN.flow_tallies = tallies
    rows = []
    for scen, run in RUNS:
        r = lst[run]
        k = (r["campaign"], run)
        sp = dict(SP[k])
        g = sp["D2-gcc"]
        for h in HOLDS:
            sp[f"gcc+h{h:g}"] = {s: hold(v, h) for s, v in g.items()}
        sp["D2-gcc"] = {s: hold(v, 0.0) for s, v in g.items()}
        RN._SP[k] = sp
        it = {"campaign": r["campaign"], "run": run, "rel": f".runs/{r['campaign']}/{run}", "fa_only": r["fa_only"] == "True"}
        o = RN.run_w(it)
        o["scenario"] = scen
        rows.append(o)
        print(run, "error" if "error" in o else "ok", flush=True)
    with open(OUT / "rows.jsonl", "w") as fh:
        for o in rows:
            fh.write(json.dumps(o, default=float) + "\n")
    report([o for o in rows if "error" not in o], [o["run"] for o in rows if "error" in o])


def pooled(rows, det):
    on_c = clr = on_o = out = 0.0
    dur = []
    for r in rows:
        for fo in r["flows"].values():
            d = fo["det"].get(det)
            if d is None:
                continue
            on_c += d["x"]["on_clear"]
            on_o += d["x"]["on_out"]
            clr += fo["clear_s"]
            out += fo["out_s"]
            dur += d["x"]["dur"]
    return {"fa_on_clear": on_c / clr if clr else None, "fa_on_out": on_o / out if out else None,
            "dur_p50": float(np.median(dur)) if dur else None, "dur_p90": float(np.percentile(dur, 90)) if dur else None,
            "spans": len(dur)}


def cols(rows, det, M):
    o = RN.measures(rows, M, det, lambda k: True)
    dd = o["dist"] or {"at": {}, "Q50": None, "Q90": None}
    v = lambda t: None if t is None else t[0]  # noqa: E731
    p = pooled(rows, det)
    return {"P_C": v(o["P_C"]), "FA_C_starts_per_h": v(o["FA_C"]), "FA_O_starts_per_h": v(o["FA_O"]),
            "fa_on_share_clear": p["fa_on_clear"], "fa_on_share_outside": p["fa_on_out"],
            "new_alarm": v(o["newR"]), "alarm_on": v(o["AON"]),
            "on_400ms": dd["at"].get(0.4) if dd["at"] else None, "on_600ms": dd["at"].get(0.6) if dd["at"] else None,
            "on_1000ms": dd["at"].get(1.0) if dd["at"] else None,
            "ton_p50_ms": None if dd["Q50"] is None else 1000 * dd["Q50"], "ton_p90_ms": None if dd["Q90"] is None else 1000 * dd["Q90"],
            "on_at_harm": v(o["H0.6_hon"]), "already_on_at_harm": v(o["H0.6_on0"]), "lead_ge_0.5s": v(o["H0.6_l05b"]),
            "lead_ge_1s": v(o["H0.6_l1b"]), "dur_p50_s": p["dur_p50"], "dur_p90_s": p["dur_p90"], "alarm_spans": p["spans"],
            "cfg_ev": o["cfg_ev"], "cfg_fa": o["cfg_fa"]}


def report(rows, bad):
    M = RN.meta()
    f = lambda x, d=3: "-" if x is None else f"{x:.{d}f}"  # noqa: E731
    S = {det: cols(rows, det, M) for det, _n in DETS}
    keys = list(next(iter(S.values())))
    with open(OUT / "summary.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["variant"] + keys)
        for det, name in DETS:
            w.writerow([name] + [S[det][k] for k in keys])
    per = []
    for r in rows:
        for det, name in DETS:
            c = cols([r], det, M)
            per.append({"scenario": r["scenario"], "run": r["run"], "variant": name, **c})
    with open(OUT / "perrun.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(per[0]))
        w.writeheader()
        w.writerows(per)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(4.6, 3.4))
        xs = [S[d]["fa_on_share_clear"] for d, _n in DETS[:-1]]
        ys = [S[d]["on_at_harm"] for d, _n in DETS[:-1]]
        ax.plot(xs, ys, "o-", color="#4a6fa5", label="GCC, H = 0 / 0.5 / 1 / 3 / 6 s")
        for (d, _n), x, y, h in zip(DETS[:-1], xs, ys, (0,) + HOLDS):
            ax.annotate(f"{h:g}", (x, y), textcoords="offset points", xytext=(4, -10), fontsize=8)
        ax.plot([S["f6:n6"]["fa_on_share_clear"]], [S["f6:n6"]["on_at_harm"]], "s", color="#c0504d", label="our detector")
        ax.set_xlabel("share of CLEAR time with the alarm on")
        ax.set_ylabel("alarm on at harm (GT-H 0.6 s)")
        ax.set_ylim(0, 1.02)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8, loc="lower right")
        fig.tight_layout()
        fig.savefig(OUT / "fig.png", dpi=150)
    except Exception as ex:  # noqa: BLE001
        print("figure not drawn:", ex)
    show = ["P_C", "FA_C_starts_per_h", "fa_on_share_clear", "fa_on_share_outside", "new_alarm", "alarm_on", "on_400ms", "on_600ms",
            "on_1000ms", "ton_p50_ms", "ton_p90_ms", "on_at_harm", "already_on_at_harm", "lead_ge_0.5s", "lead_ge_1s", "dur_p50_s", "dur_p90_s"]
    L = ["| variant | " + " | ".join(show) + " |", "|---|" + "---|" * len(show)]
    for det, name in DETS:
        L.append(f"| {name} | " + " | ".join(f(S[det][k], 0 if k.startswith("ton") else 2 if "per_h" in k or k.startswith("dur") else 3) for k in show) + " |")
    scen = defaultdict(list)
    for r in rows:
        scen[r["scenario"]].append(r)
    L2 = ["| scenario | runs | variant | alarm on | on at harm | already on at harm | CLEAR time with alarm on | FA starts / CLEAR h | new alarm |",
          "|---|---|---|---|---|---|---|---|---|"]
    for sc, rs in scen.items():
        for det, name in DETS:
            c = cols(rs, det, M)
            L2.append(f"| {sc} | {len(rs)} | {name} | {f(c['alarm_on'])} | {f(c['on_at_harm'])} | {f(c['already_on_at_harm'])} | "
                      f"{f(c['fa_on_share_clear'])} | {f(c['FA_C_starts_per_h'], 2)} | {f(c['new_alarm'])} |")
    (OUT / "tables.md").write_text("\n".join(L) + "\n\n" + "\n".join(L2) + "\n")
    print("\n".join(L))
    print("errors:", bad)


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        rr = [json.loads(x) for x in (OUT / "rows.jsonl").read_text().splitlines() if x.strip()]
        report([o for o in rr if "error" not in o], [o["run"] for o in rr if "error" in o])
    else:
        main()
