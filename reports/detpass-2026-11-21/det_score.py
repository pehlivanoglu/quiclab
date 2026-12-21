#!/usr/bin/env python3
"""Score every detector of the detector pass with the standard table code (reports/dettab.py = the scoring audit's
current-rule scorer, unchanged) over the 546 step-B runs; writes summaries for the item reports.

    det_score.py [--jobs N]   -> scores.json  {det: {group: summary}}, check.md (frozen detector vs step B / 5a)

Groups per run: all; AQM; campaign; CC; AQM x CC; campaign x block. Copa runs are those with "copa" in the name.
A detector without spans for a flow (D1-bw on Copa: no BBR estimate; D2-gcc-frame: flows without a client frame log)
leaves that flow out of its own row (stated in the reports).
"""
from __future__ import annotations

import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports"))
import dettab as T  # noqa: E402

STEPB = ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
ROWS = HERE / "rows" / "rows.jsonl"
DP: dict = {}
SYMX: dict = {}


def groups(r):
    camp = r["campaign"].split("_")[-1].replace("v4-", "")
    cc = "copa" if "copa" in r["run"] else "bbr"
    return ["all", f"AQM {r['aqm']}", f"campaign {camp}", f"CC {cc}", f"AQM x CC {r['aqm']} {cc}",
            f"block {camp} {r['block']}"]


def part(line):
    r = json.loads(line)
    if "error" in r or r["run"] not in DP:
        return None
    sp = DP[r["run"]]["spans"]

    def spans_of(det, s):
        v = sp.get(det, {}).get(s)
        return None if v is None else [tuple(x) for x in v]
    out = T.score_run(r, spans_of, sorted(sp), groups(r))
    out[("_symx", "_")] = symx(r, spans_of)
    return out


def symx(r, spans_of):
    """item 9 extras for v2-owd and sym-cap: GT-L episode end -> end of the last alarm overlapping it; alarm spans per
    GT-L episode (flapping); share of CLEAR time inside an alarm."""
    import numpy as np
    S = T.S
    S.prep(r)
    g = [x for x in groups(r) if x == "all" or (x.startswith("AQM ") and not x.startswith("AQM x"))]
    out = {}
    for det in ("v2-owd", "sym-cap"):
        endd, flap, cl, ca = [], [], 0.0, 0.0
        for s, f in r["flows"].items():
            sp = spans_of(det, s) or []
            for a, b in f["gtl"]:
                if a < S.WARM:
                    continue
                ov = [(x, y) for x, y in sp if x <= b and y >= a]
                flap.append(len(ov))
                if ov:
                    endd.append(max(y for _, y in ov) - b)
            code = f["_code"]
            n = len(code)
            m = np.zeros(n, bool)
            for x, y in sp:
                m[max(0, int(x / S.GRID)):min(n, int(y / S.GRID) + 1)] = True
            lo, hi = int(S.WARM / S.GRID), int((r["duration"] - S.SHUT) / S.GRID)
            c = code[lo:hi] == S.CLEAR
            cl += float(c.sum())
            ca += float((c & m[lo:hi]).sum())
        for x in g:
            out[(det, x)] = (endd, flap, cl, ca)
    for f in r["flows"].values():
        for k in ("_code", "_inep"):
            f.pop(k, None)
    return out


def lines():
    with STEPB.open() as fh:
        for x in fh:
            if x.strip():
                yield x


def main(argv):
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 4
    for x in ROWS.read_text().splitlines():
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            DP[r["run"]] = {"spans": r["spans"]}
    acc = {}
    n = 0
    with Pool(jobs) as p:
        for out in p.imap_unordered(part, lines(), chunksize=2):
            if out:
                sx = out.pop(("_symx", "_"))
                for k, (e, fl, cl, ca) in sx.items():
                    z = SYMX.setdefault(k, [[], [], 0.0, 0.0])
                    z[0] += e
                    z[1] += fl
                    z[2] += cl
                    z[3] += ca
                T.merge(acc, out)
                n += 1
    res = {}
    for (det, g), a in acc.items():
        m = T.summary(a)
        res.setdefault(det, {})[g] = {k: (None if isinstance(v, float) and not math.isfinite(v) else v)
                                      for k, v in m.items()}
    (HERE / "scores.json").write_text(json.dumps(res, default=float))
    import numpy as np
    sx = {}
    for (det, g), (e, fl, cl, ca) in SYMX.items():
        sx.setdefault(det, {})[g] = {"end_p50": float(np.percentile(e, 50)) if e else None,
                                     "end_p90": float(np.percentile(e, 90)) if e else None, "n_end": len(e),
                                     "flap_mean": float(np.mean(fl)) if fl else None,
                                     "flap_gt1": float(np.mean(np.array(fl) > 1)) if fl else None, "n_ep": len(fl),
                                     "calm_in_alarm": ca / cl if cl else None}
    (HERE / "symx.json").write_text(json.dumps(sx))
    fz = res["v2-owd"]["all"]
    (HERE / "check.md").write_text(
        f"Frozen detector through dettab over {n} runs: precision (GT-Q) {fz['P_Q']:.3f}, on at harm {fz['HARM']:.3f}, "
        f"GT-L onset R {fz['R']:.3f}, alarm-on R {fz['AON']:.3f}, FA/min {fz['FA']:.3f}, L_obs p50/p90 "
        f"{fz['LOBS50'] * 1e3:.0f}/{fz['LOBS90'] * 1e3:.0f} ms; step-B current row: 0.996, 0.992, 0.909, 0.983, 0.018, "
        "209/532 ms.\n")
    print((HERE / "check.md").read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
