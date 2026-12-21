#!/usr/bin/env python3
"""Candidate closing rule g = 0.5 s, cap 1.5 s (user note 2026-11-24; measurement only, nothing in use changes).
Uses chosen.py's events and b marks (refine/chosen/build-rows.jsonl, its caches); no events are rebuilt.

  1a  pair GAP = detector per-event miss / false-alarm rates under g0.5-c1.5, b marks, pooled over the emulation
      development runs only (same counts and member rule as chosen.py / errw.py); next to the DEV pair (E1 1.0 s).
  1b  readers on g0.5-c1.5: hard; RefineFixed with GAP x 0.5 / 1 / 2 at 90 / 95 / 99 / 99.9 %.
  2   emulation held-out, E1 1.0 s and g0.5-c1.5: RefineFixed with p_miss fixed (DEV under E1 1.0 s, GAP under the gap
      rule) and p_fa 0.06 .. 0.14 step 0.01, at 95 % and 99 %.
  3   first separation per leaf from gscore.Track 'first' (simulation sets): E1 1.0 s rows from chosen.py (hard, DEV x1
      95 / 99) and g0.5-c1.5 rows from here (hard, GAP x1 95 / 99).

    cand.py read --jobs N ; cand_report.py      -> refine/cand/
"""
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import chosen as C  # noqa: E402

OUT = HERE / "refine" / "cand"
CFG = "g0.5-c1.5"
FAS = tuple(round(0.06 + 0.01 * i, 2) for i in range(9))


def pairs(M):
    dev = C.pooled(M, lambda m: m["set"] == "emulation" and m["cfg"] == "W1")
    gap = C.pooled(M, lambda m: m["set"] == "emulation" and m["cfg"] == CFG)
    return {"DEV": dev, "GAP": gap}


def readers(m, P):
    R = []
    if m["cfg"] == CFG:
        R.append(("hard", None))
        for lv in C.LEVELS:
            for f in C.FACTORS:
                R.append((f"gap x{f:g} {lv * 100:g}", (P["GAP"][0] * f, P["GAP"][1] * f, lv)))
    if m["set"] == "emulation, held-out" and m["cfg"] in ("W1", CFG):
        pm = P["DEV"][0] if m["cfg"] == "W1" else P["GAP"][0]
        for fa in FAS:
            for lv in (0.95, 0.99):
                R.append((f"fa{fa:.2f} {lv * 100:g}", (pm, fa, lv)))
    return R


def main(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    M = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    P = pairs(M)
    (OUT / "pairs.json").write_text(json.dumps(P, indent=1))
    f = OUT / "read-rows.jsonl"
    done = {(json.loads(x)["run"], json.loads(x)["cfg"]) for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, readers(m, P)) for m in M if (m["run"], m["cfg"]) not in done]
    items = [x for x in items if x[1]]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(C.read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
