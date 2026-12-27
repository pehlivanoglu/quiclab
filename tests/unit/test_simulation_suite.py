"""The scenarios SIM1 to SIM6 (experiments/simulation.py) are the approved ones (docs/design/scenarios.md, section 6). Groups, capacities
and loads are worked out here from the finished plan, not with the suite's own functions."""
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

QUICLAB = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(QUICLAB)]
from experiments import emulation as E  # noqa: E402
from experiments import parts as P0  # noqa: E402
from experiments import simulation as S  # noqa: E402
from tests.unit.test_sim_plan import P, qrun  # noqa: E402  (the simulator's plan reader)

GROUPS = {          # clients behind the congested links, slot by slot
    "SIM1": [[4], [4, 4], [4, 4, 4], [16]] * 3,
    "SIM2": [[10], [3, 18], [2, 6, 15, 22], [10, 48], [12], [4, 10], [3, 8, 12, 18], [8, 52], [22], [2, 15], [4, 6, 10, 22], [18, 48]],
    "SIM4": [[100], [30, 180], [20, 60, 150, 220], [100, 480]],
    "SIM5": [[5, 24, 51], [2, 8, 14, 18, 32, 40], [3, 4, 6, 7, 11, 17, 20, 25, 27, 33, 42, 46], [2, 8, 12, 34, 37, 48, 140]],
    "SIM6": [x for a, d in ((28, 55), (55, 12), (12, 28)) for x in ([a], [1] * 100, [1] * 100 + [5, 12, 28, 55], [1] * 20 + [d])],
}
GROUPS["SIM3"] = [[3 * n for n in slot] for slot in GROUPS["SIM2"]]
CLIENTS = {"SIM1": 17, "SIM2": 100, "SIM3": 300, "SIM4": 1000, "SIM5": 1000, "SIM6": 300}      # SIM1: and ctrl


@pytest.fixture(scope="module")
def plans():
    return {p.info["scenario"]: p for p in S.plans(1)}


def path_of(p, client):
    up = {x["to"]: x["from"] for x in p.topology["links"] if not x["from"].startswith("tx-")}
    out, node = [], client
    while node in up:
        out.append((up[node], node))
        node = up[node]
    return out[::-1]


def limits(p):
    return {(x["from"], x["to"]): x["forward"]["bandwidth_mbps"] for x in p.scenario["links"] if "bandwidth_mbps" in x.get("forward", {})}


def behind(p):
    """{limited link: its clients}"""
    limited, out = limits(p), {}
    for c in p.topology["subscribers"]:
        for hop in path_of(p, c):
            if hop in limited:
                out.setdefault(hop, []).append(c)
    return out


def udp(p, t):
    """{link: UDP on the wire at time t, Mb/s}, one route per link"""
    out = Counter()
    for e in p.scenario["events"]:
        if e["type"] in ("bg", "bursts"):
            seconds, rate = (e["duration_s"], e["rate_mbps"]) if e["type"] == "bg" else (e["bursts"][0][k] for k in ("duration_s", "rate_mbps"))
            _, a, b, _ = p.topology["traffic"]["routes"][e["route"]]["path"]
            out[a, b] += rate * 1.035 * (e["at_s"] <= t < e["at_s"] + seconds)
    return out


def rates(p, t):
    out = limits(p)
    for e in p.scenario["events"]:
        if e["type"] == "link" and e["at_s"] <= t:
            out[e["from"], e["to"]] = e["bandwidth_mbps"]
    return out


def video(p, clients, lowest=False):
    return sum(800 if lowest else p.topology["subscribers"][c]["rate_kbps"] for c in clients) / 1000 * 1.05


@pytest.mark.parametrize("name", GROUPS)
def test_groups_and_loads(plans, name):
    p = plans[name]
    links = behind(p)
    assert len(p.topology["subscribers"]) == CLIENTS[name]
    assert set(p.topology["publishers"]) == {"pub"} and p.topology["publishers"]["pub"]["cc_algo"] == "bbr3"
    assert p.topology["publishers"]["pub"]["ip_ratio"] == 4                  # user, 2026-12-26, testbed and simulator
    slots = P0.timeline(len(p.expect) // 4)
    assert len(slots) == len(GROUPS[name]) == (4 if name in ("SIM4", "SIM5") else 12)
    for (a, b), groups in zip(slots.values(), GROUPS[name]):
        middle = (a + b) / 2 + 3
        load = udp(p, middle)
        mbps = rates(p, middle)
        floor = {x: (load[x] + video(p, links[x], lowest=True)) / mbps[x] for x in links}
        busy = [x for x in links if floor[x] > 1]
        assert sorted(len(links[x]) for x in busy) == groups
        hit = Counter(c for x in busy for c in links[x])
        assert max(hit.values()) == 1                                      # one congested link per client
        for x in links:
            if mbps[x] == 0.7:
                continue
            if x in busy:
                assert floor[x] == pytest.approx(1.2, abs=0.002)
            else:
                assert (load[x] + video(p, links[x])) / mbps[x] == pytest.approx(0.6, abs=0.002)
        planned = next(e for e in p.expect if e["start_s"] <= middle <= e["end_s"])
        assert set(planned["expect"]) == set(hit) and {tuple(x.split("->")) for x in planned["links"]} == set(busy)


@pytest.mark.parametrize("name", GROUPS)
def test_nothing_else_is_ever_congested(plans, name):
    p = plans[name]
    links, congested = behind(p), Counter()
    slots = [(e["start_s"], e["end_s"], set(e["expect"])) for e in p.expect]
    assert all(b[0] - a[1] >= 25 for a, b in zip(slots, slots[1:])) and slots[0][0] >= 20 and slots[-1][1] <= p.scenario["duration_s"] - 22
    edges = sorted({0, p.scenario["duration_s"], *(e["at_s"] for e in p.scenario["events"]),
                    *(e["at_s"] + e["bursts"][0]["duration_s"] for e in p.scenario["events"] if e["type"] == "bursts")})
    for a, b in zip(edges, edges[1:]):
        if b - a < 1e-6:                                                   # the same moment, rounded
            continue
        load, mbps = udp(p, (a + b) / 2), rates(p, (a + b) / 2)
        now = {c for x in links if load[x] + video(p, links[x]) > 0.61 * mbps[x] for c in links[x]}
        assert not now or any(s <= a and b <= e + 1e-6 and now <= c for s, e, c in slots)
        congested.update(dict.fromkeys(now, b - a))
    calm = {c: 1 - (congested[c] + 9 * sum(c in who for *_, who in slots)) / p.scenario["duration_s"] for c in p.topology["subscribers"]}
    private = {c for c in calm if name == "SIM6" and c.startswith("p") and int(c[1:].split("-")[0]) <= 20}
    assert min(v for c, v in calm.items() if c not in private) >= (0.39 if name == "SIM1" else 0.60)
    assert all(calm[c] >= 0.48 for c in private)


@pytest.mark.parametrize("name", GROUPS)
def test_capacity_quality_and_delay(plans, name):
    p = plans[name]
    links, mbps = behind(p), limits(p)
    sub = p.topology["subscribers"]
    leaves = [x for x in links if not any(y[0] == x[1] for y in links)]
    if name == "SIM1":
        assert sorted(mbps.values()) == [50, 50, 50, 50, 200]
    for x in links:
        if x in leaves:
            assert sum(sub[c]["rate_kbps"] == 5000 for c in links[x]) == len(links[x]) // 2 or len(links[x]) == 1
            if name != "SIM1" and mbps[x] > 12:
                assert video(p, links[x]) <= 0.45 * mbps[x] < video(p, links[x]) + 0.45
        else:
            assert mbps[x] == sum(mbps[y] for y in leaves if y[0] == x[1])
    delay = {(x["from"], x["to"]): x.get("forward", {}).get("delay_ms", 0) for x in p.scenario["links"]}
    for c in sub:
        assert sum(delay.get(x, 0) for x in path_of(p, c)) in (8, 15, 25, 40)
        assert all(delay[x] == 0 for x in path_of(p, c) if x in links)                       # a traced link has no delay
    assert {(sub[c]["rate_kbps"], delay[path_of(p, c)[-1]]) for c in sub} == {(q, d) for q in (2000, 5000) for d in (8, 15, 25, 40)}


def test_sim5_has_every_queue_on_all_sizes(plans):
    p = plans["SIM5"]
    links = behind(p)
    aqm = {(a, b): q for a, r in p.scenario["routers"].items() for b, q in r["egress"].items()}
    leaves = [x for x in links if x[0] != "r0"]
    sizes = {k: [len(links[x]) for x in leaves if aqm[x]["aqm"] == k] for k in S.AQMS}
    assert all(aqm[x]["aqm"] == "pfifo" for x in links if x[0] == "r0") and len(leaves) == 50
    assert all(len(v) in (12, 13) and min(v) <= 4 and max(v) >= 46 for v in sizes.values())
    in_c = [tuple(x.split("->")) for x in p.expect[2]["links"]]
    assert Counter(aqm[x]["aqm"] for x in in_c) == dict.fromkeys(S.AQMS, 3)
    for x, q in aqm.items():                                               # 150 ms, RED 30 / 100 / 200 ms
        ms = q["queue_limit_packets"] * 1500 * 8 / limits(p)[x] / 1000
        assert ms == pytest.approx(200 if q["aqm"] == "red" else 150, rel=0.01) or q["queue_limit_packets"] == 1000 and ms > 150
        if q["aqm"] == "red":
            assert [q[k] * 8 / limits(p)[x] / 1000 for k in ("red_min_bytes", "red_max_bytes")] == pytest.approx([30, 100], rel=1e-3)


def test_repetitions_move_the_slots_only(plans):
    other = {p.info["scenario"]: p for p in S.plans(2)}
    again = {p.info["scenario"]: p for p in S.plans(1)}
    for name, p in plans.items():
        q = other[name]
        assert again[name] == p
        assert q.topology["subscribers"] == p.topology["subscribers"] and q.scenario["links"] == p.scenario["links"]
        assert [e["links"] for e in q.expect] == [e["links"] for e in p.expect]
        starts = [[e["start_s"] for e in x.expect] for x in (p, q)]
        assert starts[0] != starts[1] and all(0 <= t - a <= 3 for s in starts for t, (a, _) in zip(s, P0.timeline().values()))
        assert all(e["start_s"] == f["start_s"] for e, f in zip(p.expect, plans["SIM1"].expect))
        seeds = [e["seed"] for e in p.scenario["events"] if "seed" in e]
        assert len(set(seeds)) == len(seeds)


def test_the_bridge_is_the_same_plan_on_the_testbed(plans):
    n4 = next(p for p in E.plans(1) if p.info["scenario"] == "N4")
    assert n4.simulator is None and plans["SIM1"].simulator == ()
    assert (n4.topology, n4.scenario, n4.expect) == (plans["SIM1"].topology, plans["SIM1"].scenario, plans["SIM1"].expect)


@pytest.mark.parametrize("name", GROUPS)
def test_the_simulator_takes_the_plan(plans, name, tmp_path, monkeypatch):
    p = plans[name]
    monkeypatch.setattr(P, "traffic_route_ips", qrun.R.scale_ext.traffic_route_ips)                # as in a real run
    (tmp_path / "topology.yaml").write_text(yaml.dump(p.topology, Dumper=yaml.CSafeDumper))
    (tmp_path / "scenario.yaml").write_text(yaml.dump(p.scenario, Dumper=yaml.CSafeDumper))
    fast = "--fast-links" in p.simulator
    lines = P.build(tmp_path, tmp_path, 1, "matched", ports="route" if fast else "global", fast_links=fast)
    records = [(x.split()[0], dict(w.split("=", 1) for w in x.split()[1:])) for x in lines]
    traced = {(r["node"], r["peer"]) for kind, r in records if kind == "monitor" and r["trace"] == "1"}
    assert traced == set(limits(p))
    rate = {}
    for kind, r in records:
        if kind == "link":
            rate |= {(r["a"], r["b"]): int(r["rate_ab"]), (r["b"], r["a"]): int(r["rate_ba"])}
    assert all(rate.pop(x) == round(m * 1e6) for x, m in limits(p).items())
    assert set(rate.values()) == {100_000_000_000 if fast else 10_000_000_000}
    falls = [r for kind, r in records if kind == "linkevent"]
    assert len(falls) == (3 * 440 if name == "SIM6" else 0) and {r["limit_p"] for r in falls} <= {"10", "150"}
