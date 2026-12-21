#!/usr/bin/env python3
"""Full evaluation: our detector against "GCC overuse + our hold" (user 2026-12-01). No detector, grouping or earlier
result is changed; every stage reads run folders only and writes under analysis-cache/paper-v1-2026-11-27/gco.

Alternative (R/gccadapt.py `ourhold`, unchanged): activation ONLY at the start of a GCC overuse span (the D2-gcc spans
of the current tables: r2.py:213-220, gcc.py:206-217); persistence and clearing by our hold condition
(shadow_v2_step3.py:270: z(F1) >= delta/2 or z(F4) >= delta/2 or a loss within T_clear) and our off timing
(shadow_v2_step5.py:54-58: off after T_clear = max(0.3 s, 2 srtt) without GCC overuse and without the hold condition).
DEPENDENCY KEPT: z(F1), z(F4) are standardised with our detector's calm statistics, which are updated only on ticks
where our CUSUM score is quiet (step3.py:198-199); so the alternative runs our CUSUM in the background and is not
independent of our detector. Onset of an alternative alarm = the start of the GCC overuse span that activated it.

Stages (resume-safe, keyed by (campaign, run)):
  det    per run of list D: fresh tick files (as rescore._spans), our run_cusum per flow -> our spans (checked equal to
         rescore/spans.jsonl n6) and the alternative's spans; then rnew._run on {ours, alternative, GCC as reference}
         with the extra tallies of R/gccadapt.py plus a per-period record (inherited?, activation) for the matched
         comparison                                                         -> gco/det.jsonl
  build  per run of list G: the frozen event construction (S2B/s2b.build_one, corr) with shadow_v2_frozen.episodes
         returning the alternative's spans (onset = GCC overuse start); same code and settings as ours
                                                                            -> gco/build.jsonl, gco/cache-alt/
  rows   grouping rows, variant S (rescore.grows_w unchanged) on those events  -> gco/rows.jsonl
  cost   per-component timing on 12 runs (gcc.detect, run_cusum, hold post-processing)  -> gco/cost.jsonl
  report tables, CSVs and figures                                               -> R/gcc-ourhold-full.md, R/gcc-ourhold-full/

    gco.py STAGE [--jobs J]
"""
import csv
import json
import math
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfgscore as C  # noqa: E402
import gccadapt as GA  # noqa: E402
import gcchold as GH  # noqa: E402
import rnew as RN  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
VAR = os.environ.get("GCO_VARIANT", "")      # "AF1" / "AF4": GCC overuse confirmed by z(F1) / z(F4) >= delta/2 at activation
assert VAR in ("", "AF1", "AF4", "AF1nF4", "AF1nF4held", "INDEP"), VAR   # INDEP: independent normalisation gate (R/gcc_indep.py)   # ...held: events only from alarms in which the hold engaged   # AF1nF4: A-F1 with the hold condition without z(F4)
GMODE = os.environ.get("GCO_GCC", "")         # "ack": GCC timed at ACK arrival (R/gccack.py); "ack33": 33 ms groups;
                                              # "ack33w<N>": 33 ms groups and trendline window N (window sweep)
assert GMODE in ("", "ack") or GMODE.startswith("ack33"), GMODE
ACK = bool(GMODE)
ACKFILE = CR / ("gccack" + GMODE[3:]) / "spans.jsonl"
SPLIT = os.environ.get("GCO_SPLIT", "")       # "cal" / "eval": calibration / evaluation half of the configurations
TAG = os.environ.get("GCO_TAG", "")           # extra output suffix; "noF4": also score A-F1 with the hold condition without z(F4)
W = CR / ((f"gco-{VAR}" if VAR else "gco") + (f"-{GMODE}" if ACK else "") + (f"-{SPLIT}" if SPLIT else "") + (f"-{TAG}" if TAG else ""))
ALT = ("gcc+ourhold-AF1-noF4" if VAR == "AF1nF4" else "gcc+ourhold-AF1-noF4-held" if VAR == "AF1nF4held"
       else "gcc+indep-AF1" if VAR == "INDEP" else f"gcc+ourhold-A{VAR[1:]}") if VAR else "gcc+ourhold"
ALT_NAME = ("GCC overuse confirmed by z(F1), hold without z(F4)" if VAR == "AF1nF4" else
            "C: GCC + normalised F1, independent calm gate" if VAR == "INDEP" else
            "A-F1, hold without z(F4), hold-gated alarms" if VAR == "AF1nF4held" else
            f"GCC overuse confirmed by z({VAR[1:]}) + our hold" if VAR else "GCC overuse + our hold") + \
    ((", GCC at ACK arrival" + (f", {GMODE[3:]} groups/window" if GMODE != "ack" else "")) if ACK else "")
DETS = (("f6:n6", "our detector"), (ALT, ALT_NAME), ("D2-gcc", "GCC overuse (reference)"))
if ACK:                                           # in the ACK-timed runs both alternatives are scored side by side
    DETS += ((("gcc+ourhold-AF1", "A-F1 (side row)") if ALT == "gcc+ourhold" else ("gcc+ourhold", "unconfirmed (side row)")),)
    if VAR == "AF1nF4":
        DETS += (("gcc+ourhold-AF1", "A-F1 with z(F4) in the hold (side row)"),)
    if VAR == "AF1nF4held":
        DETS += (("gcc+ourhold-AF1-noF4", "A-F1, hold without z(F4), ungated (side row)"),)
    if VAR == "INDEP":
        DETS += (("gcc+indep-AF1-held", "C, hold-gated alarms"), ("gcc+indep-AF1any", "C, confirmation any time in the overuse (A')"),
                 ("gcc+indep-AF1any-held", "C, A', hold-gated alarms"),
                 ("gcc+ourhold-AF1-noF4", "B: A-F1 with CUSUM-dependent normalisation (side row)"))
SPANKEYS = ("gcc+indep-AF1", "gcc+indep-AF1-held", "gcc+indep-AF1any", "gcc+indep-AF1any-held",
            "gcc+ourhold-AF1-noF4", "gcc+ourhold-AF1-noF4-held")   # kept in det rows


def tallies(f, sp, S, g1w, hl):
    d = GA.tallies(f, sp, S, g1w, hl)
    eps = sorted((a, b) for a, b in f["gtl"] if a >= S.WARM)
    per = []
    for a, b in eps:
        inh = any(p < a - 0.5 <= q for p, q in sp)
        x = None if inh else next((p for p, _q in sorted(sp) if a - 0.5 <= p <= b), None)
        per.append([round(a, 3), int(inh), None if x is None else round(x - a, 4)])
    d["x"]["per"] = per
    return d


# ------------------------------------------------------------------------------------------------ det
def _init_det():
    GA.REC = []                                   # recovery variants of gccadapt are not part of this evaluation
    RN.OUT = RN.W.OUT = CR
    import d4score
    d4score.SCR = CR / "d4"
    RN._LINES = RN.stepb_lines()
    RN._DETS = tuple(d for d, _n in DETS)
    RN.flow_tallies = tallies
    global _SPN
    _SPN = RN.spans_new()
    if ACK:                                       # replace D2-gcc by the sender-timed spans; refuse to run without them
        ack = {(r["campaign"], r["run"]): r["spans"]["D2-gcc"] for r in C.jl(ACKFILE) if "error" not in r}
        for k in list(_SPN):
            if k in ack:
                _SPN[k]["D2-gcc"] = ack[k]
            else:
                _SPN[k].pop("D2-gcc", None)


def _det(it):
    k = (it["campaign"], it["run"])
    sp = dict(_SPN[k])
    g = {s: GH.hold(v, 0.0) for s, v in (sp.get("D2-gcc") or {}).items()}
    t0 = time.process_time()
    var, ours, dur = GA.variants(it, g)          # computes the recovery variants too; only ALT is used
    t_var = time.process_time() - t0
    sp["D2-gcc"] = g
    for d, _n in DETS[1:]:
        if d in var:
            sp[d] = {s: [tuple(x[:2]) for x in v] for s, v in var[d].items()}   # indep spans carry the activating overuse start
    n6 = sp["f6:n6"]
    diff = [s for s in ours if [(round(a, 3), round(b, 3)) for a, b, *_ in n6.get(s, [])] !=
            [(round(a, 3), round(min(b, dur), 3)) for a, b, _o in ours[s]]]
    RN._SP = {k: sp}
    o = RN.run_w(it)
    o["ours_equal"] = not diff
    o["ours_diff_flows"] = diff
    o["alt_spans"] = {s: [[round(x[0], 4), round(x[1], 4)] for x in v] for s, v in var[ALT].items()}
    if VAR == "INDEP":
        o["spans_by"] = {k: {s: [[round(y, 4) for y in x] for x in v] for s, v in var[k].items()} for k in SPANKEYS}
    o["cpu_s"] = round(t_var, 2)
    return o


def det_w(it):
    try:
        return _det(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "campaign": it["campaign"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}
if TAG in ("noF4", "any"):
    DETS += (("gcc+ourhold-AF1-noF4", "A-F1, hold without z(F4)"),)
if TAG == "any":
    DETS += (("gcc+ourhold-AF1any-noF4", "A' (z(F1) confirmation any time in the overuse), hold without z(F4)"),)


def half(cfg):
    """fixed split rule, set before any result is seen: md5 of the configuration name, even -> calibration"""
    import hashlib
    return "cal" if int(hashlib.md5(cfg.encode()).hexdigest(), 16) % 2 == 0 else "eval"


ONLYG = os.environ.get("GCO_ONLYG", "") == "1"     # det only for the grouping list G (276 runs)
GFILTER = os.environ.get("GCO_GFILTER", "")        # build / rows only for one half ("cal" / "eval") of list G


def d_items():
    import cfg as CF
    return [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "fa_only": r["fa_only"] == "True"}
            for r in csv.DictReader(open(HERE / "lists-final.csv"))
            if r["D"] == "True" and (not ONLYG or r["G"] == "True") and (not SPLIT or half(CF.cfg_of(r["run"])) == SPLIT)]


def run_pool(fn, its, jobs, out, init=None):
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {(r["campaign"], r["run"]) for r in C.jl(out) if "error" not in r} if out.exists() else set()
    if out.exists():                              # error rows are retried
        good = [x for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:400]]
        out.write_text("".join(x + "\n" for x in good))
    todo = [i for i in its if (i["campaign"], i["run"]) not in done]
    print(f"{time.strftime('%T')} {out.name}: {len(todo)} to do ({len(its) - len(todo)} done)", flush=True)
    with Pool(jobs, initializer=init, maxtasksperchild=10) as p, out.open("a") as fh:
        for n, r in enumerate(p.imap_unordered(fn, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or n % 25 == 0 or n == len(todo):
                print(f"{time.strftime('%T')}   {n}/{len(todo)} {r['run']} {r.get('error', '')[:150]}", flush=True)


# ------------------------------------------------------------------------------------------------ build / rows
CFG = os.environ.get("GCO_CFG", "")                # grid configuration name: build / rows outputs go to W/cfg/<name>/
SPANKEY = os.environ.get("GCO_SPANKEY", "")         # which stored span set feeds the event construction (default: ALT)
BACKDATE = os.environ.get("GCO_BACKDATE", "") == "1"   # onset = back-dated onset of R/gccack_onset.py (default: the alarm start)
GAP = float(os.environ.get("GCO_GAP", "0") or 0)    # quiet-time gap G of the event rule (default: the frozen 0.5 s; cap unchanged)
OURS = os.environ.get("GCO_OURS", "") == "1"        # events from OUR detector's alarms (no span override)
BDIR = W / "cfg" / CFG if CFG else W


def _alt_spans():
    out = {}
    for r in C.jl(W / "det.jsonl"):
        if "error" in r:
            continue
        out[(r["campaign"], r["run"])] = r["spans_by"][SPANKEY] if SPANKEY else r["alt_spans"]
    return out


_ONS = {}


def _onsets():
    if not _ONS:
        for r in C.jl(CR / f"gcc{GMODE}" / "onsets.jsonl"):
            if "error" not in r:
                _ONS[(r["campaign"], r["run"])] = {s: {round(a, 4): o for a, o in v} for s, v in r["onsets"].items()}
    return _ONS


GRID = {f"C-{cf}-{h}-bd{bd}": (f"gcc+indep-{'AF1' if cf == 'start' else 'AF1any'}{'-held' if h == 'held' else ''}", bd)
        for cf in ("start", "any") for h in ("ung", "held") for bd in (0, 1)}   # buildm: C confirmation x gate x onset
CFGS = [c for c in os.environ.get("GCO_CFGS", "").split(",") if c] or list(GRID)   # subset of GRID (comma list)
assert all(c in GRID for c in CFGS), CFGS


def _build_one(it, alt, backdate, bdir, tmp):
    """events of one configuration from the alternative's spans [start, end(, activating overuse start)]"""
    import s2b
    import corr as X
    import shadow_v2_frozen as fz
    if GAP:
        X.G = GAP                                   # quiet-time gap of corr.form_gapx (cap unchanged)
    if not OURS:
        ons = _onsets().get((it["campaign"], it["run"]), {}) if backdate else {}
        # onset = alarm start, or the back-dated onset of the GCC overuse that activated the alarm (never later than the start)
        fz.episodes = lambda run, det="v2", mode="RTT", hold=True: {
            s: [(x[0], x[1], min(x[0], ons.get(s, {}).get(round(x[2] if len(x) > 2 else x[0], 4), x[0]))) for x in v]
            for s, v in alt.items()}
    C.use_fresh_ticks(tmp)
    X.CACHE = C.mkdir(bdir / "cache-alt")
    rows = s2b.build_one((str(C.rpath(it["rel"])), "list G", it["run"]))
    r = next(x for x in rows if x.get("cfg") == "a")
    return {**r, "campaign": it["campaign"]}


def _tmp(it):
    import tempfile
    import s2b
    sys.path.insert(0, str(C.REP / "npr-2026-11-17" / "frozen-2026-11-18"))
    s2b.patch6()
    return Path(tempfile.mkdtemp(prefix=it["run"] + "-", dir=C.mkdir(W / "ticks")))


def _build(it):
    import shutil
    tmp = _tmp(it)
    try:
        return _build_one(it, it["alt"], BACKDATE, BDIR, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _buildm(it):
    """single pass: the tick files are built once per run (cached in tmp) and every configuration in it["todo"] reads them"""
    import shutil
    tmp = _tmp(it)
    try:
        by = {}
        for n in it["todo"]:
            key, bd = GRID[n]
            by[n] = C.guarded(lambda i: _build_one(i, i["by"][key], bd, W / "cfg" / n, tmp), it)
        return {"campaign": it["campaign"], "run": it["run"], "by": by}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def buildm_w(it):
    return C.guarded(_buildm, it)


def buildm(jobs, only=0):
    keys = {GRID[n][0] for n in CFGS}
    alt, cost = {}, {}
    for r in C.jl(W / "det.jsonl"):
        if "error" not in r:
            alt[(r["campaign"], r["run"])] = {k: r["spans_by"][k] for k in keys}
            cost[(r["campaign"], r["run"])] = r.get("cpu_s") or 0.0
    outs = {n: W / "cfg" / n / ("build-test.jsonl" if only else "build.jsonl") for n in CFGS}
    done = {}
    for n, f in outs.items():
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.exists():                                # error rows are retried
            good = [x for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:400]]
            f.write_text("".join(x + "\n" for x in good))
        done[n] = {(r["campaign"], r["run"]) for r in C.jl(f)} if f.exists() else set()
    its = []
    for r in csv.DictReader(open(HERE / "lists-final.csv")):
        k = (r["campaign"], r["run"])
        if r["G"] == "True" and k in alt:
            todo = [n for n in CFGS if k not in done[n]]
            if todo:
                its.append({"campaign": k[0], "run": k[1], "rel": f".runs/{k[0]}/{k[1]}", "by": alt[k], "todo": todo})
    its = its[:only] if only else its
    its.sort(key=lambda i: -cost.get((i["campaign"], i["run"]), 0.0))   # longest runs first (det CPU time): no slow tail
    print(f"{time.strftime('%T')} buildm {len(CFGS)} configurations: {len(its)} runs to do", flush=True)
    fh = {n: f.open("a") for n, f in outs.items()}
    with Pool(jobs, maxtasksperchild=10) as p:
        for i, r in enumerate(p.imap_unordered(buildm_w, its), 1):
            for n, x in (r.get("by") or {n: {**r} for n in CFGS}).items():
                fh[n].write(json.dumps(x, default=float) + "\n")
                fh[n].flush()
            err = [n for n, x in (r.get("by") or {}).items() if "error" in x] or (["all"] if "error" in r else [])
            if err or i % 10 == 0 or i == len(its):
                print(f"{time.strftime('%T')}   {i}/{len(its)} {r['run']} {('ERROR ' + ','.join(err)) if err else ''}", flush=True)


def build_w(it):
    return C.guarded(_build, it)


def _rows(it):
    import gvar
    import rescore as RS
    gvar.patch_c7("S")
    r = RS.grows_w(("emu", ("list G", ALT_NAME, it["run"], it["cache"], str(C.rpath(it["rel"])))))
    r["campaign"] = it["campaign"]
    return r


def rows_w(it):
    try:
        return _rows(it)
    except Exception as ex:  # noqa: BLE001
        return {"run": it["run"], "campaign": it["campaign"], "error": repr(ex)}


def g_items():
    alt = _alt_spans() if not OURS else {}
    out = []
    for r in csv.DictReader(open(HERE / "lists-final.csv")):
        import cfg as CF
        if r["G"] == "True" and (OURS or (r["campaign"], r["run"]) in alt) and (not GFILTER or half(CF.cfg_of(r["run"])) == GFILTER):
            out.append({"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}",
                        "alt": alt.get((r["campaign"], r["run"]))})
    return out


# ------------------------------------------------------------------------------------------------ cost
def _cost(it):
    import gcc
    import det_eval as d
    import pandas as pd
    rd = C.rpath(it["rel"])
    run = d.Run(rd)
    out = {"run": it["run"], "campaign": it["campaign"], "flows": {}}
    for s in run.subs:
        if s == "sub-ctrl":
            continue
        a = pd.read_csv(run.sender_file(s, "acks"), usecols=["sent_mono_us", "owd_us"]).dropna()
        a = a[(a.owd_us > 0) & (a.sent_mono_us > 0)].drop_duplicates("sent_mono_us")
        pk = [(x / 1000, (x + o) / 1000, 1200) for x, o in zip(a.sent_mono_us.values, a.owd_us.values)]
        t0 = time.perf_counter()
        gcc.detect(pk)
        out["flows"][s] = {"acks": len(pk), "gcc_detect_s": time.perf_counter() - t0}
    return out


def cost_w(it):
    return C.guarded(_cost, it)


# ------------------------------------------------------------------------------------------------ main
if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = int(a[a.index("--only") + 1]) if "--only" in a else 0
    if a[0] == "det":
        its = d_items()
        run_pool(det_w, its[:only] if only else its, jobs, W / ("det-test.jsonl" if only else "det.jsonl"), _init_det)
    elif a[0] == "build":
        its = g_items()
        run_pool(build_w, its[:only] if only else its, jobs, BDIR / ("build-test.jsonl" if only else "build.jsonl"))
    elif a[0] == "buildm":                      # single-pass build of every configuration in CFGS (GRID)
        buildm(jobs, only)
    elif a[0] == "rows":
        b = {(r["campaign"], r["run"]): r for r in C.jl(BDIR / "build.jsonl") if "error" not in r}
        its = [{"campaign": k[0], "run": k[1], "rel": f".runs/{k[0]}/{k[1]}", "cache": v["cache"]} for k, v in b.items()]
        run_pool(rows_w, its, jobs, BDIR / "rows.jsonl")
    elif a[0] == "cost":
        its = [i for i in d_items() if not i["fa_only"]][::60][:12]
        run_pool(cost_w, its, 1, W / "cost.jsonl")
    elif a[0] == "report":
        import gco_report
        gco_report.main()
