"""Building blocks of the K8 plans: link sizing, topology, queues, background traffic, events, and starting one run.

Collected 2026-12-25 from the older suites v3 and v4 (in git at `6ddd358`, scripts/v3_suite.py and scripts/v4_suite.py);
only what K8 uses. Values marked (S) come from the design, (M) were measured, (T) are technical choices.
"""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RUNS = ROOT / ".runs"

# ---------------------------------------------------------------- constants

WIRE = 1.03                                  # (S) video wire rate / rendition rate
UDP_WIRE = (1200 + 20 + 8 + 14) / 1200       # (M) tc bytes per UDP payload byte: IP + UDP + Ethernet header
TCP_WIRE = (1448 + 52 + 14) / 1448           # (M) tc bytes per TCP goodput byte (MSS 1448, timestamps)
FLOW_MBPS = 2.5                              # (S) size of one background, surge or on-off flow
MAX_FLOWS = 200                              # (T) flows per traffic event (schema limit 256): above 500 Mb/s they grow
PKT_BITS = 12000                             # (S) 1500 B packets
PFIFO_MS, PFIFO_MIN_PKTS = 150.0, 20         # (S, user 2026-12-25) the only pfifo setting
RED_MIN_MS, RED_MAX_MS, RED_LIMIT_MS = 15.0, 45.0, 150.0     # (S)
AQM_LIMIT_MS, AQM_MIN_PKTS = RED_LIMIT_MS, 1000              # (S, user 2026-12-25) hard limit of the PIE / CoDel queue
U3, D3 = (1.05, 1.15, 1.3), (2.0, 5.0, 10.0)                 # (S) event load and duration levels
WARMUP_S, GAP_S, TAIL_S = 15.0, (10.0, 15.0), 10.0           # (S)
FEED_MS, FEED_MBPS = 5.0, 1000.0             # (S) publisher -> first router
CTRL_KBPS, CTRL_MBPS, CTRL_MS = 2500, 50.0, 20.0             # (S) sub-ctrl
UNSHAPED_MBPS = 10000.0                      # (T) unshaped / source / sink links: never the bottleneck
BG_RTT_MS = (20.0, 50.0)                     # (S, user 2026-12-25) base RTT of a background path; without it TCP reacts within 1 ms
RAMP_UP_S, RAMP_HOLD_S, RAMP_STEP_S = 5.0, 5.0, 0.5          # (S)
JOIN_UP_S, JOIN_HOLD_S, JOIN_DOWN_S = 15.0, 15.0, 10.0       # (S)
ASV_KEY_MS, ASV_P_MS = 5.85, 1.16            # (M) median emission time of a 5000 kb/s keyframe / P-frame
INDEP_MEAN_S, INDEP_MIN_S = 15.0, 5.0        # (S)
PERSIST_CALM_S = 30.0                        # (S) calm gap after a persistent event
PPBP_BURST_MBPS, PPBP_MEAN_BURST_S, PPBP_HURST = 2.0, 0.5, 0.8   # (T)
MIX_SHARES = {"tcp": 0.5, "onoff": 0.3, "cbr": 0.2}          # (S)
MIX_ON_S, MIX_OFF_S = 2.0, 2.0               # (S)
ONOFF_MEAN_S = 1.0                           # (S) mean on and off time of the on-off UDP sources
SALVO_N, SALVO_MEAN_B, SALVO_SHAPE, SALVO_SPREAD_S = 10, 500e3, 1.5, 2.0   # (S) short TCP flows per salvo
SALVO_MAX_B, SALVO_TAIL_S, SALVO_CC = 20_000_000, 10.0, "cubic"            # (T)


def ms_to_pkts(mbps: float, ms: float) -> int:
    return math.ceil(mbps * 1e6 * ms / 1000 / PKT_BITS)


def wire(kbps: float) -> float:
    return kbps / 1000 * WIRE


def size_link(demand: float, s: float, U: float) -> tuple[float, float]:
    """(capacity, background) for a video demand, a video share s of the calm traffic and a calm load U"""
    return round(demand / (s * U), 2), round(demand * (1 - s) / s, 3)


# ---------------------------------------------------------------- topology

@dataclass
class Egress:
    name: str
    hop: tuple[str, str]
    clients: list[str]
    demand: float                 # video demand, router Mb/s
    cap: float
    bg: float                     # background, router Mb/s
    shaped: bool = True           # False: unshaped, no AQM
    s: float | None = None        # this egress's own video share and calm load (None: the run's)
    U: float | None = None

    @property
    def route(self) -> str:
        return f"bg-{self.name}"


@dataclass
class Topo:
    """The topology YAML (as a dict), the scenario's links and the sizing of every egress."""
    s: float
    U: float
    rates: dict[str, int]         # client -> kb/s, without sub-ctrl
    egress: dict[str, Egress]
    topo: dict
    links: list[dict]
    routers: list[str]
    delays: dict[str, float]      # client -> one-way access delay

    def bottlenecks(self) -> list[Egress]:
        return [e for e in self.egress.values() if e.shaped]

    def point(self, e: Egress) -> tuple[float, float]:
        return (self.s if e.s is None else e.s), (self.U if e.U is None else e.U)


@dataclass
class Builder:
    """Topology and scenario links; nodes are added as the tree is described."""
    cc: str
    seed: int
    s: float
    U: float
    rates: dict[str, int] = field(default_factory=dict)
    egress: dict[str, Egress] = field(default_factory=dict)
    subs: dict[str, dict] = field(default_factory=dict)
    routers: list[str] = field(default_factory=list)
    switches: list[str] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)          # topology wiring
    cond: list[dict] = field(default_factory=list)           # scenario links
    ends: list[str] = field(default_factory=list)            # egresses with their own traffic source and sink
    routes: dict[str, dict] = field(default_factory=dict)
    delays: dict[str, float] = field(default_factory=dict)

    def link(self, a: str, b: str, fwd: dict, rev: dict | None = None) -> None:
        self.links.append({"from": a, "to": b})
        self.cond.append({"from": a, "to": b, "forward": fwd, **({"reverse": rev} if rev else {})})

    def feed(self, first: str) -> None:
        self.link("pub", first, {"bandwidth_mbps": FEED_MBPS, "delay_ms": FEED_MS}, {"delay_ms": FEED_MS})
        self.subs["sub-ctrl"] = {"connects_to": "pub", "rate_kbps": CTRL_KBPS}
        self.link(first, "sub-ctrl", {"bandwidth_mbps": CTRL_MBPS, "delay_ms": CTRL_MS}, {"delay_ms": CTRL_MS})

    def clients(self, up: str, rates: dict[str, int], delays: list[float]) -> None:
        for (sid, kbps), d in zip(rates.items(), delays, strict=True):
            self.delays[sid] = d
            self.subs[sid] = {"connects_to": "pub", "rate_kbps": kbps, "phase_ms": 0}
            self.link(up, sid, {"delay_ms": d}, {"delay_ms": d})

    def unshaped(self, name: str, a: str, b: str, clients: list[str]) -> None:
        demand = round(sum(wire(self.rates[c]) for c in clients), 4)
        self.egress[name] = Egress(name, (a, b), clients, demand, UNSHAPED_MBPS, 0.0, False)
        self.link(a, b, {"bandwidth_mbps": UNSHAPED_MBPS})

    def bottleneck(self, e: Egress) -> None:
        """A shaped egress with its own source and sink: the path of its background and of its events. Its base RTT is
        drawn from BG_RTT_MS and sits on the two hosts, half on the data and half on the ACKs: a router egress with
        netem could not be packet-traced."""
        (a, b), name = e.hop, e.name
        self.egress[name] = e
        self.link(a, b, {"bandwidth_mbps": e.cap})
        full = {"bandwidth_mbps": UNSHAPED_MBPS}
        half = {**full, "delay_ms": round(random.Random(f"bg-rtt-{self.seed}-{name}").uniform(*BG_RTT_MS) / 2, 2)}
        self.link(f"tx-{name}", a, dict(half), dict(full))
        self.link(b, f"rx-{name}", dict(full), dict(half))
        self.ends.append(name)
        self.routes[e.route] = {"path": [f"tx-{name}", a, b, f"rx-{name}"]}

    def topology(self) -> Topo:
        topo = {"publishers": {"pub": {"cc_algo": self.cc, "fps": 30, "ip_ratio": 4.0, "seed": self.seed}},
                "subscribers": self.subs,
                "routers": {r: {"queue_metrics": {"enabled": True, "interval_ms": 25, "queue_interval_ms": 5}}
                            for r in self.routers},
                "switches": {s: {} for s in self.switches}, "links": self.links,
                "traffic": {"senders": [{"id": f"tx-{x}"} for x in self.ends],
                            "receivers": [{"id": f"rx-{x}"} for x in self.ends], "routes": self.routes}}
        return Topo(self.s, self.U, self.rates, self.egress, topo, self.cond, self.routers, self.delays)


# ---------------------------------------------------------------- queues

def egress_caps(t: Topo) -> dict[tuple[str, str], float]:
    """Capacity of every router egress (link_defaults 100 Mb/s where none is set)."""
    caps = {}
    for c in t.links:
        a, b = c["from"], c["to"]
        caps[(a, b)] = c["forward"].get("bandwidth_mbps", 100.0)
        caps[(b, a)] = c.get("reverse", {}).get("bandwidth_mbps", 100.0)
    return {h: v for h, v in caps.items() if h[0] in t.routers}


def queue(aqm: str, cap: float) -> dict:
    """The PIE / CoDel limit grows with the link: AQM_LIMIT_MS of queue, at least the kernel's 1000 packets. The fixed
    1000 packets are 12 ms at 981 Mb/s, so on fast links the queue was full (tail drop) before the AQM could act
    (measured 2026-12-25: full 11 % of the run above 400 Mb/s)."""
    if aqm == "pfifo":
        return {"aqm": "pfifo", "queue_limit_packets": max(PFIFO_MIN_PKTS, ms_to_pkts(cap, PFIFO_MS))}
    if aqm in ("codel", "pie"):
        return {"aqm": aqm, "ecn": False, "queue_limit_packets": max(AQM_MIN_PKTS, ms_to_pkts(cap, AQM_LIMIT_MS))}
    if aqm == "fq_codel":
        return {"aqm": aqm, "ecn": False}            # kernel default limit
    if aqm == "red":
        return {"aqm": "red", "ecn": False, "queue_limit_packets": ms_to_pkts(cap, RED_LIMIT_MS),
                "red_min_bytes": round(cap * 1e6 * RED_MIN_MS / 1000 / 8),
                "red_max_bytes": round(cap * 1e6 * RED_MAX_MS / 1000 / 8)}
    raise ValueError(aqm)


def router_queues(t: Topo, aqm_at, base: str) -> dict:
    """Scenario `routers:`: every router egress with its own queue, named by aqm_at(hop). Source, sink and unshaped
    egresses carry none. `base` is the router-level default."""
    unshaped = {e.hop for e in t.egress.values() if not e.shaped}
    caps = sorted(egress_caps(t).items())
    return {r: {**queue(base, 100.0),
                "egress": {b: {} if b.startswith(("tx-", "rx-")) or (a, b) in unshaped
                           else queue(aqm_at((a, b)), cap) for (a, b), cap in caps if a == r}}
            for r in t.routers}


# ---------------------------------------------------------------- background traffic

def flow_mbps(router_mbps: float) -> float:
    return max(FLOW_MBPS, router_mbps / MAX_FLOWS)


def cbr(eid: str, route: str, router_mbps: float, duration: float, seed: int) -> dict:
    """Equal Poisson flows."""
    n = max(4, round(router_mbps / flow_mbps(router_mbps)))
    return {"at_s": 0, "type": "bg", "id": eid, "route": route, "duration_s": duration,
            "rate_mbps": round(router_mbps / UDP_WIRE, 4), "process": "poisson", "flow_weights": [1.0] * n,
            "seed": seed}


def bursty(e: Egress, duration: float, seed: int) -> list[dict]:
    return [{"at_s": 0, "type": "ppbp", "id": f"bg-{e.name}", "route": e.route, "duration_s": duration,
             "mean_mbps": round(e.bg / UDP_WIRE, 3), "burst_mbps": PPBP_BURST_MBPS,
             "mean_burst_s": PPBP_MEAN_BURST_S, "hurst": PPBP_HURST, "seed": seed}]


def mixed(e: Egress, duration: float, seed: int) -> list[dict]:
    """Half rate-limited TCP (half CUBIC, half BBR), the rest on-off TCP and cbr (MIX_SHARES)."""
    def tcp(eid: str, k: int, mbps: float, **more) -> dict:
        return {"at_s": 0, "type": "bg", "id": eid, "route": e.route, "duration_s": duration,
                "rate_mbps": round(mbps / TCP_WIRE, 3), "process": "tcp", "cc": "cubic" if k % 2 == 0 else "bbr", **more}
    rng = random.Random(seed)
    steady, onoff = MIX_SHARES["tcp"] * e.bg, MIX_SHARES["onoff"] * e.bg
    n, m = max(2, 2 * round(steady / FLOW_MBPS / 2)), max(1, round(onoff / FLOW_MBPS))
    return [*(tcp(f"bg-{e.name}-t{k}", k, steady / n) for k in range(n)),
            *(tcp(f"bg-{e.name}-o{k}", k, onoff / m, on_s=MIX_ON_S, off_s=MIX_OFF_S,
                  phase_s=round(rng.uniform(0, MIX_ON_S + MIX_OFF_S), 3)) for k in range(m)),
            cbr(f"bg-{e.name}-c", e.route, MIX_SHARES["cbr"] * e.bg, duration, seed)]


def onoff(e: Egress, i: int, duration: float, seed: int) -> list[dict]:
    """UDP sources with exponential on and off times. The on rate is scaled to the realised on-time, so the mean of
    each source is exact."""
    events = []
    n = max(4, round(e.bg / FLOW_MBPS))
    mean = e.bg / n
    for k in range(n):
        rng = random.Random(f"v4-onoff-{seed}-{e.name}-{k}")
        periods, tt, on = [], 0.0, rng.random() < 0.5
        while tt < duration:
            span = rng.expovariate(1 / ONOFF_MEAN_S)
            if on:
                a, d = round(tt, 4), round(min(span, duration - tt), 4)
                if d > 1e-3:
                    periods.append([a, d])
            tt += span
            on = not on
        if periods:
            on_time = sum(d for _, d in periods)
            events.append({"at_s": 0, "type": "bg", "id": f"bg-{e.name}-n{k}", "route": e.route,
                           "duration_s": duration, "rate_mbps": round(mean * duration / on_time / UDP_WIRE, 4),
                           "process": "poisson", "flow_weights": [1.0], "seed": seed * 1000 + i * 50 + k,
                           "periods": periods})
    return events


def background(t: Topo, mode: str, seed: int, duration: float) -> list[dict]:
    out = []
    for i, e in enumerate(t.bottlenecks()):
        if e.bg <= 0:
            continue
        own = seed * 1000 + i
        if mode == "cbr":
            out.append(cbr(f"bg-{e.name}", e.route, e.bg, duration, own))
        elif mode == "bursty":
            out += bursty(e, duration, own)
        elif mode == "mix":
            out += mixed(e, duration, own)
        elif mode == "onoff":
            out += onoff(e, i, duration, seed)
        else:
            raise ValueError(mode)
    return out


# ---------------------------------------------------------------- events

def surge_weights(router_mbps: float) -> list[float]:
    """Flows of flow_mbps, the last one fractional."""
    f = flow_mbps(router_mbps)
    n = int(router_mbps // f)
    rest = round(router_mbps - n * f, 4)
    return [f] * n + ([rest] if rest > 1e-3 else []) or [1.0]


class Events:
    """The events of one run and their planned windows. A window is the plan, not proof of congestion."""

    def __init__(self, t: Topo, seed: int):
        self.t, self.seed, self.n = t, seed, 0
        self.events: list[dict] = []
        self.windows: list[dict] = []

    def _id(self, kind: str, tgt: str) -> str:
        self.n += 1
        return f"{kind}{self.n}-{tgt}"

    def _target(self, tgt: str, u: float) -> tuple[Egress, float]:
        """The egress and the extra load (router Mb/s) that lifts it from its calm load to u"""
        e = self.t.egress[tgt]
        return e, (u - self.t.point(e)[1]) * e.cap

    def _window(self, start: float, d: float, kind: str, e: Egress, cell: str, stimulus_type: str, **extra) -> None:
        self.windows.append({"start": round(start, 3), "end": round(start + d, 3), "kind": kind, "target": e.name,
                             "cell": cell, "expected": sorted(e.clients), "stimulus_type": stimulus_type,
                             "concurrent": False, "hop": f"{e.hop[0]}->{e.hop[1]}", "d": d, **extra})

    def surge(self, tgt: str, at: float, u: float, d: float, cell: str, kind: str = "surge") -> None:
        """kind: surge, ramp (rises over RAMP_UP_S) or persist"""
        e, add = self._target(tgt, u)
        ramp = kind == "ramp"
        self.events.append({"at_s": round(at, 3), "type": "bursts", "id": self._id(kind, tgt), "route": e.route,
                            "process": "poisson", "flow_weights": surge_weights(add),
                            "seed": self.seed * 100000 + self.n,
                            "bursts": [{"start_s": 0, "duration_s": d, "rate_mbps": round(add / UDP_WIRE, 4)}],
                            "label": f"{kind} u={u} d={d} {tgt}",
                            **({"ramp_up_s": RAMP_UP_S, "ramp_step_s": RAMP_STEP_S} if ramp else {})})
        self._window(at, d, kind, e, cell, "ramp" if ramp else "surge", u=u, extra_mbps=round(add, 3))

    def tcp(self, tgt: str, at: float, n: int, cc: str, d: float, cell: str) -> None:
        e = self.t.egress[tgt]
        self.events.append({"at_s": round(at, 3), "type": "flow", "kind": "tcp", "id": self._id("tcp", tgt),
                            "route": e.route, "duration_s": d, "cc": cc, "parallel": n,
                            "label": f"tcp n={n} cc={cc} d={d} {tgt}"})
        self._window(at, d, "tcp", e, cell, "tcp", u=None, tcp_flows=n, cc=cc)

    def join(self, tgt: str, at: float, u: float, cell: str) -> float:
        """Joining viewers as one aggregate synchronised video source, from the next GOP boundary; returns the end."""
        e, add = self._target(tgt, u)
        at = float(math.ceil(at))
        d = JOIN_UP_S + JOIN_HOLD_S + JOIN_DOWN_S
        self.events.append({"at_s": at, "type": "bursts", "id": self._id("join", tgt), "route": e.route,
                            "process": "asv", "asv": {"rendition_kbps": 5000, "key_spread_ms": ASV_KEY_MS,
                                                      "p_spread_ms": ASV_P_MS},
                            "ramp_up_s": JOIN_UP_S, "ramp_down_s": JOIN_DOWN_S, "ramp_step_s": 1.0,
                            "bursts": [{"start_s": 0, "duration_s": d, "rate_mbps": round(add / UDP_WIRE, 4)}],
                            "label": f"join u={u} d={d:g} {tgt}"})
        self._window(at, d, "join", e, cell, "join", u=u, extra_mbps=round(add, 3))
        return at + d

    def web(self, tgt: str, at: float, u: float, d: float, cell: str) -> None:
        """Salvos of SALVO_N short TCP flows (Pareto sizes, starts uniform over SALVO_SPREAD_S), repeated until their
        bytes reach the mean extra load over d; salvo starts evenly spaced over [0, d - spread]."""
        e, add = self._target(tgt, u)
        target = add * 1e6 / 8 * d / TCP_WIRE        # goodput bytes over d
        rng = random.Random(f"v4-salvo-{self.seed}-{self.n}")
        xm = SALVO_MEAN_B * (SALVO_SHAPE - 1) / SALVO_SHAPE
        salvos, total = [], 0.0
        while total < target:
            sizes = [min(SALVO_MAX_B, max(1, int(xm * rng.paretovariate(SALVO_SHAPE)))) for _ in range(SALVO_N)]
            offs = [rng.uniform(0, SALVO_SPREAD_S) for _ in range(SALVO_N)]
            salvos.append(list(zip(offs, sizes)))
            total += sum(sizes)
        span = max(0.0, d - SALVO_SPREAD_S)
        flows = []
        for j, salvo in enumerate(salvos):
            t0 = span * j / (len(salvos) - 1) if len(salvos) > 1 else 0.0
            flows += [{"start_s": round(t0 + off, 4), "bytes": size} for off, size in salvo]
        flows.sort(key=lambda f: f["start_s"])
        self.events.append({"at_s": round(at, 3), "type": "salvo", "id": self._id("salvo", tgt), "route": e.route,
                            "duration_s": d + SALVO_TAIL_S, "flows": flows, "cc": SALVO_CC,
                            "label": f"shorttcp u={u} d={d} {tgt}"})
        self._window(at, d, "shorttcp", e, cell, "shorttcp", u=u, extra_mbps=round(add, 3), salvos=len(salvos),
                     flows=len(flows), planned_bytes=int(total))

    def independent(self, targets: list[str], rng: random.Random, duration: float) -> None:
        """Surges on every target at its own random times."""
        for tgt in targets:
            t = WARMUP_S + max(INDEP_MIN_S, rng.expovariate(1 / INDEP_MEAN_S))
            while True:
                u, d = rng.choice(U3), rng.choice(D3)
                if t + d > duration - TAIL_S:
                    break
                self.surge(tgt, t, u, d, tgt)
                t += d + max(INDEP_MIN_S, rng.expovariate(1 / INDEP_MEAN_S))

    def flagged_windows(self) -> list[dict]:
        """The windows in time order, those that overlap an event on another egress marked `concurrent`."""
        for w in self.windows:
            w["concurrent"] = any(v is not w and v["target"] != w["target"] and v["start"] - 1.0 <= w["end"]
                                  and w["start"] - 1.0 <= v["end"] for v in self.windows)
        return sorted(self.windows, key=lambda w: (w["start"], w["target"]))


# ---------------------------------------------------------------- one planned run

@dataclass
class Planned:
    name: str
    row: object
    duration: float
    scenario: Path
    topology: Path
    violations: list[str]


def validate(p: Planned) -> None:
    from quiclab.config.scenario import load_scenario
    from quiclab.config.schema import load_topology
    load_scenario(p.scenario, load_topology(p.topology))


def git_commit() -> str:
    out = subprocess.run(["git", "-C", str(ROOT), "describe", "--always", "--dirty"], capture_output=True, text=True)
    return out.stdout.strip() or "unknown"


def cpu_governor() -> list[str]:
    govs = {p.read_text().strip() for p in Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/scaling_governor")}
    return sorted(govs) or ["unavailable"]


def run_one(p: Planned, kdir: Path) -> bool:
    """Record p with quiclab; its plan and planned windows go into the run folder."""
    from quiclab.runtime import remove_partial_run, run_finished
    run_dir = kdir / p.name
    if run_finished(run_dir):
        return True
    remove_partial_run(run_dir)
    print(f"== {p.name} ({p.duration:.0f} s)", flush=True)
    status = subprocess.run([sys.executable, "-m", "quiclab", "--runs-dir", str(kdir), "run", "-c", str(p.topology),
                             "-s", str(p.scenario), "--run-id", p.name], cwd=ROOT,
                            env={**os.environ, "QUICLAB_GTQ_LOGGING": "1"})
    if status.returncode != 0:
        print(f"!! {p.name} failed ({status.returncode})", flush=True)
        return False
    shutil.copy(kdir / "_gen" / f"{p.name}-windows.json", run_dir / "windows.json")
    shutil.copy(kdir / "_gen" / f"{p.name}-plan.json", run_dir / "v3-plan.json")   # the name the simulator reads
    return True


def manifest_update(kdir: Path, **kv) -> None:
    path = kdir / "manifest.json"
    m = json.loads(path.read_text()) if path.exists() else {"runs": {}}
    m["runs"].update(kv.pop("runs", {}))
    path.write_text(json.dumps({**m, **kv}, indent=1) + "\n")
