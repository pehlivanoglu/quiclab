#!/usr/bin/env python3
"""K8 campaign: the balanced matrix of docs/design/experiment-matrix.md (user 2026-12-21).

    .venv/bin/python3 scripts/k8_suite.py --plan-only --campaign <scratch dir>          # plan + checks, runs nothing
    .venv/bin/python3 scripts/k8_suite.py --smoke cc --plan-only --campaign <dir>       # a smoke set, planned only
    bash scripts/run_k8.sh smoke cc                                                     # the user starts runs

Run list: configs/experiment-matrix-runs.csv (main 100, fq_codel 10, loss 10, join 5, abr 12; one row per run, every
client's rate in Mb/s). Built on suite v3 / v4 (imported, not edited): sizing rule, Builder, background modes, AQM
settings, stimuli, the runner and its checks. What is new here:

- topologies LEAF, SPLIT2, U3 (3 levels, unbalanced), U4 (4 levels, caterpillar), PAR3 (parallel leaves, no shared
  link), any number of clients, continuous client rates (the publisher ladder is the run's own rate set);
- capacity floor: C_e = max(D_e / (s U), r_max / L), L = 0.15 (0.25 at s >= 0.5), BG_e = D_e (1 - s) / s as in v3;
  a lifted egress records its actual calm load U_e = (D_e + BG_e) / C_e, so surges still reach the planned u;
- caps 1000 Mb/s per shaped link and 2500 Mb/s summed shaped capacity (spec v3 values were 100 / 300);
  unshaped and source / sink links are 10 Gb/s (they must never be the bottleneck at these rates);
- path profiles D1-D5 at the IETF RMCAT levels (RFC 8867 one-way delays; RFC 8868 NR-BPDV jitter: normal
  truncated at +-3 sigma, order kept, the `truncnormal` table quiclab ships);
- AQM `mix`: the root egress PIE, the other shaped egresses pfifo / CoDel alternating in depth order
  (PAR3: its three leaves pfifo, CoDel, PIE); pfifo50 / pfifo100: pfifo at 50 / 100 ms;
- event families surge / ramp / tcp / web (short-TCP salvos) / persist, targets rotating over the link depths so
  every depth gets the same number of events; join families sjoin / hjoin / hchurn (4 churn roles per leaf);
- whole-run Bernoulli loss on every client access link, both directions (loss block);
- CCA per run: bbr2 / bbr3 / copa / cubic (mvfst v2026.12.14.00); sender queue 500 ms in every run;
- per-packet router traces converted to Parquet right after each run's checks (router_trace.compact_traces).

Not implemented (user 2026-12-21: skip for now): ABR. The abr block (12 rows, ABR on) is left out unless --abr off is given
(then they run without adaptation and are marked abr_pending in their plan.json).
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime
import itertools
import json
import math
import random
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v3_suite as v3  # noqa: E402
import v4_suite as v4  # noqa: E402
from quiclab import ram_files, recording  # noqa: E402
from v3_suite import GAP_S, TAIL_S, U3, WARMUP_S, wire  # noqa: E402

ROOT = v3.ROOT
MATRIX_CSV = ROOT / "configs" / "experiment-matrix-runs.csv"
RUNS = v3.RUNS

# ---------------------------------------------------------------- constants

DURATION_S = 600.0                      # (S) every run
SEND_BUFFER_MS = 500                    # (S) sender queue, every run
MAX_LINK_MBPS, MAX_SUM_CAP_MBPS = 1000.0, 2500.0   # (S, user 2026-12-21: raise the caps, carefully; gate first)
UNSHAPED_MBPS = 10000.0                 # (T) unshaped / source / sink links: never the bottleneck
FLOW_SHARE = (0.15, 0.25)               # (S) per-flow share limit below / at s >= 0.5 (spec v4)
CC = {"BBRv2": "bbr2", "BBRv3": "bbr3", "Copa": "copa", "CUBIC": "cubic"}
CTRL_KBPS = v3.CTRL_KBPS                # sub-ctrl keeps its 2500 kb/s rendition (on every run's ladder)

# (S) path profiles: base RTT band (ms) spread evenly over the clients, forward jitter sigma (ms)
# (S) path profiles (matrix v3, IETF levels): one-way propagation delay per client (pub feed + access) and forward
# jitter sigma on the access link. "spread": evenly over the clients; "fixed": every client; "set": cycled.
PATHS = {"D1-short": (("spread", 10.0, 25.0), 0.0),               # RFC 8867 5.5 low delays
         "D2-default": (("fixed", 50.0), 0.0),                     # RFC 8867 default one-way delay
         "D3-mixed": (("set", (10.0, 25.0, 50.0, 100.0, 150.0)), 0.0),   # RFC 8867 5.5 RTT-fairness set
         "D4-default-jitter": (("fixed", 50.0), 5.0),              # RFC 8868 4.5 NR-BPDV: sigma 5 ms, +-15 ms
         "D5-long-jitter": (("spread", 100.0, 150.0), 10.0)}       # RFC 8867 100 ms case; 30 ms max jitter
JITTER_DIST = "truncnormal"             # (S) RFC 8868 NR-BPDV: normal truncated at +-3 sigma (netem_dist table)
MIN_ACCESS_MS = 0.5                     # (T) floor of an access delay (one-way 10 ms - 5 ms feed = 5 ms here)

# topology: leaves (egress name, client letter, share) and shaped links (name, from, to, depth, leaves under it)
TOPOS = {
    "LEAF": {"routers": ("r1",), "leaves": (("root", "a", 1.0),),
             "links": (("root", "r1", "switch-a", 1, ("root",)),), "unshaped": ()},
    "SPLIT2": {"routers": ("r1", "r2"), "leaves": (("A", "a", 0.5), ("B", "b", 0.5)),
               "links": (("root", "r1", "r2", 1, ("A", "B")), ("A", "r2", "switch-a", 2, ("A",)),
                         ("B", "r2", "switch-b", 2, ("B",))), "unshaped": ()},
    "U3": {"routers": ("r1", "r2", "r3"), "leaves": (("Y", "y", 0.4), ("A", "a", 0.4), ("B", "b", 0.2)),
           "links": (("root", "r1", "r2", 1, ("Y", "A", "B")), ("Y", "r2", "switch-y", 2, ("Y",)),
                     ("X", "r2", "r3", 2, ("A", "B")), ("A", "r3", "switch-a", 3, ("A",)),
                     ("B", "r3", "switch-b", 3, ("B",))), "unshaped": ()},
    "U4": {"routers": ("r1", "r2", "r3", "r4"),
           "leaves": (("L1", "a", 0.4), ("L2", "b", 0.3), ("L3", "c", 0.2), ("L4", "d", 0.1)),
           "links": (("root", "r1", "r2", 1, ("L1", "L2", "L3", "L4")), ("L1", "r2", "switch-a", 2, ("L1",)),
                     ("X", "r2", "r3", 2, ("L2", "L3", "L4")), ("L2", "r3", "switch-b", 3, ("L2",)),
                     ("Y", "r3", "r4", 3, ("L3", "L4")), ("L3", "r4", "switch-c", 4, ("L3",)),
                     ("L4", "r4", "switch-d", 4, ("L4",))), "unshaped": ()},
    "PAR3": {"routers": ("r1", "r2"), "leaves": (("A", "a", 0.5), ("B", "b", 0.3), ("C", "c", 0.2)),
             "links": (("A", "r2", "switch-a", 1, ("A",)), ("B", "r2", "switch-b", 1, ("B",)),
                       ("C", "r2", "switch-c", 1, ("C",))), "unshaped": (("up", "r1", "r2"),)},
}

# (S) event families: one event per cell, cells cycled; persist has its own calm gap; web 20-25 s (user 2026-12-21:
# salvo queues took 5 s typical, 9 s p90 to settle in the smoke runs, close to the 10-15 s default)
FAMILY_GAP = {"persist": (v4.FB_CALM_S, v4.FB_CALM_S), "web": (20.0, 25.0)}
CHURN = {1: [(0.0, None)], 2: [(80.0, None)], 3: [(0.0, 300.0)], 4: [(0.0, 200.0), (400.0, None)]}
# (S) per leaf: role 1 present throughout, 2 joins at 80 s, 3 leaves at 300 s, 4 leaves at 200 s and rejoins at
# 400 s (v4 H-CHURN's pattern scaled from 900 to 600 s); clients beyond the fourth of a leaf are present throughout
HJOIN_TARGETS = {"U3": ("X", "Y", "root"), "U4": ("L4", "Y", "root")}   # (S) matrix v3, join block
JOIN_U = (1.05, 1.15)                    # (S) v4 H-JOIN
REPS = 2                                 # (S, user 2026-12-21) seeds per campaign run
REP_SEED_STEP = 10000                    # (T) seed of repetition k = design seed + STEP (k - 1); no overlap
DISK_WARN_GB, DISK_STOP_GB = 50.0, 20.0     # (S, user rules) warn; never start a run below
ATTEMPTS, STOP_AFTER = 2, 3               # recordings per run; bad recordings in a row that stop the campaign
MEMORY_WAIT_S = 1800                     # wait this long for ram_files.MIN_AVAILABLE_GB before a run, then stop
AQM_LIMIT_MS = v3.RED_LIMIT_MS           # (S, user 2026-12-25) hard limit of the PIE / CoDel queue, as RED's 150 ms
AQM_MIN_PKTS = 1000                      # (S) the kernel default, kept as the smallest limit
MAX_FLOWS = 200                          # (T) flows per traffic event (schema limit 256): above 500 Mb/s the
                                         # 2.5 Mb/s flows of v3 grow so that one event holds at most 200


def _flow_mbps(router_mbps: float) -> float:
    return max(v3.BG_FLOW_MBPS, router_mbps / MAX_FLOWS)


_v3_queue = v3.queue


def queue(aqm: str, cap: float, pfifo_ms: float, legacy: bool = False) -> dict:
    """v3.queue, with a PIE / CoDel limit that grows with the link: AQM_LIMIT_MS of queue, at least the kernel's 1000
    packets. The fixed 1000 packets are 12 ms at 981 Mb/s, so on fast links the queue was full (tail drop) before the
    AQM could act (measured 2026-12-25: full 11 % of the run above 400 Mb/s)."""
    q = _v3_queue(aqm, cap, pfifo_ms, legacy)
    if aqm in ("pie", "codel"):
        q["queue_limit_packets"] = max(AQM_MIN_PKTS, v3.ms_to_pkts(cap, AQM_LIMIT_MS))
    return q


def surge_weights(router_mbps: float) -> list[float]:
    """v3.surge_weights with flows of _flow_mbps (identical up to 500 Mb/s)."""
    f = _flow_mbps(router_mbps)
    n = int(router_mbps // f)
    rest = round(router_mbps - n * f, 4)
    return [f] * n + ([rest] if rest > 1e-3 else []) or [1.0]


def cbr_event(eid: str, route: str, router_mbps: float, duration: float, seed: int) -> dict:
    """v3.cbr_event with at most MAX_FLOWS equal flows (identical up to 500 Mb/s)."""
    n = max(4, round(router_mbps / _flow_mbps(router_mbps)))
    return {"at_s": 0, "type": "bg", "id": eid, "route": route, "duration_s": duration,
            "rate_mbps": round(router_mbps / v3.UDP_WIRE, 4), "process": "poisson", "flow_weights": [1.0] * n,
            "seed": seed}


@contextlib.contextmanager
def k8_rules():
    """K8 planning only: v3's Builder / Stim / background read these module globals at call time."""
    keep = v3.SRC_SINK_MBPS, v3.surge_weights, v3.cbr_event, v3.queue
    v3.SRC_SINK_MBPS, v3.surge_weights, v3.cbr_event, v3.queue = UNSHAPED_MBPS, surge_weights, cbr_event, queue
    try:
        yield
    finally:
        v3.SRC_SINK_MBPS, v3.surge_weights, v3.cbr_event, v3.queue = keep


# ---------------------------------------------------------------- run rows

@dataclass
class Row:
    id: str
    block: str
    twin_of: str
    seed: int
    topology: str
    clients: int
    leaves: list[int]
    event: str
    path: str
    aqm: str
    cc: str
    abr: str
    bg: str
    s: float
    U: float
    loss_pct: float
    rates_mbps: list[float]
    duration: float = DURATION_S
    note: str = ""
    rep: int = 1                     # seed repetition (1 = the design seed in the CSV)
    design_seed: int = 0

    @property
    def name(self) -> str:
        return f"k8-{self.id}-{self.topology}-{self.event}-{self.aqm}-{CC.get(self.cc, self.cc)}-r{self.rep}".lower()


def load_rows(path: Path = MATRIX_CSV) -> list[Row]:
    out = []
    for r in csv.DictReader(path.open()):
        out.append(Row(r["id"], r["block"], r["twin_of"], int(r["seed"]), r["topology"], int(r["clients"]),
                       [int(x) for x in r["leaves"].split("/")], r["event"], r["path"], r["aqm"], r["cc"], r["abr"],
                       r["bg"], float(r["s"]), float(r["U"]), float(r["loss_pct"] or 0),
                       [float(x) for x in r["client_rates_mbps"].split()]))
    return out


# ---------------------------------------------------------------- topology

def client_kbps(rates_mbps: list[float]) -> list[int]:
    """Rendition rates in kb/s, unique across the run and distinct from sub-ctrl's (the ladder holds each once)."""
    out, used = [], {CTRL_KBPS}
    for r in rates_mbps:
        k = int(round(r * 1000))
        while k in used:
            k += 1
        used.add(k)
        out.append(k)
    return out


def one_way_delays(path: str, n: int, seed: int) -> list[float]:
    """One-way propagation delay per client (ms), shuffled over the clients (seeded)."""
    (kind, *arg), _ = PATHS[path]
    if kind == "fixed":
        return [arg[0]] * n
    if kind == "spread":
        lo, hi = arg
        out = [lo + (hi - lo) * i / max(1, n - 1) for i in range(n)]
    else:
        out = [arg[0][i % len(arg[0])] for i in range(n)]
    random.Random(f"k8-path-{seed}").shuffle(out)
    return out


def access_delays(path: str, n: int, seed: int) -> list[float]:
    """Access-link delays: one-way delay minus the publisher feed (at least MIN_ACCESS_MS)."""
    return [round(max(MIN_ACCESS_MS, d - v3.FEED_MS), 3) for d in one_way_delays(path, n, seed)]


def build(row: Row) -> v3.Topo:
    spec = TOPOS[row.topology]
    if len(row.leaves) != len(spec["leaves"]) or sum(row.leaves) != row.clients or len(row.rates_mbps) != row.clients:
        raise ValueError(f"{row.id}: leaves {row.leaves} / rates do not match {row.topology} with {row.clients} clients")
    kbps = client_kbps(row.rates_mbps)
    delays = access_delays(row.path, row.clients, row.seed)
    n = v4._New(row.seed, row.s, row.U, {"cc": CC[row.cc]})
    b = n.b
    b.router(*spec["routers"])
    b.switch(*(f"switch-{letter}" for _, letter, _ in spec["leaves"]))
    b.feed(spec["routers"][0])
    members: dict[str, dict[str, int]] = {}
    k = 0
    for (leaf, letter, _), size in zip(spec["leaves"], row.leaves):
        members[leaf] = {f"{letter}{i + 1}": kbps[k + i] for i in range(size)}
        k += size
    for leaf in members:
        n.rates.update(members[leaf])
    lim = FLOW_SHARE[1] if row.s >= 0.5 else FLOW_SHARE[0]
    for name, a, z in spec["unshaped"]:
        n.add(name, a, z, list(n.rates), shaped=False)
    for name, a, z, _depth, under in spec["links"]:
        clients = [c for leaf in under for c in members[leaf]]
        d = round(sum(wire(n.rates[c]) for c in clients), 4)
        c0, bg = v3._size(d, row.s, row.U)
        cfloor = math.ceil(max(wire(n.rates[c]) for c in clients) / lim * 100) / 100
        cap = max(c0, cfloor)
        u_e = row.U if cap == c0 else round((d + bg) / cap, 4)
        n.egress[name] = v4.Egress4(name, (a, z), clients, d, cap, bg, True, row.s, u_e)
        b.bottleneck(a, z, cap, name, bg)
    k = 0
    for leaf, letter, _ in spec["leaves"]:
        size = len(members[leaf])
        n.leaf_clients(f"switch-{letter}", members[leaf], tuple(delays[k:k + size]))
        k += size
    _, jitter = PATHS[row.path]
    for cond in b.cond:
        if cond["to"] in n.rates:
            if jitter:
                cond["forward"].update(jitter_ms=jitter, jitter_distribution=JITTER_DIST, jitter_keep_order=True)
            if row.loss_pct:   # netem declared lossless; loss_events turns it on at the stream start
                cond["forward"]["loss_pct"] = 0.0
                cond.setdefault("reverse", {})["loss_pct"] = 0.0
    leaf_of = {c: leaf for leaf, cs in members.items() for c in cs}
    uplink = {c: f"switch-{spec_letter(spec, leaf)}" for c, leaf in leaf_of.items()}
    t = n.topo(row.topology.lower(), "", leaf_of, uplink)
    pub = t.topo["publishers"]["pub"]
    pub["send_buffer_ms"] = SEND_BUFFER_MS
    pub["ladder_kbps"] = sorted({*kbps, CTRL_KBPS})
    return t


def spec_letter(spec: dict, leaf: str) -> str:
    return next(letter for name, letter, _ in spec["leaves"] if name == leaf)


def depth_of(row_or_topo: str) -> dict[str, int]:
    return {name: depth for name, _a, _z, depth, _u in TOPOS[row_or_topo]["links"]}


# ---------------------------------------------------------------- AQM

def aqm_of(row: Row) -> tuple[str, float]:
    """(qdisc name for v3.queue / 'mix', pfifo limit ms)."""
    if row.aqm.startswith("pfifo"):
        return "pfifo", float(row.aqm[5:] or v3.PFIFO_MS)
    return row.aqm, v3.PFIFO_MS


def mix_map(topology: str) -> dict[str, str]:
    """AQM `mix`: root PIE, the other shaped egresses pfifo / CoDel alternating in depth order; PAR3 pfifo, CoDel, PIE."""
    links = sorted(TOPOS[topology]["links"], key=lambda x: x[3])
    if topology == "PAR3":
        return {name: q for (name, *_), q in zip(links, ("pfifo", "codel", "pie"))}
    out = {}
    for i, (name, *_rest) in enumerate(links):
        out[name] = "pie" if name == "root" else ("pfifo", "codel")[(i - 1) % 2]
    return out


def routers(t: v3.Topo, row: Row) -> dict:
    name, pfifo_ms = aqm_of(row)
    if name != "mix":
        return v3.aqm_routers(t, name, pfifo_ms)
    by_hop = {e.hop: mix_map(row.topology)[n] for n, e in t.egress.items() if e.shaped}
    unshaped = {e.hop for e in t.egress.values() if not e.shaped}
    out: dict[str, dict] = {}
    for r in t.routers:
        egress = {}
        for (a, b), cap in sorted(v3.egress_caps(t).items()):
            if a != r:
                continue
            if b.startswith(("tx-", "rx-")) or (a, b) in unshaped:
                egress[b] = {}
                continue
            egress[b] = v3.queue(by_hop.get((a, b), "pfifo"), cap, pfifo_ms)
        out[r] = {**v3.queue("pfifo", 100.0, pfifo_ms), "egress": egress}
    return out


# ---------------------------------------------------------------- events

def target_cycle(topology: str, rng: random.Random):
    """Shaped links, one depth after another (round robin over depths, round robin inside a depth)."""
    by_depth: dict[int, list[str]] = {}
    for name, _a, _z, depth, _u in TOPOS[topology]["links"]:
        by_depth.setdefault(depth, []).append(name)
    for names in by_depth.values():
        rng.shuffle(names)
    depths = sorted(by_depth)
    pos = {d: 0 for d in depths}
    k = 0
    while True:
        d = depths[k % len(depths)]
        yield by_depth[d][pos[d] % len(by_depth[d])]
        pos[d] += 1
        k += 1


def family_cells(family: str, rng: random.Random):
    """Endless stream of (make, span) for one family; make(st, tgt, t) adds the event."""
    def stream(base):
        while True:
            cells = list(base)
            rng.shuffle(cells)
            yield from cells
    if family == "surge":
        for u, d in stream([(u, d) for u in U3 for d in v3.D3]):
            yield (lambda st, tgt, t, u=u, d=d: st.surge(tgt, t, u, d, f"u={u} d={d}")), d
    elif family == "ramp":
        span = v3.RAMP_UP_S + v3.RAMP_HOLD_S
        for u in stream(U3):
            yield (lambda st, tgt, t, u=u: st.surge(tgt, t, u, span, f"u={u}", ramp=True)), span
    elif family == "tcp":
        for cc, n, d in stream([(cc, n, d) for cc in ("cubic", "bbr") for n in (2, 4) for d in (5.0, 10.0)]):
            yield (lambda st, tgt, t, cc=cc, n=n, d=d: st.tcp(tgt, t, n, cc, d, f"{cc} n={n} d={d}")), d
    elif family == "web":
        for u in stream(U3):
            yield (lambda st, tgt, t, u=u: st.shorttcp(tgt, t, u, 10.0, f"u={u}")), 10.0
    elif family == "persist":
        for u, d in stream([(u, d) for u in (1.1, 1.3) for d in (30.0, 60.0)]):
            yield (lambda st, tgt, t, u=u, d=d: st.surge(tgt, t, u, d, f"u={u} d={d}", kind="persist")), d
    else:
        raise ValueError(family)


def plan_events(t: v3.Topo, row: Row) -> tuple[list, list, float]:
    rng = random.Random(f"k8-{row.event}-{row.seed}")
    st = v4.Stim4(t, row.seed)
    end = row.duration - TAIL_S
    if row.event in ("surge", "ramp", "tcp", "web", "persist"):
        gap = FAMILY_GAP.get(row.event, GAP_S)
        targets = target_cycle(row.topology, rng)
        tt = WARMUP_S
        for make, span in family_cells(row.event, rng):
            if tt + span > end:
                break
            make(st, next(targets), tt)
            tt += span + rng.uniform(*gap)
    elif row.event in ("sjoin", "hjoin"):
        tgts = ("root",) if row.event == "sjoin" else HJOIN_TARGETS[row.topology]
        cells = [(u, x) for x in tgts for u in JOIN_U]
        tt, k = WARMUP_S, 0
        while True:
            if k % len(cells) == 0:
                rng.shuffle(cells)
            u, x = cells[k % len(cells)]
            if math.ceil(tt) + v3.JOIN_UP_S + v3.JOIN_HOLD_S + v3.JOIN_DOWN_S > end:
                break
            tt = st.join(x, tt, u, f"{x} u={u}") + rng.uniform(*GAP_S)
            k += 1
    elif row.event == "hchurn":
        links = [name for name, *_ in TOPOS[row.topology]["links"]]
        v3.indep(st, links, rng, duration=row.duration)
        sessions = churn_sessions(t)
        for sid, ss in sessions.items():
            for k, (on, off) in enumerate(ss):
                if not (k == 0 and on == 0):
                    st.events.append({"at_s": on, "type": "join", "subscriber": sid})
                if off is not None:
                    st.events.append({"at_s": off, "type": "leave", "subscriber": sid})
        for w in st.windows:
            w["expected"] = sorted(c for c in w["expected"]
                                   if any(a <= w["start"] and (b is None or b >= w["end"]) for a, b in sessions[c]))
    else:
        raise ValueError(row.event)
    st.events.sort(key=lambda e: e["at_s"])
    return st.events, v3.flag_concurrent(st.windows), row.duration


def loss_events(t: v3.Topo, row: Row) -> list[dict]:
    """Random loss on every client access link, both directions, from the stream start (T0) on (user 2026-12-21):
    lost handshake or request packets before T0 made a client miss the start (smoke retest, E-loss)."""
    if not row.loss_pct:
        return []
    return [{"at_s": 0.0, "type": "link", "from": c["from"], "to": c["to"], "direction": d, "loss_pct": row.loss_pct}
            for c in t.links if c["to"] in t.rates for d in ("forward", "reverse")]


def churn_sessions(t: v3.Topo) -> dict[str, list[tuple[float, float | None]]]:
    out = {}
    for c in sorted(t.rates):
        k = int(c[1:])
        out[c] = CHURN.get(k, [(0.0, None)])
    return out


# ---------------------------------------------------------------- checks

def violations(t: v3.Topo, row: Row) -> list[str]:
    out = []
    lim = FLOW_SHARE[1] if row.s >= 0.5 else FLOW_SHARE[0]
    shaped = t.bottlenecks()
    for e in shaped:
        if e.cap > MAX_LINK_MBPS:
            out.append(f"{e.name} {e.cap:g} Mb/s > {MAX_LINK_MBPS:g}")
        for c in e.clients:
            share = wire(t.rates[c]) / e.cap
            if share > lim + 1e-9:
                out.append(f"{c} {share:.1%} of {e.name} (> {lim:.0%})")
    total = sum(e.cap for e in shaped)
    if total > MAX_SUM_CAP_MBPS:
        out.append(f"summed shaped capacity {total:.0f} Mb/s > {MAX_SUM_CAP_MBPS:g}")
    return out


# ---------------------------------------------------------------- planning

def plan_run(row: Row, gen: Path, campaign: str, abr_pending: bool = False) -> v4.Planned:
    with k8_rules():
        t = build(row)
        events, windows, duration = plan_events(t, row)
        bg = v4.background4(t, row.bg, row.seed, duration)
        queues = routers(t, row)
    data = {"duration_s": duration,
            "link_defaults": {"forward": {"bandwidth_mbps": 100}, "reverse": {"bandwidth_mbps": 100}},
            "links": t.links, "routers": queues, "events": loss_events(t, row) + bg + events}
    gen.mkdir(parents=True, exist_ok=True)
    scen, topo = gen / f"{row.name}.yaml", gen / f"{row.name}-topology.yaml"
    scen.write_text(yaml.safe_dump(data, sort_keys=False))
    topo.write_text(yaml.safe_dump(t.topo, sort_keys=False))
    (gen / f"{row.name}-windows.json").write_text(json.dumps(windows, indent=1))
    bad = violations(t, row)
    qname, pfifo_ms = aqm_of(row)
    mix = mix_map(row.topology) if qname == "mix" else None
    meta = {"campaign": f"k8-{campaign}", "block": row.block, "id": row.id, "twin_of": row.twin_of or None,
            "type": row.event, "variant": row.id, "topology": row.topology.lower(),
            "topology_opts": {"clients": row.clients, "leaves": row.leaves}, "point": "custom",
            "aqm": row.aqm, "aqm_by_egress": mix, "cc": CC[row.cc], "cc_label": row.cc,
            "abr": row.abr, "abr_pending": abr_pending, "send_buffer_ms": SEND_BUFFER_MS,
            "rep": row.rep, "design_seed": row.design_seed or row.seed, "seed": row.seed, "video_seed": row.seed, "duration_s": duration,
            "s": row.s, "U": row.U, "bg_mode": row.bg, "pfifo_limit_ms": pfifo_ms, "stimulus": row.event,
            "path_profile": row.path, "jitter_ms": PATHS[row.path][1], "jitter_distribution": JITTER_DIST,
            "one_way_delay_ms": dict(zip(sorted(t.rates, key=list(t.rates).index), one_way_delays(row.path, row.clients, row.seed))),
            "loss_pct": row.loss_pct,
            "phase": "sync", "literature": False, "client_rates_kbps": dict(t.rates),
            "egress": {e.name: {"hop": f"{e.hop[0]}->{e.hop[1]}", "C_e_mbps": e.cap, "BG_e_mbps": e.bg,
                                "D_e_mbps": e.demand, "clients": e.clients, "shaped": e.shaped,
                                "s": v4._point_of(e, t)[0], "U": v4._point_of(e, t)[1],
                                "lifted": e.shaped and v4._point_of(e, t)[1] != row.U,
                                "depth": depth_of(row.topology).get(e.name),
                                "keyframe_peak_ref_ms": round(121 * v4._point_of(e, t)[0] * v4._point_of(e, t)[1], 1)
                                if e.shaped else None}
                       for e in t.egress.values()},
            "access_delay_ms": t.delays, "asv": {"key_spread_ms": v3.ASV_KEY_MS, "p_spread_ms": v3.ASV_P_MS},
            "constraint_violations": bad, "git": v3.git_commit(), "note": row.note,
            "subscriber_paths": {}, "phases_ms": {sid: sub.get("phase_ms", 0)
                                                  for sid, sub in t.topo["subscribers"].items()}}
    (gen / f"{row.name}-plan.json").write_text(json.dumps(meta, indent=1))
    cell = SimpleNamespace(block=row.block, variant=row.id, rtype=row.event, kind=row.topology.lower(), row=row)
    return v4.Planned(row.name, cell, row.aqm, row.rep, duration, scen, topo, bad)


# ---------------------------------------------------------------- run sets

def heaviest(rows: list[Row], k: int) -> list[Row]:
    def summed(r):
        with k8_rules():
            return sum(e.cap for e in build(r).bottlenecks())
    return sorted(rows, key=summed, reverse=True)[:k]


def short(row: Row, rid: str, duration: float, **kv) -> Row:
    d = dict(vars(row))
    d.update(id=rid, block="SMOKE", twin_of=row.id, duration=duration, **kv)
    return Row(**d)


def smoke_rows(which: str, rows: list[Row]) -> list[Row]:
    """Short runs that check one new part each (user starts them; no campaign)."""
    by = {r.id: r for r in rows}
    base = by["M001"]
    if which == "rate":    # HTB at high rates + host load: the heaviest designs, 240 s each
        return [short(r, f"G{i + 1}", 240.0) for i, r in enumerate(heaviest([r for r in rows if r.abr != "on"], 6))]
    if which == "cc":      # every CCA under real shaping: SPLIT2, 8 clients, surges, pfifo50, 180 s
        ref = next(r for r in rows if r.topology == "SPLIT2" and r.clients == 8)
        return [short(ref, f"CC-{cc}", 180.0, cc=cc, event="surge", aqm="pfifo50", path="D2-default", bg="cbr",
                      abr="off", loss_pct=0.0) for cc in CC]
    if which == "topo":    # every topology at 20 clients, calm-ish (one surge family), 120 s
        out = []
        for topo in TOPOS:
            r = next(x for x in rows if x.topology == topo and x.clients == 20 and x.block == "main")
            out.append(short(r, f"T-{topo}", 120.0, event="surge", aqm="pfifo50", abr="off", loss_pct=0.0))
        return out
    if which == "events":  # every event family, mix AQM, loss, join, churn on U4 / U3, 150 s
        ref = next(r for r in rows if r.topology == "U4" and r.clients == 12 and r.block == "main")
        out = [short(ref, f"E-{f}", 150.0, event=f, aqm="pfifo50", abr="off", loss_pct=0.0)
               for f in ("surge", "ramp", "tcp", "web", "persist")]
        out.append(short(ref, "E-mix", 150.0, event="surge", aqm="mix", abr="off", loss_pct=0.0))
        out.append(short(ref, "E-loss", 150.0, event="surge", aqm="pfifo50", abr="off", loss_pct=1.0))
        for j in ("J02", "J04", "J05"):
            out.append(short(by[j], f"E-{by[j].event}-{by[j].topology}", 480.0 if by[j].event == "hchurn" else 150.0))
        return out
    if which == "retest":  # 2026-12-21 fixes (tracer buffer, RED burst, 1 % loss) on the runs that showed the problems
        pick = {"topo": ("T-SPLIT2", "T-U3"), "events": ("E-tcp", "E-loss", "E-hchurn-PAR3"), "rate": ("G1", "G2")}
        return [r for set_, ids in pick.items() for r in smoke_rows(set_, rows) if r.id in ids]
    raise ValueError(which)


def repeated(rows: list[Row], reps: int) -> list[Row]:
    """Every row reps times, repetition-major (all of seed 1 first). Repetition k runs with the design seed + REP_SEED_STEP
    (k - 1): events, background, path shuffle and video noise change; the design (client rates included) does not.
    Twins (fq_codel / loss / abr) keep the seed of their main run in every repetition."""
    out = []
    for k in range(1, reps + 1):
        for r in rows:
            d = dict(vars(r))
            d.update(rep=k, design_seed=r.seed, seed=r.seed + REP_SEED_STEP * (k - 1))
            out.append(Row(**d))
    return out


def select(rows: list[Row], blocks: list[str], abr: str) -> tuple[list[Row], list[Row]]:
    keep = [r for r in rows if r.block in blocks]
    skipped = [r for r in keep if r.abr == "on" and abr == "skip"]
    return [r for r in keep if r not in skipped], skipped


# ---------------------------------------------------------------- output

def summary(plans: list[v4.Planned]) -> str:
    L = ["| run | topology | n | event | AQM | CCA | max link | summed cap | lifted | violations |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for p in plans:
        meta = json.loads((p.scenario.parent / f"{p.name}-plan.json").read_text())
        caps = [e["C_e_mbps"] for e in meta["egress"].values() if e["shaped"]]
        lifted = sum(1 for e in meta["egress"].values() if e.get("lifted"))
        r = p.cell.row
        L.append(f"| {p.name} | {r.topology} | {r.clients} | {r.event} | {r.aqm} | {r.cc} | {max(caps):.0f} | "
                 f"{sum(caps):.0f} | {lifted} | {'; '.join(p.violations) or 'ok'} |")
    return "\n".join(L)


def record(p, kdir: Path) -> list[str]:
    """Run p until its recording is sound, ATTEMPTS times at most; return the fault of each attempt ("" = sound).
    A faulty recording moves to <campaign>-failed_runs, so the campaign folder holds sound ones only and a later
    resume records the run again. Nothing is deleted."""
    faults = []
    for _ in range(ATTEMPTS):
        if not v4.run_one(p, kdir):
            faults.append("the run did not finish")
            continue
        faults.append(recording.fault(kdir / p.name))
        if not faults[-1]:
            break
        bad = kdir.with_name(f"{kdir.name}-failed_runs")
        bad.mkdir(exist_ok=True)
        dst = next(d for i in itertools.count(1) if not (d := bad / f"{p.name}__bad{i}").exists())
        (kdir / p.name).rename(dst)
        print(f"!! {p.name}: BAD RECORDING: {faults[-1]} -> {dst}", flush=True)
    return faults


def wait_for_memory() -> bool:
    """A run keeps its files in memory (quiclab/ram_files.py). Wait up to MEMORY_WAIT_S for enough of it, so a
    passing analysis does not end the campaign."""
    end = time.monotonic() + MEMORY_WAIT_S
    while ram_files.available_gb() < ram_files.MIN_AVAILABLE_GB:
        if time.monotonic() >= end:
            return False
        print(f"waiting: {ram_files.available_gb():.1f} GB memory available", flush=True)
        time.sleep(60)
    return True


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan-only", action="store_true")
    mode.add_argument("--run", action="store_true")
    ap.add_argument("--smoke", choices=("rate", "cc", "topo", "events", "retest"), help="a smoke set instead of the campaign")
    ap.add_argument("--blocks", default="main,fq_codel,loss,join,abr", help="campaign blocks (comma-separated)")
    ap.add_argument("--abr", choices=("skip", "off"), default="skip",
                    help="ABR-on rows: skip (default) or run without adaptation (marked abr_pending)")
    ap.add_argument("--only", default=None, help="comma-separated substrings of run names")
    ap.add_argument("--campaign", type=Path, help="campaign folder (resume); default .runs/<ts>_k8[-smoke-<set>]")
    ap.add_argument("--csv", type=Path, default=MATRIX_CSV)
    ap.add_argument("--max-runs", type=int, default=None, help="start at most this many runs, then stop (batches)")
    ap.add_argument("--reps", type=int, default=REPS, help=f"seeds per campaign run (default {REPS}); smoke sets use one")
    ap.add_argument("--rep", type=int, default=None, help="run only this seed repetition (1 or 2); same --campaign folder")
    a = ap.parse_args(argv)
    rows = load_rows(a.csv)
    tag = f"smoke-{a.smoke}" if a.smoke else "main"
    kdir = a.campaign or RUNS / f"{datetime.datetime.now():%Y-%m-%d_%H%M}_k8{'-' + tag if a.smoke else ''}"
    gen = kdir / "_gen"
    if a.smoke:
        sel, skipped = smoke_rows(a.smoke, rows), []
    else:
        sel, skipped = select(rows, a.blocks.split(","), a.abr)
        sel = repeated(sel, a.reps)
        if a.rep is not None:   # one seed at a time (user 2026-12-21: all scenarios with seed 1, then seed 2)
            sel = [r for r in sel if r.rep == a.rep]
    if a.only:
        sel = [r for r in sel if any(x in r.name for x in a.only.split(","))]
    plans = [plan_run(r, gen, tag, abr_pending=(r.abr == "on")) for r in sel]
    for p in plans:
        v3.validate(p)
    bad = [f"{p.name}: {'; '.join(p.violations)}" for p in plans if p.violations]
    hours = sum(p.duration for p in plans) / 3600
    head = (f"# K8 {tag}: {len(plans)} runs, {hours:.2f} h emulated (~{hours * 1.1:.1f} h wall)\n\n"
            f"Skipped (ABR on, not implemented): {len(skipped)}. Constraint violations: {len(bad)}.\n")
    if a.plan_only:
        print(head)
        print(summary(plans))
        for x in bad:
            print("VIOLATION", x)
        return 2 if bad else 0
    if bad:
        print("constraint violations:\n" + "\n".join(bad))
        return 2
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "plan.md").write_text(head + "\n" + summary(plans) + "\n")
    v3.manifest_update(kdir, campaign=f"k8-{tag}", planned_hours=round(hours, 2),
                       skipped_abr=[r.id for r in skipped], started=datetime.datetime.now().isoformat(timespec="seconds"),
                       git=v3.git_commit(), host=v3.cpu_governor())
    from quiclab.runtime import run_finished
    started = in_a_row = 0
    failed = []
    for p in plans:
        if run_finished(kdir / p.name):
            continue
        if a.max_runs is not None and started >= a.max_runs:
            print(f"batch limit {a.max_runs} reached; resume with the same --campaign", flush=True)
            v3.manifest_update(kdir, stopped=f"batch limit {a.max_runs}")
            return 0
        free_gb = shutil.disk_usage(kdir).free / 1e9
        if free_gb < DISK_STOP_GB:
            print(f"STOP: {free_gb:.1f} GB free < {DISK_STOP_GB} GB; nothing deleted. Free space, then resume.",
                  flush=True)
            v3.manifest_update(kdir, stopped=f"disk {free_gb:.1f} GB free before {p.name}")
            return 4
        if free_gb < DISK_WARN_GB:
            print(f"WARNING: {free_gb:.1f} GB free (< {DISK_WARN_GB} GB)", flush=True)
        if not wait_for_memory():
            print(f"STOP: less than {ram_files.MIN_AVAILABLE_GB} GB memory available for {MEMORY_WAIT_S // 60} min "
                  f"before {p.name}. Stop other work, then resume.", flush=True)
            v3.manifest_update(kdir, stopped=f"memory low before {p.name}")
            return 5
        started += 1
        if a.smoke:
            ok = v4.run_one(p, kdir)
        else:
            faults = record(p, kdir)
            ok = not faults[-1]
            for f in faults:
                in_a_row = in_a_row + 1 if f else 0
        if ok:   # the container has no pyarrow: its traces arrive as CSV; convert after the run's checks (lossless)
            from quiclab import router_trace as rt
            c = rt.compact_traces(kdir / p.name)
            print(f"   traces: {c['converted']} -> Parquet, {c['bytes_csv'] / 1e6:.0f} -> {c['bytes_parquet'] / 1e6:.0f} MB"
                  + (f"; {'; '.join(c['errors'])}" if c["errors"] else ""), flush=True)
        v3.manifest_update(kdir, runs={p.name: "done" if ok else "failed" if a.smoke else f"failed: {faults[-1]}"})
        if not ok:
            failed.append(p.name)
        if in_a_row >= STOP_AFTER:
            print(f"STOP: {in_a_row} bad recordings in a row, the last: {faults[-1]}. Something is wrong with the host; "
                  "find the cause, then resume.", flush=True)
            v3.manifest_update(kdir, stopped=f"{in_a_row} bad recordings in a row at {p.name}")
            return 6
    if failed:
        print(f"{len(failed)} run(s) without a sound recording, resume to try again: {', '.join(failed)}", flush=True)
    v3.manifest_update(kdir, finished=datetime.datetime.now().isoformat(timespec="seconds"))
    if a.smoke:
        try:
            verdict, text = v4.gate_verdict([kdir / p.name for p in plans], smoke=True)
        except Exception as e:  # noqa: BLE001  (never lose the set's report to one broken run)
            verdict, text = False, f"# Smoke: FAIL\n\nReport could not be built: {e!r}\n"
        (kdir / "smoke-report.md").write_text(text)
        print(f"smoke {a.smoke}: {'PASS' if verdict else 'FAIL'} -> {kdir / 'smoke-report.md'}")
        return 0 if verdict else 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
