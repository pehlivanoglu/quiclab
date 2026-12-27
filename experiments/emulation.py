"""The 26 emulation scenarios (docs/design/scenarios.md, sections 3 to 5), some of them with fixed quality, and the Copa test. The user starts them.

    .venv/bin/python experiments/run.py plan emulation --repeat 10           # 170 runs: ten seeds of the matched sets, five of the others
    .venv/bin/python experiments/run.py start emulation --only Q1,S8 --background

T1  r0 ==core 200==> four leaves of 50 Mb/s, 4 clients each
T2  r0 ==200==> 8 clients, twice
T3  r0 ==nb 120==> home 45 (4 clients), venue 50 (6), office 25 (3);  r0 ==12==> one phone, three times
and `ctrl` at r0, which shares no limited link. Loads, queues, slots and recipes: experiments/parts.py.
"""
from __future__ import annotations

import random
from itertools import cycle, islice

from experiments.parts import FAR_MS, MIDDLE, NEAR_MS, ROUNDS, SCREEN, TOP, Net, assign, timeline, turned
from experiments.simulation import bridge
from quiclab.campaign import Plan

BBR, CUBIC, COPA = "bbr3", "cubic", "copa"
MIX = (BBR, BBR, CUBIC, COPA)
REPEATS = {"Q": 10, "K": 10, "C": 10, "S": 5, "N": 5, "R": 5}                # by the first letter of the name
DEVELOPMENT = ("S1", "S5", "S8", "S11", "N1", "N4")                         # all others are held out
JITTER = {"jitter_ms": 5, "jitter_distribution": "truncnormal", "jitter_keep_order": True}        # cut at 15 ms
LEAVES, PORTS, SITES, PHONES = ("l1", "l2", "l3", "l4"), ("p1", "p2"), ("home", "venue", "office"), ("m1", "m2", "m3")

# group -> (top qualities, controllers of the default mix)
T1 = {x: ((TOP, TOP, MIDDLE, MIDDLE), MIX) for x in LEAVES}
T2 = {x: ((SCREEN, SCREEN, TOP, TOP, *(MIDDLE,) * 4), MIX * 2) for x in PORTS}
T3 = {"home": ((SCREEN, TOP, MIDDLE, MIDDLE), MIX), "venue": ((*(TOP,) * 3, *(MIDDLE,) * 3), (*(BBR,) * 3, CUBIC, CUBIC, COPA)),
      "office": ((TOP, MIDDLE, MIDDLE), (BBR, CUBIC, COPA)), "phones": ((TOP, MIDDLE, MIDDLE), (BBR, BBR, COPA))}
MBPS = {"core": 200, **dict.fromkeys(LEAVES, 50), **dict.fromkeys(PORTS, 200), "nb": 120, "home": 45, "venue": 50, "office": 25, **dict.fromkeys(PHONES, 12)}


def two(a: str, b: str, sizes=(4, 6, 3, 3)) -> dict[str, tuple[str, ...]]:
    """Two controllers in T3, as equal as the group sizes allow, and equal in total"""
    out, turn = {}, cycle(((a, b), (b, a)))
    for group, n in zip(T3, sizes):
        out[group] = tuple(islice(cycle(next(turn) if n % 2 else (a, b)), n))
    return out


def network(name: str, seed: int, groups: dict, cc: dict[str, tuple[str, ...]] | None = None, aqm: str | dict[str, str] = "pfifo",
            mbps: dict[str, float] | None = None, delays=NEAR_MS, **more) -> Net:
    """T1, T2 or T3. Who gets which quality, delay and controller changes with the seed, but is the same in every scenario of a topology;
    another set of controllers leaves quality and delay as they are. aqm: of all links, or by link (others pfifo)"""
    net, mbps = Net(name, seed, **more), MBPS | (mbps or {})
    queue = (lambda x: aqm.get(x, "pfifo")) if isinstance(aqm, dict) else (lambda x: aqm)
    quality = [list(q) for q, _ in groups.values()]
    ms = assign(groups, [list(islice(cycle(delays[i:] + delays[:i]), len(q))) for i, q in enumerate(quality)], [quality], f"delay-{seed}")
    ccs = assign(groups, [list((cc or {}).get(g, usual)) for g, (_, usual) in groups.items()], [quality, ms], f"cc-{seed}")
    members = {}
    for i, group in enumerate(groups):
        members[group] = [f"{group}-c{j + 1}" for j in range(len(quality[i]))] if group != "phones" else [f"{x}-c1" for x in PHONES]
        for j, c in enumerate(members[group]):
            net.top[c], net.delay[c], net.cc[c] = quality[i][j], ms[i][j], ccs[i][j]
            net.router[c] = group if group != "phones" else PHONES[j]
    above = "core" if "l1" in groups else "nb" if "home" in groups else None
    if above:
        net.link(above, "r0", [c for g in groups if g != "phones" for c in members[g]], mbps[above], queue(above))
    for group in groups:
        for x, who in ([(group, members[group])] if group != "phones" else [(x, [f"{x}-c1"]) for x in PHONES]):
            net.link(x, above if above and group != "phones" else "r0", who, mbps[x], queue(x))
    net.top["ctrl"], net.delay["ctrl"], net.router["ctrl"], net.cc["ctrl"] = MIDDLE, 15, "r0", BBR
    return net


def only(cc: str, groups=T1) -> dict[str, tuple[str, ...]]:
    return {g: (cc,) * len(q) for g, (q, _) in groups.items()}


def base_story(net: Net, recipe: str = "MIX") -> None:
    for n in range(1, ROUNDS + 1):
        for slot, links in (("A", ("l1",)), ("B", ("l2", "l3")), ("C", ("l1", "l2", "l4"))):
            net.slot(f"{slot}{n}", turned(links, LEAVES, n), recipe=recipe)
        net.slot(f"D{n}", ("core",), recipe=recipe)


def matched(seed: int) -> list[Net]:
    """Q1 is the base story; every other one changes one thing"""
    out = [network(f"{x}-busy-region-evening{more}", seed, T1, **changes) for x, more, changes in (
        ("Q1", "", {}), ("Q2", "-codel", {"aqm": "codel"}), ("Q3", "-fqcodel", {"aqm": "fq_codel"}), ("Q4", "-pie", {"aqm": "pie"}),
        ("Q5", "-red", {"aqm": "red"}), ("K1", "-shifted-keyframes", {}),
        ("C1", "-one-controller-per-group", {"cc": {x: (cc,) * 4 for x, cc in zip(LEAVES, (COPA, BBR, CUBIC, BBR))}}),
        ("C2", "-controllers-swapped", {"cc": {x: (cc,) * 4 for x, cc in zip(LEAVES, (BBR, CUBIC, COPA, BBR))}}))]
    for net in out:
        base_story(net)
    shifted = out[5]
    for k, x in enumerate(LEAVES):                       # spread over the second, and over it within every leaf
        for j, c in enumerate(shifted.members[x]):
            shifted.phase[c] = round((4 * j + k) * 1000 / 16)
    return out


def stories(seed: int) -> list[Net]:
    """Every story has ROUNDS rounds of its slots; `turned` moves the links on from round to round"""
    out, rounds = [], range(1, ROUNDS + 1)

    def new(name: str, groups: dict, **more) -> Net:
        out.append(network(name, seed, groups, **more))
        return out[-1]

    s = new("S1-evening-peering-peak", T2)
    for n in rounds:
        s.slot(f"A{n}", turned(("p1",), PORTS, n), recipe="TCP")
        s.slot(f"B{n}", turned(("p2",), PORTS, n), recipe="TCP")
        s.slot(f"C{n}", turned(PORTS, PORTS, n), recipe="TCP")
        s.slot(f"D{n}", turned(PORTS, PORTS, n), recipe="TCP", stagger=(0, 4))

    s = new("S2-derby-night", T2, aqm="red", mbps=dict.fromkeys(PORTS, 100), slots=timeline(first=60))
    late = [s.members[p][j] for j in random.Random(f"join-{seed}").sample(range(8), 4) for p in PORTS]
    for i, c in enumerate(late):
        s.add(12 + 4 * i, "join", subscriber=c)
    for n in rounds:
        for slot, links in (("A", ("p1",)), ("B", ("p2",)), ("C", PORTS), ("D", PORTS)):
            s.slot(f"{slot}{n}", turned(links, PORTS, n), recipe="MIX")

    s = new("S3-overseas-viewers", T2, aqm="codel", delays=FAR_MS)
    for n in rounds:
        for slot, links in (("A", ("p1",)), ("B", PORTS), ("C", PORTS), ("D", ("p2",))):
            s.slot(f"{slot}{n}", turned(links, PORTS, n), recipe="MIX")

    s = new("S4-cable-evening", T2, aqm="pie")
    for n in rounds:
        one, other = turned(PORTS, PORTS, n)
        s.slot(f"A{n}", (other,), recipe="TCP")
        s.slot(f"B{n}", PORTS, recipe="TCP")
        start, end = s.slots[f"C{n}"]                    # the second group appears and disappears beside the first
        s.overload(one, f"C{n}-{one}", start, end, "TCP")
        s.overload(other, f"C{n}-{other}", start + 10, end - 10, "TCP")
        s.should(f"C{n}", f"{one} all the time, {other} in the middle of it", start, end, PORTS)
        s.slot(f"D{n}", (one,), recipe="TCP")

    s = new("S5-travelling-bottleneck", T1, delays=FAR_MS, slots=timeline(lengths={"A": 15, "B": 15, "C": 35, "D": 15, "E": 15}))
    for n in rounds:
        for slot, links in (("A", ("l1", "l2")), ("B", ("core",)), ("C", ("l3", "l4")), ("D", ("core",)), ("E", ("l1", "l3"))):
            s.slot(f"{slot}{n}", links if links == ("core",) else turned(links, LEAVES, n), recipe="TCP")

    s = new("S6-ordinary-weekday", T1, aqm="red", mbps={"core": 400, **dict.fromkeys(LEAVES, 100)})
    for n in rounds:
        for slot, links, load in (("A", LEAVES, 0.85), ("B", turned(("l2",), LEAVES, n), 1.0), ("D", ("core",), 0.85)):
            start, end = s.slots[f"{slot}{n}"]
            for x in links:                              # video at top quality counts here
                s.udp(start, "bursts", x, f"{slot}{n}-{x}", (load - 0.6) * s.mbps[x], end - start)
            if load < 1:
                s.should(f"{slot}{n}", f"{', '.join(links)} at {load:.0%}", start, end, ())
            else:
                s.open.append({"event": f"{slot}{n}", "what": f"{', '.join(links)} at {load:.0%}", "start_s": start, "end_s": end})
        s.slot(f"C{n}", turned(("l1", "l3"), LEAVES, n), recipe="MIX")
    s.expect.sort(key=lambda e: e["start_s"])

    s = new("S7-half-time-break", T1, aqm="codel", slots=timeline(lengths={"A": 10, "B": 35, "C": 35, "D": 15}))
    rng = random.Random(f"visits-{seed}")                # in the first round one client leaves, one pauses and two come
    leaver, sleeper, *new_ones = (rng.choice(s.members[x]) for x in LEAVES)
    b, c = s.slots["B1"][0], s.slots["C1"][0]
    s.add(b + 12, "leave", subscriber=leaver)
    s.add(b + 20, "pause", subscriber=sleeper, duration_s=5)
    for x, before in zip(new_ones, (20, 18)):
        s.add(c - before, "join", subscriber=x)
    for n in rounds:
        for slot, links in (("A", ("l1",)), ("B", ("l1", "l2")), ("C", ("l3", "l4"))):
            s.slot(f"{slot}{n}", turned(links, LEAVES, n), recipe="MIX", gone=() if n == 1 else (leaver,))
        s.slot(f"D{n}", ("core",), recipe="MIX", gone=(leaver,))

    s = new("S8-family-and-sports-bar", T3)
    for n in rounds:
        s.slot(f"A{n}", turned(("home",), SITES, n), recipe="TCP")
        s.slot(f"B{n}", turned(("home", "venue"), SITES, n), recipe="TCP")
        s.slot(f"C{n}", turned(("venue", "office"), SITES, n), turned(("m1",), PHONES, n), recipe="TCP")
        s.slot(f"D{n}", ("nb",), recipe="TCP")

    s = new("S9-mixed-neighbourhood", T3, aqm={"home": "pie", "office": "red"})
    for n in rounds:
        for slot, links in (("A", ("office",)), ("B", ("home", "office")), ("C", SITES)):
            s.slot(f"{slot}{n}", turned(links, SITES, n), recipe="TCP")
        s.slot(f"D{n}", ("nb",), recipe="TCP")

    s = new("S10-train-commuters", T3, cc=two(BBR, CUBIC))
    s.access.update(dict.fromkeys((*s.members["venue"], *(f"{x}-c1" for x in PHONES)), JITTER))
    for n in rounds:
        s.slot(f"A{n}", falls=PHONES)
        s.slot(f"B{n}", turned(("venue",), SITES, n), recipe="MIX")
        s.slot(f"C{n}", ("nb",), PHONES, recipe="MIX")
        s.slot(f"D{n}", falls=PHONES, to=1.5)

    s = new("S11-modern-home-routers", T3, aqm="fq_codel")
    for n in rounds:
        for slot, links in (("A", ("home",)), ("B", ("home", "venue")), ("C", SITES), ("D", ("venue",))):
            s.slot(f"{slot}{n}", turned(links, SITES, n), recipe="MANY")

    s = new("S12-small-office-shaper", T3, aqm="codel", cc=two(BBR, COPA))
    s.access.update(dict.fromkeys(s.top, {"loss_pct": 0.1}))
    for n in rounds:
        for slot, links in (("A", ("office",)), ("B", ("venue", "office")), ("C", ("home", "office")), ("D", SITES)):
            s.slot(f"{slot}{n}", turned(links, SITES, n), recipe="TCP")
    return out


def quiet_evening(seed: int) -> Net:
    """N1: the links move between 60 and 75 % load, never all together. Without web transfers: their bursts congest a link for a moment"""
    net = network("N1-quiet-evening", seed, T1)
    for i, x in enumerate(("core", *LEAVES)):
        for j, at in enumerate(range(15 + 4 * i, net.duration - 20, 30)):
            net.udp(at, "bursts", x, f"up-{x}-{j + 1}", 0.15 * net.mbps[x], 12)
    net.should("calm", "60 to 75 % load", 15, net.duration - 1, ())
    return net


def noisy_air(seed: int) -> Net:
    """N2: jitter, loss and small steps of the rate, but no congestion; without web transfers, as N1"""
    halves, copas = two(BBR, CUBIC), two(BBR, COPA)
    net = network("N2-noisy-air", seed, T3, cc={"home": copas["home"], "venue": halves["venue"], "office": copas["office"], "phones": (BBR,) * 3})
    net.access.update(dict.fromkeys(net.members["venue"], JITTER) | dict.fromkeys(net.members["home"] + net.members["office"], {"loss_pct": 0.5}))
    for slot, (start, end) in net.slots.items():
        for x in PHONES:
            net.rate(x, f"{slot}-{x}", start, end, 10)
    net.should("noise", "late frames are not caused by the network", 15, net.duration - 1, ())
    return net


def route_change(seed: int) -> Net:
    """N3: delays rise together without any queue: +60 ms is ambiguous, +120 ms is late"""
    net = network("N3-route-change", seed, T2, slots=timeline(lengths={"A": 10, "B": 10, "C": 10}))
    for slot, (start, end) in net.slots.items():
        n = int(slot[1:])
        port = net.members[turned(("p1",), PORTS, n)[0]]
        who, more = {"A": (port, 60), "B": (port, 120), "C": ([c for p in PORTS for c in net.members[p][(n - 1) % 2::2]], 120)}[slot[0]]
        for c in who:
            for at, ms in ((start, net.delay[c] + more), (end, net.delay[c])):
                net.add(at, "link", **{"from": net.router[c], "to": c, "delay_ms": ms, "label": f"{slot}-{c}"})
        event = {"event": slot, "what": f"+{more} ms for {len(who)} clients", "start_s": start, "end_s": end}
        if more > 100:
            net.expect.append(event | {"expect": sorted(who), "links": {f"{net.router[c]}->{c}": [c] for c in who}})
        else:
            net.open.append(event)
    return net


def planned_overload_pie(seed: int) -> Net:
    net = network("N5-planned-overload-pie", seed, T1, aqm="pie", cc=dict.fromkeys(LEAVES, (BBR, BBR, CUBIC, CUBIC)))
    base_story(net, "UDP120")
    return net


def rough_radio(seed: int) -> Net:
    """R1: CUBIC with loss and Copa with jitter fail by themselves"""
    net = network("R1-rough-radio", seed, T1, cc=dict.fromkeys(LEAVES, (CUBIC, CUBIC, COPA, COPA)))
    net.access.update({c: {"loss_pct": 1} if cc == CUBIC else JITTER for c, cc in net.cc.items() if c != "ctrl"})
    base_story(net)
    return net


def finished(net: Net, background: str = "mixed") -> Plan:
    short = net.name.split("-")[0]
    return net.plan({"scenario": short, "role": "development" if short in DEVELOPMENT else "held out"}, background)


def copa(seed: int) -> list[Plan]:
    """Copa with mvfst's default and with copaUseRttStanding, with and without jitter; the rest is the same (user, 2026-12-26)"""
    out = []
    for jitter in (False, True):
        for standing in (False, True):
            net = network(f"copa-{'jitter' if jitter else 'smooth'}-{'standing' if standing else 'default'}", seed, T1, cc=only(COPA),
                          slots={"A": (40, 50)}, duration=80)
            net.cc["ctrl"], net.abr = COPA, "fixed"
            net.server = {"copa_rtt_standing": True} if standing else {}
            net.access.update(dict.fromkeys(net.top, JITTER) if jitter else {})
            net.slot("A", ("l1", "l2"))
            out.append(net.plan({"scenario": "copa", "standing": standing, "jitter": jitter}))
    return out


def fixed(seed: int) -> list[Plan]:
    """The same runs without bitrate adaptation. Q1 to Q5 have every queue and all three controllers, but only the recipe MIX. S8 adds
    greedy TCP and a line whose rate falls, S11 many small TCP flows, N5 plain UDP: with them every kind of congestion is there"""
    nets = [*matched(seed)[:5], *(n for n in stories(seed) if n.name.split("-")[0] in ("S8", "S11"))]
    out = []
    for net, background in (*((n, "mixed") for n in nets), (planned_overload_pie(seed), "udp")):
        short, _, rest = net.name.partition("-")
        repeats, net.name, net.abr = REPEATS[short[0]], f"{short}fixed-{rest}", "fixed"
        if seed <= repeats:
            out.append(finished(net, background))
    return out


def plans(seed: int, test: str = "") -> list[Plan]:
    if test == "copa":
        return copa(seed)
    if test == "fixed":
        return fixed(seed)
    n4 = bridge(seed, testbed=True)
    n4.info["role"] = "development"
    out = [*map(finished, matched(seed)), *map(finished, stories(seed)), finished(quiet_evening(seed), "steady"), finished(noisy_air(seed), "steady"),
           finished(route_change(seed)), n4, finished(planned_overload_pie(seed), "udp"), finished(rough_radio(seed))]
    return [p for p in out if seed <= REPEATS[p.name[0]]]
