#!/usr/bin/env python3
"""FBR item 7 (task 2026-11-30): grouping of a FlowBot test-pass model (testpass.py output) read at the event closes,
in the form of R/cfg.py. Read only; nothing frozen changes.

    fbscore.py rows <tag> [--jobs N] [--only run,run]  -> ROOT/fbr/rows-<tag>.jsonl
    fbscore.py check [--jobs N]                         -> the reading path against the stored s2c rows (fb04 =
                                                           final_model.pt radius 0.4, FB/out-r04): ownsnap must be equal
    fbscore.py simbase [--jobs N] [--small]             -> ROOT/fbr/rows-simbase.jsonl (ours, one, alone on the
                                                           simulation event lists; --small: without the 1000-client runs)
    fbscore.py report <tag> [<tag> ...]                 -> FBR/fbscore.md

Reading path: S2B/s2b.one's, unchanged pieces: event lists = emulation D4 chain n = 6 (s2b.BUILD6, own events by the plan
rule, t1b_q5.plan_own), simulation = the paper's simulation event lists (frozen detector) rebuilt by R/simgv.py (own
events as stored there); c7.baselines (the latest window ended by the close; clients sharing a label with >= 2 clients
form a group); the S2C ARI hook with S2C_END=1 (ownsnap fields: exact, rp, pp, event, near, unplaced share, ARI a, ARI b,
share out; key 0 = end of the run).
Labels: WORK/testpass/<tag>/<run>.json windows (radius 0.4, 9 voters), flow -> client by <run>.clients.
Vector distances: per window, the stage-1 bottlenecked flows (fl = -1, the flows FlowBot clusters) whose client is in a
true leaf whose own-egress plan window covers the window end (s2b.native's truth, start <= t_end <= end + 0.5 s);
Euclidean distance of the 16 output values, pairs of one leaf (same label) and of two leaves (different label).
Emulation only (plan windows by c8.windows).

Report form (R/cfg.py, A): configuration = R/cfg.cfg_of (run name without -rN and .aN); per configuration the leaves of its runs pooled; mean
over configurations. Each leaf read at its last own event; exact after k = at its k-th own event.
"""
from __future__ import annotations

import json
import os
import pickle
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from itertools import combinations
from pathlib import Path

os.environ["S2C_END"] = "1"
os.environ.setdefault("OMP_NUM_THREADS", "1")
HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2C"), str(P1 / "S2B"), str(P1 / "R")]
import s2c  # noqa: E402,F401  (ARI hook, END)
import s2b  # noqa: E402  (paths)

import numpy as np  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = ROOT / "fbr"
TP = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work/testpass")
SIMGV = ROOT / "simgv" / "build.jsonl"
KS = (1, 3, 5, 10)
EMU = ("emulation", "emulation, held-out")
GROUPS = [("emulation (77 + 107 grouping runs)", lambda s, r: s in EMU),
          ("simulation, 100 clients", lambda s, r: s == "simulation, 100 clients"),
          ("simulation, 300 clients (dense block: C2 L10)", lambda s, r: s == "simulation, 300 clients"),
          ("simulation, 1000 clients (C5)", lambda s, r: s.startswith("simulation, C5")),
          ("simulation, 1000 clients (dense block: C3 / C4)", lambda s, r: "1000" in s and not s.startswith("simulation, C5"))]


def items():
    sim = {json.loads(x)["run"]: json.loads(x)["cache"] for x in open(SIMGV)}
    out = []
    for kind, (sset, det, run, cache, path) in s2b.items():
        if kind == "emu" and sset in EMU:
            out.append((kind, (sset, det, run, cache, path)))
        elif kind == "sim" and run in sim:
            out.append((kind, (sset, "frozen (simgv)", run, sim[run], path)))
    return out


def labels(src, run, suf):
    cl = (src / f"{run}.clients").read_text().split()
    return s2b.fb_windows(src / f"{run}{suf}", cl), cl


def vectors(npz, cl, d, path):
    W, leaf_hop = s2b.plan_windows(path, d)
    leaf_of = {c: n for n, m in d["leaves"].items() for c in m}
    z = np.load(npz)
    t, off, flow, vec, fl = z["t"], z["off"], z["flow"], z["z"], z["fl"]
    acc = [0.0, 0, 0.0, 0]
    for i in range(len(t)):
        te = float(t[i]) + 1.5
        act = {n for n in leaf_hop if any(h == leaf_hop[n] and s <= te <= e + 0.5 for s, e, h in W)}
        a, b = off[i], off[i + 1]
        keep = [j for j in range(a, b) if fl[j] == -1 and leaf_of.get(cl[flow[j]]) in act]
        if len(keep) < 2:
            continue
        lv = np.array([leaf_of[cl[flow[j]]] for j in keep])
        v = vec[keep].astype(float)
        dm = np.linalg.norm(v[:, None] - v[None], axis=2)
        iu = np.triu_indices(len(keep), 1)
        same = lv[iu[0]] == lv[iu[1]]
        dd = dm[iu]
        acc[0] += float(dd[same].sum()); acc[1] += int(same.sum())
        acc[2] += float(dd[~same].sum()); acc[3] += int((~same).sum())
    return acc


def one(arg):
    kind, item, tag, src, suf = arg
    import c7
    import b2
    sset, det, run, cache, path = item
    t0 = time.time()
    try:
        if kind == "emu":
            d, own = s2b.Q5.plan_own(item)
        else:
            d = pickle.loads(Path(cache).read_bytes())
            own = d["own"]
        clients, leaves, events = d["clients"], d["leaves"], d["events"]
        seq, acc = [], {}
        for i in range(len(events)):
            for n in own[i]:
                acc[n] = acc.get(n, 0) + 1
            seq.append(dict(acc))
        lab, cl = labels(Path(src), run, suf)
        c7.METHODS = ((tag, tag),)
        c7._LAB = {b2.bare(run): {tag: lab}}
        base = c7.baselines(run, clients, leaves, events, seq)
        out = {"kind": kind, "set": sset, "detector": det, "run": run, "clients": len(clients), "events": len(events),
               "leaves": {n: len(m) for n, m in leaves.items()}, "methods": base}
        npz = Path(src) / f"{run}.npz"
        if kind == "emu" and npz.exists():
            out["vec"] = vectors(npz, cl, d, path)
        out["wall_s"] = round(time.time() - t0, 2)
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": run, "set": sset, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def dump(r):
    return json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o))


def run_rows(tag, src, its, jobs, out, suf=".json"):
    args = [(k, it, tag, str(src), suf) for k, it in its if (Path(src) / f"{it[2]}{suf}").exists()]
    print(len(args), "of", len(its), "runs have", tag, "output", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(jobs) as ex, out.open("w") as fh:
        for k, f in enumerate(as_completed([ex.submit(one, a) for a in args]), 1):
            r = f.result()
            fh.write(dump(r) + "\n")
            fh.flush()
            if k % 25 == 0 or "error" in r:
                print(k, r.get("run"), r.get("error", ""), flush=True)


# ── report ────────────────────────────────────────────────────────────────

from cfg import cfg_of  # noqa: E402  (R/cfg.py: the single configuration rule)


MINLEAF = 0   # report --min-leaf N: only true leaves with >= N clients (FlowBot's operating range: >= 10 bottlenecked
              # flows give it a voter, chinese_whispers.py:164); set from the topology, never from a method's output


def entries(r, m, key):
    out = []
    for leaf, snap in r["methods"][m]["ownsnap"].items():
        if r["leaves"][leaf] < MINLEAF:
            continue
        own = [int(x) for x in snap if x != "0"]
        if key is None:
            if not own:
                continue
            kk = str(max(own))
        else:
            kk = str(key)
        if kk in snap:
            out.append((r["leaves"][leaf], snap[kk]))
    return out


def measure(es):
    if not es:
        return None
    w = sum(s for s, _ in es)
    P = sum(s * e[2] for s, e in es) / w
    R = sum(s * e[1] for s, e in es) / w
    return {"F1": 2 * P * R / (P + R) if P + R else 0.0, "ARI": sum(s * e[6] for s, e in es) / w,
            "exact": sum(bool(e[0]) for _, e in es) / len(es), "outside": sum(s * e[5] for s, e in es) / w,
            "leaves": len(es)}


def mean(v):
    v = [x for x in v if x is not None]
    return (float(np.mean(v)), len(v)) if v else (None, 0)


METH = [("v2", "ours (grouping v2)"), ("dcw", "DCW"), ("hayes", "Hayes et al. (corrected)"),
        ("rfc8382", "RFC 8382 SBD (corrected)"), ("FB", "FlowBot"), ("one", "all clients in one group"),
        ("alone", "every client alone")]


def strict(rs, m):
    """paper definition: clients of the run in no group of >= 2 at the end of the run (frag), per configuration summed"""
    sa = defaultdict(lambda: [0, 0])
    for r in rs:
        f = r["methods"][m]["frag"]
        sa[cfg_of(r["run"])][0] += f["outside"]
        sa[cfg_of(r["run"])][1] += f["clients"]
    return mean(a / b for a, b in sa.values() if b)


def table_rows(rs, m, lab):
    rs = [r for r in rs if r.get("methods") and m in r["methods"]
          and (not MINLEAF or any(n >= MINLEAF for n in r["leaves"].values()))]
    if not rs:
        return f"| {lab} | 0 | - | " + " | ".join(["-"] * 9) + " |"
    by = defaultdict(list)
    for r in rs:
        by[cfg_of(r["run"])].append(r)
    A = {c: measure([x for r in v for x in entries(r, m, None)]) for c, v in by.items()}
    Ak = {k: {c: measure([x for r in v for x in entries(r, m, k)]) for c, v in by.items()} for k in KS}

    def cell(dct, meas):
        v, n = mean(x[meas] if x else None for x in dct.values())
        return "-" if v is None else (f"{v:.3f}" if n == len(by) else f"{v:.3f} ({n})")
    so, _ = strict(rs, m)
    if MINLEAF:   # the paper's 'no group' is per run (all its clients), not per leaf: left out here
        nl = sum(n >= MINLEAF for r in rs for n in r["leaves"].values())
        return (f"| {lab} | {len(rs)} ({nl} leaves) | {len(by)} | {cell(A, 'F1')} | {cell(A, 'ARI')} | {cell(A, 'exact')} | "
                + " | ".join(cell(Ak[k], "exact") for k in KS) + f" | {cell(A, 'outside')} | - |")
    return (f"| {lab} | {len(rs)} | {len(by)} | {cell(A, 'F1')} | {cell(A, 'ARI')} | {cell(A, 'exact')} | "
            + " | ".join(cell(Ak[k], "exact") for k in KS) + f" | {cell(A, 'outside')} | {so:.3f} |")


def load(p):
    return [r for r in (json.loads(x) for x in open(p)) if "error" not in r and r.get("methods")] if p.exists() else []


def report(tags):
    base = {r["run"]: r for r in load(ROOT / "s2c" / "rows-emu-end.jsonl") if r["set"] in EMU}
    base.update({r["run"]: r for r in load(OUT / "rows-simbase.jsonl")})
    fb = {t: {r["run"]: r for r in load(OUT / f"rows-{t}.jsonl")} for t in tags}
    L = ["# FlowBot test pass: grouping read at the event closes (FBR item 7)"
         + (f", true leaves with >= {MINLEAF} clients only" if MINLEAF else ""), "",
         *([f"Only the true leaves with >= {MINLEAF} clients are scored (all methods on the same leaves; set from the "
            "topology, not from any method's output): FlowBot assigns voters only when a window has >= 10 stage-1 "
            "bottlenecked flows (chinese_whispers.py:164, r_voter 0.1). Runs = runs with at least one such leaf. The "
            "per-run 'no group' column is left out (it counts all clients of a run).", ""] if MINLEAF else []),
         "Form: mean over configurations (configuration = run name without -rN; the leaves of its runs pooled). F1, ARI a, "
         "exact and 'unplaced at last own event' are read at each group's last own event; 'exact after k' at its k-th own "
         "event ((n) = configurations entering when fewer than all); 'no group of >= 2 (paper)' = clients of the run in no "
         "group of two or more at the end of the run, summed per configuration (the paper tables' definition). Event lists: "
         "emulation n = 6 (s2b.BUILD6), simulation = the frozen-detector lists (R/simgv.py). Methods other than FlowBot: "
         "emulation from the stored s2c rows; simulation from s2b.one on the same event lists (rows-simbase); DCW, Hayes et "
         "al. and RFC 8382 have no simulation labels (never run on simulation). Definitions: FBR/fbscore.py.", ""]
    hdr = ("| method | runs | configurations | F1 | ARI a | exact | exact after 1 | 3 | 5 | 10 | unplaced at last own event "
           "| no group of >= 2 (paper) |")
    for name, sel in GROUPS:
        L += [f"## {name}", "", hdr, "|---" * 12 + "|"]
        for m, lab in METH:
            if m == "FB":
                for t in tags:
                    L.append(table_rows([r for r in fb[t].values() if sel(r["set"], r["run"])], t, f"FlowBot {t}"))
            else:
                L.append(table_rows([r for r in base.values() if sel(r["set"], r["run"])], m, lab))
        L.append("")
    for t in (tags if not MINLEAF else []):
        vr = [r for r in fb[t].values() if "vec" in r and r["set"] in EMU]
        by = defaultdict(lambda: [0.0, 0, 0.0, 0])
        for r in vr:
            for j in range(4):
                by[cfg_of(r["run"])][j] += r["vec"][j]
        sm, ns = mean(v[0] / v[1] if v[1] else None for v in by.values())
        dm, nd = mean(v[2] / v[3] if v[3] else None for v in by.values())
        if sm is not None and dm is not None:
            L += [f"Output-vector distances, {t} (emulation; stage-1 bottlenecked flows of active true leaves; mean over "
                  "configurations): same leaf " f"{sm:.3f} ({ns}), different leaves {dm:.3f} ({nd}); FlowBot paper "
                  "(their data) 0.337 / 1.051.", ""]
    (HERE / ("fbscore.md" if not MINLEAF else f"fbscore-leaf{MINLEAF}.md")).write_text("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i[1][2] in keep]
    if a[0] == "rows":
        tag = a[1]
        run_rows(tag, TP / tag, its, jobs, OUT / (f"rows-{tag}" + ("-test" if "--only" in a else "") + ".jsonl"))
    elif a[0] == "check":
        out = OUT / "check-fb04.jsonl"
        run_rows("fb04", s2b.FB4, [i for i in its if i[0] == "emu"], jobs, out, ".v9.json")
        ref = {}
        for x in open(ROOT / "s2c" / "rows-emu-end.jsonl"):
            r = json.loads(x)
            if "error" not in r and "fb04" in r["methods"]:
                ref[r["run"]] = r["methods"]["fb04"]["ownsnap"]
        n = same = 0
        for x in open(out):
            r = json.loads(x)
            if "error" in r or r["run"] not in ref:
                continue
            n += 1
            same += json.loads(dump(r["methods"]["fb04"]["ownsnap"])) == ref[r["run"]]
        print({"compared": n, "identical ownsnap": same})
    elif a[0] == "simbase":     # the other methods on the simulation event lists (s2b.one unchanged; S2C ARI hook)
        out = OUT / ("rows-simbase" + ("-test" if "--only" in a else "") + ".jsonl")
        sims = [i for i in its if i[0] == "sim"]
        if "--small" in a:
            sims = [i for i in sims if "n1000" not in i[1][2]]
        if "--big" in a:     # the 1000-client runs only (the small ones are already in the file)
            sims = [i for i in sims if "n1000" in i[1][2]]
        print(len(sims), "simulation runs", flush=True)
        with ProcessPoolExecutor(jobs) as ex, out.open("a") as fh:
            for k, f in enumerate(as_completed([ex.submit(s2b.one_w, i) for i in sims]), 1):
                r = f.result()
                fh.write(dump(r) + "\n")
                fh.flush()
                print(k, r.get("run"), r.get("error", ""), r.get("wall_s"), flush=True)
    elif a[0] == "report":
        if "--min-leaf" in a:
            i = a.index("--min-leaf")
            MINLEAF = int(a[i + 1])
            a = a[:i] + a[i + 2:]
        report(a[1:])
