"""The 26 emulation scenarios (experiments/emulation.py) are the approved ones (docs/design/scenarios.md, sections 3 to 5). Groups and loads
are worked out here from the finished plan, not with the suite's own functions."""
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments import emulation as E  # noqa: E402
from quiclab import campaign as Q  # noqa: E402

BASE = [[4], [4, 4], [4, 4, 4], [16]]
ALL3, NB, LINES = [3, 4, 6], [13], [1, 1, 1]
GROUPS = {          # clients behind the congested links, slot by slot, three rounds
    **dict.fromkeys(("Q1", "Q2", "Q3", "Q4", "Q5", "K1", "C1", "C2", "N4", "N5", "R1"), BASE * 3),
    "S1": [[8], [8], [8, 8], [8, 8]] * 3, "S2": [[8], [8], [8, 8], [8, 8]] * 3, "S3": [[8], [8, 8], [8, 8], [8]] * 3, "S4": [[8], [8, 8], [8, 8], [8]] * 3,
    "S5": [[4, 4], [16], [4, 4], [16], [4, 4]] * 3, "S6": [[], [4, 4], []] * 3,
    "S7": [[4], [4, 4], [4, 4], [15], *([4], [4, 4], [3, 4], [15]) * 2],                         # from the second round on one client is gone
    "S8": [[4], [4, 6], [1, 3, 6], NB, [6], [3, 6], [1, 3, 4], NB, [3], [3, 4], [1, 4, 6], NB],
    "S9": [[3], [3, 4], ALL3, NB, [4], [4, 6], ALL3, NB, [6], [3, 6], ALL3, NB],
    "S10": [LINES, [6], [*LINES, 13], LINES, LINES, [3], [*LINES, 13], LINES, LINES, [4], [*LINES, 13], LINES],
    "S11": [[4], [4, 6], ALL3, [6], [6], [3, 6], ALL3, [3], [3], [3, 4], ALL3, [4]],
    "S12": [[3], [3, 6], [3, 4], ALL3, [4], [3, 4], [4, 6], ALL3, [6], [4, 6], [3, 6], ALL3], "N1": [[]], "N2": [[]], "N3": [[1] * 8] * 6}
RECIPE = {**dict.fromkeys(("Q1", "Q2", "Q3", "Q4", "Q5", "K1", "C1", "C2", "R1", "S2", "S3", "S7", "S10"), (1.1, 12)),
          **dict.fromkeys(("S1", "S4", "S5", "S8", "S9", "S12"), (0, 3)), "S11": (0, 0.6), "N4": (1.2, 0), "N5": (1.2, 0), "S6": (1.1, 12)}
QUEUE = {"Q2": "codel", "Q3": "fq_codel", "Q4": "pie", "Q5": "red", "S2": "red", "S3": "codel", "S4": "pie", "S6": "red", "S7": "codel", "S11": "fq_codel",
         "S12": "codel", "N5": "pie"}
TCP_WIRE, UDP_WIRE = 1514 / 1448, 1.035


@pytest.fixture(scope="module")
def plans():
    return {seed: {p.info["scenario"]: p for p in E.plans(seed)} for seed in (1, 2)}


def path_of(p, client):
    up = {x["to"]: x["from"] for x in p.topology["links"] if not x["from"].startswith(("tx-", "pub"))}
    out, node = [], client
    while node in up:
        out.append((up[node], node))
        node = up[node]
    return out[::-1]


def limits(p):
    return {(x["from"], x["to"]): x["forward"]["bandwidth_mbps"] for x in p.scenario["links"] if "bandwidth_mbps" in x.get("forward", {})}


def behind(p):
    out = {x: [] for x in limits(p)}
    for c in p.topology["subscribers"]:
        for hop in path_of(p, c):
            if hop in out:
                out[hop].append(c)
    return out


def hop(p, e):
    return tuple(p.topology["traffic"]["routes"][e["route"]]["path"][1:3])


def video(p, clients, lowest=False):
    return sum(800 if lowest else p.topology["subscribers"][c]["rate_kbps"] for c in clients) / 1000 * 1.05


def calm(p, link):
    """mean background of the link in calm times, on the wire"""
    out = 0
    for e in p.scenario["events"]:
        if e["type"] == "bg" and hop(p, e) == link:
            out += e["rate_mbps"] * (TCP_WIRE if e["process"] == "tcp" else UDP_WIRE)
        elif e["type"] == "salvo" and hop(p, e) == link:
            assert e["at_s"] == 15 and all(f["bytes"] <= 3e6 for f in e["flows"])
            out += sum(f["bytes"] for f in e["flows"]) * 8 / 1e6 * TCP_WIRE / e["duration_s"]
    return out


def test_the_list(plans):
    assert set(plans[1]) == set(GROUPS) and len(plans[1]) == 26
    assert sum(len(E.plans(seed)) for seed in range(1, 12)) == 170
    assert [k for k, p in plans[1].items() if p.info["role"] == "development"] == ["S1", "S5", "S8", "S11", "N1", "N4"]
    assert {k: p.scenario["duration_s"] for k, p in plans[1].items() if p.scenario["duration_s"] != 580} == {"S2": 620, "S5": 725, "S7": 640, "N3": 360}


@pytest.mark.parametrize("name", GROUPS)
def test_a_plan_is_valid_and_calm_at_60_percent(plans, name, tmp_path):
    p = plans[1][name]
    Q.write_plan(tmp_path, p)
    links = behind(p)
    assert len(p.topology["subscribers"]) == 17 and not any("ctrl" in x for x in links.values())
    queues = {(a, b): q for a, r in p.scenario["routers"].items() for b, q in r["egress"].items()}
    assert set(queues) == set(links)
    for x, mbps in limits(p).items():
        assert (calm(p, x) + video(p, links[x])) / mbps == pytest.approx(0.6, abs=0.006)
        want = {"home": "pie", "office": "red"}.get(x[1], "pfifo") if name == "S9" else QUEUE.get(name, "pfifo")
        assert queues[x]["aqm"] == want
        if want != "fq_codel":
            ms = queues[x]["queue_limit_packets"] * 12 / mbps
            assert ms == pytest.approx(200 if want == "red" else 150, rel=0.01) or queues[x]["queue_limit_packets"] == 1000 and ms > 150
        assert queues[x].get("ecn", False) is False
    for x in p.scenario["links"]:                                              # the router trace needs limited links without delay or jitter
        assert not ("bandwidth_mbps" in x.get("forward", {}) and len(x["forward"]) > 1)


@pytest.mark.parametrize("name", GROUPS)
def test_the_planned_links_are_the_congested_ones(plans, name):
    p = plans[1][name]
    links, mbps = behind(p), limits(p)
    assert [sorted(map(len, e["links"].values())) for e in p.expect] == GROUPS[name]
    for e in p.expect:
        assert len(e["expect"]) == len(set(e["expect"])), "a client has two congested links"
        assert e["expect"] == sorted(c for x in e["links"].values() for c in x)
    if name in ("N1", "N2", "N3"):
        assert any(e["type"] == "salvo" for e in p.scenario["events"]) == (name == "N3"), "web transfers would congest N1 and N2"
        if name != "N3":                                                       # the paced flows of a link never all start together
            starts = {}
            for e in p.scenario["events"]:
                if e.get("process") == "tcp":
                    starts.setdefault(e["route"], []).append(e["phase_s"])
            for x in starts.values():
                assert [b - a for a, b in zip(x, x[1:])] == pytest.approx([4 / len(x)] * (len(x) - 1), abs=0.002) and x[-1] < 4
        extra = Counter()
        for e in p.scenario["events"]:
            assert e["type"] != "flow"
            if e["type"] == "bursts":
                extra[hop(p, e)] = max(extra[hop(p, e)], e["bursts"][0]["rate_mbps"] * UDP_WIRE / mbps[hop(p, e)])
            if "bandwidth_mbps" in e:
                assert e["bandwidth_mbps"] in (10, 12)
        assert all(v == pytest.approx(0.15, abs=0.001) for v in extra.values()) and len(extra) == (5 if name == "N1" else 0)
        return
    left = {e["subscriber"]: e["at_s"] for e in p.scenario["events"] if e["type"] == "leave"}
    floor, per_flow = RECIPE[name]
    seen = Counter()
    for e in p.scenario["events"]:
        if e["type"] not in ("bursts", "flow") or name == "S6" and not e["id"].startswith("C"):
            continue
        x = hop(p, e)
        seconds = e["duration_s"] if e["type"] == "flow" else e["bursts"][0]["duration_s"]
        slot = next(s for s in p.expect if s["start_s"] - 1e-6 <= e["at_s"] and e["at_s"] + seconds <= s["end_s"] + 1e-6)
        assert set(slot["links"]["->".join(x)]) == set(links[x]) - {c for c, at in left.items() if at < slot["start_s"]}
        seen[slot["event"], x, e["type"]] += e["parallel"] if e["type"] == "flow" else 1
        if e["type"] == "bursts":
            load = calm(p, x) + e["bursts"][0]["rate_mbps"] * UDP_WIRE + video(p, links[x], lowest=True)
            assert load / mbps[x] == pytest.approx(floor, abs=0.006)
    lines = {e["label"]: e["bandwidth_mbps"] for e in p.scenario["events"] if e["type"] == "link" and e["bandwidth_mbps"] < 12}
    for slot in p.expect:
        for x in slot["links"]:
            x = tuple(x.split("->"))
            if x[1] in E.PHONES:
                assert lines[f"{slot['event']}-{x[1]}"] == (1.5 if slot["event"][0] == "D" else 0.7)
            else:
                assert seen[slot["event"], x, "bursts"] == (floor > 0)
                assert seen[slot["event"], x, "flow"] == (max(1, round(mbps[x] / per_flow)) if per_flow else 0)


@pytest.mark.parametrize("name", GROUPS)
def test_calm_gaps(plans, name):
    p = plans[1][name]
    if name in ("N1", "N2"):
        return
    slots = sorted((e["start_s"], e["end_s"]) for e in (*p.expect, *p.info.get("open", [])))
    assert slots[0][0] >= 20 and all(b[0] - a[1] >= 25 for a, b in zip(slots, slots[1:])) and slots[-1][1] <= p.scenario["duration_s"] - 22
    for c in p.topology["subscribers"]:
        busy = 0
        for e in p.expect:
            for x, who in e["links"].items():
                if c in who:                                                   # links of a slot may start one after another
                    own = [v["at_s"] for v in p.scenario["events"] if v["type"] in ("bursts", "flow") and "->".join(hop(p, v)) == x
                           and e["start_s"] <= v["at_s"] < e["end_s"]]
                    busy += e["end_s"] - min(own, default=e["start_s"]) + 9
        assert 1 - busy / p.scenario["duration_s"] >= 0.39


def test_the_rounds_congest_other_links(plans):
    """No round of a scenario is like another one, but for those in which every link takes part each time"""
    for name, p in plans[1].items():
        if name in ("N1", "N2", "N3"):
            continue
        rounds = {}
        for e in p.expect:
            rounds.setdefault(e["event"][1:], []).append((e["event"][0], frozenset(e["links"])))
        assert list(rounds) == ["1", "2", "3"]
        assert rounds["1"] != rounds["2"] != rounds["3"]
        used = {x for r in rounds.values() for _, links in r for x in links}
        assert used == {"->".join(x) for x in limits(p)} - ({f"r0->{x}" for x in E.PHONES} if name in ("S9", "S11", "S12") else {"r0->core"} if name == "S6" else set()) - (
            {"r0->nb"} if name in ("S11", "S12") else set())


def test_controllers_qualities_and_delays_are_not_the_same_thing(plans):
    def table(p):
        delay = {x["to"]: x["forward"]["delay_ms"] for x in p.scenario["links"] if x["to"] in p.topology["subscribers"]}
        return {c: (p.topology["publishers"][s["connects_to"]]["cc_algo"], s["rate_kbps"], delay[c]) for c, s in p.topology["subscribers"].items() if c != "ctrl"}
    for seed, some in plans.items():
        q1 = table(some["Q1"])
        assert Counter(cc for cc, *_ in q1.values()) == {"bbr3": 8, "cubic": 4, "copa": 4}
        for leaf in E.LEAVES:
            mine = [v for c, v in q1.items() if c.startswith(leaf)]
            assert sorted(q for _, q, _ in mine) == [2000, 2000, 5000, 5000] and sorted(d for *_, d in mine) == [8, 15, 25, 40]
            assert Counter(cc for cc, *_ in mine) == {"bbr3": 2, "cubic": 1, "copa": 1}
        for cc, n in (("bbr3", 2), ("cubic", 1), ("copa", 1)):                 # every controller meets every delay and quality alike
            assert set(Counter(d for x, _, d in q1.values() if x == cc).values()) == {n}
            assert set(Counter(q for x, q, _ in q1.values() if x == cc).values()) == {2 * n}
        assert set(Counter((q, d) for _, q, d in q1.values()).values()) == {2}
        for other in ("Q2", "Q3", "Q4", "Q5", "K1"):
            assert table(some[other]) == q1
        for other in ("C1", "C2", "N5", "R1"):                                 # only the controller differs
            assert {c: v[1:] for c, v in table(some[other]).items()} == {c: v[1:] for c, v in q1.items()}
        assert Counter(cc for cc, *_ in table(some["S8"]).values()) == {"bbr3": 8, "cubic": 4, "copa": 4}
        assert Counter(cc for cc, *_ in table(some["S10"]).values()) == {"bbr3": 8, "cubic": 8}
        assert Counter(cc for cc, *_ in table(some["S12"]).values()) == {"bbr3": 8, "copa": 8}
        by_leaf = {k: [{v[0] for c, v in table(some[k]).items() if c.startswith(x)} for x in E.LEAVES] for k in ("C1", "C2")}
        assert by_leaf == {"C1": [{"copa"}, {"bbr3"}, {"cubic"}, {"bbr3"}], "C2": [{"bbr3"}, {"cubic"}, {"copa"}, {"bbr3"}]}
    assert table(plans[1]["Q1"]) != table(plans[2]["Q1"])


def test_the_matched_runs_differ_in_one_thing(plans):
    q1 = plans[1]["Q1"]
    for other in ("Q2", "Q3", "Q4", "Q5", "K1", "C1", "C2"):
        p = plans[1][other]
        assert p.scenario["events"] == q1.scenario["events"] and p.scenario["links"] == q1.scenario["links"]
        assert (p.scenario["routers"] != q1.scenario["routers"]) == other.startswith("Q")
    phase = {c: s.get("phase_ms", 0) for c, s in plans[1]["K1"].topology["subscribers"].items() if c != "ctrl"}
    assert len(set(phase.values())) == 16 and max(phase.values()) < 1000
    assert all(sorted(b - a for a, b in zip(x, x[1:]))[0] >= 249 for x in (sorted(v for c, v in phase.items() if c.startswith(y)) for y in E.LEAVES))


def test_impairments_membership_and_queues_of_single_stories(plans):
    some = plans[1]
    access = {k: {x["to"]: x["forward"] for x in p.scenario["links"] if x["to"] in p.topology["subscribers"]} for k, p in some.items()}
    dirty = {k: {c for c, x in v.items() if "jitter_ms" in x or "loss_pct" in x} for k, v in access.items()}
    assert {k: len(v) for k, v in dirty.items() if v} == {"S10": 9, "S12": 17, "N2": 13, "R1": 16}
    ms = {k: {x["delay_ms"] for c, x in v.items() if c != "ctrl"} for k, v in access.items()}
    assert ms["S3"] == ms["S5"] == {40, 60, 80, 100} and ms["Q1"] == ms["S8"] == {8, 15, 25, 40}
    s7 = {t: [e for e in some["S7"].scenario["events"] if e["type"] == t] for t in ("join", "leave", "pause")}
    assert [len(s7[t]) for t in s7] == [2, 1, 1] and {e["subscriber"][:2] for e in s7["join"]} == {"l3", "l4"}
    joins = [e for e in some["S2"].scenario["events"] if e["type"] == "join"]
    assert Counter(e["subscriber"][:2] for e in joins) == {"p1": 4, "p2": 4} and joins[0]["at_s"] == 12 and joins[-1]["at_s"] == 40
    late = {x["event"]: x for x in some["S4"].expect}["C1"]
    p2 = [e for e in some["S4"].scenario["events"] if e.get("id", "").startswith("C1-p2")]
    assert all(e["at_s"] == pytest.approx(late["start_s"] + 10) and e["duration_s"] == 15 for e in p2)


def test_the_copa_pairs_differ_in_one_thing():
    plain, standing, jitter, both = E.plans(1, test="copa")
    assert plain.scenario == standing.scenario and jitter.scenario == both.scenario and plain.topology == jitter.topology
    assert {k: v for k, v in standing.topology.items() if k != "publishers"} == {k: v for k, v in plain.topology.items() if k != "publishers"}
    a, b = (p.topology["publishers"]["pub"] for p in (plain, standing))
    assert b == a | {"copa_rtt_standing": True}
    assert all("jitter_ms" in x["forward"] for x in jitter.scenario["links"] if x["to"] in jitter.topology["subscribers"])


def test_the_runs_with_fixed_quality_are_the_same_but_for_that():
    main = {p.name.split("-", 1)[1]: p for p in E.plans(2)}
    fixed = E.plans(2, test="fixed")
    assert [p.name.split("-")[0] for p in fixed] == [f"{x}fixed" for x in ("Q1", "Q2", "Q3", "Q4", "Q5", "S8", "S11", "N5")]
    recipes = set()
    for p in fixed:
        twin = main[p.name.split("-", 1)[1]]
        assert p.scenario == twin.scenario and p.expect == twin.expect
        servers = [{k: v for k, v in x.items() if k != "abr"} for x in p.topology["publishers"].values()]
        assert servers == [{k: v for k, v in x.items() if k != "abr"} for x in twin.topology["publishers"].values()]
        assert {x["abr"]["mode"] for x in p.topology["publishers"].values()} == {"fixed"}
        assert {x["abr"]["mode"] for x in twin.topology["publishers"].values()} == {"full"}
        recipes |= {e["type"] for e in p.scenario["events"] if e["at_s"] > 15}
    assert {"flow", "bursts", "link"} <= recipes                     # greedy TCP, UDP, a line whose rate falls
