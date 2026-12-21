#!/usr/bin/env python3
"""Reference level G of the frozen detector on calm runs (user note 2026-11-26, items 2, 3, 5). Read only.

    calm.py pass1 [--jobs N]          -> G/calm1.jsonl  (per flow: uncapped max g, CLEAR seconds, rate, base RTT)
    calm.py pass2 [--jobs N]          -> G/calm2.jsonl  (per flow: false alarms in CLEAR time at every G of G/levels.json)
    calm.py levels                    -> G/levels.json  (the rule's candidates per subset + the grid)
    calm.py report                    -> G/calm-tables.md, G/calm.json

The rule (scripts/shadow_v2_results.fit_g_ref, the one that set the frozen 67.7): on the calm runs, gmax = the largest
g of the uncapped fitting pass (run_cusum with g_ref None, after arming); candidates m x gmax for m in GREF_MULT
(1, 1.25, 1.5, 2, 3, 4, 6, 8, 12); G = the first candidate whose alarms (theta_on 0.25, s3.episodes) give <= 0.1 false
alarms per minute of GT3 CLEAR time, pooled over all flows of the calm runs (gt_score.score, GT3 default Params,
need_path view); else 12 x gmax. Applied here per subset of flows, unchanged.
Per run: the folder is copied to a temporary folder outside quiclab (no symlink), tick files are built on the copy by
the frozen code and kept (tick CSVs only) under the scratchpad for pass 2, the copy is deleted; original folder state
compared before / after. Detector: the frozen label and constants (shadow_v2_frozen FROZEN["OWD"], r2._setup).
"""
from __future__ import annotations

import json
import math
import shutil
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
ROOT = REP.parent
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19"), str(REP / "paper-v1-2026-11-26" / "B4")]
from runpath import resolve  # noqa: E402
import k5_contrib as K  # noqa: E402

SCRATCH = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad")
WORK, TICKS = SCRATCH / "g-work", SCRATCH / "g-ticks"
FROZEN_G = 67.7
SIM_CAMPS = ("quic-b2-matched", "quic-b2-matched-bbr1", "quic-b2-matched-bbrH")


def items():
    import csv
    import runlist as RL
    out = []
    for r in RL.R:
        if RL.usable(r) and r["type"] in ("calm", "negcalm"):
            out.append({"run": r["name"], "campaign": r["campaign"], "path": r["paths"], "src": "emulation",
                        "aqm": r["aqm"], "cc": r["cc"]})
    for r in csv.DictReader(open(REP / "sim-inventory-2026-11-26" / "runs.csv")):
        if r["type"] == "calm" and r["campaign"] in SIM_CAMPS and r["status"] == "scored":
            rel = Path("simulation") / "quic" / "runs" / r["campaign"] / r["run"]
            p = ROOT / rel if (ROOT / rel).is_dir() else Path("/mnt/sbddisk/quiclab") / rel   # lookup rule
            if p.is_dir():
                out.append({"run": r["run"], "campaign": r["campaign"], "path": str(p), "src": "simulation QUIC",
                            "aqm": r["aqm"], "cc": f"picoquic {r['cc']}"})
    return out


def key(it):
    return f"{it['campaign']}/{it['run']}"


def _setup():
    import r2
    import shadow_v2_step3 as s3
    r2._setup()
    return r2, s3


def _rtt(run, s):
    """Base RTT of the flow from the topology: 2 x the sum of link delays on pub -> s (scenario conditions)."""
    import yaml
    sc = yaml.safe_load(open(run.path / "scenario.yaml"))
    links = sc.get("links") or []
    delay = {}
    for c in links:
        dl = (c.get("forward") or {}).get("delay_ms", 0.0)
        delay[(c["from"], c["to"])] = dl
    topo = run.topology
    adj = {}
    for lk in topo["links"]:
        adj.setdefault(lk["from"], []).append(lk["to"])
        adj.setdefault(lk["to"], []).append(lk["from"])
    pub = next(iter(topo["publishers"]))
    best, stack = None, [(pub, 0.0, {pub})]
    while stack:
        n, dsum, seen = stack.pop()
        if n == s:
            best = dsum if best is None else min(best, dsum)
            continue
        for m in adj.get(n, []):
            if m not in seen and not m.startswith(("tx-", "rx-")):
                stack.append((m, dsum + delay.get((n, m), delay.get((m, n), 0.0)), seen | {m}))
    return round(2 * best, 2) if best is not None else None


def _prep(it, keep_ticks):
    """Copy, build ticks, GT3 view; returns (run on the copy, flows, view, tmp dir to delete)."""
    import det_eval as d
    import gt3
    r2, s3 = _setup()
    rd = resolve(it["path"])
    WORK.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="g-", dir=WORK))
    cp = tmp / rd.parent.name / rd.name
    shutil.copytree(rd, cp, symlinks=False)
    run = d.Run(cp)
    td = TICKS / it["campaign"] / it["run"]
    if keep_ticks and td.exists() and all((td / f"{s}.csv").exists() for s in run.subs):
        fl = {s: s3.load_flow(td / f"{s}.csv") for s in run.subs}
    else:
        fl = r2.flows(run)
        if keep_ticks:
            import shadow_v2_frozen as fz
            td.mkdir(parents=True, exist_ok=True)
            for s, f in fz.tick_files(run, "OWD").items():
                shutil.copy2(f, td / f"{s}.csv")
    e3, l3 = gt3.run_truth(run, gt3.Params())
    view = gt3.view_of(run, e3, l3, need_path=True)
    return rd, run, fl, view, tmp


def _pass1(it):
    import det_eval as d
    import gt_score
    r2, s3 = _setup()
    rd0 = resolve(it["path"])
    before = K.folder_state(rd0)
    rd, run, fl, view, tmp = _prep(it, True)
    try:
        out = {}
        for s, df in fl.items():
            r = s3.run_cusum(df, r2.FROZEN_LABEL, None, False)
            gmax = float(r["G"][r["armed"]:].max()) if r["armed"] is not None else None
            tl = gt_score.score(run, {s: view[s]}, {("x", s): []}, ("x",))["x"] if s in view else {"clear_s": 0.0}
            out[s] = {"gmax": gmax, "clear_s": tl["clear_s"], "rate": run.topology["subscribers"][s]["rate_kbps"],
                      "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S), "gt3_episodes": tl.get("episodes", 0),
                      "rtt_ms": _rtt(run, s), "ctrl": s == "sub-ctrl"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd0) != before:
        raise RuntimeError(f"run folder changed: {rd0}")
    return {**it, "flows": out, "tick_s": float(s3.tick_of(next(iter(fl.values()))))}


def _pass2(args):
    it, levels = args
    import det_eval as d
    import gt_score
    r2, s3 = _setup()
    rd0 = resolve(it["path"])
    before = K.folder_state(rd0)
    rd, run, fl, view, tmp = _prep(it, True)
    try:
        out = {}
        for s, df in fl.items():
            if s not in view:
                continue
            fa = {}
            for G in levels:
                st = s3.episodes(s3.run_cusum(df, r2.FROZEN_LABEL, G, False), s3.THETA_ON)[0]
                n_all = sum(1 for x in st if x >= d.WARMUP_S)
                fa[f"{G:.6g}"] = [gt_score.score(run, {s: view[s]}, {("x", s): st}, ("x",))["x"]["fp"], n_all]
            out[s] = fa
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd0) != before:
        raise RuntimeError(f"run folder changed: {rd0}")
    return {"key": key(it), "fa": out}


def safe(fn):
    def w(x):
        try:
            return fn(x)
        except Exception as ex:  # noqa: BLE001
            import traceback
            it = x[0] if isinstance(x, tuple) else x
            return {"key": key(it), "error": repr(ex), "tb": traceback.format_exc()[-2000:]}
    return w


_p1, _p2 = safe(_pass1), safe(_pass2)


def p1w(x):
    return _p1(x)


def p2w(x):
    return _p2(x)


# ------------------------------------------------------------------------------------------------ subsets
def subsets(rows):
    """name -> list of (key, flow) for flows with CLEAR time; sub-ctrl only in the 'all' sets (as the rule pools it)."""
    S = {}

    def add(name, k, s):
        S.setdefault(name, []).append((k, s))
    for r in rows:
        k = f"{r['campaign']}/{r['run']}"
        for s, f in r["flows"].items():
            if f["gmax"] is None or not f["clear_s"]:
                continue
            if r["src"] == "simulation QUIC":
                add(f"simulation QUIC calm, {r['cc']}", k, s)
                add("simulation QUIC calm, all", k, s)
                continue
            add("emulation calm, all flows (as the rule pools them)", k, s)
            if r["campaign"].endswith("_v3") and r["aqm"] == "pfifo" and r["run"].endswith("-r1") and r["run"].split("-")[2] in ("calm",) \
                    and ("s030u070" in r["run"] or "s065u070" in r["run"]):
                add("stand-ins of the frozen fit (v3 C1a s030u070 / s065u070 pfifo r1)", k, s)
            if f["ctrl"]:
                continue
            bbr = r["cc"] == "bbr"
            add(f"CC {'BBR' if bbr else 'Copa'}", k, s)
            if bbr:
                add(f"queue {r['aqm']} (BBR)", k, s)
                add(f"bitrate {f['rate']} kb/s (BBR)", k, s)
                add(f"base RTT {f['rtt_ms']:g} ms (BBR)", k, s)
    return S


def cmd_levels():
    from shadow_v2_step3 import GREF_MULT
    rows = [json.loads(x) for x in (HERE / "calm1.jsonl").read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
    S = subsets(rows)
    gm = {}
    for r in rows:
        for s, f in r["flows"].items():
            gm[(f"{r['campaign']}/{r['run']}", s)] = f["gmax"]
    cand = {name: [m * max(gm[x] for x in fl) for m in GREF_MULT] for name, fl in S.items()}
    grid = [FROZEN_G * m for m in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)]
    levels = sorted({round(v, 6) for v in grid + [c for v in cand.values() for c in v]})
    (HERE / "levels.json").write_text(json.dumps({"grid": grid, "cand": cand, "levels": levels}, indent=0))
    print(len(S), "subsets,", len(levels), "levels")


def run_pool(fn, todo, out, jobs):
    with out.open("a") as fh, Pool(jobs, maxtasksperchild=2) as p:
        for i, r in enumerate(p.imap_unordered(fn, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r.get('key', r.get('run'))} {r.get('error', '')}", flush=True)


def done_keys(f):
    if not f.exists():
        return set()
    good = [x for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
    f.write_text("".join(x + "\n" for x in good))
    return {json.loads(x).get("key") or f"{json.loads(x)['campaign']}/{json.loads(x)['run']}" for x in good}


MIN_CLEAR_MIN = 10.0   # (P) least CLEAR flow-minutes at which one false alarm can still meet <= 0.1 / min


def cmd_report():
    import numpy as np
    from shadow_v2_step3 import GREF_MULT
    R1 = {f"{r['campaign']}/{r['run']}": r for r in (json.loads(x) for x in (HERE / "calm1.jsonl").read_text().splitlines() if x.strip())}
    R2 = {r["key"]: r["fa"] for r in (json.loads(x) for x in (HERE / "calm2.jsonl").read_text().splitlines()
                                       if x.strip() and '"error"' not in x[:300])}
    LV = json.loads((HERE / "levels.json").read_text())
    S = subsets(list(R1.values()))
    kf = lambda G: f"{round(G, 6):.6g}"  # noqa: E731
    res, L = {}, []
    L += ["| subset | runs | flows | wall flow-hours | CLEAR flow-hours | gmax (uncapped) | rule level G (multiple of gmax) | "
          "FA / CLEAR-min at the rule level | rule G / frozen 67.7 | frozen G: FA per flow-hour (CLEAR) | frozen G: alarms per wall flow-hour |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, fl in S.items():
        fl = [x for x in fl if x[0] in R2 and x[1] in R2[x[0]]]
        runs = len({k for k, _ in fl})
        wall = sum(R1[k]["flows"][s]["wall_s"] for k, s in fl) / 3600
        clear = sum(R1[k]["flows"][s]["clear_s"] for k, s in fl) / 60
        gmax = max(R1[k]["flows"][s]["gmax"] for k, s in fl)
        fz_fa = sum(R2[k][s][kf(FROZEN_G)][0] for k, s in fl)
        fz_all = sum(R2[k][s][kf(FROZEN_G)][1] for k, s in fl)
        row = {"runs": runs, "flows": len(fl), "wall_h": wall, "clear_min": clear, "gmax": gmax,
               "frozen_fa_clear_per_h": fz_fa / (clear / 60) if clear else None, "frozen_alarms_per_wall_h": fz_all / wall if wall else None}
        if clear < MIN_CLEAR_MIN:
            row["left_out"] = f"CLEAR {clear:.1f} flow-min < {MIN_CLEAR_MIN:g}"
            L.append(f"| {name} | {runs} | {len(fl)} | {wall:.2f} | {clear / 60:.2f} | {gmax:.1f} | LEFT OUT ({row['left_out']}) | - | - | "
                     f"{row['frozen_fa_clear_per_h']:.2f} | {row['frozen_alarms_per_wall_h']:.2f} |")
            res[name] = row
            continue
        chosen, m_ch, fa_ch = None, None, None
        for m, c in zip(GREF_MULT, LV["cand"][name]):
            fa = sum(R2[k][s][kf(c)][0] for k, s in fl)
            if fa / clear <= 0.1:
                chosen, m_ch, fa_ch = c, m, fa / clear
                break
        if chosen is None:
            chosen, m_ch, fa_ch = LV["cand"][name][-1], GREF_MULT[-1], None
        row.update(rule_G=chosen, mult=m_ch, fa_per_clear_min=fa_ch)
        res[name] = row
        L.append(f"| {name} | {runs} | {len(fl)} | {wall:.2f} | {clear / 60:.2f} | {gmax:.1f} | {chosen:.1f} (x{m_ch:g}) | "
                 f"{'-' if fa_ch is None else f'{fa_ch:.3f}'} | {chosen / FROZEN_G:.2f} | {row['frozen_fa_clear_per_h']:.2f} | "
                 f"{row['frozen_alarms_per_wall_h']:.2f} |")
    # item 5: mean time between false alarms on calm traffic vs G (grid)
    M = ["", "| G (x frozen) | G | h = G / 2 (alarm level of g) | emulation: alarms | wall flow-h | mean time between alarms, flow-h | "
         "FA in CLEAR cells per CLEAR flow-h | simulation QUIC: alarms | wall flow-h | mean time between alarms, flow-h | e^h ticks in flow-h (Wald bound, one LLR) |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    tick = float(np.median([r["tick_s"] for r in R1.values()]))
    mt = []
    for G in LV["grid"]:
        row = {}
        for src, nm in (("emulation", "emulation calm, all flows (as the rule pools them)"), ("sim", "simulation QUIC calm, all")):
            fl = [x for x in S[nm] if x[0] in R2 and x[1] in R2[x[0]]]
            n = sum(R2[k][s][kf(G)][1] for k, s in fl)
            fc = sum(R2[k][s][kf(G)][0] for k, s in fl)
            w = sum(R1[k]["flows"][s]["wall_s"] for k, s in fl) / 3600
            c = sum(R1[k]["flows"][s]["clear_s"] for k, s in fl) / 3600
            row[src] = (n, w, (w / n) if n else None, fc / c if c else None)
        h = G / 2
        bound = math.exp(h) * tick / 3600 if h < 700 else float("inf")
        mt.append({"mult": G / FROZEN_G, "G": G, "h": h, "emu_alarms": row["emulation"][0], "emu_wall_h": row["emulation"][1],
                   "emu_mtbfa_h": row["emulation"][2], "emu_fa_clear_per_h": row["emulation"][3], "sim_alarms": row["sim"][0],
                   "sim_wall_h": row["sim"][1], "sim_mtbfa_h": row["sim"][2], "wald_bound_h": bound})
        f = lambda v: "> all data (0 alarms)" if v is None else f"{v:.2f}"  # noqa: E731
        M.append(f"| {G / FROZEN_G:g} | {G:.1f} | {h:.1f} | {row['emulation'][0]} | {row['emulation'][1]:.1f} | {f(row['emulation'][2])} | "
                 f"{row['emulation'][3]:.2f} | {row['sim'][0]} | {row['sim'][1]:.1f} | {f(row['sim'][2])} | {bound:.3g} |")
    (HERE / "calm.json").write_text(json.dumps({"subsets": res, "mtbfa": mt, "tick_s": tick}, indent=1, default=float))
    with (HERE / "mtbfa.csv").open("w") as fh:
        import csv as _c
        w = _c.DictWriter(fh, fieldnames=list(mt[0]))
        w.writeheader()
        w.writerows(mt)
    (HERE / "calm-tables.md").write_text("\n".join(L + M) + "\n")
    print("\n".join(L + M))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "pass1":
        f = HERE / "calm1.jsonl"
        d0 = done_keys(f)
        its = [i for i in items() if key(i) not in d0]
        if "--only" in a:
            its = [i for i in its if i["run"] in a[a.index("--only") + 1].split(",")]
        print(len(its), "runs", flush=True)
        run_pool(p1w, its, f, jobs)
    elif a[0] == "levels":
        cmd_levels()
    elif a[0] == "report":
        cmd_report()
    elif a[0] == "pass2":
        f = HERE / "calm2.jsonl"
        d0 = done_keys(f)
        lv = json.loads((HERE / "levels.json").read_text())["levels"]
        its = [(i, lv) for i in items() if key(i) not in d0]
        print(len(its), "runs,", len(lv), "levels", flush=True)
        run_pool(p2w, its, f, jobs)
