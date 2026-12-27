"""What the scenarios of the campaign are built from (docs/design/scenarios.md, sections 3 and 4): links with their queues and background
traffic, clients, and the events that congest a link. Used by experiments/emulation.py and experiments/simulation.py.

    pub - r0 ==region==> r1 ==leaf==> r1-4 - 4 clients             ==  has a rate and a queue, and no delay
                                                                   -   has the client's delay, jitter and loss, and no rate
Load of a link: calm = background + video at top quality = 60 % of the capacity. In an event, traffic is added until background +
video at the LOWEST quality (the floor load) reaches 110 or 120 %, so that the link stays congested when every client has lowered its bitrate.
Every client adapts its bitrate (docs/design/abr.md) and starts at its top quality. With fixed quality (Net.abr) the events are heavier than that.
"""
from __future__ import annotations

import math
import random
from collections import Counter

from quiclab.campaign import Plan

LOW, MIDDLE, TOP, SCREEN = 800, 2000, 5000, 10000        # the video ladder, kb/s; SCREEN: some large screens, never in the simulation
NEAR_MS, FAR_MS = (8, 15, 25, 40), (40, 60, 80, 100)     # one way
CROSS_RTT_MS = (20, 30, 40, 50)                          # of the background traffic
VIDEO_WIRE, UDP_WIRE, TCP_WIRE = 1.05, 1.035, 1514 / 1448     # bytes on the wire per payload byte
CALM = 0.6
SLOT_S = {"A": 10, "B": 15, "C": 35, "D": 15}            # the slots of a round and how long they are; congestions are planned in slots
ROUNDS, FIRST_S, GAP_S = 3, 20, 25                       # rounds of a run, its first slot, and at least so long between two slots
MOVE_S = 3                                               # each repetition starts every slot 0-3 s later
STAGGER_S = (0, 2, 4)                                    # slot C: the links start one after another and stop together
UDP_FLOWS = 10                                           # UDP flows of one source
AQMS = ("pfifo", "codel", "fq_codel", "pie", "red")
# Calm background "mixed": shares of paced on/off TCP, short web transfers and steady UDP
TCP_SHARE, WEB_SHARE = 0.80, 0.15
ON_S = OFF_S = 2.0
PACED_MBPS, PACED_MAX = 2.5, 12                          # size of one paced TCP flow, and at most so many per link
WEB_FLOWS = 2000                                         # at most so many transfers in one process
WEB_FROM_S, WEB_MEAN_B, WEB_SHAPE, WEB_MAX_B = 15, 500e3, 1.5, 3e6     # Pareto sizes, cut at 3 MB
# Events: (floor load reached with UDP, Mb/s of capacity per greedy TCP flow); 0 = none of it
RECIPES = {"UDP120": (1.2, 0), "MIX": (1.1, 12), "TCP": (0, 3), "MANY": (0, 0.6)}


def packets(mbps: float, ms: float) -> int:
    return max(10, round(mbps * 1e6 / 8 * ms / 1000 / 1500))


def queue(aqm: str, mbps: float) -> dict:
    """The approved settings (scenarios.md, section 4)"""
    if aqm == "pfifo":
        return {"aqm": aqm, "queue_limit_packets": packets(mbps, 150)}
    if aqm == "fq_codel":
        return {"aqm": aqm, "ecn": False}                # the kernel's limit, 10240 packets
    if aqm == "red":
        return {"aqm": aqm, "queue_limit_packets": packets(mbps, 200), "ecn": False,
                "red_min_bytes": round(mbps * 1e6 / 8 * 0.030), "red_max_bytes": round(mbps * 1e6 / 8 * 0.100)}
    return {"aqm": aqm, "queue_limit_packets": max(1000, packets(mbps, 150)), "ecn": False}


def wire(kbps) -> float:
    """Mb/s on the wire of these videos"""
    return sum(kbps) / 1000 * VIDEO_WIRE


def timeline(rounds: int = ROUNDS, lengths: dict[str, float] | None = None, first: float = FIRST_S) -> dict[str, tuple[float, float]]:
    """A1, B1, ... then A2, B2, ...: name -> (start, end), before the moves of the repetition"""
    out, at = {}, first
    for n in range(1, rounds + 1):
        for x, seconds in (lengths or SLOT_S).items():
            out[f"{x}{n}"] = (at, at + seconds)
            at += seconds + GAP_S + MOVE_S
    return out


def turned(links: tuple[str, ...], among: tuple[str, ...], n: int) -> tuple[str, ...]:
    """The links of round n: each moved n - 1 places on in `among`, so that every round congests other groups"""
    return tuple(among[(among.index(x) + n - 1) % len(among)] for x in links)


def moved(slots: dict[str, tuple[float, float]], seed: int) -> dict[str, tuple[float, float]]:
    """The slots of one repetition. The same moves in every scenario, so that only the scenario differs"""
    move = random.Random(f"slots-{seed}")
    return {k: (a + m, b + m) for k, (a, b) in slots.items() for m in [round(move.uniform(0, MOVE_S), 3)]}


class Net:
    """One run. A limited link is named after its lower end."""

    def __init__(self, name: str, seed: int, simulator: tuple[str, ...] | None = None, slots: dict | None = None, duration: float | None = None):
        slots = slots or timeline()
        self.name, self.seed, self.simulator = name, seed, simulator
        self.duration = duration or math.ceil((max(b for _, b in slots.values()) + GAP_S) / 5) * 5
        self.top: dict[str, int] = {}                    # client -> its top quality, kb/s
        self.delay: dict[str, float] = {}                # client -> one way, ms
        self.router: dict[str, str] = {}                 # client -> the router it is connected to
        self.cc: dict[str, str] = {}                     # client -> its controller, bbr3 if not given
        self.phase: dict[str, int] = {}                  # client -> its keyframe moment within the second, ms
        self.access: dict[str, dict] = {}                # client -> jitter and loss of its last link
        self.server: dict = {}                           # more settings of every server
        self.abr = "full"                                # bitrate adaptation of all clients, or "fixed"
        self.ends: dict[str, tuple[str, str]] = {}       # limited link -> (from, to)
        self.members: dict[str, list[str]] = {}          # limited link -> the clients behind it
        self.mbps: dict[str, float] = {}
        self.aqm: dict[str, str] = {}
        self.events: list[dict] = []
        self.expect: list[dict] = []
        self.open: list[dict] = []                       # events without a planned answer
        self.slots = moved(slots, seed)

    def link(self, name: str, a: str, members: list[str], mbps: float, aqm: str = "pfifo") -> None:
        """A limited link a -> name"""
        self.ends[name], self.members[name], self.aqm[name], self.mbps[name] = (a, name), members, aqm, mbps

    def video(self, link: str, lowest: bool = False) -> float:
        return wire(LOW if lowest else self.top[c] for c in self.members[link])

    def calm(self, link: str) -> float:
        """background on the wire, Mb/s"""
        return CALM * self.mbps[link] - self.video(link)

    def add(self, at: float, event: str, /, **more) -> None:
        self.events.append({"at_s": round(at, 3), "type": event, **more})

    def udp(self, at: float, kind: str, link: str, name: str, mbps: float, seconds: float) -> None:
        """Poisson UDP over one link; mbps on the wire"""
        seed, rate, seconds = self.seed * 10000 + len(self.events), round(mbps / UDP_WIRE, 3), round(seconds, 3)
        more = {"duration_s": seconds, "rate_mbps": rate} if kind == "bg" else {"bursts": [{"start_s": 0, "duration_s": seconds, "rate_mbps": rate}]}
        self.add(at, kind, id=name, route=link, process="poisson", flow_weights=[1.0] * UDP_FLOWS, seed=seed, **more)

    def mixed(self, link: str, web: bool = True) -> None:
        """Calm background: paced on/off TCP, short web transfers, a little UDP. Without web the paced TCP has
        their share too, and its flows start evenly spread: two at once would congest the line of a phone"""
        total, rng = self.calm(link), random.Random(f"calm-{self.seed}-{link}")
        tcp = TCP_SHARE if web else TCP_SHARE + WEB_SHARE
        n = min(PACED_MAX, max(1, round(tcp * total / PACED_MBPS)))
        same = None if web else rng.random()
        for i in range(n):
            self.add(0, "bg", id=f"calm-{link}-tcp{i + 1}", route=link, duration_s=self.duration, rate_mbps=round(tcp * total / n / TCP_WIRE, 3),
                     process="tcp", cc="bbr" if i % 4 == 3 else "cubic", on_s=ON_S, off_s=OFF_S,
                     phase_s=round((i + (rng.random() if web else same)) * (ON_S + OFF_S) / n, 3))
        if web:
            self.web(link, WEB_SHARE * total, rng)
        self.udp(0, "bg", link, f"calm-{link}-udp", (1 - TCP_SHARE - WEB_SHARE) * total, self.duration)

    def web(self, link: str, mbps: float, rng: random.Random) -> None:
        """Short TCP transfers at random moments, not paced; mbps on the wire"""
        seconds = self.duration - WEB_FROM_S
        left, sizes = mbps * 1e6 / 8 / TCP_WIRE * seconds, []
        while left > 0:
            sizes.append(max(1, int(min(left, WEB_MAX_B, WEB_MEAN_B * (WEB_SHAPE - 1) / WEB_SHAPE * rng.paretovariate(WEB_SHAPE)))))
            left -= sizes[-1]
        starts = sorted(round(rng.uniform(0, seconds - 5), 3) for _ in sizes)
        flows = [{"start_s": t, "bytes": b} for t, b in zip(starts, sizes)]
        parts = math.ceil(len(flows) / WEB_FLOWS)
        for i in range(parts):
            self.add(WEB_FROM_S, "salvo", id=f"calm-{link}-web{i + 1 if i else ''}", route=link, duration_s=seconds, cc="cubic", flows=flows[i::parts])

    def overload(self, link: str, name: str, start: float, end: float, recipe: str) -> None:
        floor, per_flow = RECIPES[recipe]
        if floor:
            self.udp(start, "bursts", link, name, floor * self.mbps[link] - self.calm(link) - self.video(link, lowest=True), end - start)
        if per_flow:
            n = max(1, round(self.mbps[link] / per_flow))
            bbr = round(n / 4)                           # 3 CUBIC to 1 BBR
            for cc, k in (("cubic", n - bbr), ("bbr", bbr)):
                if k:
                    self.add(start, "flow", kind="tcp", id=f"{name}-{cc}", route=link, duration_s=round(end - start, 3), cc=cc, parallel=k)

    def rate(self, link: str, name: str, start: float, end: float, mbps: float) -> None:
        a, b = self.ends[link]
        for at, now in ((start, mbps), (end, self.mbps[link])):
            self.add(at, "link", **{"from": a, "to": b, "bandwidth_mbps": now, "label": name})

    def slot(self, slot: str, links: tuple[str, ...] = (), falls: tuple[str, ...] = (), recipe: str = "UDP120", to: float = 0.7,
             stagger: tuple[float, ...] | None = None, gone: tuple[str, ...] = ()) -> None:
        """Congest links in a slot: by traffic (links), or by a fall of their rate to `to` Mb/s (falls: lines of single clients).
        stagger: how much later the links start, in turn. gone: clients that are not there"""
        start, end = self.slots[slot]
        stagger = stagger or (STAGGER_S if slot[0] == "C" else (0,))
        for i, x in enumerate(links):
            self.overload(x, f"{slot}-{x}", start + stagger[i % len(stagger)], end, recipe)
        for x in falls:
            self.rate(x, f"{slot}-{x}", start, end, to)
        self.should(slot, f"{len(links)} shared links" + (f", {len(falls)} lines of single clients" if falls else ""), start, end, (*links, *falls), gone)

    def should(self, slot: str, what: str, start: float, end: float, links: tuple[str, ...], gone: tuple[str, ...] = ()) -> None:
        hit = {"->".join(self.ends[x]): sorted(set(self.members[x]) - set(gone)) for x in links}
        self.expect.append({"event": slot, "what": what, "start_s": round(start, 3), "end_s": round(end, 3),
                            "expect": sorted(c for x in hit.values() for c in x), "links": hit})

    def plan(self, info: dict, background: str = "udp") -> Plan:
        """background: udp; mixed = paced TCP, web transfers and UDP; steady = mixed without the web transfers"""
        for x in self.ends:
            if background == "udp":
                self.udp(0, "bg", x, f"calm-{x}", self.calm(x), self.duration)
            else:
                self.mixed(x, web=background == "mixed")
        cc = {c: self.cc.get(c, "bbr3") for c in self.top}
        kinds = sorted(set(cc.values()))                 # one server process per controller, all with the same video
        server = {x: "pub" if len(kinds) == 1 else f"pub-{x}" for x in kinds}
        ladder = [LOW, MIDDLE, TOP] + [SCREEN] * (SCREEN in self.top.values())
        routers = ["r0", *self.ends]
        wires = [*((p, "r0") for p in server.values()), *self.ends.values(), *((r, c) for c, r in self.router.items()),
                 *((f"tx-{x}", a) for x, (a, _) in self.ends.items()), *((b, f"rx-{x}") for x, (_, b) in self.ends.items())]
        shaped = {a for a, _ in self.ends.values()}
        topology = {
            "publishers": {p: {"cc_algo": x, "send_buffer_ms": 500, "ladder_kbps": ladder, "ip_ratio": 4, "seed": self.seed, "abr": {"mode": self.abr},
                               **(self.server if x == "copa" else {})} for x, p in server.items()},
            "subscribers": {c: {"connects_to": server[cc[c]], "rate_kbps": r, **({"phase_ms": self.phase[c]} if c in self.phase else {})}
                            for c, r in self.top.items()},
            "routers": {r: {"queue_metrics": {"enabled": True, "interval_ms": 25}} if r in shaped else {} for r in routers},
            "traffic": {"senders": [{"id": f"tx-{x}"} for x in self.ends], "receivers": [{"id": f"rx-{x}"} for x in self.ends],
                        "routes": {x: {"path": [f"tx-{x}", a, b, f"rx-{x}"]} for x, (a, b) in self.ends.items()}},
            "links": [{"from": a, "to": b} for a, b in wires]}
        links = [{"from": a, "to": b, "forward": {"bandwidth_mbps": self.mbps[x]}} for x, (a, b) in self.ends.items()]
        for c, r in self.router.items():
            links.append({"from": r, "to": c, "forward": {"delay_ms": self.delay[c], **self.access.get(c, {})}, "reverse": {"delay_ms": self.delay[c]}})
        for i, (x, (a, b)) in enumerate(self.ends.items()):
            part = {"delay_ms": CROSS_RTT_MS[i % 4] / 4}                    # the simulator needs the same delay both ways
            links += [{"from": f, "to": t, "forward": part, "reverse": part} for f, t in ((f"tx-{x}", a), (b, f"rx-{x}"))]
        queues: dict[str, dict] = {}
        for x, (a, b) in self.ends.items():
            queues.setdefault(a, {})[b] = queue(self.aqm[x], self.mbps[x])
        return Plan(self.name, topology, {"duration_s": self.duration, "links": links, "routers": {a: {"egress": e} for a, e in queues.items()},
                                          "events": sorted(self.events, key=lambda e: e["at_s"])}, self.expect,
                    {"cc": "+".join(kinds), "aqm": "+".join(x for x in AQMS if x in self.aqm.values()), **info, **({"open": self.open} if self.open else {})},
                    simulator=self.simulator)


def assign(groups: list[list[int]], values: list[list], beside: list[list[list]], seed: str) -> list[list]:
    """Hand out the values of each group so that no value goes with a quality or a delay more often than it must; otherwise a
    controller, a quality and a delay would mean the same thing. groups: their clients; beside: what the clients have already"""
    rng, best, least = random.Random(seed), None, math.inf
    for _ in range(3000):
        out = [rng.sample(v, len(v)) for v in values]
        flat = [x for v in out for x in v]
        cost = sum(n * n for other in beside for n in Counter(zip(flat, (x for v in other for x in v))).values())
        if cost < least:
            best, least = out, cost
    return best
