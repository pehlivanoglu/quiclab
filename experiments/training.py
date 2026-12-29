"""Recordings to train a learned congestion detector on (docs/design/training.md). The user starts them.

    .venv/bin/python experiments/run.py plan training --repeat 4                # 60 runs of 5 minutes
    .venv/bin/python experiments/run.py start training --repeat 4 --background

15 kinds of run, E1 to E10 with congestion and E11 to E15 without. The seed is the draw: links, rates, delays, queue, controllers, clients and
times are all drawn again, so E1-r1 and E1-r2 are different scenarios and not repetitions. Every fourth draw is for validation (settings of
the model, alarm threshold), the others are for training. The 26 + 6 scenarios of the campaign are the test: no rate of a link is taken from them.

In the simulator (user, 29 December 2026), without detector and grouping results:
    .venv/bin/python experiments/run.py start training-sim --repeat 4 --parallel 8 --truth-only --background     # 36 runs
It has no TCP, one controller per run (BBR here), no fq_codel, no RED on a link whose rate changes, and no change of delay, jitter or loss.
So nine of the kinds are possible, SIMULATED, with UDP alone as background. Other draws than those of the testbed.

    pub - r0 ==1 to 4 links==> clients        or, in some runs,        pub - r0 ==core==> 2 to 4 links ==> clients
"""
from __future__ import annotations

import math
import random

from experiments.emulation import BBR, COPA, CUBIC, MBPS
from experiments.parts import AQMS, MIDDLE, SCREEN, TOP, Net, wire
from quiclab.campaign import Plan

DURATION, FIRST_S, LAST_S, GAP_S = 300, 20, 275, 25      # no event before FIRST_S or after LAST_S, and at least GAP_S between two
MIN_MBPS, MAX_MBPS, MAX_CORE = 8, 300, 400
MAX_TCP = 100                                            # greedy flows in one event, over all its links
VALIDATION_EVERY = 4
SHARED = ("pfifo", "codel", "pie", "red")                # fq_codel protects the video from UDP and from a few flows: only where it can be congested
ANY = AQMS
KINDS = {                                                # name -> its queues; draw n takes the n-th in a shuffled order
    "E1-slow-overflow": SHARED, "E2-sudden-udp": SHARED, "E3-few-downloads": SHARED, "E4-many-tcp": ANY, "E5-udp-and-tcp": SHARED,
    "E6-borderline-load": SHARED, "E7-rate-drop": ("pfifo", "codel", "fq_codel", "pie"), "E8-rate-wanders": ("pfifo", "codel", "fq_codel", "pie"),
    "E9-viewers-arrive": ANY, "E10-aqm-under-tcp": ("codel", "pie", "red"),
    "E11-high-load": ANY, "E12-video-alone": ANY, "E13-delay-step": ANY, "E14-loss-or-jitter": ANY, "E15-harmless-rate-steps": ANY}
SIMULATED = ("E1", "E2", "E6", "E7", "E8", "E9", "E11", "E12", "E15")
CALM_KINDS = ("E11", "E12", "E13", "E14", "E15")         # no web transfers in their background: these congest a link for a moment
TESTED = sorted({*MBPS.values(), 100, 400})              # rates of the links in the test scenarios; 100 and 400: S2, S6


class Drawn(Net):
    """A Net whose links each have their own calm background"""

    def __init__(self, name: str, seed: int, simulated: bool = False):
        super().__init__(name.replace("-", "-sim-", 1) if simulated else name, seed, () if simulated else None, {"none": (0, 0)}, DURATION)
        self.slots, self.background = {}, {}

    def calm(self, link: str) -> float:
        return self.background[link]

    def mixed(self, link: str, web: bool = True) -> None:
        if self.background[link] > 0:
            super().mixed(link, web)

    def udp(self, at: float, kind: str, link: str, name: str, mbps: float, seconds: float) -> None:
        if kind != "bg" or mbps > 0:                     # E12 has no background
            super().udp(at, kind, link, name, mbps, seconds)


def between(rng: random.Random, low: float, high: float) -> float:
    """log-uniform: as many short or small ones as long or large ones"""
    return math.exp(rng.uniform(math.log(low), math.log(high)))


def windows(rng: random.Random, count: tuple[int, int], seconds: tuple[float, float]) -> dict[str, tuple[float, float]]:
    """Events of drawn number and length at drawn times; fewer when they do not fit"""
    n = rng.randint(*count)
    while True:
        for _ in range(50):
            length = [between(rng, *seconds) for _ in range(n)]
            if (spare := LAST_S - FIRST_S - GAP_S * (n - 1) - sum(length)) >= 0:
                before = sorted(rng.uniform(0, spare) for _ in range(n))
                return {f"e{i + 1}": (FIRST_S + before[i] + sum(length[:i]) + GAP_S * i, FIRST_S + before[i] + sum(length[:i + 1]) + GAP_S * i)
                        for i in range(n)}
        n -= 1


def rate_of(mbps: float, most: float = MAX_MBPS, step: float = -0.7) -> float:
    """Inside the limits, and not a rate of the test scenarios. step: up for the simulator, because down raises the load of a small link.
    The testbed has recordings with down, so it stays"""
    mbps = min(most, max(MIN_MBPS, mbps))
    while any(abs(mbps - x) < 1 for x in TESTED):
        mbps += step if mbps + step <= most else -0.7
    return round(max(mbps, MIN_MBPS), 2)


def queues(name: str, simulated: bool) -> list[str]:
    """In the order in which the draws take them"""
    no = ("fq_codel", *(("red",) if name.startswith("E15") else ())) if simulated else ()
    return random.Random(f"queues-{name}").sample(some := [q for q in KINDS[name] if q not in no], len(some))


def draw(name: str, seed: int, simulated: bool = False) -> tuple[Drawn, random.Random, float]:
    """(the network without its events, the random numbers, the calm load)"""
    kind, rng, net = name.split("-")[0], random.Random(f"training-{'sim-' if simulated else ''}{name}-{seed}"), Drawn(name, seed, simulated)
    aqm = (order := queues(name, simulated))[(seed - 1) % len(order)]
    n = rng.randint(12, 16) if kind == "E9" else rng.randint(8, 16)
    k = rng.randint(1, 2 if kind == "E9" else 4)
    sizes = [2 if kind != "E9" else 5] * k               # every link has some clients, the others go anywhere
    for _ in range(n - sum(sizes)):
        sizes[rng.randrange(k)] += 1
    nested = k > 1 and kind not in ("E7", "E8", "E9", "E15") and rng.random() < 0.4
    load, spread = rng.uniform(0.5, 0.65 if kind not in CALM_KINDS else 0.6), (list(KINDS).index(name) + seed) % 2 == 1
    links = [f"x{i + 1}" for i in range(k)]
    for x, size in zip(links, sizes):
        for j in range(size):
            c = f"{x}-c{j + 1}"
            net.top[c] = rng.choices((SCREEN if j < 2 else TOP, TOP, MIDDLE), (1, 4, 5))[0]
            net.delay[c], net.cc[c], net.router[c] = rng.randint(5, 100), rng.choices((BBR, CUBIC, COPA), (2, 1, 1))[0], x
            if simulated:
                net.cc[c] = BBR
            if spread:
                net.phase[c] = rng.randrange(1000)
    if kind == "E14":                                    # half of the clients, at least one; never CUBIC with loss or Copa with jitter
        dirty = rng.sample(sorted(net.top), max(1, len(net.top) // 2))
        for c in dirty:
            if net.cc[c] == CUBIC or net.cc[c] == BBR and rng.random() < 0.5:
                ms = round(rng.uniform(2, 8), 1)
                net.access[c] = {"jitter_ms": ms, "jitter_distribution": "truncnormal", "jitter_keep_order": True}
                net.delay[c] = max(net.delay[c], math.ceil(3 * ms) + 1)              # the jitter is cut at three deviations
            else:
                net.access[c] = {"loss_pct": round(between(rng, 0.1, 0.5), 2)}
    who = {x: [c for c in net.top if net.router[c] == x] for x in links}
    rates, calm, step = {}, {}, 0.7 if simulated else -0.7
    for x in links:
        video, best = wire(net.top[c] for c in who[x]), max(wire([net.top[c]]) for c in who[x])
        if kind == "E9":                                 # with everybody there at top quality the link is too small
            share = rng.uniform(0.45, 0.6)
            mbps = max(video / (rng.uniform(1.1, 1.4) - share), best / (0.8 * (1 - share)))
        elif kind == "E12":
            share, mbps = 0.0, max(video / rng.uniform(0.35, 0.6), best / 0.8)
        else:                                            # the video of a link has 15 % of it or more, but some of the calm load is left for others
            share = None
            mbps = max(video / rng.uniform(0.15, load - 0.1), best / (0.8 * (1 - load + 0.1)))
        rates[x] = rate_of(mbps, step=step)
        calm[x] = share * rates[x] if share is not None else load * rates[x] - video
    if nested:
        rates["core"] = rate_of(sum(rates.values()), MAX_CORE, step)
        everybody = [c for x in links for c in who[x]]
        calm["core"] = 0.0 if kind == "E12" else max(0.0, load * rates["core"] - wire(net.top[c] for c in everybody))
        net.link("core", "r0", everybody, rates["core"], aqm)
    for x in links:
        net.link(x, "core" if nested else "r0", who[x], rates[x], aqm)
    net.background = calm
    net.top["ctrl"], net.delay["ctrl"], net.router["ctrl"], net.cc["ctrl"] = MIDDLE, 15, "r0", BBR
    return net, rng, load


def targets(net: Drawn, rng: random.Random, used: dict[str, int]) -> tuple[str, ...]:
    """The links of one event: the core alone, or some of the others, so that no client has two congested links. Least used first"""
    leaves = [x for x in net.ends if x != "core"]
    if "core" in net.ends and rng.random() < 0.3:
        return ("core",)
    out = sorted(leaves, key=lambda x: (used.get(x, 0), rng.random()))[:rng.randint(1, len(leaves))]
    for x in out:
        used[x] = used.get(x, 0) + 1
    return tuple(out)


def greedy(net: Drawn, rng: random.Random, link: str, name: str, start: float, end: float, flows: int) -> None:
    """Long TCP flows, each CUBIC or, one in four, BBR"""
    bbr = sum(rng.random() < 0.25 for _ in range(flows))
    for cc, k in (("cubic", flows - bbr), ("bbr", bbr)):
        if k:
            net.add(start, "flow", kind="tcp", id=f"{name}-{cc}", route=link, duration_s=round(end - start, 3), cc=cc, parallel=k)


def congested(net: Drawn, rng: random.Random, kind: str) -> None:
    """The events of E1 to E8 and E10. Those with a planned answer go to `expect`, the others to `open`; the labels come from the recording anyway"""
    count, seconds = {"E1": ((3, 4), (25, 65))}.get(kind, ((4, 6), (3, 30)))
    net.slots, used = windows(rng, count, seconds), {}
    for slot, (start, end) in net.slots.items():
        links, certain, words = targets(net, rng, used), True, []
        for x in links:
            mbps, name = net.mbps[x], f"{slot}-{x}"
            to_floor = lambda floor: floor * mbps - net.calm(x) - net.video(x, lowest=True)  # noqa: B023, E731  extra traffic for this floor load
            if kind == "E1":
                floor, ramp = rng.uniform(1.05, 1.25), (end - start) - rng.uniform(4, 6)
                net.udp(start, "bursts", x, name, to_floor(floor), end - start)
                net.events[-1] |= {"ramp_up_s": round(ramp, 3), "ramp_step_s": 2.0}
                words.append(f"{x} grows to {floor:.0%} in {ramp:.0f} s")
            elif kind == "E2":
                floor = rng.uniform(1.05, 1.4)
                net.udp(start, "bursts", x, name, to_floor(floor), end - start)
                words.append(f"{x} at {floor:.0%}")
            elif kind == "E3":
                n, certain = rng.randint(1, 3), False
                greedy(net, rng, x, name, start, end, n)
                words.append(f"{n} downloads on {x}")
            elif kind in ("E4", "E10"):
                n = max(4, min(MAX_TCP // len(links), round(mbps / between(rng, *((0.6, 1.5) if kind == "E4" else (1, 3))))))
                greedy(net, rng, x, name, start, end, n)
                words.append(f"{n} TCP flows on {x}")
            elif kind == "E5":
                floor, n = rng.uniform(0.9, 1.15), max(1, min(MAX_TCP // len(links), round(mbps / rng.uniform(8, 20))))
                net.udp(start, "bursts", x, name, to_floor(floor), end - start)
                greedy(net, rng, x, name, start, end, n)
                words.append(f"{x} at {floor:.0%} and {n} TCP flows")
            elif kind == "E6":                           # the video at top quality counts here
                level, certain = rng.uniform(0.9, 1.05), False
                net.udp(start, "bursts", x, name, level * mbps - net.calm(x) - net.video(x), end - start)
                words.append(f"{x} at {level:.0%}")
            elif kind == "E7":
                part = between(rng, 0.1, 0.7)
                net.rate(x, name, start, end, round(max(0.7, part * mbps), 2))
                certain = certain and part <= 0.5
                words.append(f"{x} falls to {part:.0%}")
            elif kind == "E8":
                certain, at = False, start
                while at < end - 1:
                    net.add(at, "link", **{"from": net.ends[x][0], "to": x, "bandwidth_mbps": round(max(0.7, between(rng, 0.15, 0.7) * mbps), 2), "label": name})
                    at += rng.uniform(2, 4)
                words.append(f"{x} wanders between 15 and 70 %")
        if certain:
            net.should(slot, ", ".join(words), start, end, links)
        else:
            net.open.append({"event": slot, "what": ", ".join(words), "start_s": round(start, 3), "end_s": round(end, 3)})
    if kind == "E8":                                     # outside the events the rates wander too, but there is always enough
        busy = {x: [net.slots[e["label"].split("-")[0]] for e in net.events if e["type"] == "link" and e["to"] == x] for x in net.ends}
        for x, spans in busy.items():
            spans = sorted(set(spans))
            for a, b in zip([5, *(b for _, b in spans)], [*(a for a, _ in spans), DURATION - 2]):
                at = a
                while at < b - 1:
                    net.add(at, "link", **{"from": net.ends[x][0], "to": x, "bandwidth_mbps": round(rng.uniform(0.85, 1) * net.mbps[x], 2), "label": f"calm-{x}"})
                    at += rng.uniform(4, 9)


def viewers_arrive(net: Drawn, rng: random.Random) -> None:
    """E9: a third of the viewers is there from the start, the others come in waves"""
    late = [c for x in net.ends for c in rng.sample(net.members[x], len(net.members[x]) * 2 // 3)]
    rng.shuffle(late)
    most = min(5, len(late) // 2)                        # two viewers in a wave, or more
    net.slots = windows(rng, (min(4, most), most), (5, 20))
    for i, (slot, (start, end)) in enumerate(net.slots.items()):
        wave = late[i::len(net.slots)]
        for c in wave:
            net.add(start + rng.uniform(0, 3), "join", subscriber=c)
        net.open.append({"event": slot, "what": f"{len(wave)} viewers arrive", "start_s": round(start, 3), "end_s": round(end, 3)})


def without_congestion(net: Drawn, rng: random.Random, kind: str, load: float) -> None:
    """The events of E11 to E15"""
    links = list(net.ends)
    if kind == "E11":                                    # every link moves by itself between its calm load and 85 %
        for x in links:
            at, i = rng.uniform(12, 25), 1
            while at < LAST_S:
                seconds = rng.uniform(5, 25)
                net.udp(at, "bursts", x, f"up-{x}-{i}", rng.uniform(0.05, 0.85 - load) * net.mbps[x], seconds)
                at, i = at + seconds + rng.uniform(5, 15), i + 1
    elif kind == "E12":                                  # some viewers come later; there is room for all of them at top quality
        for c in rng.sample([c for c in net.top if c != "ctrl"], 3):
            net.add(rng.uniform(FIRST_S, 200), "join", subscriber=c)
    else:
        net.slots = windows(rng, (4, 6), (3, 30)) if kind != "E14" else {}
        for slot, (start, end) in net.slots.items():
            for x in rng.sample(links, rng.randint(1, len(links))):
                if kind == "E15":
                    net.rate(x, f"{slot}-{x}", start, end, round(rng.uniform(0.78, 1.3) * net.mbps[x], 2))
                elif x != "core":
                    more, who = rng.randint(20, 120), net.members[x]
                    for c in who if rng.random() < 0.5 else rng.sample(who, max(1, len(who) // 2)):
                        for at, ms in ((start, net.delay[c] + more), (end, net.delay[c])):
                            net.add(at, "link", **{"from": x, "to": c, "delay_ms": ms, "label": f"{slot}-{c}"})
            if kind == "E13":
                net.open.append({"event": slot, "what": "the path delay steps", "start_s": round(start, 3), "end_s": round(end, 3)})
    if kind != "E13":
        net.should("calm", "no congestion", 15, DURATION - 1, ())


def plans(seed: int, simulator: bool = False) -> list[Plan]:
    out = []
    for name in KINDS:
        kind = name.split("-")[0]
        if simulator and kind not in SIMULATED:
            continue
        net, rng, load = draw(name, seed, simulator)
        if kind in CALM_KINDS:
            without_congestion(net, rng, kind, load)
        elif kind == "E9":
            viewers_arrive(net, rng)
        else:
            congested(net, rng, kind)
        role = "validation" if seed % VALIDATION_EVERY == 0 else "training"
        out.append(net.plan({"scenario": kind, "role": role}, "udp" if simulator else "steady" if kind in CALM_KINDS else "mixed"))
    return out
