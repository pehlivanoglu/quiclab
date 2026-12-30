"""Harder simulations: SIM2 to SIM6 with other events, other clear time and a bad way back (docs/design/harder-tests.md). Test only.
The user starts them.

    .venv/bin/python experiments/run.py plan simulation-hard
    .venv/bin/python experiments/run.py start simulation-hard --only SIM2h --truth-only --background

In SIM1 to SIM6 every event is the same sudden overload and the time between is smooth: a plain limit on the delay finds everything. Here six
kinds of event are dealt out over the links, and in clear time short bursts stand for the web transfers, which the simulator does not have.
SIM1w is the same plan as N4w of the testbed (experiments/wayback.py). SIM2w is SIM2h with a bad way back, and nothing else.
"""
from __future__ import annotations

import copy
import math
import random
from dataclasses import replace

from experiments import parts as P, simulation as S, wayback as W
from experiments.parts import FAR_MS, MIDDLE, NEAR_MS, TOP
from quiclab.campaign import Plan

LONG_S, SHORT_S, FIRST_S, GAP_S = 580, 205, 20, (13, 20)  # length of a run, its first event, clear time between two events
KINDS = ("strong", "short", "borderline", "slow", "pulses", "fall")
SECONDS = {"strong": (10, 25), "short": (0.8, 3), "borderline": (8, 20), "slow": (15, 30), "pulses": (8, 20), "fall": (5, 20)}
PULSE_S, PAUSE_S, RAMP_STEP_S, STAGGER_S = (2, 5), (1, 3), 2.0, 2     # pulses and between them; links of an event start within STAGGER_S
SHARE_OF_LEAVES = (0.05, 0.3)                            # so many of the leaves in one event
WEB_EVERY_S, WEB_S, WEB_SHAPE, WEB_LOAD = 3, (0.05, 0.4), 1.3, (0.3, 0.5)     # clear time: a burst every so often, Pareto length, its load
MOVE_LOAD, MOVE_S, MOVE_GAP_S = 0.2, (10, 30), (5, 20)   # the links also move between 60 and 80 % load
BAD = ("upload", "radio", "loss", "steps")               # ways back
BAD_SHARE, UPLOAD_SHARE = 0.6, 0.3                       # of the leaves; upload line as a part of the leaf's rate, because it carries the ACKs


class Net(S.Net):
    def __init__(self, name: str, seed: int, duration: float):
        super().__init__(name, seed, S.LARGE, {"none": (0, 0)}, duration)
        self.slots = {}

    def draw(self, *what) -> random.Random:
        """Random numbers that do not depend on the way back: SIM2h and SIM2w have the same"""
        return random.Random("-".join(map(str, ("hard", self.name.split("-")[0][:4], self.seed, *what))))

    def bursts(self, at: float, link: str, name: str, parts: list[tuple[float, float, float]], **more) -> None:
        """One Poisson source; parts: (start, length, Mb/s on the wire)"""
        self.add(at, "bursts", id=name, route=link, process="poisson", flow_weights=[1.0] * P.UDP_FLOWS, seed=self.seed * 10000 + len(self.events),
                 bursts=[{"start_s": round(a, 3), "duration_s": round(s, 3), "rate_mbps": round(m / P.UDP_WIRE, 3)} for a, s, m in parts], **more)

    def clear_time(self) -> None:
        """Between the events: the slow movement of every link, and short bursts on every leaf"""
        for x in self.ends:
            rng, mbps, at, moves = self.draw("clear", x), self.mbps[x], 12.0, []
            while (at := at + rng.uniform(*MOVE_GAP_S)) < self.duration - 5:
                seconds = min(rng.uniform(*MOVE_S), self.duration - 2 - at)
                moves.append((at, seconds, rng.uniform(0.03, MOVE_LOAD) * mbps))
                at += seconds
            self.bursts(0, x, f"move-{x}", moves)
            if any(b == x for _, b in self.ends.values()) and any(self.router[c] == x for c in self.members[x]):
                at, web = 10.0, []
                while (at := at + rng.expovariate(1 / WEB_EVERY_S)) < self.duration - 5:
                    web.append((at, min(WEB_S[1], WEB_S[0] * rng.paretovariate(WEB_SHAPE)), rng.uniform(*WEB_LOAD) * mbps))
                self.bursts(0, x, f"web-{x}", web)

    def congest(self, link: str, name: str, kind: str, start: float, end: float, rng: random.Random) -> str:
        """One link in one event; returns it in words"""
        mbps, seconds = self.mbps[link], end - start
        to_floor = lambda floor: floor * mbps - self.calm(link) - self.video(link, lowest=True)  # noqa: E731
        if kind == "fall":
            part = between(rng, 0.3, 0.7)
            self.rate(link, name, start, end, round(max(0.7, part * mbps), 2))
            return f"{link} falls to {part:.0%}"
        if kind == "borderline":
            level = rng.uniform(0.95, 1.08)              # with the video at top quality
            self.bursts(start, link, name, [(0, seconds, level * mbps - self.calm(link) - self.video(link))])
            return f"{link} at {level:.0%}"
        floor = rng.uniform(*{"strong": (1.1, 1.25), "short": (1.2, 1.5), "slow": (1.05, 1.2), "pulses": (1.15, 1.4)}[kind])
        if kind == "pulses":
            at, parts = 0.0, []
            while at < seconds:
                on = min(rng.uniform(*PULSE_S), seconds - at)
                parts.append((at, on, to_floor(floor)))
                at += on + rng.uniform(*PAUSE_S)
            self.bursts(start, link, name, parts)
        else:
            more = {"ramp_up_s": round(0.8 * seconds, 3), "ramp_step_s": RAMP_STEP_S} if kind == "slow" else {}
            self.bursts(start, link, name, [(0, seconds, to_floor(floor))], **more)
        return f"{link} {kind} {floor:.0%}"

    def events_of(self, leaves: list[str], regions: list[str] = (), lines: list[str] = ()) -> None:
        """Events one after another over the whole run. lines: private lines, which only fall, at the same moment as the shared links"""
        rng, used, deck = self.draw("events"), {}, []
        at, i = FIRST_S + rng.uniform(0, 5), 0
        while at < self.duration - 32:
            i += 1
            slot, end_s = f"e{i}", at
            region = regions[(i // 5) % len(regions)] if regions and i % 5 == 0 else None
            free = [x for x in leaves if region is None or self.ends[x][0] != region]     # no client behind two congested links
            n = max(1, round(between(rng, *SHARE_OF_LEAVES) * len(leaves)))
            links = sorted(free, key=lambda x: (used.get(x, 0), rng.random()))[:n] + ([region] if region else [])
            words, certain, hit = [], [], []
            for x in links:
                used[x] = used.get(x, 0) + 1
                if not deck:
                    deck = rng.sample(KINDS, len(KINDS))
                kind = deck.pop()
                if kind == "fall" and (self.aqm[x] == "red" or x == region):              # the simulator cannot change the rate of RED
                    kind = "strong"
                start = at + rng.uniform(0, STAGGER_S)
                end = start + between(rng, *SECONDS[kind])
                words.append(self.congest(x, f"{slot}-{x}", kind, start, end, rng))
                hit.append(x)
                end_s = max(end_s, end)
            for x in sorted(lines, key=lambda x: (used.get(x, 0), rng.random()))[:round(rng.uniform(0.05, 0.4) * len(lines))]:
                used[x], start = used.get(x, 0) + 1, at + rng.uniform(0, STAGGER_S)
                end = start + between(rng, *SECONDS["fall"])
                self.congest(x, f"{slot}-{x}", "fall", start, end, rng)
                hit.append(x)
                end_s = max(end_s, end)
            self.slots[slot] = (at, end_s)
            self.open.append({"event": slot, "what": ", ".join(words) + (f", {len(hit) - len(links)} private lines" if lines else ""),
                              "start_s": round(at, 3), "end_s": round(end_s, 3)})
            at = end_s + rng.uniform(*GAP_S)


def between(rng: random.Random, low: float, high: float) -> float:
    """As many short or small ones as long or large ones"""
    return math.exp(rng.uniform(math.log(low), math.log(high)))


def bad_way_back(net: Net, p: Plan) -> dict[str, str]:
    """Three of five leaves get one of the four kinds, in turn, so that each kind has leaves of all sizes"""
    rng, leaves = net.draw("way"), sorted({x for x in net.router.values() if x in net.ends}, key=lambda x: len(net.members[x]))
    way, kinds = {}, []
    for i in range(0, len(leaves), 5):                   # leaves of a similar size
        for x in rng.sample(leaves[i:i + 5], round(BAD_SHARE * len(leaves[i:i + 5]))):
            kinds = kinds or rng.sample(BAD, len(BAD))
            way[x] = kinds.pop()
    for x, kind in way.items():
        if kind == "upload":
            W.upload(p, x, net.seed, max(10, round(UPLOAD_SHARE * net.mbps[x], 1)), tcp=False)
        elif kind == "radio":
            W.radio(p, W.behind(p, x), jitter_ms=8, loss_pct=1)
        elif kind == "loss":
            W.radio(p, W.behind(p, x), loss_pct=2)
        else:
            W.delay_steps(p, x, W.behind(p, x), net.seed)
    return way


def made(net: Net, scenario: str, way=None) -> Plan:
    p = net.plan({"scenario": scenario, "role": "test"})
    p.info["way_back"] = way(net, p) if way else {}
    p.scenario["events"].sort(key=lambda e: e["at_s"])
    return p


def bridge(seed: int) -> Plan:
    """SIM1w: N4w in the simulator. The drawn times come from the testbed's plan, so that both are the same"""
    p = S.bridge(seed, testbed=True)
    q = copy.deepcopy(p)
    way = W.planned_overload(q, seed)
    q.info["scenario"] = "SIM1w"
    return replace(W.finish(q, "SIM1w-bridge", way), simulator=())


def city(name: str, factor: int, duration: float, seed: int, way=None) -> Plan:
    net = Net(f"{name}-city-final-{100 * factor}", seed, duration)
    for region, leaves in S.CITY.items():
        net.region(region, "r0", tuple(n * factor for n in leaves))
    net.clear_time()
    net.events_of([x for x in net.ends if "-" in x], [x for x in net.ends if "-" not in x])
    return made(net, name, way)


def many_neighbourhoods(seed: int) -> Plan:
    """Four kinds of queue; the regions r4 and r5 are far away"""
    net, queues = Net("SIM5h-many-neighbourhoods", seed, SHORT_S), S.neighbourhood_queues()
    for region, leaves in S.MANY.items():
        net.region(region, "r0", leaves, queues)
    for c, x in net.router.items():
        if x.startswith(("r4", "r5")):
            net.delay[c] = FAR_MS[NEAR_MS.index(net.delay[c])]
    net.clear_time()
    net.events_of([x for x in net.ends if "-" in x], [x for x in net.ends if "-" not in x])
    return made(net, "SIM5h", bad_way_back)


def coincidence_night(seed: int) -> Plan:
    """100 lines of single clients fall at the same moment as groups; of 100 clients without a limited link, 50 have an upload at home"""
    net = Net("SIM6h-coincidence-night", seed, LONG_S)
    groups, lines = [f"r{n}" for n in (5, 12, 28, 55)], [f"p{i}" for i in range(1, 101)]
    for n in (5, 12, 28, 55):
        net.leaf(f"r{n}", "r0", net.clients(f"r{n}", n, f"r{n}"))
    for i, x in enumerate(lines):
        c = f"{x}-c1"
        net.top[c], net.router[c], net.delay[c] = (MIDDLE, TOP)[i % 2], x, NEAR_MS[(i + i // 4) % 4]
        net.link(x, "r0", [c], S.MIN_MBPS)
    free = net.clients("free", 100, "r0")
    net.clear_time()
    net.events_of(groups, lines=lines)

    def way(net: Net, p: Plan) -> dict[str, str]:
        out = {}
        for i in range(10):                              # ten homes of five
            W.upload(p, "r0", net.seed, 10, clients=free[5 * i:5 * i + 5], name=f"free{i + 1}", tcp=False)
            out[f"free{i + 1}"] = "upload"
        return out
    return made(net, "SIM6h", way)


def plans(seed: int) -> list[Plan]:
    return [bridge(seed), city("SIM2h", 1, LONG_S, seed), city("SIM2w", 1, LONG_S, seed, bad_way_back), city("SIM3h", 3, LONG_S, seed, bad_way_back),
            city("SIM4h", 10, SHORT_S, seed, bad_way_back), many_neighbourhoods(seed), coincidence_night(seed)]
