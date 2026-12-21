import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scenarios import catalog, generate  # noqa: E402

CASES = catalog()


def test_catalog_is_table_v():
    fam = {}
    for c in CASES.values():
        fam.setdefault(c.family, []).append(c)
    assert {k: len(v) for k, v in fam.items()} == {"lag": 5, "cross": 5, "capacity": 5, "left": 20, "right": 20}
    assert {(c.left, c.flows) for c in fam["left"]} == {(k, n) for k in (1, 2, 3, 4) for n in range(50, 251, 50)}
    assert {(c.right, c.flows) for c in fam["right"]} == {(k, n) for k in (4, 8, 12, 16) for n in range(100, 501, 100)}


@pytest.mark.parametrize("name", list(CASES))
def test_plan(name):
    c = CASES[name]
    p = generate(c, 1)
    assert abs(len(p.members) - c.flows) <= 0.3 * c.flows       # authors' per-path counts: close to nominal
    for port, l, r, rate, start, stop in p.members:
        assert 0.001 <= start <= 3 and 27 <= stop <= 30
    bn = {g: v for g, v in p.groups.items() if v["capacity_mbps"] < 2000}
    assert len(bn) == (c.left if c.family in ("lag", "left") else c.right)
    for v in bn.values():
        assert v["cross_mbps"] > 0 and 0.5 < v["hurst"] < 0.9
    lim = [l[6] for l in p.links if l[4] != "-"]
    assert set(lim) <= {100, 200, 300, 400, 500}


def test_table_v_numbers():
    caps = lambda name: [v["capacity_mbps"] for v in generate(CASES[name], 1).groups.values()  # noqa: E731
                         if v["capacity_mbps"] < 2000]
    assert all(190 < x < 215 for x in caps("FlowBot-2023-lag-40ms"))
    assert all(30 < x < 45 for x in caps("FlowBot-2023-left-4bn-50flows"))           # Table V 40-770
    assert all(700 < x < 780 for x in caps("FlowBot-2023-left-1bn-250flows"))
    assert all(15 < x < 25 for x in caps("FlowBot-2023-right-16bn-100flows"))        # Table V 20-400
    p = generate(CASES["FlowBot-2023-capacity-60Mbps"], 1)
    assert all(v["cross_mbps"] == 100 for v in p.groups.values() if v["capacity_mbps"] < 2000)
    lag = generate(CASES["FlowBot-2023-lag-200ms"], 1)
    leaf_delays = sorted(round(d) for a, b, cap, d, name, *_ in lag.links if "Rgw" not in lag.nodes[a]
                         and lag.nodes[b].startswith("R") and "leaf" in lag.nodes[b])
    assert leaf_delays[:2] == [10, 10] and all(205 < d < 215 for d in leaf_delays[2:])


def test_youtube_rates_only_in_scalability():
    rates = {m[3] for m in generate(CASES["FlowBot-2023-right-16bn-500flows"], 1).members}
    assert rates <= {0.08, 0.4, 1, 2.5, 5, 8, 10, 40} and 0.4 in rates
    assert {m[3] for m in generate(CASES["FlowBot-2023-cross-0.3"], 1).members} <= {2.5, 5, 8}


def test_load_sweeps_paired():
    for first, last in (("cross-0.3", "cross-1.5"), ("capacity-60Mbps", "capacity-180Mbps")):
        a, b = (generate(CASES["FlowBot-2023-" + k], 7) for k in (first, last))
        assert a.nodes == b.nodes and a.members == b.members


def test_sim_plan(tmp_path, monkeypatch):
    import sim

    monkeypatch.setattr(sim, "folder_of", lambda name, seed: tmp_path / name)
    k = sim.prepare("FlowBot-2023-left-4bn-50flows", 1)
    n = len(generate(CASES["FlowBot-2023-left-4bn-50flows"], 1).members)
    assert k["videoparams"] == 4 and k["video"] == n and k["bg"] == 4
    d = tmp_path / "FlowBot-2023-left-4bn-50flows"
    assert (d / "events.csv").read_text().count("\njoin,") == n
    import json
    assert json.loads((d / "flows.json").read_text()) == {"nominal": 50, "actual": n}
    import yaml
    assert len(yaml.safe_load((d / "papersim.yaml").read_text())["tcp_bg"]) == 4


def test_authors_flow_counts():
    # scalability: int(flows / k) users per bottleneck, ceil per leaf pair (deterministic)
    p = generate(CASES["FlowBot-2023-right-16bn-100flows"], 1)
    assert len(p.members) == 96
    # every (sender leaf, receiver leaf) pair carries users
    p = generate(CASES["FlowBot-2023-cross-0.3"], 2)
    pairs = {(t[0], t[1]) for t in p.traffic if t[2] != 9999}
    rleaves = [i for i, n in enumerate(p.nodes) if n.startswith("R") and "leaf" in n]
    assert {b for _, b in pairs} == set(rleaves)
