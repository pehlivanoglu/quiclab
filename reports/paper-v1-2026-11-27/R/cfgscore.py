#!/usr/bin/env python3
"""Scoring batch for the per-configuration table (user 2026-12-01, items 1-5). Existing producers reused unchanged;
only their input lists and output places are set here (this process only). Read only on run folders (folder state
checked per run). Outputs under ROOT = analysis-cache/paper-v1-2026-11-27/cfgtab.

Stages (each resume-safe: skips runs already in its output):
  detbase   GCC overuse (D2-gcc), BBR bandwidth drop (D1-bw), RFC 8382 bottleneck test (D4-rfc8382) spans per flow
            (reports/detector-r2-2026-11-16/r2.py d1 / d2 / d4, as the detector pass detpass-2026-11-21) for every
            event run of list D that has no detector-pass row                                   -> detbase.jsonl
  stepb9    step-B truth rows for the event runs of list D without one (parallel leaves, hconc f100): the B4 method
            (paper-v1-2026-11-26/B4/b4.py _worker: folder copied outside quiclab, no symlink)      -> stepb9.jsonl
            and their frozen n = 6 spans (F6/f6pass.py worker)                                    -> f6spans9.jsonl
  detscore  F6/paper_score.py rows for every event run of list D: ours (frozen n = 6, shifted copies as published)
            and the three baselines                                                                 -> detscore.jsonl
  grpbuild  event lists (frozen n = 6, S2B/s2b.build_one) for the grouping runs of list G without a row (T-HAYES out)
            and the simulation C2 L50 / L100 / uneven 300 lists (R/simgv.py build chain)           -> build-*.jsonl
  grplab    window labels: RFC 8382 SBD, dcSBD, DCW (scope-2026-11-20/sbd8.py worker) and RFC 8382 / Hayes et al.
            corrected (S2B/sbdfix.py) for the new emulation runs; RFC 8382 at 100 / 300 / 1000 clients and
            Hayes et al. at 100 / 300 clients on the simulation lists (decompressed copy, R/cost.py mirror)
                                                                                                    -> lab-*.jsonl
  fb        FlowBot radius 0.2 (FB/fb_batch.py one) and 0.4 (FB/fb_batch_r.py one) for the new emulation runs;
            radius 0.2 for the simulation C2 300 runs                                               -> fb-out/, fb-out-r04/
  grprows   S2B/s2b.py one() rows with these labels: new emulation runs, every simulation list    -> rows-emu.jsonl,
                                                                                                       rows-sim.jsonl
    cfgscore.py STAGE [--jobs J]
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = P1.parent
Q = REP.parent
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
ROOT = CR / "cfgtab"
sys.path[:0] = [str(HERE), str(P1), str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "F6"), str(P1 / "D4"), str(P1 / "FB"),
                str(REP / "paper-v1-2026-11-26" / "B4"), str(REP / "paper-v1-2026-11-26" / "B3"), str(P1 / "B"), str(REP / "scope-2026-11-20"), str(REP / "detector-r2-2026-11-16"), str(REP / "scoring-audit-2026-11-19"), str(REP / "detpass-2026-11-21"),
                str(Q / "scripts"), str(REP / "k5-contrib-2026-11-19"), str(REP)]
HAYES_FAM = "hayes (every pair shares a link)"
SIM_C2 = ["sim-C-C2-L100-n300-codel-r1", "sim-C-C2-L100-n300-codel-r2", "sim-C-C2-L100-n300-pfifo-r1",
          "sim-C-C2-L100-n300-pfifo-r2", "sim-C-C2-L50-n300-codel-r1", "sim-C-C2-L50-n300-codel-r2",
          "sim-C-C2-L50-n300-pfifo-r1.a2", "sim-C-C2-L50-n300-pfifo-r2", "sim-C-C2-uneven-n300-codel-r1",
          "sim-C-C2-uneven-n300-codel-r2", "sim-C-C2-uneven-n300-pfifo-r1", "sim-C-C2-uneven-n300-pfifo-r2"]
SIM_C2_DIR = "simulation/runs/stageC-quic/quic-C2"


def jl(p):
    p = Path(p)
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip() and '"error"' not in x[:300]] if p.exists() else []


def bare(n):
    return re.sub(r"^HO-K\d-", "", n)


def rpath(rel):
    """lookup: quiclab first, then the same relative path on the external disk"""
    for base in (Q, Path("/mnt/sbddisk/quiclab")):
        if (base / rel).exists():
            return base / rel
    raise FileNotFoundError(rel)


def fresh_tick_files(tmp, name="ticks-owd-fresh"):
    """shadow_v2_frozen.tick_files that always builds the OWD tick files with the current shadow_v2_step1 (cached tick
    files predate the packet count of 2026-12-01) from an existing OWD per-ACK dump (run folder or the known caches,
    read only) or a new dump in tmp; everything is written under tmp."""
    def tick_files(run, mode="OWD"):
        assert mode == "OWD"
        import b3
        import det_eval as d
        import numpy as np
        import owd_mode
        import shadow_v2_step1 as s1
        cands = [run.path / "shadow-v2"] + [c / run.path.parent.name / run.path.name / "shadow-v2" for c in b3.CACHES] + \
                [CR / "tick-cache" / run.path.parent.name / run.path.name / "shadow-v2"]
        dump = next((c / "v1-samples-owd" for c in cands
                     if all((c / "v1-samples-owd" / f"{s}.csv").exists() for s in run.subs)), None)
        if dump is None:
            dump = Path(tmp) / "v1-samples-owd"
            with tempfile.TemporaryDirectory(dir=tmp) as t:
                acks = {s: owd_mode.owd_acks(run, s, Path(t)) for s in run.subs}
                d.replay(run, d.TUNED, samples_to=dump, acks=acks, grouping="none")
        out = Path(tmp) / name
        out.mkdir(parents=True, exist_ok=True)
        files = {}
        for s in run.subs:
            rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
            files[s] = out / f"{s}.csv"
            if not files[s].exists():
                s1.ticks_for(run, s, dump, np.zeros(1, dtype=int), rate, s1.tick_s(run)).to_csv(files[s], index=False)
        return files
    return tick_files


def use_fresh_ticks(tmp):
    """install fresh_tick_files everywhere the chains look up tick files (this process only)"""
    import shadow_v2_frozen as fz
    fz.tick_files = fresh_tick_files(tmp)
    try:
        import npr0
        npr0._patch_tick_files = lambda: setattr(fz, "tick_files", fresh_tick_files(tmp))
    except ImportError:
        pass


def plist():
    return list(csv.DictReader(open(HERE / "lists-final.csv")))


def done_runs(f):
    return {(r.get("campaign"), r["run"]) for r in jl(f)}


def pool(fn, its, jobs, out, key=lambda it: it["run"]):
    out = Path(out)
    done = {r["run"] for r in jl(out)}
    if out.exists():
        good = [x for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        out.write_text("".join(x + "\n" for x in good))
    todo = [it for it in its if key(it) not in done]
    print(f"{time.strftime('%T')} {out.name}: {len(todo)} to do ({len(its) - len(todo)} done)", flush=True)
    if not todo:
        return
    with Pool(jobs, maxtasksperchild=2) as p, out.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(fn, todo), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0 or k == len(todo):
                print(f"{time.strftime('%T')}   {k}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


def guarded(fn, it):
    try:
        return fn(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "campaign": it.get("campaign"), "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


# ---------------------------------------------------------------------------------------------- detection
def event_runs():
    """event runs of list D (planned congestion stimulus) as (campaign, run, folder)"""
    f6 = {(r["campaign"], r["run"]) for r in jl(CR / "f6" / "rows.jsonl")}
    out = []
    for r in plist():
        if r["D"] == "True" and (r["calm_row_only"] != "True" or (r["campaign"], r["run"]) in f6):
            out.append({"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "family": r["family"]})
    return out


def _detbase(it):
    import det_eval as d
    import k5_contrib as K
    import r2
    rd = rpath(it["rel"])
    before = K.folder_state(rd)
    r2._setup()
    run = d.Run(rd)
    dur = run.duration
    fin = lambda x: round(float(dur if x == float("inf") else x), 4)  # noqa: E731
    sp = {"D1-bw": {}, "D2-gcc": {}, "D4-rfc8382": {}}
    for s in run.subs:
        d1 = r2.d1(run, s)
        if "D1-bw" in d1:           # no BBR bandwidth estimate on Copa: no D1-bw spans (as detpass-2026-11-21)
            sp["D1-bw"][s] = [(fin(a), fin(b)) for a, b in d1["D1-bw"]]
        sp["D2-gcc"][s] = [(fin(a), fin(b)) for a, b in r2.d2(run, s)["D2-gcc"]]
        sp["D4-rfc8382"][s] = [(fin(a), fin(b)) for a, b in r2.d4(run, s, True)]
    if not sp["D1-bw"]:
        del sp["D1-bw"]             # detector absent for the run, not "no alarms"
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": it["run"], "campaign": it["campaign"], "spans": sp}


def detbase_w(it):
    return guarded(_detbase, it)


def stage_detbase(jobs):
    # matched by (campaign, run): a rerun folder with the name of an older run has no detpass row of its own
    # (v4-C1-sjoin-copa-pfifo-r2: detpass row from K3, the list takes 2026-11-19_2030_v4-rerun)
    dp = {(r["campaign"], r["run"]) for r in jl(REP / "detpass-2026-11-21" / "rows" / "rows.jsonl")}
    its = [it for it in event_runs() if (it["campaign"], it["run"]) not in dp]
    pool(detbase_w, its, jobs, ROOT / "detbase.jsonl")


def no_stepb():
    import b3
    have = set()
    for f in (b3.STEPB, P1 / "B" / "k6-stepb.jsonl", REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl"):
        for x in open(f):
            if x.strip() and '"error"' not in x[:300]:
                h = json.loads(x[:x.index(', "duration"')] + "}") if ', "duration"' in x[:400] else json.loads(x)
                have.add((h["campaign"], h["run"]))
    return [it for it in event_runs() if (it["campaign"], it["run"]) not in have]


def _stepb9(it):
    """paper-v1-2026-11-26/B4/b4.py _worker with one difference: the folder copy leaves out cached tick files (they
    predate the packet count of 2026-12-01; the copy builds them again from the dump)"""
    import det_eval as d
    import detpass as DP
    import k5_contrib as K
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import stepb_rows as SB
    t0 = time.time()
    rd = rpath(it["rel"])
    before = K.folder_state(rd)
    tmp = Path(tempfile.mkdtemp(prefix="b4-", dir=mkdir(ROOT / "b4-work")))
    cp = tmp / rd.parent.name / rd.name
    try:
        shutil.copytree(rd, cp, symlinks=False, ignore=shutil.ignore_patterns("ticks", "ticks-*"))
        r2._setup()
        run = d.Run(cp)
        g = fz.FROZEN["OWD"]["g_ref"]["v2"]
        spans = {s: DP.spans_of(s3.run_cusum(df, r2.FROZEN_LABEL, g, False), run.duration) for s, df in r2.flows(run).items()}
        SB.K.farm = lambda _rd, _farm: cp
        row = SB._worker({"path": str(rd), "spans": spans})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    row.update(family=it["family"], cpu_s=round(time.time() - t0, 1))
    return row


def stepb9_w(it):
    return guarded(_stepb9, it)


def _f6spans(it):
    import f6pass as F
    F.B.b3.TMP_ROOT = ROOT / "ticks"
    return F._worker(rpath(it["rel"]))


def f6spans_w(it):
    return guarded(_f6spans, it)


def stage_stepb9(jobs):
    its = no_stepb()
    pool(stepb9_w, its, jobs, ROOT / "stepb9.jsonl")
    pool(f6spans_w, its, jobs, ROOT / "f6spans9.jsonl")


def stage_detscore(jobs):
    import paper_score as PS
    dets = ("f6:n6", "D1-bw", "D2-gcc", "D4-rfc8382")

    def spans():
        S = ORIG_SPANS()
        for f, pre in ((ROOT / "f6spans9.jsonl", "f6:"),):
            for r in jl(f):
                S.setdefault((r["campaign"], r["run"]), {}).update({pre + k: v for k, v in r["spans"].items()})
        for r in jl(ROOT / "detbase.jsonl"):
            S.setdefault((r["campaign"], r["run"]), {}).update(r["spans"])
        return S
    ORIG_SPANS = PS.spans
    PS.spans = spans
    PS.DETS = dets
    want = {(it["campaign"], it["run"]) for it in event_runs()}
    lines = PS.lines() + [x for x in (ROOT / "stepb9.jsonl").read_text().splitlines() if x.strip() and '"error"' not in x[:300]] \
        if (ROOT / "stepb9.jsonl").exists() else PS.lines()
    keep = []
    for x in lines:
        h = json.loads(x[:x.index(', "duration"')] + "}")
        if (h["campaign"], h["run"]) in want:
            keep.append(x)
    out = ROOT / "detscore.jsonl"
    done = {(r["campaign"], r["run"]) for r in jl(out)}
    keep = [x for x in keep if tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) not in done]
    print(f"{time.strftime('%T')} detscore: {len(keep)} to do", flush=True)

    def init():
        PS.init()
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, out.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(PS.row_w, keep), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0 or k == len(keep):
                print(f"{time.strftime('%T')}   {k}/{len(keep)} {r['run']} {r.get('error', '')}", flush=True)


# ---------------------------------------------------------------------------------------------- grouping
def grp_new():
    have = {bare(r["run"]) for r in jl(CR / "s2c" / "rows-emu-end.jsonl")}
    return [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "family": r["family"]}
            for r in plist() if r["G"] == "True" and r["family"] != HAYES_FAM and r["run"] not in have]


def sim_new():
    return [{"campaign": "quic-C2", "run": n, "rel": f"{SIM_C2_DIR}/{n}", "set": "simulation, 300 clients (C2 L50 / L100 / uneven)"}
            for n in SIM_C2]


def _build_emu(it):
    import s2b
    import corr as X
    tmp = Path(tempfile.mkdtemp(prefix=it["run"] + "-", dir=mkdir(ROOT / "ticks")))
    try:
        return _build_emu_in(it, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def mkdir(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


def _build_emu_in(it, tmp):
    import s2b
    import corr as X
    import sys as _s
    _s.path.insert(0, str(REP / "npr-2026-11-17" / "frozen-2026-11-18"))
    s2b.patch6()
    use_fresh_ticks(tmp)
    X.CACHE = ROOT / "cache-n6"
    X.CACHE.mkdir(parents=True, exist_ok=True)
    rows = s2b.build_one((str(rpath(it["rel"])), "list G", it["run"]))
    r = next(x for x in rows if x.get("cfg") == "a")
    return {**r, "campaign": it["campaign"]}


def build_emu_w(it):
    return guarded(_build_emu, it)


def _build_sim(it):
    import simgv
    X = simgv.patch()
    X.CACHE = ROOT / "cache-sim"
    X.CACHE.mkdir(parents=True, exist_ok=True)
    rows = X.sim_build(rpath(it["rel"]))
    r = next(x for x in rows if x["cfg"] == "a")
    return {"run": it["run"], "set": it["set"], "path": str(rpath(it["rel"])), "cache": r["cache"], "counts": r["counts"],
            "events": r["stats"].get("events")}


def build_sim_w(it):
    return guarded(_build_sim, it)


def stage_grpbuild(jobs):
    pool(build_emu_w, grp_new(), jobs, ROOT / "build-emu.jsonl")
    pool(build_sim_w, sim_new(), jobs, ROOT / "build-sim.jsonl")


def sim_lists():
    """every simulation list: the paper's (simgv) and the C2 300 additions"""
    out = [{"run": m["run"], "set": m["set"], "cache": m["cache"], "path": m["path"]} for m in jl(CR / "simgv" / "build.jsonl")]
    out += [{"run": m["run"], "set": m["set"], "cache": m["cache"], "path": m["path"]} for m in jl(ROOT / "build-sim.jsonl")]
    import pickle
    for o in out:
        o["clients"] = len(pickle.loads(Path(o["cache"]).read_bytes())["clients"])
    return out


def _sbd(it):
    import sbd8
    return sbd8.worker({"run": it["run"], "path": str(rpath(it["rel"]))})


def sbd_w(it):
    return guarded(_sbd, it)


def _fix_emu(it):
    import k5_contrib as Kc
    import sbdfix
    rd = rpath(it["rel"])
    before = Kc.folder_state(rd)
    t = time.time()
    res = sbdfix.run_one(rd)
    if Kc.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": it["run"], "windows": res, "wall_s": round(time.time() - t, 2)}


def fix_emu_w(it):
    return guarded(_fix_emu, it)


def fix_sim(rd, methods):
    """S2B/sbdfix.run_one's loop for the given methods (identical code path per method; Hayes is skipped where its
    cost exceeds real time, R/cost.md)"""
    import sbdfix as S
    flows, t0, K = S.load(rd)
    clients = sorted(flows)
    data = {c: S.per_interval(flows[c], t0, K) for c in clients}
    out = {}
    for meth in methods:
        hay = meth == "hayes"
        fl = {c: S.Flow(hay) for c in clients}
        H = S.Hayes(clients)
        wins = []
        start = S.M if hay else 2 * S.M
        for k in range(K):
            st = {c: fl[c].step(data[c][0][k], data[c][1][k], data[c][2][k]) for c in clients}
            B = [c for c in clients if st[c]["btnk"] and st[c]["skew"] is not None]
            if hay:
                for c in clients:
                    if c not in B:
                        H.cls.pop(c, None)
                cls = H.step(st, B) if B else {}
            if k + 1 < start:
                continue
            lab = {}
            if B:
                if hay:
                    for c in B:
                        lab[c] = cls[c]
                else:
                    for i, g in enumerate(S.rfc_groups(st, B)):
                        for c in g:
                            lab[c] = i
            labs = [[c, int(lab[c]) if c in lab else int(10 ** 6 + i)] for i, c in enumerate(clients)]
            wins.append([round(t0 + k * S.T, 3), S.T, labs])
        out[meth] = wins
    return out


def _fix_sim(it):
    import cost
    import k5_contrib as Kc
    cost.ROOT = ROOT / "simfix"
    rd = Path(it["path"])
    before = Kc.folder_state(rd)
    t = time.time()
    m = cost.mirror(rd)
    try:
        res = fix_sim(m, ("rfc8382", "hayes") if it["clients"] <= 300 else ("rfc8382",))
    finally:
        shutil.rmtree(m, ignore_errors=True)
    if Kc.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {"run": it["run"], "windows": res, "wall_s": round(time.time() - t, 2)}


def fix_sim_w(it):
    return guarded(_fix_sim, it)


def stage_grplab(jobs):
    em = grp_new()
    pool(sbd_w, em, jobs, ROOT / "lab-sbd.jsonl")
    pool(fix_emu_w, em, jobs, ROOT / "lab-fix-emu.jsonl")
    sims = sorted(sim_lists(), key=lambda s: s["clients"])
    pool(fix_sim_w, [s for s in sims if s["clients"] < 1000], jobs, ROOT / "lab-fix-sim.jsonl")
    pool(fix_sim_w, [s for s in sims if s["clients"] >= 1000], max(1, min(jobs, 4)), ROOT / "lab-fix-sim.jsonl")


def _fb(it):
    import fb_batch as FB
    import fb_batch_r as FR
    FB.OUT = ROOT / "fb-out"
    FR.OUT = ROOT / "fb-out-r04"
    FB.OUT.mkdir(parents=True, exist_ok=True)
    FR.OUT.mkdir(parents=True, exist_ok=True)
    FB.SCRATCH = ROOT / "fb-work"
    FR.SCRATCH = ROOT / "fb-work-r04"
    x = {"name": it["run"], "path": str(rpath(it["rel"])), "kind": it["kind"], "set": it.get("set", "")}
    a = FB.one(x)
    if it["kind"] == "emu":
        FR.one(x)
    return {"run": it["run"], **{k: v for k, v in a.items() if k.endswith("_s")}}


def fb_w(it):
    return guarded(_fb, it)


def stage_fb(jobs):
    its = [{**it, "kind": "emu"} for it in grp_new()] + [{**it, "kind": "sim300"} for it in sim_new()]
    pool(fb_w, its, jobs, ROOT / "fb.jsonl")


def ho_alias():
    """folder name -> the HO-Kn- name under which the held-out runs' labels and FlowBot output were written"""
    out = {}
    for m in jl(CR / "s2b" / "build-n6.jsonl"):
        if m["run"].startswith("HO-"):
            out[bare(m["run"])] = m["run"]
    return out


def patch_labels():
    import s2b
    sbd = {r["run"]: r["windows"] for r in jl(ROOT / "lab-sbd.jsonl")}
    fix = {r["run"]: r["windows"] for r in jl(ROOT / "lab-fix-emu.jsonl")}
    fix.update({r["run"]: r["windows"] for r in jl(ROOT / "lab-fix-sim.jsonl")})
    base_sbd, base_fix = s2b.sbd_labels(), s2b.sbdfix_labels()
    base_sbd.update(sbd)
    base_fix.update(fix)
    orig = s2b.labels_for
    alias = ho_alias()

    def labels_for(run, clients):
        if alias.get(run) and not (ROOT / "fb-out" / f"{run}.clients").exists():
            return orig(alias[run], clients)      # held-out runs: existing labels / FlowBot output keyed by the HO-Kn- name
        fbo, fb4 = s2b.FBO, s2b.FB4
        if (ROOT / "fb-out" / f"{run}.clients").exists():
            s2b.FBO, s2b.FB4 = ROOT / "fb-out", ROOT / "fb-out-r04"
        try:
            return orig(run, clients)
        finally:
            s2b.FBO, s2b.FB4 = fbo, fb4
    s2b.labels_for = labels_for


def _rows(arg):
    import os
    os.environ["S2C_END"] = "1"
    import s2c  # noqa: F401  (ARI hook, as the paper's rows)
    import s2b
    patch_labels()
    s2b.SCR = ROOT
    r = s2b.one(arg)
    r["src"] = "emulation" if arg[0] == "emu" else "simulation"
    return r


def rows_w(arg):
    try:
        return _rows(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[1][2], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def stage_grprows(jobs):
    emu = [("emu", ("list G", "v3 n6", m["run"], m["cache"], str(rpath(f".runs/{m['campaign']}/{m['run']}"))))
           for m in jl(ROOT / "build-emu.jsonl")]
    sim = [("sim", (s["set"], "frozen (simgv)", s["run"], s["cache"], s["path"])) for s in sim_lists()]
    for name, its, j in (("rows-emu.jsonl", emu, jobs), ("rows-sim.jsonl", sim, max(1, min(jobs, 4)))):
        out = ROOT / name
        done = {r["run"] for r in jl(out)}
        todo = [a for a in its if a[1][2] not in done]
        print(f"{time.strftime('%T')} {name}: {len(todo)} to do", flush=True)
        with Pool(j, maxtasksperchild=4) as p, out.open("a") as fh:
            for k, r in enumerate(p.imap_unordered(rows_w, todo), 1):
                fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                fh.flush()
                if "error" in r or k % 20 == 0 or k == len(todo):
                    print(f"{time.strftime('%T')}   {k}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


STAGES = {"detbase": stage_detbase, "stepb9": stage_stepb9, "detscore": stage_detscore, "grpbuild": stage_grpbuild,
          "grplab": stage_grplab, "fb": stage_fb, "grprows": stage_grprows}

if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "list":
        print("detbase", len([it for it in event_runs()]), "event runs; stepb9", len(no_stepb()), "; grp new", len(grp_new()),
              "; sim C2", len(sim_new()))
    else:
        STAGES[a[0]](jobs)
