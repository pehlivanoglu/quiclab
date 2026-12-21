#!/usr/bin/env python3
"""Part B replay (note 2026-11-27 12:00): detector v3 (scripts/shadow_v3.py) and its variants. Read-only on run folders.

    bpass.py rows  [--jobs N]    546 step-B runs + K6 (66 non-gate) + B4 microbenchmark list (239)   -> B/rows.jsonl
    bpass.py calm  [--jobs N]    G/calm.py calm runs (109) + the 10 K6 gate CALM runs                 -> B/calm.jsonl
    bpass.py match               level of 'constant' at the FA of v3                                 -> B/match.json
    bpass.py rows2 / calm2       the matched level only                                              -> B/rows2.jsonl, calm2.jsonl

Variants (labels registered in a separate copy of scripts/shadow_v3.py's step-3 module, executed in process only;
the frozen code and shadow_v3.py are unchanged). All use v3's statistics, gate, cap, hold and level unless named:
  v3            F1 + F2 + loss (= shadow_v3), at G x 0.5 / 0.75 / 1 / 1.5 / 2
  noF2          F1 + loss                        (without slope)
  noF1          F2 + loss                        (without queueing delay; the loss gate and the hold rule still read
                                                  z(F1), as in every R2 ablation: only the sum changes)
  noloss        F1 + F2, loss term off           (= D3 V-B H1)
  const         F1 + F2, loss term off, a constant CONST_ADD = -2 per tick (code scale; -1 in the paper's scale)
                added to the increment of every tick that is scored (masked / no-data ticks are skipped, as for every
                term); at G x 0.5 .. 2 to find the level of equal false alarms
Per flow: spans (alarm, end, onset); for v3 at 1 x G also the signal shares at the alarm (positive contributions in
the excursion, per signal of the variant's own sum; loss = step - sum of the fused signal scores, R2 definition) and
whether the flow had any loss between the GT-L onset and the alarm.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import types
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
ROOT = REP.parent
sys.path[:0] = [str(REP / "paper-v1-2026-11-26" / "B3"), str(REP / "paper-v1-2026-11-26" / "G"), str(ROOT / "scripts")]
import b3  # noqa: E402
from runpath import run_dir, resolve  # noqa: E402

SRC = ROOT / "scripts" / "shadow_v2_step3.py"
CONST_ADD = -2.0
MULTS = (0.5, 0.75, 1.0, 1.5, 2.0)
CMULTS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
K6 = ROOT / ".runs" / "2026-11-27_0036_v4-K6"
B4 = REP / "paper-v1-2026-11-26" / "B4" / "runs.json"
OLD = '''                if mode == "sum":
                    s_k += sum(s_f[f][k] for f in fs)
'''
NEW = '''                if mode == "sum":
                    s_k += sum(s_f[f][k] for f in fs)
                    if feature in CONST_LABELS:
                        s_k += CONST_ADD
'''
LAB = {"v3": None, "noF2": "B noF2: F1+sL", "noF1": "B noF1: F2+sL", "noloss": "B noloss: F1+F2", "const": "B const: F1+F2 -2"}
FEATS = {"v3": ("F1", "F2"), "noF2": ("F1",), "noF1": ("F2",), "noloss": ("F1", "F2"), "const": ("F1", "F2")}
_M = {}


def module():
    if "m" in _M:
        return _M["m"]
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    V.setup()
    src = SRC.read_text()
    assert src.count(OLD) == 1
    m = types.ModuleType("s3_bpass")
    m.__file__ = str(SRC)
    m.CONST_LABELS, m.CONST_ADD = {LAB["const"]}, CONST_ADD
    exec(compile(src.replace(OLD, NEW), "s3_bpass", "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    for k, feats in (("noF2", ("F1",)), ("noF1", ("F2",)), ("noloss", ("F1", "F2")), ("const", ("F1", "F2"))):
        m.LOSS[LAB[k]] = ("fuse", ("sum", feats))
        m.GATE[LAB[k]] = ("off", False, True) if k in ("noloss", "const") else V.GATE
        m.HOLD.add(LAB[k])
    _M["m"] = m
    return m


def variants(extra=None):
    out = {f"v3-x{m:g}": ("v3", m) for m in MULTS}
    out.update({"noF2-x1": ("noF2", 1.0), "noF1-x1": ("noF1", 1.0), "noloss-x1": ("noloss", 1.0)})
    out.update({f"const-x{m:g}": ("const", m) for m in CMULTS})
    out.update(extra or {})
    return out


def run_variant(df, kind, mult):
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    if kind == "v3":
        V.setup()
        return s3.run_cusum(df, V.LABEL, mult * V.G_REF, False)
    return module().run_cusum(df, LAB[kind], mult * V.G_REF, False)


def triples(r, dur):
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    f = lambda x: round(float(dur if x == float("inf") else x), 4)  # noqa: E731
    return [(f(a), f(b), f(o)) for a, b, o in s5.on_spans(r, s3.THETA_ON)]


def shares(r, feats):
    """Per alarm: positive contributions in the excursion before it, per signal of the variant's sum and loss
    (R2 / k5_contrib definition: loss = step - fused; ticks held with a negative fused score skipped)."""
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    t, G, sf = np.asarray(r["t"]), np.asarray(r["G"]), r["s_f"]
    out = []
    for a, _, _ in s5.on_spans(r, s3.THETA_ON):
        k1 = int(np.searchsorted(t, a))
        zero = np.flatnonzero(G[:k1] == 0)
        k0 = int(zero[-1]) if len(zero) else 0
        pos = dict.fromkeys((*feats, "loss"), 0.0)
        for k in range(k0 + 1, min(k1 + 1, len(G))):
            step = G[k] - G[k - 1]
            fused = sum(np.nan_to_num(sf[f][k]) for f in feats)
            if step == 0 and fused < 0:
                continue
            vals = {f: float(np.nan_to_num(sf[f][k])) for f in feats}
            vals["loss"] = float(step - fused)
            for f, v in vals.items():
                if v > 0:
                    pos[f] += v
        out.append(pos)
    return out


def _worker(args):
    rd, gtl, var, extras = args
    import det_eval as d
    import k5_contrib as K
    import r2
    before = K.folder_state(rd)
    b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=b3.TMP_ROOT))
    t0 = time.time()
    out = {"run": rd.name, "campaign": rd.parent.name, "spans": {}, "shares": {}, "noloss_before": {}}
    try:
        b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        for s, df in r2.flows(run).items():
            for name, (kind, mult) in var.items():
                r = run_variant(df, kind, mult)
                out["spans"].setdefault(name, {})[s] = tr = triples(r, run.duration)
                if extras and name == "v3-x1":
                    out["shares"][s] = shares(r, FEATS["v3"])
                    t, lost = df.t.to_numpy(), df.l.to_numpy()
                    ends = {}
                    for a, b in gtl.get(s, []):
                        ends[a] = max(b, ends.get(a, b))
                    starts = [x[0] for x in tr if x[0] >= d.WARMUP_S]
                    n_ep = n_nl = 0
                    for a, b in sorted(ends.items()):
                        if a < d.WARMUP_S:
                            continue
                        z = next((x for x in starts if a - d.PRE_ONSET_LEAD_S <= x <= min(b, a + d.SEARCH_S)), None)
                        if z is None:
                            continue
                        n_ep += 1
                        n_nl += int(not (lost[(t >= a) & (t <= z)] > 0).any())
                    out["noloss_before"][s] = [n_ep, n_nl]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["cpu_s"] = round(time.time() - t0, 1)
    return out


def worker(args):
    try:
        return _worker(args)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": args[0].name, "campaign": args[0].parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def items():
    S = {r["run"]: r for r in b3.stepb_rows()}
    its = {(r["campaign"], r["run"]): (run_dir(r["campaign"], r["run"]), {s: f["gtl"] for s, f in r["flows"].items()}) for r in S.values()}
    for rd in sorted(K6.glob("v4-E*")):
        its.setdefault((rd.parent.name, rd.name), (rd, {}))
    k6s = HERE / "k6-stepb.jsonl"          # K6 step-B rows (b4.py worker): GT-L for the 'loss before the alarm' count
    if k6s.exists():
        for x in k6s.read_text().splitlines():
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                its[(r["campaign"], r["run"])] = (its[(r["campaign"], r["run"])][0], {s: f["gtl"] for s, f in r["flows"].items()})
    for it in json.loads(B4.read_text()):
        rd = resolve(it["path"])
        its.setdefault((rd.parent.name, rd.name), (rd, {}))
    return list(its.values())


def run_pass(out, var, extras, jobs, its):
    done = set()
    if out.exists():
        good = [x for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {(json.loads(x)["campaign"], json.loads(x)["run"]) for x in good}
        out.write_text("".join(x + "\n" for x in good))
    todo = [(rd, g, var, extras) for rd, g in its if (rd.parent.name, rd.name) not in done]
    print(f"{len(todo)} runs, {len(var)} variants", flush=True)
    with out.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)


# ------------------------------------------------------------------------------------------------ calm runs
def _calm(args):
    it, var = args
    import calm as C
    import det_eval as d
    import gt_score
    _r2, s3 = C._setup()
    rd0 = C.resolve(it["path"])
    before = C.K.folder_state(rd0)
    rd, run, fl, view, tmp = C._prep(it, True)
    try:
        out = {}
        for s, df in fl.items():
            if s not in view:
                continue
            row = {"rate": run.topology["subscribers"][s]["rate_kbps"], "ctrl": s == "sub-ctrl",
                   "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S)}
            for name, (kind, mult) in var.items():
                r = run_variant(df, kind, mult)
                st = s3.episodes(r, s3.THETA_ON)[0]
                tl = gt_score.score(run, {s: view[s]}, {("x", s): st}, ("x",))["x"]
                row[name] = [sum(1 for x in st if x >= d.WARMUP_S), tl["fp"]]
            row["clear_s"] = tl["clear_s"]
            out[s] = row
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if C.K.folder_state(rd0) != before:
        raise RuntimeError(f"run folder changed: {rd0}")
    return {**{k: it[k] for k in ("run", "campaign", "src")}, "flows": out}


def calm_w(args):
    try:
        return _calm(args)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": args[0]["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def calm_items():
    import calm as C
    its = C.items()
    for rd in sorted(K6.glob("v4-GATE-calm-*")):
        its.append({"run": rd.name, "campaign": rd.parent.name, "path": str(rd), "src": "K6 gate calm", "aqm": "pfifo", "cc": "bbr"})
    return its


def run_calm(out, var, jobs):
    its = calm_items()
    with Pool(jobs, maxtasksperchild=4) as p, out.open("w") as fh:
        for i, r in enumerate(p.imap_unordered(calm_w, [(it, var) for it in its]), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)


def matched():
    m = json.loads((HERE / "match.json").read_text())
    return {k: ("const", v["mult"]) for k, v in m["levels"].items() if v.get("mult")}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "rows":
        run_pass(HERE / "rows.jsonl", variants(), True, jobs, items())
    elif a[0] == "calm":
        run_calm(HERE / "calm.jsonl", variants(), jobs)
    elif a[0] == "rows2":
        run_pass(HERE / "rows2.jsonl", matched(), False, jobs, items())
    elif a[0] == "calm2":
        run_calm(HERE / "calm2.jsonl", matched(), jobs)
    elif a[0] in ("match", "report"):
        import breport as R
        getattr(R, "cmd_" + a[0])()
