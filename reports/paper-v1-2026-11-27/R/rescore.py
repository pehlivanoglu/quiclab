#!/usr/bin/env python3
"""Re-scoring of the emulation lists with the current detector (user 2026-12-01). Two layers; every stage is per run
and resume-safe (a run already in a stage's output is skipped), so K7 runs are added later by rerunning the stages.

Detector: scripts/shadow_v3_n6.py episodes() with the code as of 2026-12-01 (loss window 2 intervals, loss gate 2
intervals, sigma floors F1 / F2 / F4 1 ms, loss 0.001; G 72, 33 ms; R/detector-now.md). Lists: R/lists-final.csv.
Outputs: ROOT = analysis-cache/paper-v1-2026-11-27/rescore.

LAYER 1 (expensive, independent of the scoring windows)
  spans     our detector's alarm spans per flow, every run of list D (event and false-alarm-only)      [our detector]
            -> spans.jsonl; check against R/fl1.py variant V on the 539 main-list runs -> check-v.md
  stepb     step-B truth rows for the event runs of D without one (B4 method; R/cfgscore.py)          [independent]
  base      GCC / BBR drop / RFC 8382 test spans for event runs without a detector-pass row          [independent]
            (runs with a row keep detpass-2026-11-21)
  build     event lists of list G (frozen n = 6 chain S2B/s2b.build_one with the current code)      [our detector]
  labels    grouping-baseline window labels (sbd8: RFC 8382 SBD, dcSBD, DCW; sbdfix: RFC 8382, Hayes et al.)
            for G runs without existing labels                                                       [independent]
  fb        FlowBot r 0.2 / 0.4 for G runs without existing output                                    [independent]
  grows     grouping rows, grouping variant S (grouping_v2s.MergeS), own events by the plan rule, ours and every
            baseline at our event closes (S2B/s2b.py one)                                            [our detector]
LAYER 2 (cheap; minutes)
  score PRE POST   F6/paper_score.py rows for the event runs of D (ours + the three baselines), with the tolerance
            before a GT-L period PRE (s) and the end of the detection window POST (s) as parameters (published:
            PRE 1.0, POST 2.0; scoring-audit-2026-11-19/stepb_report.py:49) -> score-PRE-POST.jsonl
            and the false-alarm rows of the false-alarm-only runs without a step-B row (calm, negcalm; the F6 calm
            rule with our spans)                                                       -> calm-PRE-POST.jsonl

    rescore.py STAGE [--jobs J]          rescore.py score PRE POST [--jobs J]
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfgscore as C  # noqa: E402  (paths, lists, run lookup, existing workers)

ROOT = C.CR / "rescore"
C.ROOT = ROOT                     # cfgscore's workers write their scratch and outputs here


def d_runs():
    main = {(rd.parent.name, rd.name) for rd in main_items()}
    return [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "family": r["family"],
             "fa_only": r["fa_only"] == "True", "main": (r["campaign"], r["run"]) in main} for r in C.plist() if r["D"] == "True"]


_MAIN = None


def main_items():
    global _MAIN
    if _MAIN is None:
        import f6curve
        _MAIN = f6curve.main_items()
    return _MAIN


# ---------------------------------------------------------------------------------------------- layer 1
def _spans(it):
    import det_eval as d
    import f6pass as F
    import k5_contrib as K
    import r2
    import shadow_v3_n6 as N6
    rd = C.rpath(it["rel"])
    before = K.folder_state(rd)
    F.B.b3.TMP_ROOT = ROOT / "ticks"
    F.B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    try:
        F.B.b3.patch_ticks(tmp)
        C.use_fresh_ticks(tmp)          # tick files built now (current packet count), never the cached ones
        r2._setup()
        run = d.Run(rd)
        F.tick_frames(run, tmp)
        fin = lambda x: round(float(run.duration if x == float("inf") else x), 4)  # noqa: E731
        sp = {s: [(fin(a), fin(b), fin(o)) for a, b, o in v] for s, v in N6.episodes(run).items()}
        out_sp = {"n6": json.loads(json.dumps(sp))}
        if it.get("main"):          # check variant: the current detector with the old packet count (bytes / 1200)
            out_sp["bytes1200"] = json.loads(json.dumps(bytes1200_spans(run, tmp, fin)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"run": it["run"], "campaign": it["campaign"], "spans": out_sp}


def bytes1200_spans(run, tmp, fin):
    """the current detector on tick files whose sent-packet count is bytes / 1200 (shadow_v2_step1 with the per-packet
    log hidden), the same dump and code otherwise; runs with a 33 ms frame interval only (None otherwise)"""
    import shadow_v2_step1 as s1
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import shadow_v3_n6 as N6
    if abs(s1.tick_s(run) - N6.TICK_S) > 1e-9:
        return None
    keep = s1.packet_send_times
    s1.packet_send_times = lambda _run, _sid: None
    try:
        files = C.fresh_tick_files(tmp, name="ticks-owd-bytes1200")(run, "OWD")
    finally:
        s1.packet_send_times = keep
    N6.setup()
    return {s: [(fin(a), fin(b), fin(o)) for a, b, o in s5.on_spans(s3.run_cusum(s3.load_flow(f), N6.LABEL, N6.G_REF, False), s3.THETA_ON)]
            for s, f in files.items()}


def spans_w(it):
    return C.guarded(_spans, it)


def stage_spans(jobs):
    C.pool(spans_w, d_runs(), jobs, ROOT / "spans.jsonl")
    try:                            # the check never stops the chain (user 2026-12-01): a failure goes into the report
        check_v()
    except Exception as ex:  # noqa: BLE001
        import traceback
        (HERE / "rescore-check-v.md").write_text("# rescore check V: FAILED to build\n\n```\n" + traceback.format_exc() + "```\n")
        print(f"check V failed: {ex!r} (written to R/rescore-check-v.md)", flush=True)


def span_diff(a, b):
    """(differing alarm spans, largest start difference s) between two {flow: [(start, end, onset)]}"""
    nd, dmax = 0, 0.0
    for s in set(a) | set(b):
        x, y = a.get(s, []), b.get(s, [])
        if x == y:
            continue
        sx, sy = {round(v[0], 3) for v in x}, {round(v[0], 3) for v in y}
        nd += len(sx ^ sy) + sum(1 for v, w in zip(x, y) if v != w and round(v[0], 3) == round(w[0], 3))
        for t in sx ^ sy:
            other = sy if t in sx else sx
            dmax = max(dmax, min((abs(t - u) for u in other), default=0.0))
        for v, w in zip(x, y):
            if v != w and round(v[0], 3) == round(w[0], 3):
                dmax = max(dmax, abs(v[1] - w[1]))
    return nd, dmax


def pkt_profile(rel):
    """per flow of one run: packets counted in <sub>-pkts.csv, bytes / 1200, share of packets below 1200 bytes, and
    lost packets (sum of newly_lost in <sub>-acks.csv) per counted packet; reading only"""
    import io
    import subprocess
    import pandas as pd
    rd = C.rpath(rel)
    out = {}
    for f in sorted(rd.glob("publishers/*/*-pkts.csv*")):
        sid = f.name.split("-pkts.csv")[0]
        raw = subprocess.run(["zstd", "-dcq", str(f)], capture_output=True, check=True).stdout if f.name.endswith(".zst") else f.read_bytes()
        x = pd.read_csv(io.BytesIO(raw), usecols=["size"])["size"].to_numpy()
        a = next(iter(f.parent.glob(f"{sid}-acks.csv*")), None)
        lost = None
        if a is not None:
            ra = subprocess.run(["zstd", "-dcq", str(a)], capture_output=True, check=True).stdout if a.name.endswith(".zst") else a.read_bytes()
            lost = int(pd.read_csv(io.BytesIO(ra), usecols=["newly_lost"])["newly_lost"].sum())
        out[sid] = {"pkts": len(x), "b1200": float(x.sum()) / 1200, "small": float((x < 1200).mean()) if len(x) else 0.0,
                    "loss": (lost / len(x)) if lost is not None and len(x) else None}
    return out


def check_v():
    """three-way check on the main-list runs: R/fl1.py V (loss gate 3, bytes / 1200) -> current gate with bytes / 1200
    (the loss gate's effect) -> current detector (the packet count's effect)"""
    from collections import Counter
    V = {(r["campaign"], r["run"]): r["spans"]["V"] for r in C.jl(C.CR / "fl1" / "spans.jsonl")}
    S = {(r["campaign"], r["run"]): r["spans"] for r in C.jl(ROOT / "spans.jsonl")}
    P = {r["run"]: r for r in C.plist()}
    q = {k: v["queue"] for k, v in P.items()}
    fam = {k: v["family"] for k, v in P.items()}
    main = [(rd.parent.name, rd.name) for rd in main_items()]
    nsp = lambda x: sum(len(v) for v in x.values())  # noqa: E731
    L = ["# Current detector against R/fl1.py variant V, the two changes separated (main list)", "",
         "V = slope 2, loss 2, floors 1 ms / 0.001, loss gate 3 intervals, sent packets bytes / 1200. X = the current code "
         "with sent packets as bytes / 1200 (loss gate 2). Now = the current code (loss gate 2, packets counted). "
         "Spans compared per flow; 'largest difference' = the largest start (or end, for matched starts) difference. "
         "Share of spans = differing spans / all alarm spans of both variants together (each span counted once per variant).", ""]
    top2 = []
    for name, fa, fb in (("loss gate 3 -> 2 (V against X)", lambda k: V.get(k), lambda k: S.get(k, {}).get("bytes1200")),
                         ("packet count bytes / 1200 -> counted (X against now)", lambda k: S.get(k, {}).get("bytes1200"), lambda k: S.get(k, {}).get("n6")),
                         ("both (V against now)", lambda k: V.get(k), lambda k: S.get(k, {}).get("n6"))):
        ks = [k for k in main if fa(k) is not None and fb(k) is not None]
        rows = [(k[1],) + span_diff(fa(k), fb(k)) + (nsp(fa(k)) + nsp(fb(k)),) for k in ks]
        diff = [r for r in rows if r[1]]
        tot = sum(r[3] for r in rows)
        nd = sum(r[1] for r in diff)
        L += [f"## {name}", "", f"Equal on {len(ks) - len(diff)} of {len(ks)} runs; **{len(diff)} runs differ**; differing alarm spans "
              f"{nd} of {tot} ({100 * nd / max(tot, 1):.2f} %); largest difference {max((r[2] for r in diff), default=0):.3f} s.", ""]
        for lab, key in (("scenario family", fam), ("queue type", q)):
            g_all, g_run, g_nd, g_tot = Counter(), Counter(), Counter(), Counter()
            for r in rows:
                g = key.get(r[0], "?")
                g_all[g] += 1
                g_tot[g] += r[3]
                if r[1]:
                    g_run[g] += 1
                    g_nd[g] += r[1]
            L += [f"By {lab}:", "", f"| {lab} | runs | runs that differ | alarm spans | differing spans | share % |", "|---|---|---|---|---|---|"] + \
                 [f"| {g} | {g_all[g]} | {g_run[g]} | {g_tot[g]} | {g_nd[g]} | {100 * g_nd[g] / max(g_tot[g], 1):.2f} |" for g in sorted(g_all)] + [""]
        L += ["| run | differing spans | largest difference s |", "|---|---|---|"] + \
             [f"| {r} | {n} | {dm:.3f} |" for r, n, dm, _t in sorted(diff, key=lambda x: -x[1])[:40]] + \
             ([f"| ... {len(diff) - 40} more |  |  |"] if len(diff) > 40 else []) + [""]
        if name.startswith("packet count"):
            top2 = sorted(diff, key=lambda x: -x[1])[:3]
    L += ["Runs with a frame interval other than 33 ms (15 / 60 fps) have no X row (the check variant is built for 33 ms "
          "tick files only); they appear in 'both' only.", "",
          "## Why counted packets and bytes / 1200 differ (the runs with the most differing spans in comparison 2)", "",
          "Per flow: packets counted in the per-packet log, bytes / 1200, their ratio, the share of packets below 1200 "
          "bytes (the sender's full packets are 1232 bytes; smaller ones are frame tails, ACK-only and control packets), and "
          "lost packets per counted packet. The loss rate the detector sees is lost / sent; with bytes / 1200 the "
          "denominator is smaller by the ratio, so the loss rate is higher by the same factor. Where the loss rate sits near "
          "the loss term's threshold (heavy loss, e.g. 0.5 BDP pfifo), that factor moves alarms in and out.", ""]
    for r in top2:
        try:
            pr = pkt_profile(f".runs/{P[r[0]]['campaign']}/{r[0]}")
        except Exception as ex:  # noqa: BLE001
            L += [f"{r[0]}: profile not read ({ex!r})", ""]
            continue
        L += [f"### {r[0]} ({r[1]} differing spans)", "", "| flow | counted | bytes / 1200 | ratio | share < 1200 B | loss per packet |",
              "|---|---|---|---|---|---|"] + \
             [f"| {s} | {v['pkts']} | {v['b1200']:.0f} | {v['pkts'] / max(v['b1200'], 1):.3f} | {v['small']:.3f} | "
              f"{'-' if v['loss'] is None else format(v['loss'], '.4f')} |" for s, v in pr.items()] + [""]
    (HERE / "rescore-check-v.md").write_text("\n".join(L) + "\n")
    print("check V written", flush=True)


def stage_stepb(jobs):
    its = C.no_stepb()
    C.pool(C.stepb9_w, its, jobs, ROOT / "stepb9.jsonl")


def stage_base(jobs):
    C.stage_detbase(jobs)


def stage_build(jobs):
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}"}
           for r in C.plist() if r["G"] == "True"]
    C.pool(C.build_emu_w, its, jobs, ROOT / "build-emu.jsonl")


def has_labels():
    import s2b
    al = C.ho_alias()
    sbd, fix = set(s2b.sbd_labels()), set(s2b.sbdfix_labels())
    return sbd | {k for k, v in al.items() if v in sbd or k in sbd}, fix | {k for k, v in al.items() if v in fix}


def stage_labels(jobs):
    sbd, fix = has_labels()
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}"}
           for r in C.plist() if r["G"] == "True"]
    C.pool(C.sbd_w, [i for i in its if C.bare(i["run"]) not in sbd and i["run"] not in sbd], jobs, ROOT / "lab-sbd.jsonl")
    C.pool(C.fix_emu_w, [i for i in its if i["run"] not in fix], jobs, ROOT / "lab-fix-emu.jsonl")


def stage_fb(jobs):
    import s2b
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "kind": "emu"}
           for r in C.plist() if r["G"] == "True"]
    al = C.ho_alias()
    its = [i for i in its if not (s2b.FBO / f"{i['run']}.clients").exists() and not (s2b.FBO / f"{al.get(i['run'], '-')}.clients").exists()]
    C.pool(C.fb_w, its, jobs, ROOT / "fb.jsonl")


def _grows(arg):
    import gvar
    gvar.patch_c7("S")             # grouping variant S (identical output to the frozen merge, R/s_check.py)
    return C._rows(arg)


def grows_w(arg):
    try:
        return _grows(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[1][2], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def stage_grows(jobs):
    its = [("emu", ("list G", "current n6", m["run"], m["cache"], str(C.rpath(f".runs/{m['campaign']}/{m['run']}"))))
           for m in C.jl(ROOT / "build-emu.jsonl")]
    out = ROOT / "rows-emu.jsonl"
    done = {r["run"] for r in C.jl(out)}
    todo = [a for a in its if a[1][2] not in done]
    print(f"{time.strftime('%T')} rows-emu: {len(todo)} to do", flush=True)
    with Pool(jobs, maxtasksperchild=4) as p, out.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(grows_w, todo), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0 or k == len(todo):
                print(f"{time.strftime('%T')}   {k}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


# ---------------------------------------------------------------------------------------------- layer 2
def stage_score(pre, post, jobs):
    import paper_score as PS
    import stepb_report as SR
    dets = ("f6:n6", "D1-bw", "D2-gcc", "D4-rfc8382")
    orig = PS.spans

    def spans():
        S = orig()
        for k in S:                                        # our spans: the current detector's, never the F6 rows
            S[k].pop("f6:n6", None)
        for r in C.jl(ROOT / "spans.jsonl"):
            S.setdefault((r["campaign"], r["run"]), {})["f6:n6"] = r["spans"]["n6"]
        for r in C.jl(ROOT / "detbase.jsonl"):
            S.setdefault((r["campaign"], r["run"]), {}).update(r["spans"])
        return S
    PS.spans = spans
    PS.DETS = dets
    ev = {(it["campaign"], it["run"]) for it in d_runs() if not it["fa_only"]} | \
         {(it["campaign"], it["run"]) for it in d_runs() if it["fa_only"]}
    lines = PS.lines() + [x for x in (ROOT / "stepb9.jsonl").read_text().splitlines() if x.strip() and '"error"' not in x[:300]] \
        if (ROOT / "stepb9.jsonl").exists() else PS.lines()
    keep = [x for x in lines if tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) in ev]
    tag = f"{pre:g}-{'end' if post == float('inf') else f'{post:g}'}"
    out = ROOT / f"score-{tag}.jsonl"
    done = {(r["campaign"], r["run"]) for r in C.jl(out)}
    keep = [x for x in keep if tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) not in done]
    print(f"{time.strftime('%T')} score PRE {pre} POST {post}: {len(keep)} to do", flush=True)

    def init():
        SR.PRE, SR.POST = pre, post
        PS.init()
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, out.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(PS.row_w, keep), 1):
            r["PRE"], r["POST"] = pre, ("end" if post == float("inf") else post)
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 100 == 0 or k == len(keep):
                print(f"{time.strftime('%T')}   {k}/{len(keep)} {r['run']} {r.get('error', '')}", flush=True)
    calm_score(pre, post, jobs)


def _calm(arg):
    """the F6 calm rule (F6/f6pass.py _calm) for one detector, our spans from layer 1"""
    it, sp, pre = arg
    import numpy as np
    import det_eval as d
    import gt3
    import gtl_fix as FX
    import stepb_report as S
    S.PRE = pre
    rd = C.rpath(it["rel"])
    run = d.Run(rd)
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    lo_t, hi_t = S.WARM, run.duration - S.SHUT
    flows = {}
    for s, spans in sp.items():
        if s not in view:
            continue
        E, code = view[s]
        eps, _ab = FX.merge([(a, b) for a, b in E])
        n = len(code)
        inep = np.zeros(n, bool)
        for a, b in eps:
            if a >= S.WARM:
                inep[int(a / S.GRID):int(b / S.GRID) + 1] = True
        lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
        iv = [(a - S.PRE, b) for a, b in eps if a >= S.WARM]
        st = [a for a, b, o in spans if a >= S.WARM]
        outside = [x for x in st if not any(lo <= x <= hi for lo, hi in iv)]
        flows[s] = {"ctrl": s == "sub-ctrl", "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S),
                    "clear_s": float((code[lo_k:hi_k] == S.CLEAR).sum()) * S.GRID, "out_s": float((~inep[lo_k:hi_k]).sum()) * S.GRID,
                    "n6": [len(st), sum(1 for x in outside if code[min(n - 1, int(x / S.GRID))] == S.CLEAR), len(outside)]}
    return {"run": it["run"], "campaign": it["campaign"], "flows": flows}


def calm_w(arg):
    try:
        return _calm(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[0]["run"], "campaign": arg[0]["campaign"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def calm_score(pre, post, jobs):
    import paper_score as PS
    stepb = set()
    for x in PS.lines() + ((ROOT / "stepb9.jsonl").read_text().splitlines() if (ROOT / "stepb9.jsonl").exists() else []):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    N = {(r["campaign"], r["run"]): r["spans"]["n6"] for r in C.jl(ROOT / "spans.jsonl")}
    its = [(it, N[(it["campaign"], it["run"])], pre) for it in d_runs()
           if it["fa_only"] and (it["campaign"], it["run"]) not in stepb and (it["campaign"], it["run"]) in N]
    out = ROOT / f"calm-{pre:g}-{'end' if post == float('inf') else f'{post:g}'}.jsonl"
    done = {r["run"] for r in C.jl(out)}
    its = [a for a in its if a[0]["run"] not in done]
    print(f"{time.strftime('%T')} calm rows: {len(its)} to do", flush=True)
    with Pool(jobs, maxtasksperchild=8) as p, out.open("a") as fh:
        for r in p.imap_unordered(calm_w, its):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()


def cover():
    """coverage check (user 2026-12-01): every stage has an error-free row for every run of the final lists that it
    should cover, keyed by (campaign, run) wherever the stage's rows carry a campaign; writes R/rescore-cover.md and
    returns the number of gaps (rescore.sh exits non-zero on any gap or error row)"""
    import csv
    from collections import Counter
    import b3
    import s2b
    rows = list(csv.DictReader(open(HERE / "lists-final.csv")))
    D = {(r["campaign"], r["run"]) for r in rows if r["D"] == "True"}
    G = {(r["campaign"], r["run"]) for r in rows if r["G"] == "True"}
    E = {(i["campaign"], i["run"]) for i in C.event_runs()}
    names = Counter(r["run"] for r in rows)
    gnames = Counter(r for _c, r in G)

    def keys(paths, need_campaign=True):
        k, err = set(), 0
        for p in paths:
            for x in (Path(p).read_text().splitlines() if Path(p).exists() else []):
                if not x.strip():
                    continue
                if '"error"' in x[:300]:
                    err += 1
                    continue
                h = json.loads(x[:x.index(', "duration"')] + "}") if ', "duration"' in x[:400] else json.loads(x)
                k.add((h["campaign"], h["run"]) if need_campaign else h["run"])
        return k, err

    R_ = ROOT
    sb_files = [b3.STEPB, C.P1 / "B" / "k6-stepb.jsonl", C.REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl", R_ / "stepb9.jsonl"]
    out, gaps = [], 0

    def row(stage, key, want, have, err, note=""):
        nonlocal gaps
        miss = sorted(want - have)
        gaps += len(miss) + err
        out.append(f"| {stage} | {key} | {len(want)} | {len(want & have)} | {len(miss)} {miss[:3] if miss else ''} | {err} | {note} |")

    sp, e1 = keys([R_ / "spans.jsonl"])
    row("spans (our detector)", "campaign, run", D, sp, e1)
    sb, e2 = keys(sb_files)
    row("step-B truth rows", "campaign, run", E, sb, e2, "4 files (scoring-audit, B/k6-stepb, B4, rescore/stepb9)")
    dp, _ = keys([C.REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"])
    db, e3 = keys([R_ / "detbase.jsonl"])
    row("detection baselines", "campaign, run", E, dp | db, e3, "detpass-2026-11-21 + rescore/detbase")
    for tag in ("0.5-end", "1-2"):
        sc, e4 = keys([R_ / f"score-{tag}.jsonl"])
        ca, e5 = keys([R_ / f"calm-{tag}.jsonl"])
        row(f"score {tag} + calm {tag}", "campaign, run", D, sc | ca, e4 + e5, f"overlap score / calm: {len(sc & ca)}")
    bu, e6 = keys([R_ / "build-emu.jsonl"])
    row("event lists (build)", "campaign, run", G, bu, e6)
    gn = {r for _c, r in G}
    gr, e7 = keys([R_ / "rows-emu.jsonl"], need_campaign=False)
    row("grouping rows", "run (rows carry no campaign; input folder from build)", gn, gr, e7)
    al = C.ho_alias()
    sbd, fix = has_labels()
    ls_, e8 = keys([R_ / "lab-sbd.jsonl"], need_campaign=False)      # computed in this re-scoring (labels stage)
    lf_, e9 = keys([R_ / "lab-fix-emu.jsonl"], need_campaign=False)
    fb_, e10 = keys([R_ / "fb.jsonl"], need_campaign=False)
    have_sbd = {r for r in gn if C.bare(r) in sbd or r in sbd} | ls_
    have_fix = {r for r in gn if r in fix} | lf_
    have_fb = {r for r in gn if (s2b.FBO / f"{r}.clients").exists() or (s2b.FBO / f"{al.get(r, '-')}.clients").exists()} | fb_
    row("baseline window labels (sbd8)", "run name", gn, have_sbd, e8, f"existing labels + rescore/lab-sbd ({len(ls_ & gn)})")
    row("baseline window labels (sbdfix)", "run name", gn, have_fix, e9, f"existing labels + rescore/lab-fix-emu ({len(lf_ & gn)})")
    row("FlowBot output", "run name", gn, have_fb, e10, f"FB/out + rescore/fb ({len(fb_ & gn)})")
    dupl = sorted(n for n, c in names.items() if c > 1)
    L = ["# Coverage of the re-scoring against the final lists", "", f"R/rescore.py cover, {time.strftime('%F %T')}. "
         f"Lists: R/lists-final.csv, D {len(D)} runs ({len(E)} event runs), G {len(G)} runs. Every count is of error-free "
         "rows.", "", "| stage | key | runs wanted | rows | missing | error rows | note |", "|---|---|---|---|---|---|---|"] + out + \
        ["", f"Run names on more than one row of the lists: {dupl or 'none'}. Run names in G more than once: "
         f"{sorted(n for n, c in gnames.items() if c > 1) or 'none'} (stages keyed by run name are unambiguous on G).", "",
         f"**Gaps + error rows: {gaps}.**"]
    (HERE / "rescore-cover.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[4:]), flush=True)
    return gaps


STAGES = {"spans": stage_spans, "stepb": stage_stepb, "base": stage_base, "build": stage_build, "labels": stage_labels,
          "fb": stage_fb, "grows": stage_grows}

if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "score":
        # POST "end": the detection window ends with the GT-L period, [a - PRE, b] (S.POST = inf, min(b, a + inf) = b)
        stage_score(float(a[1]), float("inf") if a[2] == "end" else float(a[2]), jobs)
    elif a[0] == "checkv":
        check_v()
    elif a[0] == "cover":
        sys.exit(1 if cover() else 0)
    else:
        STAGES[a[0]](jobs)
