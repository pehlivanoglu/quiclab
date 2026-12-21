#!/usr/bin/env python3
"""QUESTION 'missing numbers' items 7 and 11. Nothing frozen changes; outputs only under --out (outside quiclab and /tmp).

    rnums.py sigma --out DIR [--jobs N]   item 7: EWMA sigma of F1 on calm ticks, jitter cells and siblings
                                          (frozen detector replayed in memory)          -> DIR/sigma.jsonl, DIR/sigma.md
    rnums.py uqs --out DIR                item 11: section-1 row by load U and by video share s, main list, from
                                          DIR/f6/rows.jsonl (paper_score.py rebuilt into DIR) -> DIR/by-U-s.md

sigma: an in-memory copy of scripts/shadow_v2_step3.py whose only change is one appended line that records
sqrt(var_F1) (the EWMA sigma before the floor) on every armed tick that the detector treats as calm (the same 'calm' flag
that gates its statistics update). Per flow: p50 of those values and the share of ticks where the floor 0.2731 ms binds.
Per cell: p50 over the video flows of the per-flow p50 (sub-ctrl separate). Tick files: frozen OWD ticks where they exist,
else built under DIR/ticks (never in a run folder; folder_state checked).
uqs: s and U per cell from S1/s1-cells.csv column 'background' ('cbr (s 0.3, U 0.7, point ...)'); a run whose cell has no
parsable s or U is listed as left out.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import tempfile
import types
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "F6"), str(P1 / "D4"), str(P1.parent / "scoring-audit-2026-11-19")]
import f6pass as FP  # noqa: E402  (paths)

OUT = None
_M = None


def sigmod():
    global _M
    if _M is not None:
        return _M
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    V.setup()
    src = (FP.Q / "scripts" / "shadow_v2_step3.py").read_text()
    a = "            sig = max(math.sqrt(max(var[f], 0.0)), FLOORS.get(f, LOSS_FLOOR))\n"
    assert src.count(a) == 1
    m = types.ModuleType("s3_sig")
    m.__file__ = str(FP.Q / "scripts" / "shadow_v2_step3.py")
    exec(compile(src.replace(a, a + "            if f == 'F1' and calm: SIGLOG.append(math.sqrt(max(var[f], 0.0)))\n"), m.__name__, "exec"), m.__dict__)
    m.SIGLOG = []
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    _M = m
    return m


def cells_sigma():
    pre = {"T2 jit2 (pfifo + CoDel)": "v4-T2-sburst-jit2-", "T2 jit5 (pfifo + CoDel)": "v4-T2-sburst-jit5-",
           "T2 jit10 (pfifo + CoDel)": "v4-T2-sburst-jit10-", "sibling v4-A2 def pfifo + CoDel": ("v4-A2-sburst-def-pfifo-", "v4-A2-sburst-def-codel-"),
           "v3-M12 jitfwd": "v3-M12-sburst-jitfwd-", "v3-M12 jitrev": "v3-M12-sburst-jitrev-", "sibling v3-C2 s030u070 pfifo": "v3-C2-sburst-s030u070-pfifo-",
           "v4-M m12 jitfwd": "v4-M-sburst-m12-jitfwd-", "v4-M m12 jitrev": "v4-M-sburst-m12-jitrev-"}
    return {k: (v if isinstance(v, tuple) else (v,)) for k, v in pre.items()}


def main_items():
    import b3
    rm = FP.removed()
    out = []
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            if h["run"] not in rm and '"aqm": "cake"' not in x[:400]:
                out.append(h)
    return out


def _sig(h):
    import det_eval as d
    import k5_contrib as K
    import shadow_v3 as V
    from runpath import resolve
    try:
        rd = resolve(str(FP.Q / ".runs" / h["campaign"] / h["run"]))
        before = K.folder_state(rd)
        B = FP.B
        B.b3.TMP_ROOT = OUT / "ticks"
        B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
        try:
            B.b3.patch_ticks(tmp)
            run = d.Run(rd)
            fl, how = FP.tick_frames(run, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if K.folder_state(rd) != before:
            raise RuntimeError("run folder changed")
        m = sigmod()
        out = {"campaign": h["campaign"], "run": h["run"], "ticks": how, "flows": {}}
        floor = m.FLOORS["F1"]
        for s, df in fl.items():
            m.SIGLOG.clear()
            m.run_cusum(df, V.LABEL, FP.G, False)
            v = np.array(m.SIGLOG)
            out["flows"][s] = {"n": int(len(v)), "p50": float(np.median(v)) if len(v) else None,
                               "p90": float(np.percentile(v, 90)) if len(v) else None, "floor_share": float((v < floor).mean()) if len(v) else None}
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"campaign": h["campaign"], "run": h["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def sigma(jobs):
    C = cells_sigma()
    items = [h for h in main_items() if any(h["run"].startswith(p) for ps in C.values() for p in ps)]
    print(len(items), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=10) as p, (OUT / "sigma.jsonl").open("w") as fh:
        for r in p.imap_unordered(_sig, items):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(r["run"], r.get("ticks", ""), r.get("error", ""), r.get("tb", "")[-600:], flush=True)
    rows = [json.loads(x) for x in open(OUT / "sigma.jsonl")]
    L = ["# Item 7: EWMA sigma of F1 on calm ticks (frozen detector, in-memory copy recording sqrt(var_F1) before the floor)", "",
         f"Runs {len(rows)}, errors {sum('error' in r for r in rows)}. Floor F1 = 0.2731 ms.", "",
         "| cell | runs | video flows | sigma F1 p50 over flows of the per-flow p50 (ms) | per-flow p50 range | share of calm ticks below the floor (median) | sub-ctrl sigma p50 |",
         "|---|---|---|---|---|---|---|"]
    for name, ps in C.items():
        rs = [r for r in rows if "error" not in r and any(r["run"].startswith(p) for p in ps)]
        v = [f["p50"] for r in rs for s, f in r["flows"].items() if s != "sub-ctrl" and f["p50"] is not None]
        fs = [f["floor_share"] for r in rs for s, f in r["flows"].items() if s != "sub-ctrl" and f["floor_share"] is not None]
        c = [f["p50"] for r in rs for s, f in r["flows"].items() if s == "sub-ctrl" and f["p50"] is not None]
        few = " **FEW**" if len(rs) < 3 else ""
        L.append(f"| {name}{few} | {len(rs)} | {len(v)} | {np.median(v):.3f} | {min(v):.3f} - {max(v):.3f} | {np.median(fs):.3f} | "
                 f"{(np.median(c) if c else float('nan')):.3f} |" if v else f"| {name} | {len(rs)} | 0 | - | - | - | - |")
    (OUT / "sigma.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def uqs():
    import f6report as R
    cellinfo = {}
    for c in csv.DictReader(open(P1 / "S1" / "s1-cells.csv")):
        mm = re.search(r"s ([0-9.]*), U ([0-9.]*)", c["background"])
        cellinfo[c["cell"]] = (mm.group(1) or None, mm.group(2) or None) if mm else (None, None)
    rows = [r for r in R.jl(OUT / "f6" / "rows.jsonl") if "error" not in r]
    import b3
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    mainr = [r for r in rows if (r["campaign"], r["run"]) in stepb]
    L = [f"# Item 11: main list by load U and by video share s (rebuilt rows: {len(mainr)} runs)", ""]
    for kname, idx in (("U", 1), ("s", 0)):
        g, left = defaultdict(list), []
        for r in mainr:
            v = cellinfo.get(R.cell(r["run"]), (None, None))[idx]
            (g[v].append(r) if v else left.append(r["run"]))
        L += [f"## By {kname}", "", "| " + kname + " | flows | " + " | ".join(R.H) + " | queue types | scenario types |", "|---|---|" + "---|" * (len(R.H) + 2)]
        for v in sorted(g, key=float):
            rs = g[v]
            qs = sorted({r["aqm"] for r in rs})
            ts = sorted({r["type"] for r in rs})
            for fl, flt in (R.ALL, R.NOC):
                y = R.m(R.agg(rs, "f6:n6", flt))
                L.append(f"| {v}{R.few(y['runs'])} | {fl} | " + " | ".join(R.cells(y)) + f" | {', '.join(qs)} | {', '.join(ts)} |")
        L += ["", f"Left out (no s / U in S1 background): {len(left)} runs: {', '.join(sorted(left))}", ""]
    (OUT / "by-U-s.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    OUT = Path(a[a.index("--out") + 1]).resolve()
    q = FP.Q.resolve()
    assert not str(OUT).startswith(("/tmp", str(q))), "output must be outside /tmp and quiclab"
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    {"sigma": lambda: sigma(jobs), "uqs": uqs}[a[0]]()
