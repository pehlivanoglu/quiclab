#!/usr/bin/env python3
"""Quick test (user 2026-11-30): slope and loss windows of the frozen detector (shadow_v3_n6, G 72, 33 ms tick) made
equal. Frozen: slope F2 = F1[k] - F1[k-2] (2 intervals), loss rate over 0.1 s = 3 intervals.
    n6     frozen (recomputed here; must equal F6/rows.jsonl 'n6')
    s3l3   slope over 3 intervals (F1[k] - F1[k-3]), loss over 3 (unchanged)
    s2l2   slope over 2 (unchanged), loss over 2 intervals (0.066 s)
Nothing else changes (F2 floor 0.3682 ms, shadow_v2_frozen.py:35, and the calm statistics rule unchanged: F2's mean / sigma are learned from the
calm warm-up as before). Read only on run folders; outputs in analysis-cache/w23.

    w23.py spans [--jobs J]   -> ROOT/spans.jsonl
    w23.py score [--jobs J]   -> ROOT/score.jsonl  (F6/paper_score.py measures, no shifted copies)
    w23.py report             -> R/w23.md
"""
import json
import shutil
import sys
import tempfile
import types
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "F6"), str(P1 / "D4")]
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/w23")
G = 72.0
DETS = ("n6", "s3l3", "s2l2")
# chosen from the existing per-run scores (F6 rows): slope removal (noF2) moves the delay p50 most / loss removal
# (noloss) raises the false alarms most
SLOPE = ["v4-M-sburst-m2-capdrop-pfifo-r2", "v4-A2-sburst-def-codel-r2", "v4-E1-sburst-gop2000-pie-r2",
         "v4-M-sstress-m9-s030u070-codel-r2", "v4-T3-smild-u105-pfifo-r2"]
LOSS = ["v3-C6-sjoin-s030u070-pfifo-r1", "v4-A5-hindep-def-fq_codel-r2", "v3-C6-sjoin-s030u070-codel-r2",
        "v3-C4-sramp-s030u070-fq_codel-r1", "v3-G3-sburst-s030u070-fq_codel-r1"]
RUNS = SLOPE + LOSS
SET = "small"
_M = None
TYPE_CAP, N_PER_GROUP, REPS = 3, 15, 2


def cfg(run):
    import re
    return re.sub(r"-r\d+$", "", run)


def select():
    """set 'big': 15 slope-sensitive + 15 loss-sensitive configurations, 2 repetitions each, from the per-run F6 scores
    (ROOT/select.json, built from analysis-cache f6/rows.jsonl). Sensitivity of a configuration = mean over its
    repetitions of (delay p50 noF2 - n6) resp. (FA rule O noloss - n6); only configurations with >= 2 repetitions that
    have GT-L episodes; at most TYPE_CAP configurations per scenario type in each group; the two repetitions with the
    lowest r number. A configuration is in one group only."""
    import math
    from collections import defaultdict
    out = json.load(open(ROOT / "select.json"))
    z = lambda v: 0.0 if v is None or (isinstance(v, float) and math.isnan(v)) else v  # noqa: E731
    C = defaultdict(list)
    for o in out:
        C[cfg(o["run"])].append(o)
    C = {k: sorted(v, key=lambda o: int(o["run"].rsplit("-r", 1)[1]))[:REPS] for k, v in C.items() if len(v) >= REPS}
    sl = {k: sum(z(o["d50_noF2"]) - z(o["d50"]) for o in v) / len(v) for k, v in C.items()}
    lo = {k: sum(z(o["fa_noloss"]) - z(o["fa"]) for o in v) / len(v) for k, v in C.items()}
    used, groups = set(), {}
    for name, sc in (("slope", sl), ("loss", lo)):
        per, pick = defaultdict(int), []
        for k in sorted(sc, key=lambda k: -sc[k]):
            t = C[k][0]["type"]
            if k in used or per[t] >= TYPE_CAP:
                continue
            per[t] += 1
            used.add(k)
            pick.append({"cfg": k, "type": t, "aqm": C[k][0]["aqm"], "score": round(sc[k], 4),
                         "runs": [o["run"] for o in C[k]]})
            if len(pick) == N_PER_GROUP:
                break
        groups[name] = pick
    (ROOT / "set-big.json").write_text(json.dumps(groups, indent=1))
    for name, pick in groups.items():
        print(name)
        for p in pick:
            print(f"  {p['cfg']:45s} {p['type']:9s} {p['aqm']:9s} {p['score']:.3f}")


def use_set(name):
    global SET, SLOPE, LOSS, RUNS
    SET = name
    if name == "big":
        g = json.load(open(ROOT / "set-big.json"))
        SLOPE = [r for p in g["slope"] for r in p["runs"]]
        LOSS = [r for p in g["loss"] for r in p["runs"]]
        RUNS = SLOPE + LOSS
    elif name == "main":
        import f6curve                       # the paper's main detector list (539 runs, F6/f6curve.main_items)
        SLOPE, LOSS = [], []
        RUNS = sorted(rd.name for rd in f6curve.main_items())


def f(name):
    return ROOT / (name if SET == "small" else name.replace(".", f"-{SET}."))


def loss2():
    """in-memory copy of shadow_v2_step3 with the fused loss window 0.1 s -> 0.066 s (2 ticks of 33 ms)"""
    global _M
    if _M:
        return _M
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    V.setup()
    src = Path(s3.__file__).read_text()
    a = 'w = max(1, int(round((param if kind == "rate" else 0.1) / T)))'
    assert src.count(a) == 1
    m = types.ModuleType("s3_loss2")
    m.__file__ = s3.__file__
    exec(compile(src.replace(a, a.replace("else 0.1)", "else 0.066)")), m.__name__, "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    _M = m
    return m


def _span(rd):
    import f6pass as F
    import det_eval as d
    import k5_contrib as K
    import r2
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    F.B.b3.TMP_ROOT = ROOT / "ticks"
    before = K.folder_state(rd)
    F.B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    try:
        F.B.b3.patch_ticks(tmp)
        r2._setup()
        V.setup()
        run = d.Run(rd)
        fl, how = F.tick_frames(run, tmp)
        m2 = loss2()
        sp = {"n6": {}, "s3l3": {}, "s2l2": {}}
        for s, df in fl.items():
            sp["n6"][s] = F.B.triples(s3.run_cusum(df, V.LABEL, G, False), run.duration)
            d3 = df.copy()
            d3["F2"] = d3["F1"] - d3["F1"].shift(3)
            sp["s3l3"][s] = F.B.triples(s3.run_cusum(d3, V.LABEL, G, False), run.duration)
            sp["s2l2"][s] = F.B.triples(m2.run_cusum(df, V.LABEL, G, False), run.duration)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"run": rd.name, "campaign": rd.parent.name, "ticks": how, "spans": json.loads(json.dumps(sp))}


def span_w(rd):
    try:
        return _span(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def score(jobs):
    import paper_score as PS
    dets = tuple(f"w:{x}" for x in DETS)

    def spans():
        S = {}
        for x in open(f("spans.jsonl")):
            r = json.loads(x)
            if "error" not in r:
                S[(r["campaign"], r["run"])] = {f"w:{k}": v for k, v in r["spans"].items()}
        return S
    PS.spans = spans
    PS.MAIN = "none"
    PS.DETS = dets
    keep = {(json.loads(x)["campaign"], json.loads(x)["run"]) for x in open(f("spans.jsonl"))}
    ls = [x for x in PS.lines() if tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) in keep]

    def init():
        PS.init()
        PS.X.LEVELS = ()
        PS.X.BASES = dets
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, (f("score.jsonl")).open("w") as fh:
        for r in p.imap_unordered(PS.row_w, ls):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(r["run"], r.get("error", ""), flush=True)


def report():
    import d4report3 as R3
    noc = R3.NOC[1]
    S = [json.loads(x) for x in open(f("score.jsonl"))]
    S = [r for r in S if "error" not in r]
    sp = {json.loads(x)["run"]: json.loads(x) for x in open(f("spans.jsonl"))}
    f6 = {}
    for x in open(P1 / "F6" / "rows.jsonl"):
        if any(r in x[:200] for r in RUNS):
            r = json.loads(x)
            f6[r["run"]] = r["spans"]["n6"]
    same = [r for r in RUNS if r in sp and "spans" in sp[r] and f6.get(r) == sp[r]["spans"]["n6"]]
    lab = {"n6": "frozen (slope 2, loss 3)", "s3l3": "slope 3, loss 3", "s2l2": "slope 2, loss 2"}
    head = ["runs", "detector", "P rule C", "P rule O", "onset R", "alarm-on R", "delay p50 ms", "delay p90 ms",
            "FA rule C /h", "FA rule O /h", "on at harm GT-L", "alarms / flow-h"]
    L = ["# Slope and loss windows equal (quick test, 2026-11-30)", "",
         "Detector: shadow_v3_n6 (G 72, 33 ms interval). Frozen: slope F2 = F1[k] - F1[k-2] (2 intervals), loss rate over "
         "0.1 s (3 intervals). Variants: both over 3 intervals; both over 2. Nothing else changed (F2 floor and the calm "
         "statistics rule as frozen). Measures: F6/paper_score.py, need_path on, flows without sub-ctrl. R/w23.py.", "",
         f"Check: recomputed frozen spans equal F6/rows.jsonl 'n6' on {len(same)} / {len(RUNS)} runs.", "",
         "Runs chosen from the existing F6 per-run scores, not at random: 'slope runs' = removing the slope (noF2) moves "
         "the delay p50 most (about 140 -> 370 ms); 'loss runs' = removing the loss term (noloss) raises FA rule O most "
         "(x 3 to x 9).", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]

    def line(name, rs, det):
        y = R3.m(R3.agg(rs, f"w:{det}", noc))
        v = [name, lab[det], R3.f3(y["P_C"]), R3.f3(y["P_O"]), R3.f3(y["R"]), R3.f3(y["AON"]),
             f"{1000 * y['D50']:.0f}", f"{1000 * y['D90']:.0f}", f"{y['FA_C']:.2f}", f"{y['FA_O']:.2f}", R3.f3(y["H_L"]),
             f"{y['al_h']:.1f}"]
        return "| " + " | ".join(str(x) for x in v) + " |"
    for name, grp in (("slope runs (5)", SLOPE), ("loss runs (5)", LOSS), ("all 10", RUNS)):
        rs = [r for r in S if r["run"] in grp]
        for det in DETS:
            L.append(line(name, rs, det))
    L += ["", "## Per run", "", "| run | detector | onset R | delay p50 ms | delay p90 ms | FA rule C /h | FA rule O /h | alarms / flow-h |",
          "|---|---|---|---|---|---|---|---|"]
    for run in RUNS:
        rs = [r for r in S if r["run"] == run]
        for det in DETS:
            y = R3.m(R3.agg(rs, f"w:{det}", noc))
            L.append(f"| {run} | {lab[det]} | {R3.f3(y['R'])} | {1000 * y['D50']:.0f} | {1000 * y['D90']:.0f} | "
                     f"{y['FA_C']:.2f} | {y['FA_O']:.2f} | {y['al_h']:.1f} |")
    (HERE / "w23.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


KEYS = [("P_C", "P rule C", 3), ("P_O", "P rule O", 3), ("R", "onset R", 3), ("AON", "alarm-on R", 3),
        ("D50", "delay p50 ms", "ms"), ("D90", "delay p90 ms", "ms"), ("FA_C", "FA rule C /h", 2),
        ("FA_O", "FA rule O /h", 2), ("H_L", "on at harm GT-L", 3), ("al_h", "alarms / flow-h", 1)]


def fmt(v, k):
    import math
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "-"
    return f"{1000 * v:.0f}" if k == "ms" else f"{v:.{k}f}"


def report_big():
    import math
    import d4report3 as R3
    noc = R3.NOC[1]
    g = json.load(open(ROOT / "set-big.json"))
    S = [json.loads(x) for x in open(f("score.jsonl"))]
    bad = [r["run"] for r in S if "error" in r]
    S = [r for r in S if "error" not in r]
    sp = {json.loads(x)["run"]: json.loads(x) for x in open(f("spans.jsonl"))}
    f6 = {}
    for x in open(P1 / "F6" / "rows.jsonl"):
        r = json.loads(x)
        if r["run"] in set(RUNS) and "spans" in r:
            f6[r["run"]] = r["spans"]["n6"]
    same = [r for r in RUNS if r in sp and "spans" in sp[r] and f6.get(r) == sp[r]["spans"]["n6"]]
    lab = {"n6": "frozen (slope 2, loss 3)", "s3l3": "slope 3, loss 3", "s2l2": "slope 2, loss 2"}
    by = {}
    for r in S:
        by.setdefault(cfg(r["run"]), []).append(r)
    Y = {c: {d: R3.m(R3.agg(rs, f"w:{d}", noc)) for d in DETS} for c, rs in by.items()}

    def ok(v):
        return v is not None and not (isinstance(v, float) and math.isnan(v))
    L = ["# Slope and loss windows equal: 30 configurations x 2 repetitions (2026-11-30)", "",
         "Detector: shadow_v3_n6 (G 72, 33 ms interval). Frozen: slope F2 = F1[k] - F1[k-2] (2 intervals), loss rate over "
         "0.1 s (3 intervals). Variants: both over 3 intervals (s3l3); both over 2 (s2l2). Nothing else changed (F2 floor "
         "0.3682 ms (shadow_v2_frozen.py:35) and the calm statistics rule as frozen). Measures: F6/paper_score.py, need_path on, flows without sub-ctrl. "
         "R/w23.py --set big.", "",
         f"Runs scored: {len(S)} (errors: {', '.join(bad) or 'none'}). Check: recomputed frozen spans equal F6/rows.jsonl "
         f"'n6' on {len(same)} / {len(RUNS)} runs.", "",
         "Selection (not random; R/w23.py select): configurations with >= 2 repetitions, ranked by the F6 per-run scores. "
         "Slope group: mean over repetitions of (delay p50 without slope - frozen), largest 15. Loss group: mean of "
         "(FA rule O without loss - frozen), largest 15. At most 3 configurations per scenario type in each group; the two "
         "lowest repetitions. Lists in analysis-cache w23/set-big.json and at the end.", "",
         "## Mean over configurations (each configuration: its 2 repetitions pooled); pooled over all runs beside", ""]
    head = ["group", "detector"] + [h for _, h, _ in KEYS]
    for title, mode in (("mean over configurations", "mean"), ("pooled over runs", "pool")):
        L += [f"### {title}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for name, cs in (("slope (15 cfg)", [p["cfg"] for p in g["slope"]]), ("loss (15 cfg)", [p["cfg"] for p in g["loss"]]),
                         ("all (30 cfg)", [p["cfg"] for p in g["slope"] + g["loss"]])):
            cs = [c for c in cs if c in Y]
            for d in DETS:
                if mode == "mean":
                    vals = []
                    for k, _, fm in KEYS:
                        xs = [Y[c][d][k] for c in cs if ok(Y[c][d][k])]
                        vals.append(fmt(sum(xs) / len(xs), fm) if xs else "-")
                else:
                    y = R3.m(R3.agg([r for r in S if cfg(r["run"]) in cs], f"w:{d}", noc))
                    vals = [fmt(y[k], fm) for k, _, fm in KEYS]
                L.append("| " + " | ".join([name, lab[d]] + vals) + " |")
        L.append("")
    L += ["## Direction per configuration against the frozen detector", "",
          "Configurations where the variant is lower / equal / higher than the frozen detector (2 repetitions pooled).", "",
          "| group | variant | delay p50 lower / eq / higher | delay p90 lower / eq / higher | FA rule O lower / eq / higher | "
          "onset R lower / eq / higher |", "|---|---|---|---|---|---|"]
    for name, cs in (("slope", [p["cfg"] for p in g["slope"]]), ("loss", [p["cfg"] for p in g["loss"]])):
        for d in ("s3l3", "s2l2"):
            cells = []
            for k in ("D50", "D90", "FA_O", "R"):
                lo = eq = hi = 0
                for c in cs:
                    a, b = Y[c]["n6"][k], Y[c][d][k]
                    if not (ok(a) and ok(b)):
                        continue
                    if abs(b - a) < 1e-9:
                        eq += 1
                    elif b < a:
                        lo += 1
                    else:
                        hi += 1
                cells.append(f"{lo} / {eq} / {hi}")
            L.append(f"| {name} | {lab[d]} | " + " | ".join(cells) + " |")
    L += ["", "## Per configuration (2 repetitions pooled)", "",
          "| group | configuration | type | queue | detector | onset R | delay p50 ms | delay p90 ms | FA rule C /h | FA rule O /h | alarms / flow-h |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name in ("slope", "loss"):
        for p in g[name]:
            if p["cfg"] not in Y:
                continue
            for d in DETS:
                y = Y[p["cfg"]][d]
                L.append(f"| {name} | {p['cfg']} | {p['type']} | {p['aqm']} | {lab[d]} | {fmt(y['R'], 3)} | {fmt(y['D50'], 'ms')} | "
                         f"{fmt(y['D90'], 'ms')} | {fmt(y['FA_C'], 2)} | {fmt(y['FA_O'], 2)} | {fmt(y['al_h'], 1)} |")
    (HERE / "w23-big.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def report_main():
    """main list (539 runs): mean over configurations (repetitions pooled), pooled beside; by queue and all; direction
    counts; per-configuration values to R/w23-main.csv"""
    import csv
    import math
    import d4report3 as R3
    noc = R3.NOC[1]
    S = [json.loads(x) for x in open(f("score.jsonl"))]
    bad = [r["run"] for r in S if "error" in r]
    S = [r for r in S if "error" not in r]
    sp = {}
    for x in open(f("spans.jsonl")):
        r = json.loads(x)
        sp[(r["campaign"], r["run"])] = r
    same = tot = 0
    for x in open(P1 / "F6" / "rows.jsonl"):
        r = json.loads(x)
        k = (r["campaign"], r["run"])
        if k in sp and "spans" in sp[k]:
            tot += 1
            same += r["spans"]["n6"] == sp[k]["spans"]["n6"]
    errs = [k[1] for k, v in sp.items() if "error" in v]
    lab = {"n6": "frozen (slope 2, loss 3)", "s3l3": "slope 3, loss 3", "s2l2": "slope 2, loss 2"}
    qname = {"pfifo": "pfifo", "codel": "CoDel", "pie": "PIE", "fq_codel": "FQ-CoDel", "red": "RED"}
    by, aqm = {}, {}
    for r in S:
        c = cfg(r["run"])
        by.setdefault(c, []).append(r)
        aqm[c] = qname.get(r.get("aqm"), "mixed-queue topology" if r.get("aqm") in (None, "mixed") else str(r.get("aqm")))
    Y = {c: {d: R3.m(R3.agg(rs, f"w:{d}", noc)) for d in DETS} for c, rs in by.items()}

    def ok(v):
        return v is not None and not (isinstance(v, float) and math.isnan(v))
    groups = [("all", sorted(by))] + [(q, sorted(c for c in by if aqm[c] == q)) for q in
                                     ("pfifo", "CoDel", "PIE", "FQ-CoDel", "RED", "mixed-queue topology")]
    groups += [(q, sorted(c for c in by if aqm[c] == q)) for q in sorted(set(aqm.values())) if q not in dict(groups)]
    groups = [(n, cs) for n, cs in groups if cs]
    nrun = lambda cs: sum(len(by[c]) for c in cs)  # noqa: E731
    L = ["# Slope and loss windows equal: main list (2026-11-30)", "",
         "Detector: shadow_v3_n6 (G 72, 33 ms interval). Frozen: slope F2 = F1[k] - F1[k-2] (2 intervals), loss rate over "
         "0.1 s (3 intervals). Variants: both over 3 intervals (s3l3); both over 2 (s2l2). Nothing else changed (F2 floor "
         "0.3682 ms (shadow_v2_frozen.py:35) and the calm statistics rule as frozen). Measures: F6/paper_score.py, need_path on, flows without sub-ctrl. "
         "R/w23.py --set main.", "",
         f"Run list: the paper's main detector list (F6/f6curve.main_items), {len(RUNS)} runs. Scored: {len(S)} runs, "
         f"{len(by)} configurations; span errors: {', '.join(errs) or 'none'}; score errors: {', '.join(bad) or 'none'}. "
         f"Check: recomputed frozen spans equal F6/rows.jsonl 'n6' on {same} / {tot} runs.", "",
         "Configuration = run name without the repetition suffix; its repetitions pooled. Per-configuration values: R/w23-main.csv.", ""]
    head = ["queue", "cfg / runs", "detector"] + [h for _, h, _ in KEYS]
    for title, mode in (("Mean over configurations", "mean"), ("Pooled over runs", "pool")):
        L += [f"## {title}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for name, cs in groups:
            for d in DETS:
                if mode == "mean":
                    vals = []
                    for k, _, fm in KEYS:
                        xs = [Y[c][d][k] for c in cs if ok(Y[c][d][k])]
                        vals.append(fmt(sum(xs) / len(xs), fm) if xs else "-")
                else:
                    y = R3.m(R3.agg([r for c in cs for r in by[c]], f"w:{d}", noc))
                    vals = [fmt(y[k], fm) for k, _, fm in KEYS]
                L.append("| " + " | ".join([name, f"{len(cs)} / {nrun(cs)}", lab[d]] + vals) + " |")
        L.append("")
    L += ["## Direction per configuration against the frozen detector", "",
          "Configurations where the variant is lower / equal / higher than the frozen detector (repetitions pooled); "
          "configurations without a value in either are left out.", "",
          "| queue | variant | delay p50 | delay p90 | FA rule C | FA rule O | onset R | alarm-on R | P rule O |",
          "|---|---|---|---|---|---|---|---|---|"]
    for name, cs in groups:
        for d in ("s3l3", "s2l2"):
            cells = []
            for k in ("D50", "D90", "FA_C", "FA_O", "R", "AON", "P_O"):
                lo = eq = hi = 0
                for c in cs:
                    a, b = Y[c]["n6"][k], Y[c][d][k]
                    if not (ok(a) and ok(b)):
                        continue
                    if abs(b - a) < 1e-9:
                        eq += 1
                    elif b < a:
                        lo += 1
                    else:
                        hi += 1
                cells.append(f"{lo} / {eq} / {hi}")
            L.append(f"| {name} | {lab[d]} | " + " | ".join(cells) + " |")
    (HERE / "w23-main.md").write_text("\n".join(L) + "\n")
    with open(HERE / "w23-main.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["configuration", "queue", "runs", "detector"] + [k for k, _, _ in KEYS])
        for c in sorted(by):
            for d in DETS:
                w.writerow([c, aqm[c], len(by[c]), d] + [Y[c][d][k] if ok(Y[c][d][k]) else "" for k, _, _ in KEYS])
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ROOT.mkdir(parents=True, exist_ok=True)
    if "--set" in a:
        use_set(a[a.index("--set") + 1])
    if a[0] == "select":
        select()
    elif a[0] == "report" and SET == "big":
        report_big()
    elif a[0] == "report" and SET == "main":
        report_main()
    elif a[0] == "spans":
        import f6pass as F
        if SET == "main":
            import f6curve
            its = f6curve.main_items()
        else:
            its = [rd for rd in F.items() if rd.name in set(RUNS)]
        print(len(its), "runs", flush=True)
        with Pool(jobs, maxtasksperchild=2) as p, (f("spans.jsonl")).open("w") as fh:
            for r in p.imap_unordered(span_w, its):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                print(r["run"], r.get("error", "ok"), flush=True)
    elif a[0] == "score":
        score(jobs)
    elif a[0] == "report":
        report()
