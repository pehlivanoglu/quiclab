"""The audit's right answers follow from its plans (experiments/audit.py). The load is worked out here from the finished plan, not
with the suite's own functions."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments import audit as A  # noqa: E402


@pytest.fixture(scope="module")
def plans():
    return {seed: A.plans(seed) for seed in (1, 2, 3)}


def own(plans):
    return [p for p in plans if p.info["kind"] != "others"]


def path_of(topology, client):
    up = {link["to"]: link["from"] for link in topology["links"] if not link["from"].startswith("tx-")}
    out, node = [], client
    while node in up:
        out.append((up[node], node))
        node = up[node]
    return out


def loads_at(p, t):
    """{link: load} of the rate-limited links at time t, from the video of the clients that are there and the UDP bursts"""
    limit = {(x["from"], x["to"]): x["forward"]["bandwidth_mbps"] for x in p.scenario["links"] if "bandwidth_mbps" in x.get("forward", {})}
    gone, mbps = set(), {}
    joins = {e["subscriber"]: e["at_s"] for e in p.scenario["events"] if e["type"] == "join"}
    for e in p.scenario["events"]:
        if e["type"] == "link" and "bandwidth_mbps" in e and e["at_s"] <= t:
            limit[e["from"], e["to"]] = e["bandwidth_mbps"]
        if e["type"] == "leave" and e["at_s"] <= t:
            gone.add(e["subscriber"])
        if e["type"] == "bursts" and e["at_s"] <= t < e["at_s"] + e["bursts"][0]["duration_s"]:
            route = p.topology["traffic"]["routes"][e["route"]]["path"]
            mbps[route[1], route[2]] = mbps.get((route[1], route[2]), 0) + e["bursts"][0]["rate_mbps"] * 1.035
    for c, x in p.topology["subscribers"].items():
        if c not in gone and joins.get(c, 0) <= t:
            for hop in path_of(p.topology, c):
                mbps[hop] = mbps.get(hop, 0) + x["rate_kbps"] / 1000 * 1.05
    return {f"{a}->{b}": mbps.get((a, b), 0) / rate for (a, b), rate in limit.items()}


def test_names_and_kinds(plans):
    for some in plans.values():
        assert len({p.name for p in some}) == len(some)
    assert {p.info["kind"] for p in plans[1]} == {"calm", "delay", "load", "noise", "group", "churn", "fast", "traffic", "long", "fault", "others"}
    assert [p.name for p in A.plans(1, quick=True)] == list(A.QUICK)


def test_the_expected_links_are_the_overloaded_ones(plans):
    checked = 0
    for p in own(plans[1]):
        tcp = any(e["type"] == "flow" for e in p.scenario["events"])
        if tcp and p.info["kind"] != "fast" or p.info["kind"] in ("delay", "noise", "traffic") or p.info["aqm"] == "fq_codel":
            continue                                                     # not decided by the load of UDP
        for e in p.expect:
            mid = (e["start_s"] + e["end_s"]) / 2
            over = {link for link, x in loads_at(p, mid).items() if x > 1}
            assert over == set(e["links"]), (p.name, e["event"], over)
            assert all(x < 0.95 or x > 1.15 for x in loads_at(p, mid).values()), (p.name, e["event"])
            checked += 1
    assert checked > 150


def test_nobody_has_two_congested_links_at_once(plans):
    for some in plans.values():
        for p in own(some):
            for e in p.expect:
                clients = [c for x in e["links"].values() for c in x]
                assert len(clients) == len(set(clients)) and sorted(clients) == e["expect"], p.name
                for link, members in e["links"].items():
                    for c in members:
                        on_path = {f"{a}->{b}" for a, b in path_of(p.topology, c)}
                        assert on_path & set(e["links"]) == {link}, (p.name, e["event"], c)


def test_fq_codel_protects_the_small_flows(plans):
    p = next(p for p in plans[1] if p.name == "group-bbr2-fq_codel")
    links = {e["event"]: e["links"] for e in p.expect}
    # leaf a: 40 Mb/s for 14 flows, 2.9 each; a 2.5 Mb/s video fits. Leaf b: 25 for 13, 1.9 each. core: 90 for 20, 4.5 each, 5.0 for the large ones
    assert links["two"] == {"r1->ra": ["a1", "a3", "a4"], "r1->rb": ["b1", "b2", "b3"]}
    assert links["core"] == {"r0->r1": ["a1", "a4", "b2", "c3"]}
    fast = next(p for p in plans[1] if p.name == "fast-fq_codel")
    assert fast.expect[0]["expect"] == []                                # 400 Mb/s for 24 flows


def test_queue_limits(plans):
    def limit(name, router="r1", to="ra"):
        return next(p for p in plans[1] if p.name == name).scenario["routers"][router]["egress"][to].get("queue_limit_packets")
    assert limit("fast-codel") == limit("fast-pie") == limit("fast-pfifo") == 5000      # 150 ms of 400 Mb/s
    assert limit("fast-codel-1000") == limit("fast-pie-1000") == 1000
    assert limit("group-bbr2-codel") == 1000 and limit("group-bbr2-pfifo") == 500 and limit("fast-fq_codel") is None


def test_everybody_behind_an_expected_link_is_expected(plans):
    for p in own(plans[1]):
        if p.info["aqm"] == "fq_codel":
            continue
        there = {e["subscriber"]: e["at_s"] for e in p.scenario["events"] if e["type"] == "join"}
        left = {e["subscriber"]: e["at_s"] for e in p.scenario["events"] if e["type"] == "leave"}
        for e in p.expect:
            for link, members in e["links"].items():
                behind = {c for c in p.topology["subscribers"] if link in {f"{a}->{b}" for a, b in path_of(p.topology, c)}
                          and there.get(c, 0) < e["start_s"] and left.get(c, 1e9) > e["start_s"]}
                assert behind == set(members), (p.name, e["event"], link)


def test_calm_time(plans):
    for some in plans.values():
        for p in own(some):
            busy = sorted((e["start_s"], e["end_s"]) for e in p.expect if e["expect"])
            assert not busy or busy[0][0] >= 10
            assert all(b[0] - a[1] >= 9 for a, b in zip(busy, busy[1:])), p.name


def test_delay_steps(plans):
    p = next(p for p in plans[1] if p.name == "delay-cubic")
    first = p.expect[0]
    assert set(first["expect"]) == {c for c, ms in first["added_ms"].items() if ms > 100}
    steps = [e for e in p.scenario["events"] if e["type"] == "link" and e["to"] == "a1"]
    assert [round(b["at_s"] - a["at_s"], 3) for a, b in zip(steps[::2], steps[1::2])] == [3, 3, 3, 3, 3, 0.1, 0.6]
    assert steps[0]["delay_ms"] - steps[1]["delay_ms"] == first["added_ms"]["a1"]
    assert {ms for e in p.expect[:5] for ms in e["added_ms"].values()} == set(A.ADDED_MS)
