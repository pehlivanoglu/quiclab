"""Unit tests for orchestrator/shaping.py qdisc chain synthesis."""

import pytest

from quiclab.config.schema import AqmKind, DirectionSpec
from quiclab.orchestrator.shaping import (
    client_flow_ids,
    flow_pin_commands,
    live_aqm_commands,
    live_shaping_commands,
    offload_disable_commands,
    shaping_commands,
)


def test_empty_spec_yields_no_commands():
    assert shaping_commands("r1-eth0", DirectionSpec()) == []


def test_netem_only_is_root_netem():
    spec = DirectionSpec(delay_ms=20)
    assert shaping_commands("r1-eth0", spec) == [
        "tc qdisc replace dev r1-eth0 root handle 10: netem delay 20ms limit 50000",
    ]


def test_netem_renders_jitter_and_loss():
    spec = DirectionSpec(delay_ms=20, jitter_ms=5, loss_pct=1)
    assert shaping_commands("r1-eth0", spec) == [
        "tc qdisc replace dev r1-eth0 root handle 10: "
        "netem delay 20ms 5ms loss 1% limit 50000",
    ]


def test_loss_only_is_valid_netem():
    spec = DirectionSpec(loss_pct=0.5)
    assert shaping_commands("r1-eth0", spec) == [
        "tc qdisc replace dev r1-eth0 root handle 10: netem loss 0.5% limit 50000",
    ]


def test_rate_only_is_htb_with_explicit_quantum():
    spec = DirectionSpec(bandwidth_mbps=50)
    assert shaping_commands("r1-eth0", spec) == [
        "tc qdisc replace dev r1-eth0 root handle 5: htb default 1",
        "tc class add dev r1-eth0 parent 5: classid 5:1 htb "
        "rate 50mbit ceil 50mbit burst 15k quantum 1500",
    ]


def test_rate_plus_netem_chains_netem_under_htb():
    spec = DirectionSpec(bandwidth_mbps=50, delay_ms=20)
    cmds = shaping_commands("r1-eth0", spec)
    assert cmds[:2] == shaping_commands("r1-eth0", DirectionSpec(bandwidth_mbps=50))
    assert cmds[2] == (
        "tc qdisc add dev r1-eth0 parent 5:1 handle 10: netem delay 20ms limit 50000"
    )


def test_rate_plus_aqm_chains_aqm_under_htb():
    spec = DirectionSpec(bandwidth_mbps=20)
    cmds = shaping_commands("r1-eth0", spec, AqmKind.dualpi2, 8)
    assert cmds[2] == "tc qdisc add dev r1-eth0 parent 5:1 handle 20: dualpi2 target 8ms"


@pytest.mark.parametrize(
    ("aqm", "expected"),
    [
        (
            AqmKind.red,
            "red limit 240000 min 20000 max 60000 avpkt 1200 burst 28 "
            "probability 0.1 bandwidth 20mbit ecn",
        ),
        (AqmKind.pie, "pie ecn"),
        (AqmKind.fq_codel, "fq_codel ecn"),
        (AqmKind.codel, "codel ecn"),
        (AqmKind.cake, "cake unlimited besteffort"),
    ],
)
def test_rate_plus_ecn_aqm_uses_reproducible_command(aqm, expected):
    commands = shaping_commands(
        "r1-eth0", DirectionSpec(bandwidth_mbps=20), aqm
    )

    assert commands[2] == f"tc qdisc add dev r1-eth0 parent 5:1 handle 20: {expected}"


def test_full_chain_uses_netem_child_slot_for_aqm():
    spec = DirectionSpec(bandwidth_mbps=20, delay_ms=5)
    cmds = shaping_commands("r1-eth0", spec, AqmKind.dualpi2)
    assert cmds[2] == (
        "tc qdisc add dev r1-eth0 parent 5:1 handle 10: netem delay 5ms limit 50000"
    )
    assert cmds[3] == "tc qdisc add dev r1-eth0 parent 10:1 handle 20: dualpi2"


def test_aqm_only_is_root_aqm():
    spec = DirectionSpec()
    assert shaping_commands("r1-eth0", spec, AqmKind.dualpi2) == [
        "tc qdisc replace dev r1-eth0 root handle 20: dualpi2",
    ]


def test_netem_plus_aqm_without_rate():
    spec = DirectionSpec(delay_ms=10)
    assert shaping_commands("r1-eth0", spec, AqmKind.dualpi2) == [
        "tc qdisc replace dev r1-eth0 root handle 10: netem delay 10ms limit 50000",
        "tc qdisc add dev r1-eth0 parent 10:1 handle 20: dualpi2",
    ]


def test_live_aqm_change_replaces_only_the_leaf():
    spec = DirectionSpec(bandwidth_mbps=20)

    assert live_aqm_commands(
        "r1-eth0", spec, AqmKind.red, AqmKind.dualpi2
    ) == [
        "tc qdisc del dev r1-eth0 parent 5:1 handle 20:",
        "tc qdisc add dev r1-eth0 parent 5:1 handle 20: red limit 240000 "
        "min 20000 max 60000 avpkt 1200 burst 28 probability 0.1 "
        "bandwidth 20mbit ecn",
    ]


def test_root_qdisc_always_uses_replace():
    for spec in (
        DirectionSpec(delay_ms=1),
        DirectionSpec(bandwidth_mbps=1),
        DirectionSpec(),
    ):
        first = shaping_commands(
            "x-eth0", spec, AqmKind.dualpi2 if spec.is_noop() else None
        )[0]
        assert first.startswith("tc qdisc replace dev x-eth0 root ")


def test_jitter_without_delay_rejected_by_schema():
    with pytest.raises(ValueError, match="jitter_ms requires delay_ms"):
        DirectionSpec(jitter_ms=5)


def test_is_noop():
    assert DirectionSpec().is_noop()
    assert not DirectionSpec(delay_ms=0).is_noop()


def test_offload_disable_commands():
    assert offload_disable_commands("sub-eth0") == [
        "ethtool -K sub-eth0 gso off tso off gro off",
        "ethtool -K sub-eth0 tx-udp-segmentation off",
    ]


def test_live_changes_rate_and_netem_without_replacing_qdiscs():
    previous = DirectionSpec(
        bandwidth_mbps=20, delay_ms=0, jitter_ms=0, loss_pct=0
    )
    updated = DirectionSpec(
        bandwidth_mbps=10, delay_ms=25, jitter_ms=3, loss_pct=1
    )

    assert live_shaping_commands("r1-eth0", previous, updated) == [
        "tc class change dev r1-eth0 parent 5: classid 5:1 htb "
        "rate 10mbit ceil 10mbit burst 15k quantum 1500",
        "tc qdisc change dev r1-eth0 parent 5:1 handle 10: "
        "netem delay 25ms 3ms loss 1% limit 50000",
    ]


def test_live_root_netem_change_preserves_qdisc():
    previous = DirectionSpec(loss_pct=0)
    updated = DirectionSpec(delay_ms=10, jitter_ms=2, loss_pct=0.5)

    assert live_shaping_commands("r1-eth0", previous, updated) == [
        "tc qdisc change dev r1-eth0 root handle 10: "
        "netem delay 10ms 2ms loss 0.5% limit 50000",
    ]


@pytest.mark.parametrize(
    ("previous", "updated"),
    [
        (DirectionSpec(), DirectionSpec(bandwidth_mbps=10)),
        (DirectionSpec(bandwidth_mbps=10), DirectionSpec()),
        (
            DirectionSpec(bandwidth_mbps=10),
            DirectionSpec(bandwidth_mbps=10, loss_pct=1),
        ),
    ],
)
def test_live_structural_change_rejected(previous, updated):
    with pytest.raises(ValueError, match="flush queued packets"):
        live_shaping_commands("r1-eth0", previous, updated)


def test_red_profile_defaults_unchanged_and_scales() -> None:
    from quiclab.config.schema import AqmKind
    from quiclab.orchestrator.shaping import _aqm_name

    spec = DirectionSpec(bandwidth_mbps=20)
    assert _aqm_name(AqmKind.red, spec, None) == (
        "red limit 240000 min 20000 max 60000 avpkt 1200 burst 28 probability 0.1 bandwidth 20mbit ecn")
    scaled = _aqm_name(AqmKind.red, DirectionSpec(bandwidth_mbps=90), None, None, (100_000, 300_000))
    assert "limit 1200000 min 100000 max 300000" in scaled and "burst 139" in scaled


def test_client_flow_ids_are_sorted_from_0x301_and_bounded():
    assert client_flow_ids(["sub-b", "sub-a", "sub-ctrl"]) == {"sub-a": 0x301, "sub-b": 0x302, "sub-ctrl": 0x303}
    assert max(client_flow_ids([f"s{i:03d}" for i in range(256)]).values()) == 0x400
    with pytest.raises(ValueError):
        client_flow_ids([f"s{i:03d}" for i in range(257)])


def test_flow_pins_mark_priority_on_fq_codel_and_filter_on_cake():
    ips, ids = {"sub-b": "10.0.0.3", "sub-a": "10.0.0.2"}, {"sub-a": 0x301, "sub-b": 0x302}
    fq = flow_pin_commands("r-eth1", AqmKind.fq_codel, ips, ids)
    assert fq == [
        "tc qdisc replace dev r-eth1 clsact",
        "tc filter replace dev r-eth1 parent 20: pref 1124 handle 1 protocol all "
        "flow hash keys src,dst,proto,proto-src,proto-dst divisor 768 baseclass 20:1",
        "tc filter replace dev r-eth1 egress pref 100 handle 1 protocol ip flower dst_ip 10.0.0.2 "
        "action skbedit priority 20:301 continue",
        "tc filter replace dev r-eth1 egress pref 101 handle 1 protocol ip flower dst_ip 10.0.0.3 "
        "action skbedit priority 20:302 continue",
    ]
    # the only qdisc filter is the catch-all: every protocol, onto sub-queues 0..767, below the pinned ids 0x301..
    qd = [c for c in fq if "parent 20:" in c]
    assert len(qd) == 1 and "protocol all" in qd[0] and "divisor 768 baseclass 20:1" in qd[0]
    assert all(int(c.split("priority 20:")[1].split()[0], 16) - 1 >= 768 for c in fq if "priority 20:" in c)
    cake = flow_pin_commands("r-eth1", AqmKind.cake, ips, ids)
    assert cake == [
        "tc filter replace dev r-eth1 parent 20: pref 100 handle 1 protocol ip flower dst_ip 10.0.0.2 classid 20:301",
        "tc filter replace dev r-eth1 parent 20: pref 101 handle 1 protocol ip flower dst_ip 10.0.0.3 classid 20:302",
    ]
    for aqm in (AqmKind.pfifo, AqmKind.red, AqmKind.pie, AqmKind.codel, AqmKind.dualpi2, None):
        assert flow_pin_commands("r-eth1", aqm, ips, ids) == []


def test_jitter_distribution_and_order_keeping_reach_netem():
    spec = DirectionSpec(delay_ms=20, jitter_ms=10, jitter_distribution="normal", jitter_keep_order=True)
    cmds = shaping_commands("s-eth1", spec)
    assert cmds[-1].endswith("netem delay 20ms 10ms distribution normal rate 10gbit limit 50000")
    plain = shaping_commands("s-eth1", DirectionSpec(delay_ms=20, jitter_ms=10))[-1]
    assert "distribution" not in plain and "rate" not in plain
    with pytest.raises(ValueError):
        DirectionSpec(delay_ms=20, jitter_keep_order=True)


def test_htb_burst_unchanged_up_to_491_mbit():
    for mbps in (1, 50, 100, 277, 491.52):
        cmds = shaping_commands("r1-eth0", DirectionSpec(bandwidth_mbps=mbps))
        assert cmds[1].endswith(" burst 15k quantum 1500"), cmds[1]


def test_htb_burst_scales_to_quarter_ms_above_491_mbit():
    cmds = shaping_commands("r1-eth0", DirectionSpec(bandwidth_mbps=883))
    # 883e6 / 8 * 0.00025 = 27593 B -> 27 kB (1024 B units, rounded up)
    assert cmds[1] == ("tc class add dev r1-eth0 parent 5: classid 5:1 htb "
                       "rate 883mbit ceil 883mbit burst 27k cburst 27k quantum 1500")


def test_truncnormal_jitter_runs_tc_with_the_shipped_table():
    from quiclab.orchestrator import netem_dist
    spec = DirectionSpec(delay_ms=45, jitter_ms=5, jitter_distribution="truncnormal", jitter_keep_order=True)
    cmds = shaping_commands("r1-eth0", spec)
    assert cmds == [f"TC_LIB_DIR={netem_dist.DIR} tc qdisc replace dev r1-eth0 root handle 10: "
                    "netem delay 45ms 5ms distribution truncnormal rate 10gbit limit 50000"]
    assert (netem_dist.DIR / "truncnormal.dist").is_file()
    # other distributions keep the system table and the plain command
    plain = shaping_commands("r1-eth0", DirectionSpec(delay_ms=45, jitter_ms=5, jitter_distribution="normal"))
    assert plain[0].startswith("tc qdisc replace")


def test_truncnormal_live_change_keeps_the_table_dir():
    from quiclab.orchestrator import netem_dist
    before = DirectionSpec(delay_ms=45, jitter_ms=5, jitter_distribution="truncnormal")
    after = DirectionSpec(delay_ms=45, jitter_ms=10, jitter_distribution="truncnormal")
    cmds = live_shaping_commands("r1-eth0", before, after)
    assert cmds == [f"TC_LIB_DIR={netem_dist.DIR} tc qdisc change dev r1-eth0 root handle 10: "
                    "netem delay 45ms 10ms distribution truncnormal limit 50000"]


def test_truncnormal_table_is_bounded_symmetric_and_matches_the_generator():
    from statistics import NormalDist, pstdev
    from quiclab.orchestrator import netem_dist
    shipped = [int(x) for line in (netem_dist.DIR / "truncnormal.dist").read_text().splitlines()
               if not line.startswith("#") for x in line.split()]
    assert shipped == netem_dist.truncnormal_table()
    assert len(shipped) == 4096 and shipped == sorted(shipped)
    assert max(abs(v) for v in shipped) <= 3 * netem_dist.SCALE
    assert shipped == [-v for v in reversed(shipped)]
    sd = pstdev(shipped) / netem_dist.SCALE        # truncated at +-3 sigma: ~0.986
    assert 0.97 < sd < 0.995
    assert abs(NormalDist().inv_cdf(0.75) - shipped[3072] / netem_dist.SCALE) < 0.01


def test_red_burst_unchanged_where_the_kernel_accepts_it():
    from quiclab.orchestrator import shaping as S
    for mbps in (10, 100, 434):
        lo, hi = round(mbps * 1e6 * 0.015 / 8), round(mbps * 1e6 * 0.045 / 8)
        assert S._red_burst(lo, hi) == round((2 * lo + hi) / (3 * S._RED_AVPKT))


def test_red_burst_lowered_to_what_the_kernel_accepts_at_high_rate():
    # smoke rate G1 (2026-12-21): 828.5 Mb/s, burst 2158 gave Wlog 10 and fls(max) 23: RTNETLINK Invalid argument
    from quiclab.orchestrator import shaping as S
    for mbps in (494.1, 828.5, 1000):
        lo, hi = round(mbps * 1e6 * 0.015 / 8), round(mbps * 1e6 * 0.045 / 8)
        b = S._red_burst(lo, hi)
        w = S._red_wlog(lo, b, S._RED_AVPKT)
        assert w > 0 and hi.bit_length() + w < 32 and lo.bit_length() + w < 32
        assert S._red_wlog(lo, b + 1, S._RED_AVPKT) + hi.bit_length() >= 32   # the largest accepted burst
    assert S._red_wlog(1553456, 2158, 1200) == 10                              # the refused G1 setting


def test_a_pfifo_keeps_its_length_in_time_when_the_rate_changes():
    from quiclab.config.scenario import Scenario
    from quiclab.config.schema import TopologyConfig
    from quiclab.orchestrator.mininet_backend import LiveNetwork
    topology = TopologyConfig.model_validate({
        "publishers": {"p": {}}, "routers": {"r": {}}, "subscribers": {c: {"connects_to": "p"} for c in "ab"},
        "links": [{"from": "p", "to": "r"}, {"from": "r", "to": "a"}, {"from": "r", "to": "b"}]})
    scenario = Scenario.model_validate({
        "duration_s": 20, "links": [{"from": "r", "to": c, "forward": {"bandwidth_mbps": 12}} for c in "ab"],
        "routers": {"r": {"egress": {"a": {"aqm": "pfifo", "queue_limit_packets": 150},
                                     "b": {"aqm": "codel", "queue_limit_packets": 1000}}}},
        "events": [{"at_s": t, "type": "link", "from": "r", "to": c, "bandwidth_mbps": m}
                   for c in "ab" for t, m in ((5, 1.5), (8, 0.7), (12, 12))]})
    ran = []
    network = LiveNetwork(topology, scenario, lambda node, command: ran.append(command) or (0, ""), None)
    for e in scenario.events:
        network.apply_event(e)
    limits = [c for c in ran if "pfifo" in c]
    assert [c.split()[-1] for c in limits] == ["19", "10", "150"]          # as in the simulator (test_sim_plan.py)
    assert all(c.startswith("tc qdisc change dev") and "parent 5:1 handle 20:" in c for c in limits)
    assert len(ran) == 9 and "rate 1.5mbit" in ran[0]
