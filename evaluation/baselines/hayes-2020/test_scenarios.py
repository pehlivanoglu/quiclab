import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scenarios import CASES, DURATION_S, teacup  # noqa: E402

from quiclab.config.schema import TopologyConfig  # noqa: E402
from quiclab.orchestrator.mininet_backend import _path_hops  # noqa: E402


def models(factor, reverse, seed=1):
    topo, scen, members = teacup(factor, reverse, seed, DURATION_S)
    t = TopologyConfig.model_validate(topo)
    return t, scen, members


@pytest.mark.parametrize("reverse", [False, True])
def test_forward_and_ack_paths(reverse):
    t, _, members = models(1, reverse)
    for sid, sub in t.subscribers.items():
        access = "ra" if sub.connects_to == "src1" else "rb"
        assert _path_hops(t, sub.connects_to, sid)[:3] == [(sub.connects_to, access), (access, "rm"), ("rm", "rs")]
        # ACKs: shortest path back to the flow's own server, over its own access link
        assert _path_hops(t, sid, sub.connects_to)[-3:] == [("rs", "rm"), ("rm", access), (access, sub.connects_to)]
    assert members["A"]["flows"] == ["s11", "s12"] and members["B"]["flows"] == ["s21", "s22"]


@pytest.mark.parametrize("factor", [0.5, 1, 2])
def test_reverse_variant_only_adds_reverse_load(factor):
    plain, plain_s, _ = teacup(factor, False, 3, DURATION_S)
    rev, rev_s, _ = teacup(factor, True, 3, DURATION_S)
    assert plain == rev
    assert plain_s["links"] == rev_s["links"] and plain_s["routers"] == rev_s["routers"]
    extra = [e for e in rev_s["events"] if e not in plain_s["events"]]
    assert [e["id"] for e in extra] == ["ack-load"] and len(rev_s["events"]) == len(plain_s["events"]) + 1


def test_paper_numbers():
    topo, scen, _ = teacup(1, True, 1, DURATION_S)
    caps = {(c["from"], c["to"]): (c["forward"].get("bandwidth_mbps"), c["reverse"].get("bandwidth_mbps"))
            for c in scen["links"]}
    assert caps[("ra", "rm")] == caps[("rb", "rm")] == (10.0, 10.0) and caps[("rm", "rs")] == (25.0, 25.0)
    assert {p["cc_algo"] for p in topo["publishers"].values()} == {"newreno"}
    q = scen["routers"]
    assert q["ra"]["egress"]["rm"]["queue_limit_packets"] == 125 and q["rm"]["egress"]["rs"]["queue_limit_packets"] == 312
    assert len(CASES) == 6 and scen["duration_s"] == 400
