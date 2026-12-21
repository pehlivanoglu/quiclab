#!/usr/bin/env python3
"""Loss form and paper scale on 5 runs (user note 2026-11-26 21:40). Replays only; the frozen code is not changed.

    lossv.py pick   -> L/pick.json   (K1 A2 sburst-def, per AQM the repetition with the highest loss rate in GT-L episodes)
    lossv.py run    -> L/rows.jsonl
    lossv.py report -> L/REPORT.md tables (printed)

run_cusum is taken from scripts/shadow_v2_step3.py as source and executed as a separate module with these edits only
(each asserted to occur exactly once):
  - extra per-tick outputs: POS (positive loss term added in the tick) and GL (positive loss in the excursion);
  - VARIANT switch: "v0" frozen; "v1" loss term = 2 * L (L = lost / sent over the trailing 0.1 s, the code's own
    x["L"]), no normalisation, gate or cap; "v2" no loss term (gate "off"); "v3" every term (z - 1) and every g-level
    halved: cap 2G -> G, loss cap G/4 -> G/8, score g/(2G) -> g/G (so on at g >= G/4, off below G/8).
The hold rule's "loss within T_clear" clause is unchanged in every variant.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import types
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "B3")]
import b3  # noqa: E402  (paths: reports, k5-contrib, detpass, scripts)
from runpath import run_dir  # noqa: E402

ROOT = HERE.parents[2]
SRC = ROOT / "scripts" / "shadow_v2_step3.py"
EDITS = [  # (old, new, what) — every edit is asserted to match exactly once
    ("    score = np.zeros(n)\n", "    score = np.zeros(n)\n    POS, GL = np.zeros(n), np.zeros(n)\n    pos = 0.0\n", "outputs"),
    ("    cap_l = g_ref / 4 if (gate_cap and g_ref) else math.inf\n",
     "    cap_l = (g_ref / (8 if VARIANT == 'v3' else 4)) if (gate_cap and g_ref) else math.inf\n", "v3: loss cap G/4 -> G/8"),
    ("    cap = 2 * g_ref if g_ref else math.inf\n",
     "    cap = (g_ref if VARIANT == 'v3' else 2 * g_ref) if g_ref else math.inf\n", "v3: cap 2G -> G"),
    ("            score[k] = g / (2 * g_ref) if g_ref else 0.0\n            continue\n",
     "            score[k] = g / ((1 if VARIANT == 'v3' else 2) * g_ref) if g_ref else 0.0\n            continue\n", "v3: score (masked tick)"),
    ("                s_f[f][k] = DELTA * (zc - DELTA / 2)\n",
     "                s_f[f][k] = (DELTA / 2 if VARIANT == 'v3' else DELTA) * (zc - DELTA / 2)\n", "v3: term 2(z-1) -> (z-1)"),
    ("            gate_kind_k = None\n" if False else "            s_l = s_f[\"L\"][k]\n",
     "            s_l = s_f[\"L\"][k]\n            if VARIANT == 'v2':\n                gate = False\n", "v2: gate closed"),
    ("            s_k = pos + (min(0.0, s_l) if gate_kind != \"off\" else 0.0)\n",
     "            s_k = pos + (min(0.0, s_l) if (gate_kind != \"off\" and VARIANT != 'v2') else 0.0)\n"
     "            if VARIANT == 'v1':\n"
     "                pos = 2.0 * (float(x['L'][k]) if np.isfinite(x['L'][k]) else 0.0)\n"
     "                s_k = pos\n", "v1: loss term 2L; v2: no negative loss part"),
    ("        G[k], S[k] = g, s_k\n        score[k] = g / (2 * g_ref) if g_ref else 0.0\n",
     "        G[k], S[k] = g, s_k\n        POS[k], GL[k] = (pos if kind == 'fuse' else 0.0), (g_loss if kind == 'fuse' else 0.0)\n"
     "        score[k] = g / ((1 if VARIANT == 'v3' else 2) * g_ref) if g_ref else 0.0\n", "outputs + v3 score"),
    ('    return {"G": G, "score": score,', '    return {"POS": POS, "GL": GL, "G": G, "score": score,', "outputs"),
]
V3_CONSTANTS = [
    ("scripts/shadow_v2_step3.py:163", "loss cap per excursion", "g_ref / 4", "g_ref / 8"),
    ("scripts/shadow_v2_step3.py:186", "cap on g", "2 * g_ref", "g_ref"),
    ("scripts/shadow_v2_step3.py:190, :286", "score", "g / (2 * g_ref)", "g / g_ref"),
    ("scripts/shadow_v2_step3.py:220", "signal term", "DELTA * (zc - DELTA / 2) = 2(z - 1)", "(DELTA / 2) * (zc - DELTA / 2) = (z - 1)"),
]
_MOD = {}


def module(variant):
    if variant in _MOD:
        return _MOD[variant]
    import shadow_v2_step3 as s3
    src = SRC.read_text()
    for old, new, _ in EDITS:
        assert src.count(old) == 1, (variant, old[:60])
        src = src.replace(old, new)
    m = types.ModuleType(f"s3_{variant}")
    m.__file__ = str(SRC)
    m.VARIANT = variant
    exec(compile(src, f"s3_{variant}", "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):   # the frozen tables r2._setup filled
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    _MOD[variant] = m
    return m


def loss_in(df, eps):
    l, n, t = df.l.to_numpy(), df.n.to_numpy(), df.t.to_numpy()
    m = np.zeros(len(t), bool)
    for a, b in eps:
        m |= (t >= a) & (t <= b)
    return float(l[m].sum()), float(n[m].sum())


def _work(args):
    rd, gtl, mode = args
    import det_eval as d
    import detpass as DP
    import k5_contrib as K
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    before = K.folder_state(rd)
    b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=b3.TMP_ROOT))
    try:
        b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        g = fz.FROZEN["OWD"]["g_ref"]["v2"]
        fl = r2.flows(run)
        if mode == "pick":
            lo = se = 0.0
            for s, df in fl.items():
                a, b = loss_in(df, gtl.get(s, []))
                lo, se = lo + a, se + b
            return {"run": rd.name, "campaign": rd.parent.name, "loss_in_gtl": lo, "sent_in_gtl": se}
        out = {"run": rd.name, "campaign": rd.parent.name, "duration": run.duration, "spans": {}, "contrib": {}, "v0loss": {}}
        frozen = {s: DP.spans_of(s3.run_cusum(df, r2.FROZEN_LABEL, g, False), run.duration) for s, df in fl.items()}
        out["spans"]["frozen"] = frozen
        for v in ("v0", "v1", "v2", "v3"):
            M = module(v)
            out["spans"][v], out["contrib"][v] = {}, {}
            for s, df in fl.items():
                r = M.run_cusum(df, r2.FROZEN_LABEL, g, False)
                out["spans"][v][s] = DP.spans_of(r, run.duration)
                out["contrib"][v][s] = K.signed_contribution(r)
                if v == "v0":
                    rows = []
                    t = np.asarray(r["t"])
                    for a, _, _ in s5.on_spans(r, s3.THETA_ON):
                        k1 = int(np.searchsorted(t, a))
                        gl = float(r["GL"][k1])
                        rows.append({"t": a, "g": float(r["G"][k1]), "loss_pos": gl,
                                     "needed": bool(gl > 0 and r["G"][k1] - gl < s3.THETA_ON * 2 * g)})
                    out["v0loss"][s] = rows
            out["lossrate"] = {s: loss_in(df, gtl.get(s, [])) for s, df in fl.items()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return out


def stepb():
    return {r["run"]: r for r in b3.stepb_rows()}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "pick":
        S = stepb()
        cands = [r for n, r in S.items() if n.startswith("v4-A2-sburst-def-") and "-cake-" not in n]
        with Pool(4) as p:
            res = p.map(_work, [(run_dir(r["campaign"], r["run"]), {s: f["gtl"] for s, f in r["flows"].items()}, "pick") for r in cands])
        best = {}
        for x in res:
            q = x["run"].split("-")[4]
            x["rate"] = x["loss_in_gtl"] / x["sent_in_gtl"] if x["sent_in_gtl"] else 0.0
            if q not in best or x["rate"] > best[q]["rate"]:
                best[q] = x
        (HERE / "pick.json").write_text(json.dumps({"all": res, "best": best}, indent=1))
        for q, x in best.items():
            print(q, x["run"], f"{x['rate']:.4%}")
    elif a[0] == "run":
        S = stepb()
        best = json.loads((HERE / "pick.json").read_text())["best"]
        items = [(run_dir(x["campaign"], x["run"]), {s: f["gtl"] for s, f in S[x["run"]]["flows"].items()}, "run") for x in best.values()]
        with Pool(5) as p, (HERE / "rows.jsonl").open("w") as fh:
            for r in p.imap_unordered(_work, items):
                fh.write(json.dumps(r, default=float) + "\n")
                print("done", r["run"], flush=True)
