#!/usr/bin/env python3
"""Stage C plan folders (spec section 6; user decisions 2026-11-19). Uses the v4 suite's own sizing, background and
stimulus code (scripts/v4_suite.py, scripts/v3_suite.py, read only; nothing there is edited) through a process-local
dispatch for the new topology kind "stagec".

    python3 simulation/simlab/stagec_gen.py <out dir> --clients 300 --layout L50 [--aqm pfifo] [--seed 1] [--point DEF]

Topology "stagec": publisher -> r1 -> r2 (the upstream egress "up", shaped) -> one switch per leaf (each leaf egress
shaped) -> clients. Every egress sized by the v4 rule at the run's point (DEF: s 0.30, U 0.50; EXT: U 0.70).
Layouts (P, user 2026-11-19 / spec 6): equal leaves of 10, 50, 100 clients; "uneven" = leaf sizes 2-200 from the
fixed list UNEVEN[N]. Client bitrates 500 and 1000 kb/s alternating inside every leaf (spec: mixed). Leaves are named
l01, l02, ... (zero-padded) in the order of UNEVEN / equal blocks; clients <leaf>c<k>.
Stimuli (600 s, P): independent surges on every leaf and on the upstream egress (v3 indep: levels U3, durations D3,
gaps 15 s exponential, >= 5 s), plus PAIR_SHARE x (number of leaves) two-leaf surges (two random leaves, same start,
level and duration). Background: the v4 rule (cbr).

Block C5 (user 2026-11-23, "few shared leaves, one leaf congested at a time"; reports/sim-quic/
stagec-status-tree-scenario-2026-11-23.md): layouts TREE (T4 = 4 x 250, T3u = 280 / 330 / 390, T3u-sparse = T3u at
about 1 event / min). Only the leaf egresses are bottlenecks: the up link r1 -> r2 carries no background and no
stimulus and is sized at U_UP of the video demand. Stimuli: ONE queue of events for the whole tree, never
overlapping (gap >= TREE_GAP_MIN_S after an event ends), RATE events per minute, 15 % two-leaf events (same start,
level, duration on two leaves), 85 % one-leaf events, one-leaf events dealt to the leaves in shuffled rounds (every
leaf gets the same number, +-1); levels U3, durations D3; gaps = TREE_GAP_MIN_S + the rest of the time split by
exponential weights.
"""

from __future__ import annotations

import argparse
import random
import shutil
import sys
from pathlib import Path

QUICLAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QUICLAB))
sys.path.insert(0, str(QUICLAB / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scale_ext  # noqa: E402,F401
import v3_suite as v3  # noqa: E402
import v4_suite as v4  # noqa: E402

DURATION_S = 600.0                                       # (P) user 2026-11-19
RATES = (500, 1000)                                      # (S) spec 6: mixed; alternating inside a leaf (P)
EQUAL = {"L10": 10, "L50": 50, "L100": 100}
_BASE = [2, 3, 5, 8, 12, 20, 50, 100, 200]               # (P) uneven 2-200
UNEVEN = {100: [2, 3, 5, 8, 12, 20, 50], 300: [2, 3, 5, 8, 12, 20, 50, 200], 1000: _BASE + _BASE + [200]}
PAIR_SHARE = 0.2                                         # (P) two-leaf surges: 0.2 per leaf (at least 2)
TREE = {"T4": ([250] * 4, 3.0, 1080.0), "T3u": ([280, 330, 390], 3.0, 840.0),     # (P) user 2026-11-23:
        "T3u-sparse": ([280, 330, 390], 1.0, 1200.0)}                            # sizes, events / min, run s
# S2 (user GO 2026-11-26): T4 scaled in clients per leaf to 10,000 clients; T4x10m = the 30 s measurement run (no event)
TREE.update({"T4x10": ([2500] * 4, 3.0, 600.0), "T4x10m": ([2500] * 4, 3.0, 30.0)})
# T3u-sparse: user 2026-11-23, short form 1,200 s (5-6 own events per leaf per run; the 10-event count is not read here)
TREE_PAIR_SHARE, TREE_GAP_MIN_S, U_UP = 0.15, 8.0, 0.30                         # (P) 2026-11-23
# Block C6, clean events (user 2026-11-27, reports/sim-quic/clean-proposal-2026-11-27): layout -> (leaf sizes, number of
# leaves under the shared mid link r2 -> r3 (0: none), run s). L10c = C1 L10 (up over 10 leaves of 10); T3L = three
# levels: up (r1 -> r2) over all, the mid link X (r2 -> r3) over l01-l04, l05-l10 directly under r2. "-smoke": the 120 s
# smoke form. The mid egress is named X (user 2026-11-27, analysis note SIMQ2: grouping_score.LEVEL reads only root / X /
# Y / up as non-leaf), the root keeps the name up.
CLEAN = {"L10c": ([10] * 10, 0, 3600.0), "T3L": ([10] * 10, 4, 3600.0),
         "L10c-smoke": ([10] * 10, 0, 120.0), "T3L-smoke": ([10] * 10, 4, 120.0),
         # 240 s smoke (2026-11-27): the 120 s form gave no up / X episode at seed 1; 240 s covers a full round
         "L10c-smoke240": ([10] * 10, 0, 240.0), "T3L-smoke240": ([10] * 10, 4, 240.0),
         # T4u (user 2026-11-28, replaces S1): the C5 T4 tree (4 x 250 under up, 1,080 s) with the clean rule; up sized
         # as in C5 (video only at U_UP, no standing background: only the up episodes add load) and in every second
         # round (CLEAN_UP_EVERY). "-smoke": 4 x 25 clients, 240 s, same rules (checks the up surge and CoDel ports).
         "T4u": ([250] * 4, 0, 1080.0), "T4u-smoke": ([25] * 4, 0, 240.0),
         # "-smoke1000" (user 2026-11-28, note SIM-3 A.3): T4u at its full 1,000 clients, 240 s, same rules
         "T4u-smoke1000": ([250] * 4, 0, 240.0)}
CLEAN_Q_S, CLEAN_M_S, CLEAN_JOINT = 5.0, 5.0, 0.15   # (user 2026-11-27) quiet >= Q + Exp(mean M); joint share
CLEAN_UP_EVERY = {"T4u": 2, "T4u-smoke": 2, "T4u-smoke1000": 2}   # (user 2026-11-28, option b) up in every k-th round
CLEAN_VIDEO_UP = ("T4u", "T4u-smoke", "T4u-smoke1000")   # (user 2026-11-28, option i) up sized as the TREE layouts
# Queue limit "the same as in the testbed" (user 2026-11-28, note SIM-3 A.1, alternative A; reports/sim-quic/
# c6-t4u-2026-11-28/codel-limit.md). The testbed's CoDel limit is the kernel default, 1,000 packets, on every link;
# expressed as a time at the testbed's split4l link rates (K1 / K6: up 68.67 Mb/s -> 174.7 ms, leaf 34.33 Mb/s ->
# 349.5 ms at 1,500 B) and converted back at the simulated rate: limit = round(1000 x C_sim / C_testbed) packets (the
# packet size cancels). Only the run's shaped egresses (v3-plan.json 'egress') get it; make(..., tb_limit=True).
TB_LIMIT_P = 1000
TB_RATE_MBPS = {"up": 68.67, "leaf": 34.33}
TB_RULE = ("queue limit = the testbed's CoDel limit (kernel default 1000 packets) as a time at the testbed's split4l "
           "rate (up 68.67 Mb/s = 174.7 ms, leaf 34.33 Mb/s = 349.5 ms at 1500 B), converted back at the simulated "
           "rate: round(1000 x C_sim / C_testbed) (user 2026-11-28, note SIM-3 A.1, alternative A)")
LAYOUTS = (*EQUAL, "uneven", *TREE, *CLEAN)


def duration_of(layout: str) -> float:
    if layout in CLEAN:
        return CLEAN[layout][2]
    return TREE[layout][2] if layout in TREE else DURATION_S


def leaf_sizes(n: int, layout: str) -> list[int]:
    if layout in CLEAN:
        sizes = CLEAN[layout][0]
    elif layout in TREE:
        sizes = TREE[layout][0]
    elif layout == "uneven":
        sizes = UNEVEN[n]
    else:
        k = EQUAL[layout]
        assert n % k == 0, (n, layout)
        sizes = [k] * (n // k)
    assert sum(sizes) == n, (n, layout, sum(sizes))
    return sizes


def build_stagec(variant: str, s: float, U: float, seed: int, opts: dict) -> v4.Topo:
    sizes = leaf_sizes(opts["n"], variant)
    w = max(2, len(str(len(sizes))))
    names = [f"l{i + 1:0{w}d}" for i in range(len(sizes))]
    n = v4._New(seed, s, U, {})
    b = n.b
    n_mid = CLEAN[variant][1] if variant in CLEAN else 0
    b.router("r1", "r2", *(("r3",) if n_mid else ()))
    b.switch(*(f"switch-{x}" for x in names))
    b.feed("r1")
    leaves = {}
    for x, k in zip(names, sizes):
        leaves[x] = {f"{x}c{j + 1:0{len(str(k))}d}": RATES[j % 2] for j in range(k)}
        n.rates.update(leaves[x])
    if variant in TREE or variant in CLEAN_VIDEO_UP:   # video only (s = 1, no background) at U_UP
        n.add("up", "r1", "r2", list(n.rates), point=(1.0, U_UP))
    else:
        n.add("up", "r1", "r2", list(n.rates))
    if n_mid:   # T3L: the shared mid link X over the first n_mid leaves, sized by the same rule
        n.add("X", "r2", "r3", [c for x in names[:n_mid] for c in leaves[x]])
    for i, x in enumerate(names):
        n.add(x, "r3" if i < n_mid else "r2", f"switch-{x}", list(leaves[x]))
        n.leaf_clients(f"switch-{x}", leaves[x])
    leaf_of = {c: x for x in names for c in leaves[x]}
    return n.topo("stagec", variant, leaf_of, {c: f"switch-{leaf_of[c]}" for c in leaf_of})


def plan_tree(t: v4.Topo, seed: int) -> tuple[list, list, float]:
    _, rate, dur = TREE[t.variant]
    rng = random.Random(f"stagec-tree-{t.variant}-{len(t.rates)}-{seed}")
    st = v4.Stim4(t, seed)
    leaves = sorted(x for x in t.egress if x != "up")
    span = dur - v3.WARMUP_S - v3.TAIL_S
    n_ev = int(span * rate / 60)
    n_pair = round(TREE_PAIR_SHARE * n_ev)
    singles = []
    while len(singles) < n_ev - n_pair:
        rnd = leaves[:]
        rng.shuffle(rnd)
        singles += rnd
    targets = [(x,) for x in singles[:n_ev - n_pair]] + [tuple(sorted(rng.sample(leaves, 2))) for _ in range(n_pair)]
    rng.shuffle(targets)
    levels = [(rng.choice(v3.U3), rng.choice(v3.D3)) for _ in targets]
    spare = span - sum(d for _, d in levels) - TREE_GAP_MIN_S * len(targets)
    assert spare > 0, (t.variant, spare)
    w = [rng.expovariate(1.0) for _ in range(len(targets) + 1)]   # + 1: the time left after the last event
    at = v3.WARMUP_S
    for tg, (u, d), wi in zip(targets, levels, w):
        at += spare * wi / sum(w)
        for x in tg:
            st.surge(x, at, u, d, "+".join(tg))
        at += d + TREE_GAP_MIN_S
    assert at - TREE_GAP_MIN_S <= dur - v3.TAIL_S + 1e-6
    return st.events, v3.flag_concurrent(st.windows), dur


def plan_clean(t: v4.Topo, seed: int) -> tuple[list, list, float]:
    """C6 (user 2026-11-27): one queue of episodes for the whole tree. Next start = end of the previous episode +
    CLEAN_Q_S + Exp(mean CLEAN_M_S); the first start at WARMUP + Exp; the queue stops when an episode would end after
    dur - TAIL. Each episode is joint with probability CLEAN_JOINT (two different leaves, same start, level, duration;
    never up / X), else one link from shuffled rounds over all links (leaves, X, up), never the same link twice
    in a row; joint episodes take no slot of a round. Levels U3, durations D3. Same rule as draws.py of the proposal.
    CLEAN_UP_EVERY k > 1: up is in rounds 0, k, 2k, ... only (the other rounds hold the remaining links)."""
    dur = CLEAN[t.variant][2]
    rng = random.Random(f"stagec-clean-{t.variant}-{len(t.rates)}-{seed}")
    st = v4.Stim4(t, seed)
    leaves = sorted(x for x in t.egress if x not in ("up", "X"))
    links = leaves + [x for x in ("X", "up") if x in t.egress]
    every, n_round = CLEAN_UP_EVERY.get(t.variant, 1), 0
    rnd, last = [], None
    at = v3.WARMUP_S + rng.expovariate(1 / CLEAN_M_S)
    while True:
        u, d = rng.choice(v3.U3), rng.choice(v3.D3)
        if at + d > dur - v3.TAIL_S:
            break
        if rng.random() < CLEAN_JOINT:
            tg = tuple(sorted(rng.sample(leaves, 2)))
        else:
            if not rnd:
                rnd = [x for x in links if x != "up" or n_round % every == 0]
                n_round += 1
                rng.shuffle(rnd)
                if rnd[0] == last:
                    rnd[0], rnd[1] = rnd[1], rnd[0]
            tg = (rnd.pop(0),)
            last = tg[0]
        for x in tg:
            st.surge(x, at, u, d, "+".join(tg))
        at += d + CLEAN_Q_S + rng.expovariate(1 / CLEAN_M_S)
    return st.events, v3.flag_concurrent(st.windows), dur


def plan_stagec(t: v4.Topo, seed: int) -> tuple[list, list, float]:
    if t.variant in CLEAN:
        return plan_clean(t, seed)
    if t.variant in TREE:
        return plan_tree(t, seed)
    rng = random.Random(f"stagec-{t.variant}-{len(t.rates)}-{seed}")
    st = v4.Stim4(t, seed)
    leaves = sorted(x for x in t.egress if x != "up")
    v3.indep(st, leaves + ["up"], rng, DURATION_S)
    if len(leaves) >= 2:
        for _ in range(max(2, round(PAIR_SHARE * len(leaves)))):
            a, b = rng.sample(leaves, 2)
            u, d = rng.choice(v3.U3), rng.choice(v3.D3)
            at = rng.uniform(v3.WARMUP_S, DURATION_S - v3.TAIL_S - d)
            for x in (a, b):
                st.surge(x, at, u, d, f"{a}+{b}")
    return st.events, v3.flag_concurrent(st.windows), DURATION_S


_topo_of, _plan_type4 = v4.topo_of, v4.plan_type4


def _topo_dispatch(c, seed):
    if c.kind != "stagec":
        return _topo_of(c, seed)
    s, U = c.su
    return build_stagec(c.variant, s, U, seed, c.opts)


def _plan_dispatch(rtype, t, seed, variant="", stim="surge"):
    if rtype != "stagec":
        return _plan_type4(rtype, t, seed, variant, stim)
    return plan_stagec(t, seed)


v4.topo_of = _topo_dispatch           # process-local; v4_suite.py itself is unchanged
v4.plan_type4 = _plan_dispatch


def make(out: Path, clients: int, layout: str, aqm: str, seed: int, point: str, block: str,
         tb_limit: bool = False) -> dict:
    cell = v4.Cell(block, "stagec", layout, "stagec", (aqm,), point=point, seeds=(seed,), opts={"n": clients})
    gen = out / "gen"
    p = v4.plan_run(cell, aqm, seed, gen, "sim-stagec")
    (out / "grouping").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(p.topology, out / "topology.yaml")
    shutil.copyfile(p.scenario, out / "scenario.yaml")
    shutil.copyfile(gen / f"{p.name}-windows.json", out / "grouping" / "windows.json")
    shutil.copyfile(gen / f"{p.name}-plan.json", out / "v3-plan.json")
    info = {"name": p.name, "duration": p.duration, "violations": p.violations,
            "leaves": dict(zip(sorted(x for x in cell_egress(out) if x not in ("up", "X")), leaf_sizes(clients, layout)))}
    if tb_limit:
        info["queue_limit_packets"] = apply_tb_limit(out)
    return info


def apply_tb_limit(out: Path) -> dict[str, int]:
    """TB_RULE on a plan folder: queue_limit_packets on each shaped egress in scenario.yaml (same dump options as the
    suite: safe_dump, sort_keys False), the rule and the limits recorded in v3-plan.json. AQM egresses only."""
    import ast
    import json
    import yaml
    pj = out / "v3-plan.json"
    plan = json.loads(pj.read_text())
    eg = ast.literal_eval(plan["egress"]) if isinstance(plan["egress"], str) else plan["egress"]
    scen = yaml.safe_load((out / "scenario.yaml").read_text())
    lim = {}
    for k, e in eg.items():
        kind = "up" if k == "up" else "leaf" if k[:1] == "l" and k[1:].isdigit() else None
        if kind is None:
            raise ValueError(f"tb_limit: no testbed rate for egress {k!r}")
        a, b = e["hop"].split("->")
        q = scen["routers"][a]["egress"][b]
        if q.get("aqm") not in ("codel", "pie"):
            raise ValueError(f"tb_limit: egress {k} ({e['hop']}) has aqm {q.get('aqm')!r}, not CoDel / PIE")
        lim[k] = round(TB_LIMIT_P * float(e["C_e_mbps"]) / TB_RATE_MBPS[kind])
        q["queue_limit_packets"] = lim[k]
    (out / "scenario.yaml").write_text(yaml.safe_dump(scen, sort_keys=False))
    plan["queue_limit_rule"] = TB_RULE
    plan["queue_limit_packets"] = lim
    pj.write_text(json.dumps(plan, indent=1))
    return lim


def cell_egress(out: Path) -> dict:
    import json
    return json.loads((out / "v3-plan.json").read_text())["egress"]


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--clients", type=int, required=True)
    ap.add_argument("--layout", choices=LAYOUTS, required=True)
    ap.add_argument("--aqm", default="pfifo")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--point", default="DEF", choices=sorted(v4.POINTS))
    ap.add_argument("--block", default="C")
    a = ap.parse_args(argv)
    r = make(a.out, a.clients, a.layout, a.aqm, a.seed, a.point, a.block)
    print(f"{r['name']}: {a.clients} clients, {len(r['leaves'])} leaves, {r['duration']:g} s, violations {r['violations']}")


if __name__ == "__main__":
    main(sys.argv[1:])
