"""The GCC-based detector against libwebrtc and on simple traces."""
import csv
import itertools
import random
import sys
from pathlib import Path

import pytest

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.baselines.run_reader import Run  # noqa: E402
from evaluation.detector import gcc as G  # noqa: E402

# States of trace() from libwebrtc's own inter_arrival_delta.cc and trendline_estimator.cc (main, 2026-12-25), compiled
# and fed the same packets: n = normal, o = overusing, u = underusing, each with its number of updates in a row
REF = "n177o24n10o13n11o25n12o3n11o21n16u51n2u1n1u3n5u1n4u5n1u21n278u8n117"


def trace():
    """2000 packets in whole us: jitter, a growing and a shrinking queue, bursts, a silence of 2.5 s, reordering"""
    rng = random.Random(7)
    t, out = 0, []
    for i in range(2000):
        t += rng.choice([0, 100, 1000, 5000, 6000, 20000, 33000]) + (2_500_000 if i == 1200 else 0)
        queue = max(0, 1500 * (i - 400)) if i < 700 else max(0, 450_000 - 2000 * (i - 700))
        arrival = t + 30_000 + queue + rng.randrange(3000) + (rng.randrange(20_000) if i > 1500 else 0)
        out.append((t, arrival, 1200, arrival + 15_000 + rng.choice([0, 0, 10_000])))
    return out


def ramp(per_s, seconds=6.0, start=3.0):
    """A packet every 10 ms; from `start` on the delay grows by per_s ms per second for one second"""
    out = []
    for i in range(round(seconds * 100)):
        t = i / 100
        send, d = round(t * 1e6), 20_000 + round(per_s * 1000 * min(max(t - start, 0), 1))
        out.append((send, send + d, 0, send + d + 20_000))
    return out


def test_same_states_as_libwebrtc():
    states = [s[0] for _, s in G.detect(trace())]
    assert "".join(f"{k}{len(list(g))}" for k, g in itertools.groupby(states)) == REF


def test_a_growing_delay_raises_an_alarm_and_a_high_flat_one_does_not():
    (on, off), = G.episodes(G.detect(ramp(100)))
    assert 3.0e6 < on < 3.5e6 and on < off < 4.5e6
    flat = [(s, a + 200_000, z, k + 200_000) for s, a, z, k in ramp(0)]
    assert G.episodes(G.detect(flat)) == []


def test_an_alarm_is_timed_at_the_sender():
    late = [(s, a, z, k + 100_000) for s, a, z, k in ramp(100)]
    assert G.episodes(G.detect(late))[0][0] == G.episodes(G.detect(ramp(100)))[0][0] + 100_000


def test_an_alarm_still_on_at_the_end():
    assert G.episodes([(1, "normal"), (2, "overusing"), (3, "overusing")]) == [(2, 3)]


def test_every_packet_of_an_ack_is_used(tmp_path):
    pub = tmp_path / "publishers" / "pub"
    pub.mkdir(parents=True)
    (tmp_path / "topology.yaml").write_text("subscribers: {a: {connects_to: pub}}\n")
    (tmp_path / "scenario.yaml").write_text("duration_s: 6\n")
    (tmp_path / "events.csv").write_text("event,applied_s,applied_mono_ns\nepoch,0,0\n")
    (pub / "a-pkts.csv").write_text("send_mono_us,pn,size,streams\n" + "".join(f"{100 * n},{n},{1000 + n},3\n" for n in range(1, 7)))
    # packet 0 left before the packet log started, packet 3 is lost, packet 4 came without a receive time
    (pub / "a-pktacks.csv").write_text("ack_mono_us,ranges,owd_us\n800,0-0,40\n900,1-2;4-5,50;60;;70\n950,6-6,80\n")
    assert G.packets(Run(tmp_path), "a") == [(100, 150, 1001, 900), (200, 260, 1002, 900), (500, 570, 1005, 900), (600, 680, 1006, 950)]
    (pub / "a-pkts.csv").write_text("send_mono_us,pn,size,streams\n100,1,1001,3\n600,6,1006,3\n")
    with pytest.raises(KeyError):                            # a hole later in the log is a fault
        G.packets(Run(tmp_path), "a")


def test_a_run_folder(tmp_path):
    run = tmp_path / "r"
    (run / "publishers" / "pub").mkdir(parents=True)
    (run / "topology.yaml").write_text("subscribers: {a: {connects_to: pub}}\n")
    (run / "scenario.yaml").write_text("duration_s: 6\n")
    (run / "events.csv").write_text("event,applied_s,applied_mono_ns\nepoch,0,1000000000\n")          # run time 0 = 1 s of the clock
    rows = [(k + 1_000_000, s + 1_000_000, a - s) for s, a, _, k in ramp(100)]
    rows.insert(50, (rows[49][0], rows[49][1], ""))                                                 # an ACK without a receive time
    (run / "publishers" / "pub" / "a-acks.csv").write_text("mono_us,sent_mono_us,owd_us\n" + "".join("%s,%s,%s\n" % r for r in rows))
    (run / "publishers" / "pub" / "a-pktacks.csv").write_text("ack_mono_us,ranges\n")                # an older run
    assert len(G.packets(Run(run), "a")) == 600
    sys.argv = ["gcc", str(run)]
    G.main()
    row, = csv.DictReader((run / "detector" / "gcc.csv").open())
    on = G.episodes(G.detect(ramp(100)))[0][0] / 1e6
    assert row["client_id"] == "a" and float(row["t_on"]) == pytest.approx(on, abs=1e-5)
