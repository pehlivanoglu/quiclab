#!/usr/bin/env python3
"""D3 (user note 2026-11-26 22:40): the detector without backlog growth F3, with and without loss. Replays on copies;
the frozen code and constants are not changed, nothing is adopted.

    d3.py pass1 [--jobs N]   546 step-B runs + the 184 grouping runs: frozen, V-A, V-B at 0.75 / 1 / 1.25 / 1.5 / 1.75 (+2.0
                             for bracketing only), each with hold H1 and H2          -> D3/rows1.jsonl
    d3.py match              matched levels of V-B (H1, H2) to FA 1.10 and to V-A's FA -> D3/match.json
    d3.py pass2 [--jobs N]   same runs, V-B at the matched levels                     -> D3/rows2.jsonl
    d3.py calm [--jobs N]    the 109 calm runs (G/calm.py items), every variant       -> D3/calm.jsonl
    d3.py report             -> D3/REPORT.md tables, D3/*.csv

Variants (labels registered in a separate copy of scripts/shadow_v2_step3.py, executed in process only):
  V-A  fusion F1 + F2 + loss term (gate level + cap G/4, as frozen), hold rule      (= R2 abl:no-F3; checked against
       the detector pass's no-F3@G spans)
  V-B  fusion F1 + F2, no loss term (gate off), hold rule
  H1   hold rule unchanged: no decay while z(F1) >= 1 or z(F4) >= 1 or a loss within T_clear
  H2   the drain-time clause z(F4) >= 1 removed; in V-B also the loss clause removed (V-A keeps it)
  Levels: G = m x 67.7; the cap 2G, the loss cap G/4 and the on / off levels follow G (as G/sens.py).
Ticks: B3/b3.py patch_ticks (run folder ticks, existing caches, else a temporary build outside quiclab, deleted).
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
P1 = HERE.parent
sys.path[:0] = [str(P1 / "B3"), str(P1 / "G"), str(P1 / "L")]
import b3  # noqa: E402  (paths: reports, k5-contrib, detpass, scripts)
from runpath import run_dir, resolve  # noqa: E402

ROOT = HERE.parents[2]
SRC = ROOT / "scripts" / "shadow_v2_step3.py"
G0 = 67.7
MULTS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)    # 0.5 and 2.0 only to bracket matched levels (GCC FA, FA 1.10)
HOLD_OLD = '            if zc_now["F1"] >= DELTA / 2 or zc_now["F4"] >= DELTA / 2 or (hold_loss and t[k] - last_loss_t <= t_clear):\n'
HOLD_NEW = ('            if zc_now["F1"] >= DELTA / 2 or (zc_now["F4"] >= DELTA / 2 and not NO_F4_HOLD) '
            'or (hold_loss and t[k] - last_loss_t <= t_clear):\n')
VA, VB, VBN = "d3 VA F1+F2+sL", "d3 VB F1+F2", "d3 VB F1+F2 -holdloss"
_MOD = {}


def module(h2: bool):
    if h2 in _MOD:
        return _MOD[h2]
    import r2
    import shadow_v2_step3 as s3
    r2._setup()
    src = SRC.read_text()
    assert src.count(HOLD_OLD) == 1
    src = src.replace(HOLD_OLD, HOLD_NEW)
    m = types.ModuleType(f"s3_d3_{'h2' if h2 else 'h1'}")
    m.__file__ = str(SRC)
    m.NO_F4_HOLD = h2
    exec(compile(src, m.__name__, "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    for lab, gate in ((VA, ("level", True, True)), (VB, ("off", False, True)), (VBN, ("off", False, False))):
        m.LOSS[lab] = ("fuse", ("sum", ("F1", "F2")))
        m.GATE[lab] = gate
        m.HOLD.add(lab)
    _MOD[h2] = m
    return m


def variants(extra=None):
    """name -> (h2, label, multiple of G)."""
    out = {"VA-H1": (False, VA, 1.0), "VA-H2": (True, VA, 1.0)}
    for m in MULTS:
        out[f"VB-H1-x{m:g}"] = (False, VB, m)
        out[f"VB-H2-x{m:g}"] = (True, VBN, m)
    for k, (h2, mult) in (extra or {}).items():
        out[k] = (h2, VBN if h2 else VB, mult)
    return out


def triples(r, dur):
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5

    def fin(x):
        return round(float(dur if x == float("inf") else x), 4)
    return [(fin(a), fin(b), fin(o)) for a, b, o in s5.on_spans(r, s3.THETA_ON)]


def _worker(args):
    rd, gtl, var, want_frozen = args
    import det_eval as d
    import k5_contrib as K
    import r2
    import shadow_v2_step3 as s3
    t0 = time.time()
    before = K.folder_state(rd)
    b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=b3.TMP_ROOT))
    out = {"run": rd.name, "campaign": rd.parent.name, "spans": {}, "noloss_before": {}}
    try:
        b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        dur = run.duration
        for s, df in r2.flows(run).items():
            if want_frozen:
                rf = s3.run_cusum(df, r2.FROZEN_LABEL, G0, False)
                tr = triples(rf, dur)
                out["spans"].setdefault("frozen", {})[s] = tr
                # item 5: frozen alarms in GT-L episodes, and whether the flow had any loss between onset and alarm
                t, lost = df.t.to_numpy(), df.l.to_numpy()
                ends = {}
                for a, b in gtl.get(s, []):
                    ends[a] = max(b, ends.get(a, b))
                n_ep = n_nl = 0
                starts = [x[0] for x in tr if x[0] >= d.WARMUP_S]
                for a, b in sorted(ends.items()):
                    if a < d.WARMUP_S:
                        continue
                    z = next((x for x in starts if a - d.PRE_ONSET_LEAD_S <= x <= min(b, a + d.SEARCH_S)), None)
                    if z is None:
                        continue
                    n_ep += 1
                    m = (t >= a) & (t <= z)
                    n_nl += int(not (lost[m] > 0).any())
                out["noloss_before"][s] = [n_ep, n_nl]
            for name, (h2, lab, mult) in var.items():
                M = module(h2)
                out["spans"].setdefault(name, {})[s] = triples(M.run_cusum(df, lab, mult * G0, False), dur)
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


def run_items():
    """546 step-B runs (with GT-L) + the grouping runs outside them (dev 77, held-out 107)."""
    S = {r["run"]: r for r in b3.stepb_rows()}
    items = {(r["campaign"], r["run"]): (run_dir(r["campaign"], r["run"]), {s: f["gtl"] for s, f in r["flows"].items()}) for r in S.values()}
    facts = P1.parent / "testbed-facts-2026-11-25"
    grp = []
    for f in ("dev-runs.txt", "heldout-runs.txt"):
        for p in (facts / f).read_text().split():
            rd = resolve(p)
            grp.append([rd.parent.name, rd.name, f.split("-")[0]])
            items.setdefault((rd.parent.name, rd.name), (rd, {}))
    (HERE / "grouping-runs.json").write_text(json.dumps(grp))
    return list(items.values())


def run_pass(out, var, want_frozen, jobs):
    done = set()
    if out.exists():
        good = [x for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {(json.loads(x)["campaign"], json.loads(x)["run"]) for x in good}
        out.write_text("".join(x + "\n" for x in good))
    todo = [(rd, g, var, want_frozen) for rd, g in run_items() if (rd.parent.name, rd.name) not in done]
    print(f"{len(todo)} runs, {len(var)} variants", flush=True)
    with out.open("a") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "pass1":
        run_pass(HERE / "rows1.jsonl", variants(), True, jobs)
    elif a[0] == "pass2":
        mt = json.loads((HERE / "match.json").read_text())
        extra = {k: (v["h2"], v["mult"]) for k, v in mt["levels"].items() if v.get("mult")}
        run_pass(HERE / "rows2.jsonl", {k: (h2, VBN if h2 else VB, m) for k, (h2, m) in extra.items()}, False, jobs)
    elif a[0] in ("match", "calm", "report"):
        import d3_report as R
        getattr(R, "cmd_" + a[0])(jobs)
