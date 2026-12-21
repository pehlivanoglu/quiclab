#!/usr/bin/env python3
"""Cost (task 2026-11-30, items 9 and 10). Single core, this machine. Nothing frozen changes; run folders read only.

grouping N LAYOUT [--events E] [--seed S]
    The frozen GroupingV2 (reader R1 + merge, grouping_v2 setting) on a synthetic event stream: N clients in the
    LAYOUT's leaves, every event targets one leaf (single-leaf share 0.846, else two leaves at once: the C5 T4 measure,
    sim-paper-setup README section 5); every member of a target leaf marked with probability 1 - 0.031 and every other
    client with probability 0.0892 (miss / member and false alarm / non-member observation of the n = 6 event lists,
    184 emulation runs, pooled; measured 2026-11-30). LAYOUT: T4 (4 leaves of N / 4) or L100 (leaves of 100).
    Per event: time of the reader (refinement) and of the merge step (GroupingV2.t_split / t_merge), live blocks,
    live block pairs with a score. At the end: bytes held per client (reader state) and per live pair (merge state),
    deep sizes of the objects (sys.getsizeof, shared objects counted once).
baselines RUN [--seconds S] [--dcw-seconds D]
    RFC 8382 and Hayes et al. as run here (S2B/sbdfix.py, the corrected versions) and DCW (FlowBot code's
    CobottleneckDetector, scope-2026-11-20/sbd8.py settings) on one simulation run, the first S (DCW: D) seconds after
    the common start (default 60; D defaults to S). Per interval: the per-flow part and the grouping part timed separately; input
    preparation timed once.
    -> ROOT/cost/<mode>-<args>.json, printed
"""
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
Q = P1.parents[1]
sys.path[:0] = [str(P1 / "S2B"), str(P1)]
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27") / "cost"
P_MISS, P_FA, SINGLE = 0.031, 0.0892, 0.846


def deep(o, seen):
    if id(o) in seen:
        return 0
    seen.add(id(o))
    s = sys.getsizeof(o)
    if isinstance(o, dict):
        s += sum(deep(k, seen) + deep(v, seen) for k, v in o.items())
    elif isinstance(o, (list, tuple, set, frozenset)):
        s += sum(deep(x, seen) for x in o)
    elif hasattr(o, "__dict__"):
        s += deep(o.__dict__, seen)
    return s


def grouping(n, layout, events, seed):
    import s2b  # noqa: F401  (paths)
    import grouping_v2 as V2
    rng = random.Random(seed)
    clients = [f"c{i}" for i in range(n)]
    size = n // 4 if layout == "T4" else 100
    leaves = [clients[i:i + size] for i in range(0, n, size)]
    G = V2.GroupingV2(clients)
    per = []
    log = (ROOT / f"grouping-n{n}-{layout}-e{events}-s{seed}.events.jsonl").open("w")   # one line per event (kept if stopped)
    for e in range(events):
        tg = rng.sample(range(len(leaves)), 1 if rng.random() < SINGLE or len(leaves) < 2 else 2)
        tset = {c for i in tg for c in leaves[i]}
        ins = {c for c in clients if rng.random() < ((1 - P_MISS) if c in tset else P_FA)}
        outs = set(clients) - ins
        a, b = G.t_split, G.t_merge
        G.add(ins, outs, set())
        live = sum(1 for g in G.R.block.values() if g)
        pairs = len(G.M.scores(G.R))
        per.append({"event": e + 1, "reader_ms": 1000 * (G.t_split - a), "merge_ms": 1000 * (G.t_merge - b),
                    "blocks": live, "pairs": pairs})
        log.write(json.dumps(per[-1]) + "\n")
        log.flush()
    rd = deep(G.R, set())
    mg = deep(G.M, set())
    last = per[-1]
    res = {"clients": n, "layout": layout, "leaves": len(leaves), "events": events, "seed": seed,
           "p_miss": P_MISS, "p_fa": P_FA, "single_leaf_share": SINGLE, "per_event": per,
           "reader_ms_mean_last20": float(np.mean([p["reader_ms"] for p in per[-20:]])),
           "merge_ms_mean_last20": float(np.mean([p["merge_ms"] for p in per[-20:]])),
           "blocks_end": last["blocks"], "pairs_end": last["pairs"],
           "reader_bytes": rd, "reader_bytes_per_client": rd / n,
           "merge_bytes": mg, "merge_bytes_per_pair": mg / max(1, last["pairs"])}
    return res


def mirror(rd):
    """simulation folders keep their logs zstd-compressed: the files read here are decompressed into ROOT/cost/mirror
    (outside quiclab), as FB/fb_export.mirror does; nothing is written into the run folder"""
    import shutil
    import subprocess
    import yaml
    m = ROOT / "mirror" / rd.name

    def has(rel):
        return any((rd / f"{rel}{z}").exists() for z in ("", ".zst"))

    def get(rel, src=None):
        a, b = rd / (src or rel), m / rel
        if b.exists():
            return
        b.parent.mkdir(parents=True, exist_ok=True)
        if a.exists():
            shutil.copyfile(a, b)
        elif a.with_name(a.name + ".zst").exists():
            with b.open("wb") as fh:
                subprocess.run(["zstd", "-dcq", str(a.with_name(a.name + ".zst"))], stdout=fh, check=True)
        else:
            raise FileNotFoundError(a)
    for rel in ("topology.yaml", "scenario.yaml", "events.csv"):
        get(rel)
    topo = yaml.safe_load((m / "topology.yaml").read_text())
    pub = next(iter(topo["publishers"]))
    dropped = []
    for sid in list(topo["subscribers"]):
        if sid == "sub-ctrl":
            dropped.append(sid)            # the simulation's control client; not a grouped client
            continue
        p = f"publishers/{pub}/{sid}"
        for kind in ("owd", "acks"):
            get(f"{p}-{kind}.csv")
        # the 1000-client runs log no pkts.csv; sbdfix reads only its send_mono_us, which sent.csv carries
        # (same rows and send times as pkts.csv on all 100 clients of sim-C-C1-L100-n100-pfifo-r1, checked 2026-11-30)
        get(f"{p}-pkts.csv", None if has(f"{p}-pkts.csv") else f"{p}-sent.csv")
    if dropped:
        for sid in dropped:
            topo["subscribers"].pop(sid)
        (m / "topology.yaml").write_text(yaml.safe_dump(topo))   # the mirror's copy only
    (m / "DROPPED").write_text(" ".join(dropped))
    return m


def baselines(run, seconds, dcw_seconds):
    import sbdfix as SF
    import sbd_baselines as B
    from runpath import resolve
    sys.path[:0] = [str(Q / "reports" / "scope-2026-11-20"), str(Q / "reports" / "npr-2026-11-17" / "a4-diag")]
    from baselines.sbd.detector import CobottleneckDetector
    src = Path(run) if Path(run).is_absolute() else resolve(run)
    rd = mirror(src) if any(src.glob("*.zst")) else src
    out = {"run": Path(run).name, "path": str(rd), "seconds": seconds,
           "left_out": (rd / "DROPPED").read_text().split() if (rd / "DROPPED").exists() else []}
    # RFC 8382 and Hayes (corrected)
    t = time.perf_counter()
    flows, t0, K = SF.load(rd)
    clients = sorted(flows)
    out["clients"] = len(clients)
    out["load_s"] = time.perf_counter() - t
    K = min(K, int(seconds / SF.T))
    t = time.perf_counter()
    data = {c: SF.per_interval(flows[c], t0, K) for c in clients}
    out["prep_s"] = time.perf_counter() - t
    for meth in ("rfc8382", "hayes"):
        hay = meth == "hayes"
        fl = {c: SF.Flow(hay) for c in clients}
        H = SF.Hayes(clients)
        tf = tg = 0.0
        nb = []
        for k in range(K):
            a = time.perf_counter()
            st = {c: fl[c].step(data[c][0][k], data[c][1][k], data[c][2][k]) for c in clients}
            Bn = [c for c in clients if st[c]["btnk"] and st[c]["skew"] is not None]
            b = time.perf_counter()
            if hay:
                for c in clients:
                    if c not in Bn:
                        H.cls.pop(c, None)
                if Bn:
                    H.step(st, Bn)
            elif Bn:
                SF.rfc_groups(st, Bn)
            tf += b - a
            tg += time.perf_counter() - b
            nb.append(len(Bn))
        out[meth] = {"intervals": K, "per_flow_ms_per_interval": 1000 * tf / K, "grouping_ms_per_interval": 1000 * tg / K,
                     "bottlenecked_flows_p50_max": [float(np.median(nb)), int(max(nb))]}
    # DCW (FlowBot code), the first `seconds` after the common start
    t = time.perf_counter()
    df, cl = B.flow_table(rd, "oracle", 0.005)
    t_first = df.time.min()
    df = df[df.time < t_first + dcw_seconds]
    out["dcw_table_s"] = time.perf_counter() - t
    det = CobottleneckDetector(df, 1.5, t_unit=0.005, model_th=0.8)
    seq = int(1.5 / 0.005)
    t = time.perf_counter()
    sel = det._get_selected_dfs(t_first, t_first + dcw_seconds, seq)
    ts = time.perf_counter() - t
    t = time.perf_counter()
    det.classify(t_first, t_first + dcw_seconds, sel, method="dcw", seq_len=seq)
    tc = time.perf_counter() - t
    out["dcw"] = {"windows": len(sel), "select_ms_per_window": 1000 * ts / max(1, len(sel)),
                  "classify_ms_per_window": 1000 * tc / max(1, len(sel))}
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "grouping":
        n, layout = int(a[1]), a[2]
        ev = int(a[a.index("--events") + 1]) if "--events" in a else 200
        seed = int(a[a.index("--seed") + 1]) if "--seed" in a else 1
        r = grouping(n, layout, ev, seed)
        name = f"grouping-n{n}-{layout}-e{ev}-s{seed}.json"
    else:
        sec = float(a[a.index("--seconds") + 1]) if "--seconds" in a else 60.0
        dsec = float(a[a.index("--dcw-seconds") + 1]) if "--dcw-seconds" in a else sec
        r = baselines(a[1], sec, dsec)
        name = f"baselines-{Path(a[1]).name}-{int(sec)}s.json"
    (ROOT / name).write_text(json.dumps(r, indent=1))
    print(json.dumps({k: v for k, v in r.items() if k != "per_event"}, indent=1))
