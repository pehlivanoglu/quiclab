"""GT-Q router tracer output: parsing, pairing traps, identity, sender matching, health."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from quiclab import router_trace as rt  # noqa: E402


def ipw(dotted: str) -> int:
    """IPv4 as the tracer prints it: the network-order word read little-endian."""
    a, b, c, d = (int(x) for x in dotted.split("."))
    return a | b << 8 | c << 16 | d << 24


def portw(port: int) -> int:
    return ((port & 0xFF) << 8) | (port >> 8)


A, B, X = "10.99.0.3", "10.99.0.4", "10.99.0.9"   # video A, video B, cross traffic


def rec(kind, t_enq, t, src, dst, length=1442, ifindex=3, reason=0, h=7, prio=0, eth=8, sport=4433, dport=5000):
    return (f"{kind},{t_enq},{t},{ifindex},{eth},{ipw('10.99.0.2') if src == 'pub' else ipw(src)},"
            f"{ipw(dst)},17,{portw(sport)},{portw(dport)},{length},{h},{prio},{reason}")


def raw_text(lines, counters, lost=0, start=1_000, end=99_000_000_000):
    out = [f"Attaching 4 probes...", f"# gtq-tracer start {start}", *lines]
    if lost:
        out.append(f"Lost {lost} events")
    out.append(f"# gtq-tracer end {end}")
    out += [f"@{k}[3]: {v}" for k, v in counters.items()]
    return "\n".join(out) + "\n"


TRAPS = [
    # 1. plain dequeue
    rec(1, 2_000_000_000, 2_001_000_000, "pub", A),
    # 2. batched dequeue: two skbs handed over at one instant (same t)
    rec(1, 2_000_500_000, 2_002_000_000, "pub", A),
    rec(1, 2_000_600_000, 2_002_000_000, "pub", B),
    # 3. requeue: first dequeue at 2.003 s, requeued and dequeued again at 2.0045 s
    rec(1, 2_000_700_000, 2_003_000_000, "pub", A),
    rec(2, 2_000_700_000, 2_004_500_000, "pub", A),
    # 4. dropped at enqueue (tail drop): the tracer saw net_dev_queue, then kfree_skb
    rec(4, 2_005_000_000, 2_005_000_100, X, B, reason=72),
    # 5. fq_codel overlimit: a packet of A arrives, fq_codel drops from the fattest flow (B's head)
    rec(4, 2_000_800_000, 2_006_000_000, "pub", B, reason=73),
    rec(1, 2_006_000_000, 2_007_000_000, "pub", A),
    # 6. skb address reuse: the same skb address enqueued twice in a row is two independent rows
    rec(1, 2_008_000_000, 2_008_100_000, "pub", A),
    rec(1, 2_008_200_000, 2_008_300_000, "pub", A),
    # 7. nohit: dequeued in the first second (enqueued before the tracer attached)
    rec(3, 0, 1_000_500, "pub", A),
    # 8. a non-IPv4 frame (ARP): kept for the counts, address fields empty
    rec(1, 2_009_000_000, 2_009_100_000, "pub", A, eth=0x0608, length=42),
]
COUNTS = {"n_enq": 10, "n_deq": 8, "n_drop": 2, "n_requeue": 1, "n_nohit": 1, "n_batched": 1, "n_truncated": 0}


def table(lines=TRAPS, counters=COUNTS, **kw):
    raw = rt.parse_raw(raw_text(lines, counters, **kw))
    return raw, rt.packets_table(raw, 3)


def test_parse_counters_markers_and_lost_events():
    raw, _ = table(lost=5)
    assert raw.counters["n_enq"] == {3: 10} and raw.counters["n_batched"] == {3: 1}
    assert raw.lost_events == 5 and raw.start_ns == 1_000 and raw.end_ns == 99_000_000_000
    assert len(raw.records) == len(TRAPS)


def test_requeue_keeps_the_last_dequeue_and_one_row():
    _, t = table()
    req = t[t["t_enq_ns"] == 2_000_700_000]
    assert len(req) == 1 and req["kind"].iloc[0] == "dequeue" and req["t_deq_ns"].iloc[0] == 2_004_500_000


def test_batched_dequeue_rows_are_all_kept_with_their_own_flow():
    _, t = table()
    batch = t[t["t_deq_ns"] == 2_002_000_000]
    assert sorted(batch["daddr"]) == [A, B]


def test_drops_are_attributed_to_the_dropped_packet_and_carry_the_reason():
    _, t = table()
    drops = t[t["kind"] == "drop"]
    assert len(drops) == 2
    fat = drops[drops["reason"] == 73].iloc[0]
    assert fat["daddr"] == B and fat["t_enq_ns"] == 2_000_800_000 and fat["t_deq_ns"] == -1
    tail = drops[drops["reason"] == 72].iloc[0]
    assert tail["saddr"] == X and tail["t_drop_ns"] == 2_005_000_100


def test_address_reuse_gives_independent_rows_and_decoded_fields():
    _, t = table()
    reuse = t[t["t_enq_ns"].isin([2_008_000_000, 2_008_200_000])]
    assert len(reuse) == 2
    assert set(reuse["sport"]) == {4433} and set(reuse["dport"]) == {5000} and set(reuse["saddr"]) == {"10.99.0.2"}
    arp = t[t["len"] == 42].iloc[0]
    assert arp["saddr"] == "" and arp["proto"] == -1


def test_rows_sorted_by_event_time_and_nohit_has_no_enqueue():
    _, t = table()
    when = t["t_deq_ns"].where(t["t_deq_ns"] >= 0, t["t_drop_ns"])
    assert when.is_monotonic_increasing
    assert t[t["kind"] == "nohit"]["t_enq_ns"].tolist() == [-1]


def _counts_row(raw, t, **extra):
    tracer = rt.Tracer(router="router", ifaces={3: "router-eth1"}, hops={}, raw=Path("x"), log=Path("y"),
                       started_ns=1, stopped_clean=True)
    row = rt._count_row(tracer, 3, "router-eth1", raw, t)
    row.update(extra)
    return row


def test_identity_holds_for_the_trap_stream():
    raw, t = table()
    row = _counts_row(raw, t)
    assert row["rows_dequeue"] == 10 - 2 - 0 and row["rows_drop"] == 2
    ok, why = rt.identity(row)
    assert ok, why
    assert row["nohit_late"] == 0 and row["oversize"] == 0


def test_identity_fails_on_residual_or_missing_rows():
    raw, t = table(counters={**COUNTS, "n_enq": 11})
    assert not rt.identity(_counts_row(raw, t))[0]
    raw, t = table(lines=TRAPS[:-1])  # one row lost in the ring buffer
    assert not rt.identity(_counts_row(raw, t))[0]


def test_late_nohit_and_oversize_are_counted():
    lines = TRAPS + [rec(3, 0, 5_000_000_000, "pub", A), rec(1, 6_000_000_000, 6_000_100_000, "pub", A, length=3000)]
    raw, t = table(lines=lines)
    row = _counts_row(raw, t)
    assert row["nohit_late"] == 1 and row["oversize"] == 1


def test_match_flow_skips_packets_lost_before_the_router():
    send = [1000 + 10 * k for k in range(10)]
    size = [1400, 1400, 900, 1400, 1400, 1200, 1400, 1400, 1400, 700]
    keep = [0, 1, 2, 4, 5, 6, 8, 9]                    # 3 and 7 lost before the router
    t_enq = [send[k] + 5000 for k in keep]
    length = [size[k] + rt.QUIC_OVERHEAD_BYTES for k in keep]
    idx, rate = rt.match_flow(t_enq, length, send, size)
    assert rate == 1.0
    # size-identical neighbours of a lost packet may shift by one; distinct sizes resynchronise
    assert idx[2] == 2 and idx[4] == 5 and idx[7] == 9


def test_match_flow_unmatched_router_packet_lowers_the_rate():
    idx, rate = rt.match_flow([6000, 6010], [1442, 999], [1000, 1010], [1400, 1400])
    assert idx == [0, -1] and rate == 0.5


def test_first_ack_per_packet_number(tmp_path):
    p = tmp_path / "acks.csv"
    p.write_text("ack_mono_us,ranges\n100,0-2\n150,1-1;4-5\n200,3-3\n")
    assert rt.first_ack_us(p, 6).tolist() == [100, 100, 100, 200, 150, 150, -1]


def test_flag_env_overrides_topology(monkeypatch):
    class T:
        gtq_logging = True
    monkeypatch.delenv(rt.GTQ_ENV, raising=False)
    assert rt.enabled(T())
    monkeypatch.setenv(rt.GTQ_ENV, "0")
    assert not rt.enabled(T())
    T.gtq_logging = False
    monkeypatch.setenv(rt.GTQ_ENV, "1")
    assert rt.enabled(T())
    monkeypatch.setenv(rt.GTQ_ENV, "")
    assert not rt.enabled(T())


def test_tracer_argv_mask():
    argv = rt.tracer_argv(Path("/r/x.raw"), 4026531840, [3, 5])
    assert argv[-2:] == ["4026531840", str((1 << 3) | (1 << 5))] and argv[0] == "bpftrace"


def test_service_stats_ideal_link_is_one():
    import pandas as pd
    n, ser = 100, 1_200_000          # 1500 B at 10 Mb/s = 1.2 ms
    deq = [10**9 + k * ser for k in range(n)]
    t = pd.DataFrame({"kind": ["dequeue"] * n, "t_enq_ns": [10**9] * n, "t_deq_ns": deq, "len": [1500] * n})
    sv = rt.service_stats(t, 0, [(0.0, 10.0)])
    assert sv["gap_p50"] == pytest.approx(1.0) and sv["gap_p99"] == pytest.approx(1.0)
    # 10 Mb/s: 25 packets = 30 ms windows (rule of 2026-11-16), so 118.8 ms of backlog holds 3 windows
    assert sv["gap_within10"] == 1.0 and sv["win20_n"] == 3 and sv["win20_within5"] == 1.0 and sv["win_ms"] == 30.0
    assert rt.window_ns(100e6) == rt.WIN20_NS and rt.window_ns(9.81e6) == 30_581_040


def test_service_stats_measures_every_rate_with_its_own_window():
    """The rate falls from 12 to 0.7 Mb/s while the link is busy: a window of 12 Mb/s would hold 1-2 packets."""
    import pandas as pd
    def link(slow):                                  # 1000 packets at 12 Mb/s, then 200 at `slow`
        deq = [10**9 + k * 1_000_000 for k in range(1000)]
        deq += [deq[-1] + 1_000_000 + round(k * 12_000 / slow * 1e3) for k in range(200)]
        t = pd.DataFrame({"kind": ["dequeue"] * 1200, "t_enq_ns": [10**9] * 1200, "t_deq_ns": deq, "len": [1500] * 1200})
        return rt.service_stats(t, 0, [(0.0, 12.0), (2.0, 0.7)])
    good, bad = link(0.7), link(0.8)
    assert good["win20_within5"] == 1.0 and good["win20_n"] == 39 + 7 and good["win_ms"] == 428.57
    assert bad["win20_within5"] == pytest.approx(39 / bad["win20_n"]), "a link that is 14 % too fast is still found"


def test_service_stats_tolerance_floor_15us():
    """Rate-independent jitter on a 100 Mb/s link (packet time 120 us): gaps of 134 / 106 us
    (+-14 us) are outside +-10 % (12 us) but inside the 15 us floor."""
    import numpy as np
    import pandas as pd
    n, ser = 2000, 120_000          # 1500 B at 100 Mb/s
    jit = np.where(np.arange(n) % 2 == 0, 14_000, -14_000)
    deq = 10**9 + np.cumsum(np.full(n, ser) + jit)
    t = pd.DataFrame({"kind": ["dequeue"] * n, "t_enq_ns": [10**9] * n, "t_deq_ns": deq, "len": [1500] * n})
    sv = rt.service_stats(t, 0, [(0.0, 100.0)])
    assert sv["gap_within10"] < 0.01 and sv["gap_within_tol"] == 1.0
    assert sv["jitter_us_p1"] == pytest.approx(-14) and sv["jitter_us_p99"] == pytest.approx(14)


def test_service_stats_ideal_is_the_previous_packet():
    """HTB releases packet i+1 after paying packet i: a 42 B packet after a 1500 B one
    leaves 1.2 ms later at 10 Mb/s, which is ideal (the old statistic said ~36)."""
    import pandas as pd
    lens = [1500, 42] * 50
    deq, t = [], 10**9
    for ln in lens:
        deq.append(t)
        t += round(8 * ln / 10e6 * 1e9)
    tab = pd.DataFrame({"kind": ["dequeue"] * len(lens), "t_enq_ns": [10**9] * len(lens), "t_deq_ns": deq,
                        "len": lens})
    sv = rt.service_stats(tab, 0, [(0.0, 10.0)])
    assert sv["gap_p99"] == pytest.approx(1.0, abs=1e-3) and sv["gap_within10"] == 1.0


def test_service_stats_leaves_out_htb_burst():
    """Two busy periods at 100 Mb/s (15 kB bucket): the first packets of each leave back to back after idle.
    Those gaps fail the per-gap tolerance; only the share past bucket + 2 full packets is gated."""
    import pandas as pd
    from quiclab.orchestrator.shaping import htb_burst_bytes
    ser, n, burst_n = 96_000, 400, 10          # 1200 B at 100 Mb/s
    deq, enq = [], []
    for start in (10**9, 2 * 10**9):
        t = start
        for k in range(n):
            deq.append(t)
            enq.append(start)
            t += 1_000 if k < burst_n else ser   # 10 packets leave 1 us apart, then the link rate
    tab = pd.DataFrame({"kind": ["dequeue"] * len(deq), "t_enq_ns": enq, "t_deq_ns": deq, "len": [1200] * len(deq)})
    sv = rt.service_stats(tab, 0, [(0.0, 100.0)])
    assert sv["gap_within_tol"] < 0.99                     # all gaps: the bursts fail
    assert sv["gap_within_tol_steady"] == 1.0
    left_out = -(-(htb_burst_bytes(100.0) + rt.BURST_SLACK_PKTS * rt.MTU_BYTES) // 1200)
    assert sv["burst_gaps"] == 2 * left_out
    assert htb_burst_bytes(100.0) == 15 * 1024 and htb_burst_bytes(1000.0) == 31 * 1024


def _health_run(tmp_path, lines, counters, lost=0, stopped=True):
    run = tmp_path / "run"
    (run / rt.TRACE_DIR).mkdir(parents=True)
    (run / "logs").mkdir()
    raw = run / rt.TRACE_DIR / "router.raw"
    raw.write_text(raw_text(lines, counters, lost=lost))
    tracer = rt.Tracer(router="router", ifaces={3: "router-eth1"}, hops={"router-eth1": ("router", "switch")},
                       raw=raw, log=run / "logs" / "router-tracer.log", started_ns=1, stopped_clean=stopped)
    counts = rt.finalize(run, [tracer])
    (run / rt.CPU_FILE).write_text("mono_ns,idle\n1,0.80\n2,0.60\n")
    return run, tracer, counts


# The traps plus enough plain dequeues that one unmatched dequeue is below UNMATCHED_MAX_SHARE.
PAD = [rec(1, 3_000_000_000 + k * 100_000, 3_000_050_000 + k * 100_000, "pub", A) for k in range(30_000)]
PAD_COUNTS = {**COUNTS, "n_enq": COUNTS["n_enq"] + len(PAD), "n_deq": COUNTS["n_deq"] + len(PAD)}


def test_health_valid_run(tmp_path):
    run, tracer, counts = _health_run(tmp_path, TRAPS + PAD, PAD_COUNTS)
    values, line = rt.health(run, on=True, tracers=[tracer], counts=counts)
    assert values["router-eth1.unmatched_deq"] == 1 and values["router-eth1.unmatched_enq"] == 0
    assert values["router-eth1.unmatched_deq_ratio"] == f"{1 / PAD_COUNTS['n_deq']:.3e}"
    assert values["router-eth1.rows_match"] == 1 and values["router-eth1.accounting_ok"] == 1
    assert values["gt_q_invalid"] == 0, values["invalid_reasons"]
    assert values["cpu_idle_min"] == 0.6 and values["cpu_idle_mean"] == 0.7
    assert not (run / rt.TRACE_DIR / "router.raw").exists()
    assert rt.packets_path(run / rt.TRACE_DIR, "router-eth1").exists()
    assert values["bytes_router_trace"] > 0 and "ok" in line
    assert rt.read_health(run)["gt_q_invalid"] == "0"


def test_accounting_rule_ratio_and_200ms_window(tmp_path):
    # 1 unmatched dequeue in 8 dequeues: within the minimum allowance of 3
    run, tracer, counts = _health_run(tmp_path, TRAPS, COUNTS)
    values, _ = rt.health(run, on=True, tracers=[tracer], counts=counts)
    assert values["gt_q_invalid"] == 0 and values["router-eth1.unmatched_allowed"] == 3
    # 4 unmatched dequeues, 1 s apart, in a short trace: above max(3, 5e-5 x dequeues)
    spread = [rec(3, 0, 20_000_000_000 + k * 1_000_000_000, "pub", A) for k in range(3)]
    run1 = tmp_path / "c"
    run1.mkdir()
    run1, tracer1, counts1 = _health_run(run1, TRAPS + spread, {**COUNTS, "n_nohit": 4})
    v1, _ = rt.health(run1, on=True, tracers=[tracer1], counts=counts1)
    assert v1["router-eth1.unmatched_deq"] == 4 and "allowed 3" in v1["invalid_reasons"]
    # three unmatched dequeues within 200 ms break the window rule even at a tiny ratio
    burst = [rec(3, 0, 50_000_000_000 + k * 50_000_000, "pub", A) for k in range(3)]
    many = PAD * 4
    pad4 = [rec(1, 4 * 10**9 + k * 10_000, 4 * 10**9 + k * 10_000 + 5_000, "pub", A) for k in range(len(many))]
    n = {**COUNTS, "n_enq": COUNTS["n_enq"] + len(pad4), "n_deq": COUNTS["n_deq"] + len(pad4), "n_nohit": 4}
    run2 = tmp_path / "w"
    run2.mkdir()
    run2, tracer2, counts2 = _health_run(run2, TRAPS + pad4 + burst, n)
    v2, _ = rt.health(run2, on=True, tracers=[tracer2], counts=counts2)
    assert v2["router-eth1.unmatched_deq"] == 4 and v2["router-eth1.unmatched_deq_max_200ms"] == 3
    assert "200 ms window" in v2["invalid_reasons"]


def test_unmatched_enqueues_kept_out_of_packets_csv(tmp_path):
    """Orphan enqueue records (kind 5) and enqueues still open at exit go to
    <iface>-unmatched-enq.csv only: the GT-Q labeler reads <iface>-packets.csv."""
    orphan = "5,2500000000,2600000000,3,0,0,0,0,0,0,0,0,0,0"
    counters = {**PAD_COUNTS, "n_enq": PAD_COUNTS["n_enq"] + 2}
    run, tracer, counts = _health_run(tmp_path, TRAPS + PAD + [orphan], counters)
    raw_extra = "@enq[0xffff888100000001]: 98000000000\n@eif[0xffff888100000001]: 3\n" \
                "@enq[0xffff888100000002]: 97000000000\n@eif[0xffff888100000002]: 4\n"
    raw = rt.parse_raw(raw_text(TRAPS + PAD + [orphan], counters) + raw_extra)
    assert raw.open_enq["0xffff888100000001"] == 98_000_000_000 and raw.open_if["0xffff888100000002"] == 4
    un = rt.unmatched_enqueues(raw, 3)
    assert list(un["kind"]) == ["orphan", "open_at_exit"] and list(un["t_enq_ns"]) == [2_500_000_000, 98_000_000_000]
    table_ = rt.packets_table(raw, 3)
    assert (table_["kind"].isin(["dequeue", "drop", "nohit"])).all() and 2_500_000_000 not in set(table_["t_enq_ns"])
    assert counts[0]["unmatched_enq"] == 2 and counts[0]["unmatched_enq_rows"] == 1   # exit dump not in this raw
    assert (run / rt.TRACE_DIR / "router-eth1-unmatched-enq.csv").exists()


def test_health_marks_lost_events_and_unclean_stop_invalid(tmp_path):
    run, tracer, counts = _health_run(tmp_path, TRAPS, COUNTS, lost=3)
    values, line = rt.health(run, on=True, tracers=[tracer], counts=counts)
    assert values["gt_q_invalid"] == 1 and "lost" in values["invalid_reasons"] and "INVALID" in line


def test_health_counts_a_routers_lost_events_once(tmp_path):
    # one bpftrace per router: its lost count repeats on every interface row of that router
    run, tracer, counts = _health_run(tmp_path, TRAPS, COUNTS, lost=3)
    counts = counts + [dict(counts[0], iface="router-eth2", ifindex=4)]
    values, _ = rt.health(run, on=True, tracers=[tracer], counts=counts)
    assert values["lost_events"] == 3


def test_tracer_ring_buffer_is_16_mb_per_cpu():
    assert rt.TRACER_ENV["BPFTRACE_PERF_RB_PAGES"] == "4096"


def test_health_tracer_failed_to_start_is_invalid_but_written(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    tracer = rt.Tracer(router="router", ifaces={3: "router-eth1"}, hops={}, raw=run / "nope.raw", log=run / "nope.log")
    tracer.errors.append("tracer exited at start (status 1)")
    counts = rt.finalize(run, [tracer])
    values, _ = rt.health(run, on=True, tracers=[tracer], counts=counts)
    assert values["gt_q_invalid"] == 1 and "exited at start" in values["invalid_reasons"]


def test_health_logging_off(tmp_path):
    values, line = rt.health(tmp_path, on=False)
    assert values["gt_q_invalid"] == 0 and values["gtq_logging"] == 0 and "off" in line


def _shared():
    """configs shared.yaml: pub - router - switch - sub-a..d, router - sub-ctrl; the shared link has 6 Mb/s, 100 packets"""
    from quiclab.config.scenario import load_scenario
    from quiclab.config.schema import load_topology
    t = load_topology(ROOT / "configs/topologies/shared.yaml")
    return t, load_scenario(ROOT / "configs/scenarios/shared-cross.yaml", t)


def test_traced_interfaces():
    from quiclab.orchestrator.mininet_backend import gtq_trace_interfaces
    t, s = _shared()
    # router -> switch and router -> sub-ctrl (delay-only netem, subtracted offline);
    # router -> pub carries no subscriber's forward traffic; pub -> router is the publisher's egress
    traced = gtq_trace_interfaces(t, s)
    assert {hop for _, hop in traced["pub"]} == {("pub", "router")}
    assert {hop for _, hop in traced["router"]} == {("router", "switch"), ("router", "sub-ctrl")}
    # netem loss on an egress excludes it (the loss would look like queue drops)
    s.links[1].forward.loss_pct = 1.0
    assert {hop for _, hop in gtq_trace_interfaces(t, s)["router"]} == {("router", "sub-ctrl")}


def test_bpftrace_script_present_and_uses_the_planned_tracepoints():
    text = rt.SCRIPT.read_text()
    body = text.split("*/", 1)[1]
    # raw tracepoints: each program has its own recursion guard (classic ones share one per CPU)
    for probe in ("rawtracepoint:net_dev_queue", "rawtracepoint:qdisc_dequeue", "rawtracepoint:kfree_skb"):
        assert probe in body
    assert "tracepoint:net:" not in body and "args->" not in body
    assert "qdisc_enqueue" not in body   # only mentioned in the header comment


def test_bdp_queue_limit_option_off_by_default_and_derived_when_set():
    from quiclab.orchestrator.mininet_backend import bdp_queue_limit, initial_shaping_commands
    t, s = _shared()
    assert s.router_queue("router").queue_limit_bdp is None
    assert any("pfifo limit 100" in cmd for _, cmd in initial_shaping_commands(t, s))
    forward, _ = s.initial_link("router", "switch")
    # 6 Mb/s x 120 ms (sub-d: 2 x (10 + 50) ms) / 12000 bit = 60 packets per BDP
    assert bdp_queue_limit(t, s, ("router", "switch"), forward, 1.0) == 60
    assert bdp_queue_limit(t, s, ("router", "switch"), forward, 1.5) == 90


def test_health_attached_tracer_that_saw_nothing_is_invalid(tmp_path):
    run, tracer, counts = _health_run(tmp_path, [], {c: 0 for c in COUNTS})
    values, _ = rt.health(run, on=True, tracers=[tracer], counts=counts)
    assert values["gt_q_invalid"] == 1 and "no packet traced" in values["invalid_reasons"]


def test_stale_requeue_is_a_different_packet_not_folded():
    # seen in the first real run: a "requeue" 2.8 s after the address's first dequeue
    lines = TRAPS + [rec(2, 2_000_000_000, 4_800_000_000, "pub", A)]
    raw, t = table(lines=lines, counters={**COUNTS, "n_requeue": 2})
    first = t[t["t_enq_ns"] == 2_000_000_000]
    assert len(first) == 1 and first["t_deq_ns"].iloc[0] == 2_001_000_000   # not moved to 4.8 s
    stale = t[t["t_deq_ns"] == 4_800_000_000]
    assert stale["kind"].tolist() == ["nohit"] and stale["t_enq_ns"].tolist() == [-1]
    row = _counts_row(raw, t)
    assert rt.identity(row)[0] and row["requeue_stale"] == 1 and row["nohit_late"] == 1


def test_a_few_late_nohits_are_reported_not_fatal(tmp_path):
    lines = TRAPS + [rec(2, 2_000_000_000, 4_800_000_000, "pub", A)]
    run, tracer, counts = _health_run(tmp_path, lines, {**COUNTS, "n_requeue": 2})
    values, _ = rt.health(run, on=True, tracers=[tracer], counts=counts)
    # 1 late nohit of 8 dequeues is above 1e-4: invalid here; in a real run 2 of 146 332 is not
    assert values["router-eth1.requeue_stale"] == 1 and values["gt_q_invalid"] == 1
    assert 2 <= rt.NOHIT_MAX_SHARE * 146_332


def _flow_table(arr_us, length, deq_us=None, src="10.99.0.2", dst="10.99.0.3"):
    """Router rows of one flow; deq_us None = dropped here."""
    import pandas as pd
    deq_us = deq_us or [t + 50 for t in arr_us]
    return pd.DataFrame({"kind": ["drop" if d is None else "dequeue" for d in deq_us],
                         "t_enq_ns": [t * 1000 for t in arr_us],
                         "t_deq_ns": [-1 if d is None else d * 1000 for d in deq_us],
                         "saddr": src, "daddr": dst, "proto": 17, "len": length})


def _match(tables, send, size):
    return rt.match_path({i: rt.flow_hop(t, "10.99.0.2", "10.99.0.3") for i, t in tables.items()}, send, size)


def test_match_path_ignores_pure_ack_sized_router_packets():
    t = _flow_table([6000, 6005, 6010, 6020], [1442, 90, 1442, 90])
    idx, rate = _match({"e": t}, [1000, 1010], [1400, 1400])["e"]
    assert idx.tolist() == [0, 1] and rate == 1.0


def _two_hops(lost):
    """400 + lost + 400 packets; the middle ones are dropped at the first egress. Sizes repeat, as in real flows."""
    n = 800 + lost
    send = [10 * k for k in range(n)]
    size = [900 if k % 7 == 0 else 1400 for k in range(n)]
    drop = set(range(400, 400 + lost))
    first = _flow_table([t + 5 for t in send], [x + 42 for x in size], [None if k in drop else send[k] + 9 for k in range(n)])
    keep = [k for k in range(n) if k not in drop]
    second = _flow_table([send[k] + 5000 for k in keep], [size[k] + 42 for k in keep])
    return send, size, keep, first, second


def test_match_path_survives_a_loss_burst_longer_than_the_lookahead():
    send, size, keep, first, second = _two_hops(3 * rt.MATCH_LOOKAHEAD)
    # matching this egress against the sender log finds a packet of the right size for each one, but the wrong one:
    # a high match rate alone proves nothing
    old, _ = rt.match_flow((second["t_enq_ns"] // 1000).tolist(), second["len"].tolist(), send, size)
    assert old != keep
    out = _match({"r2": second, "pub": first}, send, size)      # order of the dict does not matter
    assert out["pub"][1] == 1.0 and out["r2"][1] == 1.0
    assert out["r2"][0].tolist() == keep


def test_match_path_does_not_trust_a_hop_whose_count_differs():
    send, size, _, first, second = _two_hops(20)
    third = second.assign(t_enq_ns=second["t_enq_ns"] + 10**6, t_deq_ns=second["t_deq_ns"] + 10**6)
    hole = second.drop(index=range(100, 110)).reset_index(drop=True)     # tracer lost events
    out = _match({"pub": first, "r2": hole, "r3": third}, send, size)
    assert out["pub"][1] == 1.0
    assert out["r2"][1] == 0.0 and out["r3"][1] == 0.0 and set(out["r3"][0].tolist()) == {-1}


def test_match_run_reports_per_egress(tmp_path):
    pub = tmp_path / "publishers" / "pub"
    pub.mkdir(parents=True)
    (pub / "sub-a-pkts.csv").write_text("send_mono_us,pn,size\n1000,1,1400\n1010,2,1400\n")
    t = _flow_table([1005, 1015], [1442] * 2)
    out = rt.match_run(tmp_path, [("e", t)], {"sub-a": ("pub", "10.99.0.2", "10.99.0.3"),
                                             "sub-b": ("pub", "10.99.0.2", "10.99.0.4")})
    assert set(out) == {("e", "sub-a")}
    assert out["e", "sub-a"]["idx"].tolist() == [0, 1] and out["e", "sub-a"]["rate"] == 1.0


def test_packets_written_as_parquet_and_read_identically_to_csv(tmp_path):
    pytest.importorskip("pyarrow")
    run, _, _ = _health_run(tmp_path, TRAPS + PAD, PAD_COUNTS)
    trace = run / rt.TRACE_DIR
    pq = trace / "router-eth1-packets.parquet"
    assert pq.exists() and not (trace / "router-eth1-packets.csv").exists()
    table = rt.read_packets(pq)
    assert list(table.columns) == list(rt.PACKET_FIELDS)
    # the same rows as CSV (the pre-2026-12-21 format), read the old way, give an identical DataFrame
    csv_path = tmp_path / "old-packets.csv"
    table.to_csv(csv_path, index=False)
    old = rt.read_packets(csv_path)
    assert old.equals(table)
    assert rt.read_packets(pq, usecols=["kind", "saddr", "len"]).equals(old[["kind", "saddr", "len"]])
    assert set(table["saddr"]) - {""} and table["saddr"].map(type).eq(str).all()


def test_packets_path_prefers_parquet_and_still_finds_old_csv(tmp_path):
    d = tmp_path / rt.TRACE_DIR
    d.mkdir()
    (d / "r1-eth2-packets.csv").write_text("kind\n")
    assert rt.packets_path(d, "r1-eth2").name == "r1-eth2-packets.csv"
    assert [p.name for p in rt.packets_files(d)] == ["r1-eth2-packets.csv"]
    (d / "r1-eth2-packets.parquet").write_bytes(b"")
    (d / "r2-eth1-packets.parquet").write_bytes(b"")
    assert rt.packets_path(d, "r1-eth2").name == "r1-eth2-packets.parquet"
    assert [p.name for p in rt.packets_files(d)] == ["r1-eth2-packets.parquet", "r2-eth1-packets.parquet"]
    assert [rt.iface_of(p) for p in rt.packets_files(d)] == ["r1-eth2", "r2-eth1"]


def test_packets_fall_back_to_csv_without_pyarrow(tmp_path, monkeypatch):
    import pandas as pd
    monkeypatch.setattr(rt, "_parquet_ok", lambda: False)
    t = pd.DataFrame({c: [1] for c in rt.PACKET_FIELDS})
    t["kind"], t["saddr"], t["daddr"] = "dequeue", "10.0.0.1", ""
    path = rt.write_packets(t, tmp_path, "r1-eth2")
    assert path.name == "r1-eth2-packets.csv" and rt.read_packets(path)["saddr"].tolist() == ["10.0.0.1"]


def test_compact_traces_converts_csv_losslessly_and_is_idempotent(tmp_path):
    pytest.importorskip("pyarrow")
    run, _, _ = _health_run(tmp_path, TRAPS + PAD, PAD_COUNTS)
    trace = run / rt.TRACE_DIR
    pq = trace / "router-eth1-packets.parquet"
    original = rt.read_packets(pq)
    # simulate a container run without pyarrow: the trace arrives as CSV
    pq.unlink()
    original.to_csv(trace / "router-eth1-packets.csv", index=False)
    r = rt.compact_traces(run)
    assert (r["converted"], r["failed"], r["errors"]) == (1, 0, [])
    assert not (trace / "router-eth1-packets.csv").exists() and pq.exists()
    assert rt.read_packets(pq).equals(original)
    assert r["bytes_parquet"] < r["bytes_csv"]
    again = rt.compact_traces(run)
    assert (again["converted"], again["skipped"]) == (0, 0)   # nothing left to convert


def test_compact_traces_keeps_csv_without_pyarrow_or_on_mismatch(tmp_path, monkeypatch):
    import pandas as pd
    d = tmp_path / rt.TRACE_DIR
    d.mkdir()
    t = pd.DataFrame({c: [1, 2] for c in rt.PACKET_FIELDS})
    t["kind"], t["saddr"], t["daddr"] = "dequeue", "10.0.0.1", ""
    t.to_csv(d / "r1-eth2-packets.csv", index=False)
    monkeypatch.setattr(rt, "_parquet_ok", lambda: False)
    r = rt.compact_traces(tmp_path)
    assert r["converted"] == 0 and r["errors"] and (d / "r1-eth2-packets.csv").exists()
    monkeypatch.undo()                 # pyarrow back; now force a read-back mismatch
    pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    write = pq.ParquetWriter.write_table
    wrong = (lambda self, x, **k: write(self, x.slice(0, 1), **k),                          # a row is missing
             lambda self, x, **k: write(self, x.take([1, 0]), **k),                         # another order
             lambda self, x, **k: [write(self, x, **k), write(self, x, **k)])               # a block too many
    t["len"] = [1, 2]
    t.to_csv(d / "r1-eth2-packets.csv", index=False)
    for how in wrong:
        monkeypatch.setattr(pq.ParquetWriter, "write_table", how)
        r = rt.compact_traces(tmp_path)
        assert r["failed"] == 1 and (d / "r1-eth2-packets.csv").exists()
        assert not (d / "r1-eth2-packets.parquet").exists()


def test_a_trace_in_many_blocks_is_the_same(tmp_path, monkeypatch):
    """Converted in blocks and read as categories: the same rows, and the same matching input"""
    pytest.importorskip("pyarrow")
    import pandas as pd
    d = tmp_path / rt.TRACE_DIR
    d.mkdir()
    n = 5000
    t = pd.DataFrame({c: range(n) for c in rt.PACKET_FIELDS})
    t["kind"], t["saddr"], t["daddr"] = ["dequeue", "drop"] * (n // 2), [f"10.0.0.{i % 7}" for i in range(n)], ["", "10.0.0.9"] * (n // 2)
    t.to_csv(d / "r1-eth2-packets.csv", index=False)
    monkeypatch.setattr(rt, "CONVERT_BLOCK", 10_000)
    before = dict(rt.trace_tables(tmp_path, ["r1-eth2"]))["r1-eth2"]
    assert rt.compact_traces(tmp_path)["errors"] == []
    path = d / "r1-eth2-packets.parquet"
    import pyarrow.parquet as pq
    assert pq.ParquetFile(path).num_row_groups > 10 and rt.read_packets(path).equals(rt._typed(t))
    after = dict(rt.trace_tables(tmp_path, ["r1-eth2"]))["r1-eth2"]
    for x in (before, after):
        assert (x.astype({c: str for c in ("kind", "saddr", "daddr")}) == t[x.columns]).all().all() and x["saddr"].dtype == "category"


