#!/usr/bin/env python3
"""Variant v1s (errread3.py; user note 2026-11-24c; measurement only) next to hard, v1 and the current two-sided reader.
Same inputs as v3eval.py (g 0.5 s / cap 1.5 s, b marks, GAP pair). Readers: hard; err 95; v1 95; v1s 95 (and v1s 99 for
reference). Held-out emulation: v1s sweep p_fa 0.06 .. 0.14 at 95 / 99 (err / v1 sweeps from v3eval). -> refine/v1s/"""
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cand as K  # noqa: E402
import chosen as C  # noqa: E402
import v3eval as VE  # noqa: E402

OUT = HERE / "refine" / "v1s"


def readers(m, pm, pf):
    R = [("hard", None)]
    for mode in ("err", "v1", "v1s"):
        R.append((f"{mode} 95", dict(p_miss=pm, p_fa=pf, level=0.95, mode=mode)))
    R.append(("v1s 99", dict(p_miss=pm, p_fa=pf, level=0.99, mode="v1s")))
    if m["set"] == "emulation, held-out":
        for fa in K.FAS:
            for lv in (0.95, 0.99):
                R.append((f"sweep v1s fa{fa:.2f} {lv * 100:g}", dict(p_miss=pm, p_fa=fa, level=lv, mode="v1s")))
    return R


def main(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    pm, pf = json.loads((K.OUT / "pairs.json").read_text())["GAP"]
    M = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    f = OUT / "read-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, readers(m, pm, pf)) for m in M if m["cfg"] == K.CFG and m["run"] not in done]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(VE.read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
