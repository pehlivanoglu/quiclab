#!/usr/bin/env python3
"""Appendix rows (user 2026-11-21, addition F): the strict-rule rows S2 / S4 (AMBIGUOUS / NO_DATA as calm; false alarms
over all non-episode time) and S6 (held alarms as misses), each with the shifted-alarm baseline under the SAME rule
(100 circular shifts per flow, seed 20261119, stepb_report.shifted, unchanged), next to the frozen detector.
Per-run seed: [20261119, crc32(run name)]. (stepb_report.py seeded each run with Python's hash() of the run name, which
is randomised per interpreter start, so its shifted rows are not reproducible draw for draw; the 'current' row here is
the same rule with reproducible draws.)

    appendix_shift.py [--jobs N]   -> appendix-strict.md
"""
from __future__ import annotations

import json
import zlib
import math
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stepb_report as S  # noqa: E402

RULES = ("current", "S2 AMBIGUOUS / NO_DATA as calm", "S4 FA over all non-episode time", "S6 held alarms as misses")
SUMK = ("tp", "fp", "det", "ep", "skip", "aon", "calm_s")
SUMQ = ("alarms", "matched", "hon", "hn")


def sums(T, Q):
    v = {k: sum(x.get(k, 0) for x in T) for k in SUMK}
    v.update({"q_" + k: sum(x.get(k, 0) for x in Q) for k in SUMQ})
    return v


def ratios(v):
    ep = v["ep"] - v["skip"]
    d = lambda a, b: a / b if b else math.nan  # noqa: E731
    return {"P_Q": d(v["q_matched"], v["q_alarms"]), "HARM": d(v["q_hon"], v["q_hn"]), "R": d(v["det"], ep),
            "AON": d(v["aon"], ep), "P_L": d(v["tp"], v["tp"] + v["fp"]), "FA": d(v["fp"], v["calm_s"] / 60)}


def add(a, b):
    for k, x in b.items():
        a[k] = a.get(k, 0) + x


def part(line):
    r = json.loads(line)
    if "error" in r:
        return None
    rng = np.random.default_rng([S.SEED, zlib.crc32(r["run"].encode())])   # reproducible (see doc)
    S.prep(r)
    out = {"det": {}, "shift": {}}
    sh = {s: [S.shifted(f, r["duration"], rng) for _ in range(S.NSHIFT)] for s, f in r["flows"].items()}
    for rn in RULES:
        rule = S.RULES[rn]
        out["det"][rn] = sums([S.flow_score(f, r["duration"], rule) for f in r["flows"].values()],
                              [S.gtq_score(f, rule) for f in r["flows"].values()])
        out["shift"][rn] = [sums([S.flow_score(f, r["duration"], rule, sh[s][k]) for s, f in r["flows"].items()],
                                 [S.gtq_score(f, rule, sh[s][k]) for s, f in r["flows"].items()])
                            for k in range(S.NSHIFT)]
    return out


def lines():
    with (HERE / "stepb" / "rows.jsonl").open() as fh:
        for x in fh:
            if x.strip():
                yield x


def main(argv):
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 4
    det = {rn: {} for rn in RULES}
    shf = {rn: [{} for _ in range(S.NSHIFT)] for rn in RULES}
    n = 0
    with Pool(jobs) as p:
        for o in p.imap_unordered(part, lines(), chunksize=2):
            if o is None:
                continue
            n += 1
            for rn in RULES:
                add(det[rn], o["det"][rn])
                for k in range(S.NSHIFT):
                    add(shf[rn][k], o["shift"][rn][k])
    keys = (("P_Q", "precision (GT-Q)"), ("HARM", "on at harm"), ("R", "GT-L onset R"), ("AON", "GT-L alarm-on R"),
            ("P_L", "GT-L precision"), ("FA", "FA / min"))
    L = ["# Appendix rows: strict rules S2 / S4 / S6 with the shifted-alarm baseline under the same rule (2026-11-21)\n",
         f"{n} in-scope runs (step B). Client disconnects: 0 of {n}. Baseline: each flow's frozen alarm spans shifted "
         "circularly by one uniform offset within [warm-up, end - shut-down], 100 shifts per flow, numpy seed 20261119 "
         "(stepb_report.shifted, unchanged); mean [2.5, 97.5 %] over the shifts. Other strict rules and the 'all strict' "
         "row: stepb-report.md.\n",
         "| rule | " + " | ".join(f"{lab}: detector / shifted mean [2.5, 97.5 %]" for _, lab in keys) + " |",
         "|---" * (len(keys) + 1) + "|"]
    for rn in RULES:
        m = ratios(det[rn])
        sm = [ratios(shf[rn][k]) for k in range(S.NSHIFT)]
        cells = []
        for k, _ in keys:
            v = [x[k] for x in sm if x[k] is not None and math.isfinite(x[k])]
            cells.append(f"{S.fmt(m[k])} / {np.mean(v):.3f} [{np.percentile(v, 2.5):.3f}, {np.percentile(v, 97.5):.3f}]"
                         if v else f"{S.fmt(m[k])} / -")
        L.append(f"| {rn} | " + " | ".join(cells) + " |")
    (HERE / "appendix-strict.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
