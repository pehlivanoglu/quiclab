#!/usr/bin/env python3
"""Round sigma floors (task 2026-11-30, 'Test of round sigma floors (1 ms)'). Nothing frozen is edited: the windows and
the floors are inputs (DETS below); each detector runs an in-memory copy of scripts/shadow_v2_step3.py with
  - the fused loss-rate window set to LOSS_W ticks (frozen: round(0.1 s / 0.033 s) = 3),
  - FLOORS replaced by the detector's floors (frozen: shadow_v2_frozen.FROZEN["OWD"]["floors"]; loss: LOSS_FLOOR 1e-3),
  - a counter of floor use (scored ticks of a signal with a finite value; floored = EWMA sigma below the floor).
The slope window: F2 = F1[k] - F1[k - slope] recomputed from the tick frame when slope != 2 (the tick files' W_G = 2).
Everything else as shadow_v3_n6 (G 72, 33 ms tick, theta, clip, calm rule, gate, loss cap, hold, masks, warm-up).

    R   windows slope 2 / loss 2 intervals, frozen floors      (= R/w23.py 's2l2')
    V   windows slope 2 / loss 2 intervals, floors F1 1 ms, F2 1 ms, F4 0.001 s (= 1 ms), F3 frozen (unused by v3),
        loss 0.001 (unchanged)
Check: 'n6' = shadow_v3_n6 itself (frozen module, frozen floors, windows 2 / 3) against F6/rows.jsonl 'n6'.

    fl1.py spans [--jobs J]          main list (539)        -> ROOT/fl1/spans.jsonl (spans n6 / R / V, floor counts)
    fl1.py score [--jobs J]          F6/paper_score.py measures for R and V -> ROOT/fl1/score.jsonl
    fl1.py build DET [--jobs J]      grouping lists (184 runs), C/cbuild chain, onsets of DET -> ROOT/fl1/build-DET.jsonl
    fl1.py rows DET [--jobs J]       S2B/s2b rows (S2C end hook) -> ROOT/fl1/rows-DET.jsonl
    fl1.py report                    -> R/fl1.md, R/fl1-det.csv, R/fl1-grp.csv
Read only on run folders (folder state checked in the detection pass; the grouping chain is levels.py's).
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import shutil
import sys
import tempfile
import types
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1.parent), str(P1 / "F6"), str(P1 / "D4"), str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2F"), str(P1 / "C")]
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27") / "fl1"
G = 72.0
FROZEN_FLOORS = {"F1": 0.2731, "F2": 0.3682, "F3": 0.004279, "F4": 0.004138}   # shadow_v2_frozen.py:35 (checked at run time)
DETS = {
    "R": {"slope": 2, "loss_w": 2, "floors": dict(FROZEN_FLOORS)},
    "V": {"slope": 2, "loss_w": 2, "floors": {"F1": 1.0, "F2": 1.0, "F3": FROZEN_FLOORS["F3"], "F4": 0.001}},
}
SIG = ("F1", "F2", "F4", "L")
_MOD = {}


def module(det):
    """in-memory copy of shadow_v2_step3 for DETS[det]"""
    if det in _MOD:
        return _MOD[det]
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    assert fz.FROZEN["OWD"]["floors"] == FROZEN_FLOORS
    V.setup()
    src = Path(s3.__file__).read_text()
    a = '        w = max(1, int(round((param if kind == "rate" else 0.1) / T)))\n'
    b = '        w = LOSS_W if kind == "fuse" else max(1, int(round(param / T)))\n'
    c = "            sig = max(math.sqrt(max(var[f], 0.0)), FLOORS.get(f, LOSS_FLOOR))\n"
    d = ("            _sd, _fl = math.sqrt(max(var[f], 0.0)), FLOORS.get(f, LOSS_FLOOR)\n"
         "            sig = max(_sd, _fl)\n"
         "            if np.isfinite(x[f][k]):\n"
         "                FLOOR_N[f] = FLOOR_N.get(f, 0) + 1\n"
         "                FLOOR_U[f] = FLOOR_U.get(f, 0) + (_sd < _fl)\n")
    assert src.count(a) == 1 and src.count(c) == 1
    m = types.ModuleType(f"s3_fl1_{det}")
    m.__file__ = s3.__file__
    exec(compile(src.replace(a, b).replace(c, d), m.__name__, "exec"), m.__dict__)
    for name in ("FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    m.FLOORS.clear()
    m.FLOORS.update(DETS[det]["floors"])
    m.LOSS_W = DETS[det]["loss_w"]
    m.FLOOR_N, m.FLOOR_U = {}, {}
    _MOD[det] = m
    return m


def frame(df, det):
    w = DETS[det]["slope"]
    if w == 2:
        return df
    d2 = df.copy()
    d2["F2"] = d2["F1"] - d2["F1"].shift(w)
    return d2


def run_det(df, det):
    import shadow_v3 as V
    m = module(det)
    m.FLOOR_N.clear()
    m.FLOOR_U.clear()
    res = m.run_cusum(frame(df, det), V.LABEL, G, False)
    cnt = {f: [m.FLOOR_N.get(f, 0), m.FLOOR_U.get(f, 0)] for f in SIG}
    return res, cnt


# ---------------------------------------------------------------------------------------------- detection
def _span(rd):
    import f6pass as F
    import det_eval as d
    import k5_contrib as K
    import r2
    import shadow_v3_n6 as N6
    F.B.b3.TMP_ROOT = ROOT / "ticks"
    before = K.folder_state(rd)
    F.B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    try:
        F.B.b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        fl, how = F.tick_frames(run, tmp)
        f = lambda x: round(float(run.duration if x == float("inf") else x), 4)  # noqa: E731
        sp = {"n6": {s: [(f(a), f(b), f(o)) for a, b, o in v] for s, v in N6.episodes(run).items()}}
        cnt = {}
        for det in DETS:
            sp[det], cnt[det] = {}, {}
            for s, df in fl.items():
                res, c = run_det(df, det)
                sp[det][s] = F.B.triples(res, run.duration)
                cnt[det][s] = c
        sat = relay_sat(run)
        masked = {s: [int(df.masked.sum()), len(df)] for s, df in fl.items()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"run": rd.name, "campaign": rd.parent.name, "ticks": how, "spans": json.loads(json.dumps(sp)), "floor": cnt,
            "relay_saturated": sat, "masked_ticks": masked}


def relay_sat(run):
    """per flow: [ACK rows, rows with relay_saturated != 0] from publishers/<pub>/<sub>-acks.csv[.zst] (read only)"""
    import io
    import subprocess
    import pandas as pd
    pub = next(iter(run.topology["publishers"]))
    out = {}
    for s in run.subs:
        f = run.path / "publishers" / pub / f"{s}-acks.csv"
        if f.exists():
            df = pd.read_csv(f, usecols=["relay_saturated"])
        elif f.with_name(f.name + ".zst").exists():
            raw = subprocess.run(["zstd", "-dcq", str(f.with_name(f.name + ".zst"))], capture_output=True, check=True).stdout
            df = pd.read_csv(io.BytesIO(raw), usecols=["relay_saturated"])
        else:
            out[s] = None
            continue
        out[s] = [len(df), int((df.relay_saturated.fillna(0) != 0).sum())]
    return out


def span_w(rd):
    try:
        return _span(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def score(jobs):
    import paper_score as PS
    dets = tuple(f"fl:{x}" for x in DETS)

    def spans():
        S = {}
        for x in open(ROOT / "spans.jsonl"):
            r = json.loads(x)
            if "error" not in r:
                S[(r["campaign"], r["run"])] = {f"fl:{k}": r["spans"][k] for k in DETS}
        return S
    PS.spans = spans
    PS.MAIN = "none"
    PS.DETS = dets
    keep = {(json.loads(x)["campaign"], json.loads(x)["run"]) for x in open(ROOT / "spans.jsonl")}
    ls = [x for x in PS.lines() if tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) in keep]
    print(len(ls), "runs", flush=True)

    def init():
        PS.init()
        PS.X.LEVELS = ()
        PS.X.BASES = dets
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, (ROOT / "score.jsonl").open("w") as fh:
        for k, r in enumerate(p.imap_unordered(PS.row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)


# ---------------------------------------------------------------------------------------------- grouping
GDET = None


def gpatch():
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import corr as X
    if getattr(fz, "_fl1_patched", None) == GDET:
        return X

    def episodes(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        m = module(GDET)
        out = {}
        for s, f in fz.tick_files(run, "OWD").items():
            res, _c = run_det(s3.load_flow(f), GDET)
            out[s] = s5.on_spans(res, m.THETA_ON)
        return out
    fz.episodes = episodes
    fz._v3_patched = True          # cbuild.patch() leaves it alone
    fz._fl1_patched = GDET
    X.CACHE = ROOT / f"cache-{GDET}"
    X.VARS = ("a",)
    return X


def ginit(det):
    global GDET
    GDET = det
    gpatch()


def gbuild_one(item):
    import cbuild
    res = cbuild._one(item)
    for x in res:
        x["level"] = f"fl:{GDET}"
    return res


def gpool(fn, its, jobs, out, init_args=None):
    with Pool(jobs, initializer=ginit if init_args else None, initargs=init_args or (), maxtasksperchild=4) as p, \
            out.open("w") as fh:
        for k, res in enumerate(p.imap_unordered(fn, its), 1):
            for x in (res if isinstance(res, list) else [res]):
                fh.write(json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if k % 20 == 0:
                print(f"  {k}/{len(its)}", flush=True)


# ---------------------------------------------------------------------------------------------- report
QN = {"pfifo": "pfifo", "codel": "CoDel", "pie": "PIE", "fq_codel": "FQ-CoDel", "red": "RED"}
KEYS = [("P_C", "P rule C", 3), ("P_O", "P rule O", 3), ("P_G1", "P vs GT1 (queue)", 3), ("R", "onset R", 3),
        ("AON", "alarm-on R", 3), ("D50", "delay p50 ms", "ms"), ("D90", "delay p90 ms", "ms"), ("FA_C", "FA rule C /h", 2),
        ("FA_O", "FA rule O /h", 2), ("H_L", "on at harm", 3), ("lead05", "lead >= 0.5 s", 3), ("lead1", "lead >= 1 s", 3),
        ("dur50", "alarm length p50 s", 2)]
DIR = ("D50", "D90", "FA_C", "FA_O", "R", "AON")


def ok(v):
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def fmt(v, k):
    if not ok(v):
        return "-"
    return f"{1000 * v:.0f}" if k == "ms" else f"{v:.{k}f}"


def cfg(run):
    return re.sub(r"-r\d+$", "", run)


def meta():
    """cell -> queue, controller, load U, type, random loss (S1/s1-cells.csv)"""
    out = {}
    for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv")):
        m = re.search(r"U ([\d.]+)", x["background"])
        q = x["queues"]
        out[x["cell"]] = {"queue": QN.get(q, q or "-"), "cc": {"bbr": "BBR", "copa": "Copa"}.get(x["cc"], x["cc"] or "-"),
                          "U": m.group(1) if m else "-", "type": x["type"], "rloss": x["random_loss"] == "yes"}
    return out


def jitter_ms(campaign, run):
    import yaml
    rel = Path(".runs") / campaign / run / "scenario.yaml"           # lookup: quiclab first, then the external disk
    f = next(p for p in (P1.parents[1] / rel, Path("/mnt/sbddisk/quiclab") / rel) if p.exists())
    sc = yaml.safe_load(f.read_text())
    j = 0.0
    for lk in sc.get("links", []) or []:
        for dd in ("forward", "reverse"):
            j = max(j, float((lk.get(dd) or {}).get("jitter_ms") or 0))
    for e in sc.get("events", []) or []:
        for v in [e] + [v for v in e.values() if isinstance(v, dict)]:
            if isinstance(v, dict) and v.get("jitter_ms"):
                j = max(j, float(v["jitter_ms"]))
    return j


def measures(y):
    y = dict(y)
    y["lead05"], y["lead1"] = y["lead_L"][2], y["lead_L"][3]
    return y


def report():
    import d4report3 as R3
    import cfg as CF
    import byk
    import numpy as np
    noc = R3.NOC[1]
    MT = meta()
    SP = [json.loads(x) for x in open(ROOT / "spans.jsonl")]
    sperr = [r["run"] for r in SP if "error" in r]
    SP = {(r["campaign"], r["run"]): r for r in SP if "error" not in r}
    f6 = {}
    for x in open(P1 / "F6" / "rows.jsonl"):
        r = json.loads(x)
        if (r["campaign"], r["run"]) in SP:
            f6[(r["campaign"], r["run"])] = r["spans"]["n6"]
    same = sum(1 for k in SP if f6.get(k) == SP[k]["spans"]["n6"])
    w23 = {}
    wf = ROOT.parent / "w23" / "spans-main.jsonl"
    if wf.exists():
        for x in open(wf):
            r = json.loads(x)
            if "spans" in r:
                w23[(r["campaign"], r["run"])] = r["spans"]["s2l2"]
    same_w = sum(1 for k in SP if k in w23 and w23[k] == SP[k]["spans"]["R"])
    S = [json.loads(x) for x in open(ROOT / "score.jsonl")]
    scerr = [r["run"] for r in S if "error" in r]
    S = [r for r in S if "error" not in r]
    jit = {}
    for r in S:
        jit[(r["campaign"], r["run"])] = jitter_ms(r["campaign"], r["run"])
    by = defaultdict(list)
    for r in S:
        by[cfg(r["run"])].append(r)
    Y = {c: {d: measures(R3.m(R3.agg(rs, f"fl:{d}", noc))) for d in DETS} for c, rs in by.items()}
    m_of = lambda c: MT.get(c, {"queue": "-", "cc": "-", "U": "-", "type": "-", "rloss": False})  # noqa: E731
    jl_of = lambda c: max((jit.get((r["campaign"], r["run"])) or 0) for r in by[c])  # noqa: E731
    reps = defaultdict(int)
    for c in by:
        reps[len(by[c])] += 1
    L = ["# Round sigma floors (1 ms): R against V", "",
         "R: shadow_v3_n6 with slope 2 / loss 2 intervals, frozen floors (F1 0.2731 ms, F2 0.3682 ms, F4 0.004138 s, loss "
         "0.001). V: the same with F1 1 ms, F2 1 ms, F4 0.001 s (1 ms); loss 0.001 unchanged. Nothing else changed. "
         "Measures: F6/paper_score.py, need_path on, video flows (sub-ctrl out). Every configuration counted once: its "
         "repetitions' counts summed, then the mean over configurations; pooled over runs beside. R/fl1.py.", "",
         f"Detection runs: {len(SP)} (span errors: {', '.join(sperr) or 'none'}; score errors: {', '.join(scerr) or 'none'}), "
         f"{len(by)} configurations; repetitions per configuration: " + ", ".join(f"{k}: {v}" for k, v in sorted(reps.items())) + ".",
         f"Check 1: recomputed frozen detector equals F6/rows.jsonl 'n6' on {same} of {len(SP)} runs.",
         f"Check 2: R equals R/w23.py 's2l2' (main list) on {same_w} of {len(SP)} runs" + ("" if w23 else " (w23 main spans not found)") + ".",
         "'P vs GT1 (queue)': the scoring has no precision against GT-Q episodes; GT1 (standing queue on a hop of the path) is "
         "the queue truth it scores precision against. FEW = fewer than 3 configurations in the group.", ""]
    na = nr = ns = mt = mn = 0
    for r in SP.values():
        for s, v in r["relay_saturated"].items():
            if v is None:
                na += 1
            else:
                nr += v[0]
                ns += v[1]
        for s, v in r["masked_ticks"].items():
            mt += v[0]
            mn += v[1]
    L += [f"Relay-saturated mask (Part 1, item 4; measured): ACK rows with relay_saturated != 0: {ns} of {nr} "
          f"({ns / nr if nr else 0:.6f}); flows without an ACK log: {na}. All masks together: {mt} of {mn} intervals "
          f"({mt / mn if mn else 0:.4f}) masked, all flows of the {len(SP)} runs.", ""]
    head = ["group", "cfg / runs", "det"] + [h for _, h, _ in KEYS]

    def block(title, groups):
        out = []
        for mode in ("mean", "pool"):
            out += [f"### {title}: {'mean over configurations' if mode == 'mean' else 'pooled over runs'}", "",
                    "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
            for name, cs in groups:
                if not cs:
                    continue
                few = " (FEW)" if len(cs) < 3 else ""
                for d in DETS:
                    if mode == "mean":
                        vals = []
                        for k, _, fm in KEYS:
                            xs = [Y[c][d][k] for c in cs if ok(Y[c][d][k])]
                            vals.append(fmt(sum(xs) / len(xs), fm) if xs else "-")
                    else:
                        y = measures(R3.m(R3.agg([r for c in cs for r in by[c]], f"fl:{d}", noc)))
                        vals = [fmt(y[k], fm) for k, _, fm in KEYS]
                    out.append("| " + " | ".join([name + few, f"{len(cs)} / {sum(len(by[c]) for c in cs)}", d] + vals) + " |")
            out.append("")
        return out
    allc = sorted(by)
    L += ["## a. Detection overall", ""] + block("a", [("all", allc)])
    for dim, key in (("queue type", "queue"), ("controller", "cc"), ("load U", "U")):
        vals = sorted({m_of(c)[key] for c in allc})
        L += [f"## b. By {dim}", ""] + block(f"b {dim}", [(v, [c for c in allc if m_of(c)[key] == v]) for v in vals])
    jl = sorted({jl_of(c) for c in allc})
    L += ["## b. By jitter level (largest jitter_ms on any link of the run's scenario.yaml)", ""] + \
        block("b jitter", [(f"{j:g} ms", [c for c in allc if jl_of(c) == j]) for j in jl])
    weak = [("slow rise (sjoin, hjoin)", [c for c in allc if m_of(c)["type"] in ("sjoin", "hjoin")]),
            ("FQ-CoDel", [c for c in allc if m_of(c)["queue"] == "FQ-CoDel"]),
            ("random loss (S1 cells with random loss)", [c for c in allc if m_of(c)["rloss"]]),
            ("calm at load 0.85", [c for c in allc if m_of(c)["type"] == "calm" and m_of(c)["U"] == "0.85"]),
            ("Hayes et al. set-up (hytb)", [c for c in allc if m_of(c)["type"] == "hytb"])]
    L += ["## c. Weak spots", "", "Groups with no configuration in the main list are listed as empty: " +
          (", ".join(n for n, cs in weak if not cs) or "none") + ".", ""] + block("c", weak)
    L += ["## d. Direction per configuration (V against R; repetitions pooled)", "",
          "| group | " + " | ".join(f"{k} lower / eq / higher" for k in DIR) + " |", "|---|" + "---|" * len(DIR)]
    for name, cs in [("all", allc)] + [(v, [c for c in allc if m_of(c)["queue"] == v]) for v in sorted({m_of(c)["queue"] for c in allc})]:
        cells = []
        for k in DIR:
            lo = eq = hi = 0
            for c in cs:
                a, b = Y[c]["R"][k], Y[c]["V"][k]
                if not (ok(a) and ok(b)):
                    continue
                if abs(b - a) < 1e-12:
                    eq += 1
                elif b < a:
                    lo += 1
                else:
                    hi += 1
            cells.append(f"{lo} / {eq} / {hi}")
        L.append(f"| {name} ({len(cs)} cfg) | " + " | ".join(cells) + " |")
    L.append("")
    # tolerance from the repetitions of R
    L += ["## Proposed tolerance for 'no change' (from the spread between repetitions under R)", "",
          "Computed on the configurations with >= 2 repetitions (R only): (1) per configuration, |measure of repetition 1 - "
          "measure of repetition 2| (the two lowest repetition numbers); its median and p90 over configurations = the "
          "spread a single configuration shows when nothing changes. (2) For the mean over configurations: the mean using "
          "repetition 1 of every configuration minus the mean using repetition 2; |difference| = how far two runs of the "
          "same detector move the headline value. Proposal (for your decision): a V - R difference counts as 'no change' "
          "when the per-configuration difference is within (1) p50, and the headline difference within (2).", "",
          "| measure | cfg with 2 reps | (1) per-cfg |rep1 - rep2| p50 / p90 | (2) |mean rep1 - mean rep2| | V - R (mean over cfg) |",
          "|---|---|---|---|---|"]
    two = [c for c in allc if len(by[c]) >= 2]
    for k, name, fm in KEYS:
        dif, m1, m2 = [], [], []
        for c in two:
            rs = sorted(by[c], key=lambda r: int(r["run"].rsplit("-r", 1)[1]))[:2]
            a = measures(R3.m(R3.agg([rs[0]], "fl:R", noc)))[k]
            b = measures(R3.m(R3.agg([rs[1]], "fl:R", noc)))[k]
            if ok(a):
                m1.append(a)
            if ok(b):
                m2.append(b)
            if ok(a) and ok(b):
                dif.append(abs(a - b))
        vr = [Y[c]["V"][k] - Y[c]["R"][k] for c in allc if ok(Y[c]["V"][k]) and ok(Y[c]["R"][k])]
        sc = (lambda v: f"{1000 * v:.0f} ms") if fm == "ms" else (lambda v: f"{v:.3f}")
        L.append(f"| {name} | {len(dif)} | {sc(float(np.median(dif))) if dif else '-'} / {sc(float(np.percentile(dif, 90))) if dif else '-'} | "
                 f"{sc(abs(np.mean(m1) - np.mean(m2))) if m1 and m2 else '-'} | {sc(float(np.mean(vr))) if vr else '-'} |")
    L.append("")
    # f. floor use
    L += ["## f. Share of scored (unmasked, armed, with data) intervals in which the floor is the value used", "",
          "Per signal: intervals with sigma (EWMA, calm-updated) below the floor / intervals scored with a finite value. "
          "Video flows; pooled over runs.", "",
          "| group | det | F1 | F2 | F4 | loss |", "|---|---|---|---|---|---|"]
    qrun = {(r["campaign"], r["run"]): m_of(cfg(r["run"]))["queue"] for r in S}
    for name, sel in [("all", lambda k: True)] + [(q, (lambda k, q=q: qrun.get(k) == q)) for q in sorted(set(qrun.values()))]:
        for d in DETS:
            cells = []
            for sg in SIG:
                n = u = 0
                for k, r in SP.items():
                    if k not in qrun or not sel(k):
                        continue
                    for s, c in r["floor"][d].items():
                        if s == "sub-ctrl":
                            continue
                        n += c[sg][0]
                        u += c[sg][1]
                cells.append(f"{u / n:.3f}" if n else "-")
            L.append(f"| {name} | {d} | " + " | ".join(cells) + " |")
    L.append("")
    with open(HERE / "fl1-det.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["configuration", "queue", "cc", "U", "type", "jitter_ms", "runs", "det"] + [k for k, _, _ in KEYS])
        for c in allc:
            for d in DETS:
                w.writerow([c, m_of(c)["queue"], m_of(c)["cc"], m_of(c)["U"], m_of(c)["type"], jl_of(c), len(by[c]), d] +
                           [Y[c][d][k] if ok(Y[c][d][k]) else "" for k, _, _ in KEYS])
    # e. grouping
    gf = {d: ROOT / f"rows-{d}.jsonl" for d in DETS}
    if all(f.exists() for f in gf.values()):
        GR = {d: byk.load(gf[d])[0] for d in DETS}
        gb = {d: defaultdict(list) for d in DETS}
        for d in DETS:
            for r in GR[d]:
                gb[d][CF.cfg_of(r["run"])].append(r)
        gc = sorted(set(gb["R"]) & set(gb["V"]))
        nrun = sum(len(gb["R"][c]) for c in gc)
        L += ["## e. Grouping (frozen grouping v2) on the events of R and of V", "",
              f"Grouping list: {nrun} runs, {len(gc)} configurations (R rows {len(GR['R'])}, V rows {len(GR['V'])}). Each "
              "leaf's last own event; way A (a configuration's repetitions' leaves pooled), mean over configurations; pooled "
              "over all leaves beside. 'outside' = size-weighted share of a leaf's clients in no group of two or more "
              "(R/cfg.py measure). k = after the k-th own event (leaves with >= k own events).", "",
              "| det | point | F1 mean / pooled | ARI mean / pooled | exact mean / pooled | outside mean / pooled | cfg |",
              "|---|---|---|---|---|---|---|"]
        res = {}
        for d in DETS:
            for key, lab in ((None, "last own event"), (1, "k = 1"), (3, "k = 3"), (5, "k = 5"), (10, "k = 10")):
                A = {c: CF.measure([x for r in gb[d][c] for x in CF.entries(r, "v2", key)]) for c in gc}
                A = {c: a for c, a in A.items() if a}
                P = CF.measure([x for c in gc for r in gb[d][c] for x in CF.entries(r, "v2", key)])
                res[(d, key)] = A
                cell = lambda mm: f"{np.mean([a[mm] for a in A.values()]):.3f} / {P[mm]:.3f}" if A and P else "-"  # noqa: E731
                L.append(f"| {d} | {lab} | {cell('F1')} | {cell('ARI')} | {cell('exact')} | {cell('outside')} | {len(A)} |")
        lo = eq = hi = 0
        for c in gc:
            a, b = res[("R", None)].get(c), res[("V", None)].get(c)
            if a and b:
                if abs(b["F1"] - a["F1"]) < 1e-12:
                    eq += 1
                elif b["F1"] < a["F1"]:
                    lo += 1
                else:
                    hi += 1
        L += ["", f"F1 at the last own event, V against R per configuration: lower {lo} / equal {eq} / higher {hi}.", ""]
        dif = []
        for c in gc:
            rs = sorted(gb["R"][c], key=lambda r: int(r["run"].rsplit("-r", 1)[1]))
            if len(rs) >= 2:
                a = CF.measure(CF.entries(rs[0], "v2", None))
                b = CF.measure(CF.entries(rs[1], "v2", None))
                if a and b:
                    dif.append(abs(a["F1"] - b["F1"]))
        if dif:
            L += [f"Spread between repetitions under R (grouping F1, last own event, {len(dif)} configurations with >= 2 "
                  f"repetitions): |rep1 - rep2| p50 {np.median(dif):.3f}, p90 {np.percentile(dif, 90):.3f}.", ""]
        with open(HERE / "fl1-grp.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["configuration", "det", "point", "F1", "ARI", "exact", "outside", "leaves"])
            for (d, key), A in res.items():
                for c, a in sorted(A.items()):
                    w.writerow([c, d, "last" if key is None else key, a["F1"], a["ARI"], a["exact"], a["outside"], a["leaves"]])
    else:
        L += ["## e. Grouping", "", "Grouping rows not found yet (fl1.py build / rows).", ""]
    (HERE / "fl1.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:60]))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "spans":
        import f6curve
        its = f6curve.main_items()
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i.name in keep]
        out = ROOT / ("spans.jsonl" if "--only" not in a else "spans-test.jsonl")
        print(len(its), "runs", flush=True)
        with Pool(jobs, maxtasksperchild=2) as p, out.open("w") as fh:
            for k, r in enumerate(p.imap_unordered(span_w, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                if "error" in r or k % 25 == 0:
                    print(k, r["run"], r.get("error", ""), flush=True)
    elif a[0] == "score":
        score(jobs)
    elif a[0] in ("build", "rows"):
        det = a[1]
        assert det in DETS
        if a[0] == "build":
            import s2f
            its = s2f.items()
            if "--only" in a:
                keep = set(a[a.index("--only") + 1].split(","))
                its = [i for i in its if i[2] in keep]
            (ROOT / f"cache-{det}").mkdir(exist_ok=True)
            print(f"{det}: {len(its)} runs", flush=True)
            gpool(gbuild_one, its, jobs, ROOT / (f"build-{det}-test.jsonl" if "--only" in a else f"build-{det}.jsonl"), (det,))
        else:
            os.environ["S2C_END"] = "1"
            import s2c  # noqa: F401  (ARI hook)
            import s2b
            paths = s2b.emu_paths()
            its = []
            for x in open(ROOT / f"build-{det}.jsonl"):
                m = json.loads(x)
                if "error" not in m and m.get("cfg") == "a":
                    its.append(("emu", (m["set"], f"fl {det}", m["run"], m["cache"], paths[m["run"]][0])))
            print(f"{det}: {len(its)} event lists", flush=True)
            gpool(s2b.one_w, its, jobs, ROOT / f"rows-{det}.jsonl")
    elif a[0] == "report":
        report()
