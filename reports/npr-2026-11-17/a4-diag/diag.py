#!/usr/bin/env python3
"""POST-HOC diagnosis of the A.4 validation result (user request 2026-11-20, made after the result was seen).

Nothing here changes a candidate, a parameter, the valset or the decision. Frozen code only (frozen-2026-11-18
npr0b / candidates / step12, frozen v2-owd detector, gtq / gt3 / gt_score / gt_score_v2 at their defaults).

    rows   --set fb|other [--only RUN,...] [--jobs 2]   -> <set>/rows.jsonl
    report                                             -> diag-report.md

fb    = every main-table valset run of L1 fbload and L2 fbcross (x20-x80), all seeds: parts a-f. FB-LAG (L3), FB-SCALE
        (L4), FB-COLD (L5) and P-PAR (L6) are kept unseen (user 2026-11-20): not read here, in no set (GT-Q per event, events, detector, groups over events, extra pair column).
other = every other main-table valset run: part d (detector) only. Parts g-i read a4/valset/rows.jsonl and
        a4/dev/rows.jsonl (no new computation).

Inputs are read through a link farm (k5_contrib.farm): GT-Q / GT-H truth is written in the farm (gtq.score), the frozen
tick files are linked read-only from a4/valset/cache. Run folders are checked unchanged (file list, sizes, mtimes).
Check per FB run: the rebuilt E1-0.5 / E0 events hash to the a4 row's values, and the pair counts recomputed here
equal the a4 row's (the extra column uses the same pair loop).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reports/ (runpath)
from runpath import resolve  # noqa: E402  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NPRD = HERE.parent
A4 = NPRD / "a4"
FROZEN = NPRD / "frozen-2026-11-18"
sys.path[:0] = [str(FROZEN), str(A4), str(ROOT / "reports" / "k5-contrib-2026-11-19"),
                str(ROOT / "reports" / "detector-r2-2026-11-16"), str(ROOT / "scripts"),
                str(ROOT / "reports" / "v3-detector"), str(ROOT / "reports" / "sets-low-threshold-2026-11-16"),
                str(ROOT)]

VALCACHE = resolve(A4 / "valset" / "cache")
A4ROWS = A4 / "valset" / "rows.jsonl"
DEVROWS = A4 / "dev" / "rows.jsonl"
DET = "v2-owd"
CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
EXAMPLE = "v4-L1-fbload-def-pfifo-r1"
BOOT, BOOT_SEED = 10_000, 20261119      # as a4-rules.md (same method; post-hoc columns)
EV_AT = (1, 2, 5, 10, 20, 50)


DIAG_FB = ("L1", "L2")                    # (P) user 2026-11-20: FB-LOAD and FB-CROSS only
WITHHELD = ("L3", "L4", "L5", "L6")       # (P) user 2026-11-20: FB-LAG, FB-SCALE, FB-COLD, P-PAR kept unseen


def is_fb(r):
    return r["block"] in DIAG_FB


def cell_of(name):
    return name.rsplit("-r", 1)[0]


def seed_col(rep):
    return "r1" if rep == 1 else "r2" if rep == 2 else "r3+"


def a4_rows():
    return [json.loads(x) for x in A4ROWS.read_text().splitlines() if x.strip()]


def runs_of(kind, only):
    R = [r for r in a4_rows() if r["table"] == "main" and (is_fb(r) if kind == "fb" else
                                                             not is_fb(r) and r["block"] not in WITHHELD)]
    return [r for r in R if not only or r["run"] in only]


# ------------------------------------------------------------------------------------------------- worker

def worker(args):
    try:
        return _worker(*args)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": args[0]["run"], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def link_ticks(rd, fd):
    if (fd / "shadow-v2").exists() or (fd / "shadow-v2").is_symlink():
        return
    c = VALCACHE / rd.parent.name / rd.name / "shadow-v2"
    if c.exists():
        os.symlink(c, fd / "shadow-v2")


def detector(fd, rd):
    """Part d: frozen v2-owd per client; GT-L (GT3 source B) P / R under the 2 s rule (headline) and 10 s; share of
    time in alarm after warm-up, calm vs stimulus (union of the run's stimulus windows, v3-stimuli.csv)."""
    import det_eval as d
    import gt3
    import gt_score
    import gt_score_v2 as v2
    import r2
    import score_runs as sr
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    r2._setup()
    run = d.Run(fd)
    spans, starts = {}, {}
    for s, df in r2.flows(run).items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
        spans[(DET, s)] = [(a, b) for a, b, _ in s5.on_spans(r, s3.THETA_ON)]
        starts[(DET, s)] = [a for a, _ in spans[(DET, s)]]
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    old = gt_score.score(run, view, starts, (DET,))[DET]
    old.update(sr.alarm_on(view, spans, DET))
    new = v2.score(run, view, starts, (DET,))[DET]
    new.update(v2.alarm_on(view, spans, DET))
    stim = []
    with open(rd / "v3-stimuli.csv") as fh:
        for x in csv.DictReader(fh):
            stim.append((float(x["start"]), float(x["end"])))
    stim = merge(stim)
    T = float(run.duration)
    w = d.WARMUP_S
    stim_s = sum(max(0.0, min(b, T) - max(a, w)) for a, b in stim)
    calm_s = max(0.0, T - w) - stim_s
    per = {}
    for (det, s), sp in spans.items():
        sp = [(max(a, w), min(b, T)) for a, b in sp if b > w]
        on = sum(max(0.0, b - a) for a, b in sp)
        on_st = sum(overlap(a, b, stim) for a, b in sp)
        per[s] = {"on_s": on, "on_stim_s": on_st, "on_calm_s": on - on_st}
    keep = ("episodes", "detected", "tp", "fp", "clear_s", "latency", "alarm_on")
    return {"v2": {k: new[k] for k in keep}, "v1": {k: old[k] for k in keep}, "stim_s": stim_s, "calm_s": calm_s,
            "clients": per}


def merge(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def overlap(a, b, iv):
    return sum(max(0.0, min(b, y) - max(a, x)) for x, y in iv)


def pair_loop(clients, leaves, groups, together):
    """grouping_score.Score.close's pair loop (smallest group per client, ties by key), with 'same' = same leaf
    (rule) and, for the extra column, 'same' = same leaf or both in `together`."""
    rank = {c: i for i, c in enumerate(clients)}
    key = lambda g: tuple(sorted((rank.get(c, -1) for c in g), reverse=True))   # noqa: E731
    small = {}
    for c in clients:
        cg = [g for g in groups if c in g]
        if cg:
            small[c] = min(cg, key=lambda g: (len(g), key(g)))
    leaf_of = {c: n for n, s in leaves.items() for c in s}
    P, A = np.zeros(5), np.zeros(5)
    for i, a in enumerate(clients):
        for b in clients[i + 1:]:
            same = leaf_of.get(a) is not None and leaf_of.get(a) == leaf_of.get(b)
            alt = same or (a in together and b in together)
            for vec, sm in ((P, same), (A, alt)):
                if a not in small or b not in small:
                    vec[4] += 1
                elif small[a] == small[b]:
                    vec[0 if sm else 1] += 1
                else:
                    vec[2 if sm else 3] += 1
    merged = sorted({tuple(sorted({leaf_of[c] for c in g if c in leaf_of})) for g in set(small.values())
                     if len({leaf_of[c] for c in g if c in leaf_of}) >= 2})
    return P, A, small, merged


def _worker(item, kind):
    import k5_contrib as K
    rd = resolve(item["path"])
    before = K.folder_state(rd)
    fd = K.farm(rd, HERE / kind / "farm")
    link_ticks(rd, fd)
    out = {k: item[k] for k in ("run", "campaign", "table", "rep", "block", "type", "variant", "aqm", "n_clients",
                                "n_leaves")}
    out["cell"] = cell_of(item["run"])
    out["det"] = detector(fd, rd)
    if kind == "fb":
        out.update(fb_part(item, rd, fd))
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["run_folder_unchanged"] = True
    return out


def fb_part(item, rd, fd):
    import candidates as C
    import gtq
    import npr0
    import npr0b
    import step12
    import yaml
    # a: topology and stimulus design
    topo = yaml.safe_load(open(rd / "topology.yaml"))
    plan = json.loads((rd / "v3-plan.json").read_text())
    links = [{"from": l["from"], "to": l["to"], "mbps": (l.get("forward") or {}).get("bandwidth_mbps"),
              "delay_ms": (l.get("forward") or {}).get("delay_ms")} for l in topo.get("links", [])]
    stim = []
    with open(rd / "v3-stimuli.csv") as fh:
        for x in csv.DictReader(fh):
            stim.append({k: x[k] for k in ("start", "end", "kind", "target", "hop", "cell", "u_nominal",
                                            "nonvideo_load", "video_load", "total_load")})
    egress = {n: e.get("hop") for n, e in plan.get("egress", {}).items()}
    # b: GT-Q truth in the farm
    if not (fd / "truth" / "gtq.csv").exists() and not (fd / "truth" / "gtq-status.csv").exists():
        gtq.score(fd)
    gq = defaultdict(list)          # flow -> [(resource, t0, t1)]
    res_eps = defaultdict(list)     # resource -> [(t0, t1)]
    if (fd / "truth" / "gtq.csv").exists():
        with open(fd / "truth" / "gtq.csv") as fh:
            for x in csv.DictReader(fh):
                gq[x["flow"]].append((x["resource"], float(x["t0"]), float(x["t1"])))
                res_eps[x["resource"]].append((float(x["t0"]), float(x["t1"])))
    status = None
    if (fd / "truth" / "gtq-status.csv").exists():
        with open(fd / "truth" / "gtq-status.csv") as fh:
            status = list(csv.DictReader(fh))
    # c: events, rebuilt with the frozen builder; member onset times captured from form_window
    npr0.CACHE = VALCACHE
    cap = {}
    fw = npr0b.form_window

    def form_window(ons, W):
        r = fw(ons, W)
        cap[W] = r
        return r
    npr0b.form_window = form_window
    try:
        row = npr0b._worker(rd)
    finally:
        npr0b.form_window = fw
    for nm in ("E1-0.5", "E0"):
        h = hashlib.sha256(json.dumps(row["cands"][nm], sort_keys=True).encode()).hexdigest()
        if h != item["check"][nm]:
            raise RuntimeError(f"rebuilt {nm} events differ from the a4 row")
    clients = row["clients"]
    ts = {n: {"members": frozenset(v["members"]), "level": v["level"]} for n, v in row["truth"].items()}
    leaves = {n: set(v["members"]) for n, v in ts.items() if v["level"] == "leaf"}
    leaf_of = {c: n for n, s in leaves.items() for c in s}
    leaf_hop = {n: egress.get(n) for n in leaves}
    m_at = {round(e["t0"], 4): e["m"] for e in cap.get(0.5, [])}
    ev = [e for e in row["cands"]["E1-0.5"] if e["ones"]]
    e0 = [e for e in row["cands"]["E0"] if e["ones"]]

    def congested(t0, close):
        cl = {c for c in clients if any(a < close and b > t0 for _, a, b in gq.get(c, []))}
        lv = sorted(n for n, h in leaf_hop.items() if any(a < close and b > t0 for a, b in res_eps.get(h, [])))
        other = sorted(h for h, v in res_eps.items() if h not in leaf_hop.values()
                       and any(a < close and b > t0 for a, b in v))
        return cl, lv, other

    evrows = {}
    for basis, E in (("E1-0.5", ev), ("E0", e0)):
        rows = []
        for e in E:
            cl, lv, other = congested(e["t0"], e["close"])
            m = m_at.get(round(e["t0"], 4)) if basis == "E1-0.5" else None
            first = {}
            if m:
                for c, o in m.items():
                    if c in leaf_of:
                        first[leaf_of[c]] = min(first.get(leaf_of[c], math.inf), o["t"])
            rows.append({"t0": e["t0"], "close": e["close"], "n": len(e["ones"]),
                         "leaves": sorted({leaf_of[c] for c in e["ones"] if c in leaf_of}),
                         "spread_ms": (1000 * (max(first.values()) - min(first.values())) if len(first) >= 2 else None),
                         "gtq_clients": sorted(cl), "gtq_leaves": lv, "gtq_other": other, "gt1_hot": e["hot"],
                         "na": len(e["na"])})
        evrows[basis] = rows
    cands = {}
    for name in CANDS:
        basis = C.CANDIDATES[name][2]
        E = e0 if basis == "E0" else ev
        ser = C.run(name, E, clients, None)
        ref = step12.score_series(ts, clients, E, lambda i, s=ser: s[i])["pairs"]
        Ptot, Atot = np.zeros(5), np.zeros(5)
        per = []
        for i, e in enumerate(E):
            together = set(evrows[basis][i]["gtq_clients"])
            P, A, small, merged = pair_loop(clients, leaves, ser[i], together)
            Ptot += P
            Atot += A
            per.append({"P": P.tolist(), "A": A.tolist(), "n_groups": len(ser[i]),
                        "largest": max((len(g) for g in ser[i]), default=0),
                        "small_sizes": sorted(Counter(len(g) for g in set(small.values())).items()),
                        "merged": merged,
                        "groups": [sorted(g) for g in ser[i]] if item["run"] == EXAMPLE else None})
        if not np.allclose(Ptot, np.array(ref)):
            raise RuntimeError(f"{name}: recomputed pairs {Ptot.tolist()} != frozen {ref}")
        cands[name] = {"basis": basis, "pairs": Ptot.tolist(), "alt_pairs": Atot.tolist(), "per_event": per}
    return {"links": links, "stim": stim, "egress": egress, "leaf_hop": leaf_hop, "truth": row["truth"],
            "gtq_status": status, "gtq_n": {k: len(v) for k, v in res_eps.items()}, "events": evrows, "cands": cands}


def cmd_rows(kind, jobs, only):
    (HERE / kind).mkdir(parents=True, exist_ok=True)
    out = HERE / kind / "rows.jsonl"
    done = set()
    if out.exists():
        good = [x for x in out.read_text().splitlines() if x.strip().endswith("}") and '"error"' not in x]
        done = {json.loads(x)["run"] for x in good}
        out.write_text("".join(x + "\n" for x in good))
    items = [r for r in runs_of(kind, only) if r["run"] not in done]
    print(f"{len(items)} runs ({len(done)} done)", flush=True)
    with out.open("a") as fh, Pool(jobs, maxtasksperchild=1) as pool:
        for i, r in enumerate(pool.imap_unordered(worker, [(it, kind) for it in items]), 1):
            fh.write(json.dumps(r, default=lambda o: None if isinstance(o, float) and not math.isfinite(o)
                                else sorted(o) if isinstance(o, (set, frozenset)) else str(o)) + "\n")
            fh.flush()
            print(f"  {i}/{len(items)} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)
    return 0


def main(argv):
    if argv[:1] == ["rows"]:
        return cmd_rows(argv[argv.index("--set") + 1], int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2,
                        set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None)
    if argv[:1] == ["report"]:
        import diag_report
        return diag_report.main()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
