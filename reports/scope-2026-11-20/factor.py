#!/usr/bin/env python3
"""Per-event grouping rows for the factor table (scope part 1) and the grouping weak-spot ranking (5b / 5c).
POST-HOC (user 2026-11-20, after the A.4 result). Nothing frozen is changed: events are rebuilt with the frozen
builder (npr0b._worker) and checked against the A.4 / dev row hashes; candidate series and pair counts come from the
frozen code and are checked against the frozen totals (diag.fb_part); the NPR read trace is checked against the
frozen read at every event (explain._worker).

    factor.py rows [--only RUN,...] [--jobs 2]   -> factor/rows.jsonl

Runs, in this order (factor cells first):
  1. factor cells: K1 A8 llong2, v3 C13 llong (codel from the dev rows; pfifo has no NPR row: rebuilt with the frozen
     builder, flagged "no_frozen_row"), N1 hshift def / sustained, L9 sbnsb sb / nsb, N4 hconc, X3 hdepth tree16
     (A+C targets), the hhier cells (a+b targets);
  2. every other visible main / robustness validation run (no L1 / L2: their rows are in a4-diag/fb and explain;
     no L3-L6: unseen).
GT-Q truth is written in factor/farm (links to the run folders; run folders are checked unchanged).
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NPRD = ROOT / "reports" / "npr-2026-11-17"
DIAG = NPRD / "a4-diag"
sys.path.insert(0, str(DIAG))
import diag  # noqa: E402  (sets sys.path for the frozen tools)
import explain  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import resolve  # noqa: E402  (quiclab first, then the external disk)

OUT = HERE / "factor"
WITHHELD = ("L3", "L4", "L5", "L6")
FB = ("L1", "L2")
FACTOR_KEYS = ("-A8-llong2-", "-C13-llong-", "-N1-hshift-", "-L9-sbnsb-", "-N4-hconc-", "-X3-hdepth-", "-hhier-")
DEVCACHE = resolve(NPRD / "a4" / "dev" / "cache")


def items():
    V = [r for r in diag.a4_rows() if "error" not in r and r["table"] in ("main", "robustness")
         and r["block"] not in WITHHELD + FB]
    for r in V:
        r["cache"] = str(diag.VALCACHE)
    D = [json.loads(x) for x in (NPRD / "a4" / "dev" / "rows.jsonl").read_text().splitlines() if x.strip()]
    for r in D:
        if "-C13-llong-" in r["run"] and "error" not in r:
            r = dict(r, table="dev", cache=str(DEVCACHE))
            V.append(r)
    have = {r["run"] for r in V}
    v3 = ROOT / ".runs" / "2026-11-14_1818_v3"
    for rd in sorted(v3.glob("v3-C13-llong-s030-*-r*")):
        if rd.name not in have and (rd / "v3-checks.json").exists():
            p = rd.name.rsplit("-r", 1)
            V.append({"run": rd.name, "path": str(rd), "campaign": v3.name, "table": "dev", "rep": int(p[1]),
                      "block": "C13", "type": "llong", "variant": "s030", "aqm": rd.name.split("-")[-2],
                      "n_clients": None, "n_leaves": None, "check": None, "cache": str(DEVCACHE)})
    first = [r for r in V if any(k in r["run"] for k in FACTOR_KEYS)]
    rest = [r for r in V if r not in first]
    return sorted(first, key=lambda r: r["run"]) + sorted(rest, key=lambda r: r["run"])


def worker(item):
    try:
        return _worker(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item["run"], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def _worker(item):
    import k5_contrib as K
    import npr0
    import npr0b
    rd = resolve(item["path"])
    before = K.folder_state(rd)
    diag.VALCACHE = resolve(item["cache"])
    npr0.CACHE = diag.VALCACHE
    real = npr0b._worker
    memo = {}

    def once(p):                          # the frozen builder, run once per run and shared by both parts
        if "row" not in memo:
            memo["row"] = real(p)
        return memo["row"]
    npr0b._worker = once
    try:
        row = once(rd)
        if item.get("check") is None:     # no frozen NPR row (v3 C13 pfifo): hashes of the frozen builder's output
            item = dict(item, check={nm: hashlib.sha256(json.dumps(row["cands"][nm], sort_keys=True).encode())
                                     .hexdigest() for nm in ("E1-0.5", "E0")}, no_frozen_row=True)
        fd = K.farm(rd, OUT / "farm")
        out = {k: item.get(k) for k in ("run", "campaign", "table", "rep", "block", "type", "variant", "aqm")}
        out["no_frozen_row"] = bool(item.get("no_frozen_row"))
        out["clients"] = row["clients"]
        diag.EXAMPLE = item["run"]       # fb_part keeps per-event groups for this run (needed for leaf F1 per episode)
        out.update(diag.fb_part(item, rd, fd))
        ex = explain._worker(item)
        out["matrix"], out["order"], out["readers"] = ex["matrix"], ex["order"], ex["readers"]
    finally:
        npr0b._worker = real
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["run_folder_unchanged"] = True
    return out


def main(argv):
    if argv[:1] != ["rows"]:
        print(__doc__)
        return 2
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    OUT.mkdir(exist_ok=True)
    f = OUT / "rows.jsonl"
    done = set()
    if f.exists():
        good = [x for x in f.read_text().splitlines() if x.strip().endswith("}") and '"error"' not in x]
        done = {json.loads(x)["run"] for x in good}
        f.write_text("".join(x + "\n" for x in good))
    todo = [r for r in items() if r["run"] not in done and (not only or r["run"] in only)]
    print(f"{len(todo)} runs ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=1) as pool:
        for i, r in enumerate(pool.imap(worker, todo), 1):
            fh.write(json.dumps(r, default=lambda o: None if isinstance(o, float) and not math.isfinite(o)
                                else sorted(o) if isinstance(o, (set, frozenset)) else str(o)) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
