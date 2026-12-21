#!/usr/bin/env python3
"""POST-HOC (user 2026-11-20): event-by-event trace of why the frozen NPR readers keep the FB leaves together.

    explain.py rows [--only RUN,...] [--jobs 2]   -> explain/rows.jsonl   (L1 + L2 main valset runs)

Per run, with the frozen events (npr0b._worker, E1-0.5; hash checked against the a4 row) and the frozen readers
(npr_var.make "B" and "A-m0.20-f0.05"):
  - the client x event matrix X (1 / 0 / NA, NA reason), per event: which leaves have a 1, and what the clients of
    the other leaves get (0 / NA by reason);
  - each read traced with a copy of npr.Reader.read's loop (same evalue, same e-BH, same propose): every tested node,
    its e-value, the e-BH threshold, accepted or not, and the split proposed for an accepted node (its leaf make-up);
    the root's proposed split is also recorded when the root is NOT accepted (what the test rejected);
  - the groups of the traced read are asserted equal to the frozen read's groups at every event;
  - the first event at which the four leaves are separate groups (each leaf a node, nothing mixed), if any.
Nothing in the frozen code is changed; run folders are checked unchanged.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import diag  # noqa: E402  (paths, sets)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reports/ (runpath)
from runpath import resolve  # noqa: E402  (quiclab first, then the external disk)

READERS = {"NPR-B": "B", "NPR-A": "A-m0.20-f0.05"}
ALPHA = 0.05


def leaf_mix(g, clients, leaf_of):
    c = Counter(leaf_of.get(clients[i], "?") for i in g)
    return dict(sorted(c.items()))


def traced_read(rd, clients, leaf_of, a=ALPHA):
    """Copy of npr.Reader.read's loop for one alpha, recording every test."""
    import npr
    T = len(rd.X)
    ever = np.flatnonzero(np.nansum(np.array(rd.X), axis=0) > 0) if T else np.array([], int)
    root = tuple(int(i) for i in ever)
    nodes = [root] if len(root) >= 2 else []
    level, tests_out, evals, depth = list(nodes), [], {}, 0
    while level:
        tests = []
        for g in level:
            if g not in evals:
                evals[g] = rd.evalue(g, T)
            tests.append((g, evals[g]))
        K = len(tests)
        order = sorted(tests, key=lambda z: -z[1])
        kstar = max((i + 1 for i, (_, E) in enumerate(order) if E >= K / (a * (i + 1))), default=0)
        nxt = []
        for rank, (g, E) in enumerate(order):
            acc = rank < kstar
            prop = npr.propose(rd._mat(np.array(g), T)) if (acc or g == root) else None
            rec = {"depth": depth, "n": len(g), "mix": leaf_mix(g, clients, leaf_of), "logE": math.log(E) if E > 0 else None,
                   "thr_logE": math.log(K / (a * (rank + 1))), "accepted": acc, "split": None}
            if prop is not None:
                s = prop[0]
                h1 = tuple(x for x, v in zip(g, s) if v)
                h2 = tuple(x for x, v in zip(g, s) if not v)
                rec["split"] = [leaf_mix(h1, clients, leaf_of), leaf_mix(h2, clients, leaf_of)]
                rec["m1f1"] = [round(prop[1], 4), round(prop[2], 4)]
                if acc:
                    for h in (h1, h2):
                        if len(h) >= 2:
                            nodes.append(h)
                            nxt.append(h)
            elif acc:
                rec["split"] = "none proposed"
            tests_out.append(rec)
        level = nxt
        depth += 1
    groups = [tuple(clients[i] for i in g) for g in nodes]
    return groups, tests_out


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
    import npr_var
    import step12
    rd_ = resolve(item["path"])
    before = K.folder_state(rd_)
    npr0.CACHE = diag.VALCACHE
    row = npr0b._worker(rd_)
    for nm in ("E1-0.5", "E0"):
        h = hashlib.sha256(json.dumps(row["cands"][nm], sort_keys=True).encode()).hexdigest()
        if h != item["check"][nm]:
            raise RuntimeError(f"rebuilt {nm} events differ from the a4 row")
    clients = row["clients"]
    leaves = {n: set(v["members"]) for n, v in row["truth"].items() if v["level"] == "leaf"}
    leaf_of = {c: n for n, s in leaves.items() for c in s}
    ev = [e for e in row["cands"]["E1-0.5"] if e["ones"]]
    mat = []
    for e in ev:
        on = sorted({leaf_of[c] for c in e["ones"] if c in leaf_of})
        other = Counter()
        for c in clients:
            if leaf_of.get(c) in on:
                continue
            other["1" if c in e["ones"] else ("NA:" + e["na"][c]) if c in e["na"] else "0"] += 1
        own = Counter()
        for c in clients:
            if leaf_of.get(c) not in on:
                continue
            own["1" if c in e["ones"] else ("NA:" + e["na"][c]) if c in e["na"] else "0"] += 1
        mat.append({"t0": e["t0"], "on_leaves": on, "own": dict(own), "other": dict(other),
                    "col": "".join("1" if c in e["ones"] else ("n" if c in e["na"] else "0")
                                   for c in sorted(clients, key=lambda c: (leaf_of.get(c, "~"), c)))})
    out = {k: item[k] for k in ("run", "rep", "block", "type", "variant", "aqm")}
    out["order"] = sorted(clients, key=lambda c: (leaf_of.get(c, "~"), c))
    out["matrix"] = mat
    out["readers"] = {}
    for name, spec in READERS.items():
        rd = npr_var.make(spec, clients)
        trace, first4 = [], None
        for i, e in enumerate(ev):
            rd.add(step12.matrix_col(e, clients))
            frozen = rd.read((ALPHA,))["groups"][ALPHA]
            groups, tests = traced_read(rd, clients, leaf_of)
            if sorted(map(sorted, groups)) != sorted(map(sorted, frozen)):
                raise RuntimeError(f"{name}: traced read differs from frozen read at event {i + 1}")
            sets_ = [set(g) for g in groups]
            if first4 is None and all(any(s == L for s in sets_) for L in leaves.values()):
                first4 = i + 1
            trace.append({"i": i + 1, "groups": [leaf_mix(tuple(clients.index(c) for c in g), clients, leaf_of)
                                                  for g in groups], "tests": tests})
        out["readers"][name] = {"trace": trace, "first_4leaf_event": first4}
    if K.folder_state(rd_) != before:
        raise RuntimeError(f"run folder changed: {rd_}")
    out["run_folder_unchanged"] = True
    return out


def main(argv):
    if argv[:1] != ["rows"]:
        print(__doc__)
        return 2
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    (HERE / "explain").mkdir(exist_ok=True)
    f = HERE / "explain" / "rows.jsonl"
    done = set()
    if f.exists():
        good = [x for x in f.read_text().splitlines() if x.strip().endswith("}") and '"error"' not in x]
        done = {json.loads(x)["run"] for x in good}
        f.write_text("".join(x + "\n" for x in good))
    items = [r for r in diag.runs_of("fb", only) if r["run"] not in done]
    print(f"{len(items)} runs ({len(done)} done)", flush=True)
    with f.open("a") as fh, Pool(jobs, maxtasksperchild=1) as pool:
        for i, r in enumerate(pool.imap_unordered(worker, items), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"  {i}/{len(items)} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
