"""The simulation scenarios SIM1 to SIM6 (docs/design/scenarios.md, section 6). The user starts them.

    .venv/bin/python experiments/run.py plan simulation --repeat 10          # 60 runs
    .venv/bin/python experiments/run.py start simulation --only SIM3 --background

One server; clients behind leaf links, leaves behind region links (SIM1: one core link). Loads, queues and slots: experiments/parts.py.
SIM1 is N4 of the emulation (experiments/emulation.py): the same plan runs on the testbed.
"""
from __future__ import annotations

import math

from experiments import parts as P
from experiments.parts import MIDDLE, NEAR_MS, TOP
from quiclab.campaign import Plan

VIDEO_SHARE, MIN_MBPS = 0.45, 12
AQMS = ("pfifo", "codel", "pie", "red")                  # the simulator has no fq_codel
LARGE = ("--fast-links", "--ports", "route")             # links without a rate must not limit 1000 clients

CITY = {"r1": (2, 4, 8, 12, 22), "r2": (3, 6, 10, 15, 18)}
CITY_SLOTS = {"A": ("r2-10",), "B": ("r2-3", "r2-18"), "C": ("r1-2", "r2-6", "r2-15", "r1-22"), "D": ("r1", "r2-10")}
MANY = {"r1": (2, 4, 8, 12, 20, 34), "r2": (2, 3, 5, 9, 14, 22, 33, 52), "r3": (3, 4, 6, 8, 12, 17, 24, 32, 42, 52),
        "r4": (2, 3, 5, 7, 10, 14, 19, 25, 32, 40, 48, 55), "r5": (2, 4, 6, 8, 11, 14, 18, 22, 27, 32, 37, 42, 46, 51)}
MANY_SLOTS = {"A": ("r2-5", "r3-24", "r5-51"), "B": ("r1-2", "r2-14", "r3-8", "r4-40", "r5-18", "r5-32"),
              "C": ("r1-4", "r1-20", "r2-3", "r2-33", "r3-6", "r3-17", "r3-42", "r4-7", "r4-25", "r5-11", "r5-27", "r5-46"),
              "D": ("r2", "r1-34", "r3-12", "r4-2", "r4-48", "r5-8", "r5-37")}


class Net(P.Net):
    def clients(self, group: str, n: int, router: str) -> list[str]:
        """Half of them (rounded down) up to 5 Mb/s, the others up to 2; every quality meets every delay"""
        shift, names = len(self.ends), [f"{group}-c{i + 1}" for i in range(n)]
        for i, c in enumerate(names):
            self.top[c], self.router[c] = TOP if i % 2 else MIDDLE, router
            self.delay[c] = NEAR_MS[(i + i // 4 + shift) % 4]
        return names

    def leaf(self, name: str, a: str, members: list[str], aqm: str = "pfifo") -> None:
        """Its video at top quality is 45 % of the capacity"""
        self.link(name, a, members, max(MIN_MBPS, math.ceil(round(P.wire(self.top[c] for c in members) / VIDEO_SHARE, 6))), aqm)

    def region(self, name: str, a: str, leaves: tuple[int, ...], aqms: dict[str, str] | None = None) -> None:
        names = {f"{name}-{n}": n for n in leaves}
        for leaf, n in names.items():
            self.leaf(leaf, name, self.clients(leaf, n, leaf), (aqms or {}).get(leaf, "pfifo"))
        self.link(name, a, [c for leaf in names for c in self.members[leaf]], sum(self.mbps[leaf] for leaf in names))


def bridge(seed: int, testbed: bool = False) -> Plan:
    """SIM1 = N4: a core link of 200 Mb/s above four leaves of 50 Mb/s, and one client that shares nothing"""
    net = Net("N4-planned-overload-pfifo" if testbed else "SIM1-bridge", seed, None if testbed else ())
    leaves = [f"l{i}" for i in range(1, 5)]
    for x in leaves:
        net.link(x, "core", net.clients(x, 4, x), 50)
    net.link("core", "r0", list(net.top), 200)
    net.top["ctrl"], net.delay["ctrl"], net.router["ctrl"] = MIDDLE, 15, "r0"
    net.slot("A", ("l1",))
    net.slot("B", ("l2", "l3"))
    net.slot("C", ("l1", "l2", "l4"))
    net.slot("D", ("core",))
    return net.plan({"scenario": "N4" if testbed else "SIM1"})


def city(number: int, factor: int, seed: int) -> Plan:
    """The same city three times: 100, 300 and 1000 clients"""
    def grown(link: str) -> str:
        region, _, size = link.partition("-")
        return f"{region}-{int(size) * factor}" if size else region
    net = Net(f"SIM{number}-city-final-{100 * factor}", seed, LARGE)
    for region, leaves in CITY.items():
        net.region(region, "r0", tuple(n * factor for n in leaves))
    for slot, links in CITY_SLOTS.items():
        net.slot(slot, tuple(grown(x) for x in links))
    return net.plan({"scenario": f"SIM{number}"})


def neighbourhood_queues() -> dict[str, str]:
    """Every queue type on leaves of all sizes: along the sizes, each four leaves have the four types, in a turning order. First the
    twelve leaves of slot C, so that it has three of each type, then the leaves of the other slots, then those never congested"""
    def turn(link: str) -> int:
        return 0 if link in MANY_SLOTS["C"] else 1 if any(link in x for x in MANY_SLOTS.values()) else 2
    leaves = sorted((turn(x), n, x) for region, sizes in MANY.items() for n in sizes for x in [f"{region}-{n}"])
    return {x: AQMS[(i + i // 4) % 4] for i, (_, _, x) in enumerate(leaves)}


def many_neighbourhoods(seed: int) -> Plan:
    net, queues = Net("SIM5-many-neighbourhoods", seed, LARGE), neighbourhood_queues()
    for region, leaves in MANY.items():
        net.region(region, "r0", leaves, queues)
    for slot, links in MANY_SLOTS.items():
        net.slot(slot, links)
    return net.plan({"scenario": "SIM5"})


def coincidence_night(seed: int) -> Plan:
    """100 clients on lines of their own suffer at the same moment as real groups; 100 share no limited link"""
    net = Net("SIM6-coincidence-night", seed, LARGE)
    for n in (5, 12, 28, 55):
        net.leaf(f"r{n}", "r0", net.clients(f"r{n}", n, f"r{n}"))
    lines = tuple(f"p{i}" for i in range(1, 101))
    for i, x in enumerate(lines):
        c = f"{x}-c1"
        net.top[c], net.router[c], net.delay[c] = (MIDDLE, TOP)[i % 2], x, NEAR_MS[(i + i // 4) % 4]
        net.link(x, "r0", [c], MIN_MBPS)
    net.clients("free", 100, "r0")
    net.slot("A", ("r28",))
    net.slot("B", falls=lines)
    net.slot("C", ("r5", "r12", "r28", "r55"), lines)
    net.slot("D", ("r55",), lines[:20])
    return net.plan({"scenario": "SIM6"})


def plans(seed: int) -> list[Plan]:
    return [bridge(seed), city(2, 1, seed), city(3, 3, seed), city(4, 10, seed), many_neighbourhoods(seed), coincidence_night(seed)]
