"""Sound recordings (quiclab/recording.py), the warnings, and what the campaign does with bad ones (k8_suite.record / main)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "experiments" / "k8")]
import k8_suite as k8  # noqa: E402
from quiclab import recording as R  # noqa: E402
from quiclab.config.schema import load_topology  # noqa: E402
from quiclab.runtime import code_version, edge_interfaces  # noqa: E402


TOPOLOGY = """publishers: {pub: {ladder_kbps: [1000], cc_algo: cubic}}
subscribers: {a1: {connects_to: pub, rate_kbps: 1000}, a2: {connects_to: pub, rate_kbps: 1000}}
routers: {r: {}}
traffic: {senders: [{id: tx}], receivers: [{id: rx}], routes: {x: {path: [tx, r, rx]}}}
links: [{from: pub, to: r}, {from: r, to: a1}, {from: r, to: a2}, {from: tx, to: r}, {from: r, to: rx}]
"""
SCENARIO = """duration_s: 60
links:
- {from: r, to: a1, forward: {bandwidth_mbps: 1.5, delay_ms: 0.25, jitter_ms: 10, jitter_distribution: truncnormal, jitter_keep_order: true, loss_pct: 0.5}}
- {from: r, to: a2, forward: {bandwidth_mbps: 300}}
routers: {r: {egress: {a1: {aqm: pie, queue_limit_packets: 40, ecn: false}, a2: {aqm: red, queue_limit_packets: 3442, red_min_bytes: 516281, red_max_bytes: 1548844}}}}
events:
- {at_s: 10, type: bursts, id: udp, route: x, process: poisson, flow_weights: [1.0], seed: 1, bursts: [{start_s: 0, duration_s: 10, rate_mbps: 8}]}
- {at_s: 20, type: flow, kind: tcp, id: tcp, route: x, duration_s: 5}
- {at_s: 50, type: leave, subscriber: a2}
"""


# as tc prints them (the values that it rounds or scales too)
TC = {("r", "a1"): """qdisc htb 5: root refcnt 2 r2q 10 default 0x1 direct_packets_stat 0 direct_qlen 1000
qdisc netem 10: parent 5:1 limit 50000 delay 250us  10ms loss 0.5% rate 10Gbit seed 15093238418670030352
qdisc pie 20: parent 10:1 limit 40p target 15ms tupdate 15ms alpha 2 beta 20
class htb 5:1 root leaf 10: prio 0 rate 1500Kbit ceil 1500Kbit burst 15Kb cburst 1600b
class netem 10:1 parent 10: leaf 20:
""", ("r", "a2"): """qdisc htb 5: root refcnt 2 r2q 10 default 0x1 direct_packets_stat 0 direct_qlen 1000
qdisc red 20: parent 5:1 limit 5042Kb min 516281b max 1548844b ecn
class htb 5:1 root leaf 20: prio 0 rate 300Mbit ceil 300Mbit burst 15Kb cburst 1600b
"""}


def make(run, holes=(), lost=0, reasons=""):
    """A sound 60 s run, second 0 at 1 s of both clocks; a2 leaves at 50 s"""
    def write(name, head, rows):
        p = run / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(head + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
    us = lambda t: int(1e6 + t * 1e6)  # noqa: E731
    run.mkdir(parents=True)
    (run / "topology.yaml").write_text(TOPOLOGY)
    (run / "scenario.yaml").write_text(SCENARIO)
    write("events.csv", "event,at_s,applied_s,applied_mono_ns,applied_unix_ns,status,error", [
        (n, t, t, us(t) * 1000, us(t) * 1000, "applied", "") for n, t in (("epoch", 0), ("bursts", 10), ("flow", 20), ("leave", 50), ("end", 60))])
    t = np.arange(0, 60, .02)
    for a, b in holes:
        t = t[(t < a) | (t > b)]
    for i, s in enumerate(("a1", "a2")):   # the clients take turns: one client alone is silent for longer
        end = (60, 50)[i]
        frames = [(k, us(k / 30), 4167, 4 * k) for k in range(30 * end)]
        write(f"publishers/pub/{s}-pkts.csv", "send_mono_us,pn,size,streams", [(us(x), 1, 1200, 4 * int(x * 30)) for x in t[i::2] if x < end])
        write(f"publishers/pub/{s}-frames.csv", "index,send_us,size,stream", frames)
        write(f"publishers/pub/{s}-drops.csv", "index", [])
        write(f"publishers/pub/{s}-cc.csv", "cc", [("cubic",)])
        write(f"publishers/pub/{s}-abrframes.csv", "index,gop,keyframe,rate_kbps,size,ready_us,first_sent_us,acked_us,dropped_us,reason",
              [(k, k // 30, int(k % 30 == 0), 1000, size, at, at + 1000, at + 50000, "", "") for k, at, size, _ in frames])
        write(f"publishers/pub/{s}-abr.csv", "boundary,state,action,old_kbps,new_kbps,wait_gops", [(k, "clean", "STAY", 1000, 1000, 4) for k in range(1, end)])
        write(f"publishers/pub/{s}-abrticks.csv", "x", [])
        for x in ("acks", "applimited", "pktacks"):
            write(f"publishers/pub/{s}-{x}.csv", "x", [])
        write(f"clients/{s}-frames.csv", "index,recv_us", [f[:2] for f in frames])
        write(f"clients/{s}-playback.csv", "t_us,frames", [(us(x), int(x * 30)) for x in range(end + 1)])
    write("traffic/udp-bursts.csv", "burst,start_s,duration_s,rate_mbps", [(0, 0, 10, 8)])
    write("traffic/udp-flows.csv", "flow,bytes", [(0, 10_000_000)])
    write("traffic/udp-sent.csv", "t_us,sent_bytes", [(us(20), 10_000_000)])
    write("traffic/tcp.csv", "flow,start_s,end_s,bytes", [("tcp", 0, 5, 1000)])
    write("router-trace/interfaces.csv", "router,iface", [("r", "r-eth1")])
    write("router-trace/r-eth1-packets.csv", "kind", [])
    write("truth/congestion.csv", "client_id,t_onset,t_end", [("a1", 10.5, 12)])
    write("truth/congestion-clients.csv", "client_id,status,normal_ms,congested_s", [("a1", "labelled", 3, 1.5), ("a2", "labelled", 2, 0)])
    (run / "code.json").write_text('{"commit": "abc", "changed": []}')
    edges = edge_interfaces(load_topology(run / "topology.yaml"))
    (run / "qdiscs.txt").write_text("".join(f"== {n} {i}\n{TC.get((n, p), 'qdisc noqueue 0: root refcnt 2')}\n"
                                            for e in edges for n, p, i in ((e.a, e.b, e.a_iface), (e.b, e.a, e.b_iface))))
    write("gtq-health.csv", "key,value", [("tracer_started", 1), ("tracer_stopped_clean", 1), ("lost_events", lost), ("cpu_idle_min", 0.8),
                                          ("r-eth1.win20_within5", 1.0), ("gt_q_invalid", int(bool(reasons))), ("invalid_reasons", f'"{reasons}"')])


@pytest.mark.parametrize("kw,text", [({}, ""), ({"holes": [(2, 3)]}, ""), ({"holes": [(20, 20.2)]}, ""), ({"holes": [(20, 20.5)]}, "1 sending pause"),
                                     ({"lost": 7}, "7 tracer events lost"), ({"reasons": "the run's files filled the 20 GB memory area"}, "memory area")])
def test_fault(tmp_path, kw, text):
    make(tmp_path / "r", **kw)
    f = R.fault(tmp_path / "r")
    assert (text in f) if text else f == ""


@pytest.mark.parametrize("name,old,new,text", [
    ("publishers/pub/a1-applimited.csv", None, None, "a1: no pub/a1-applimited.csv"),
    ("clients/a1-frames.csv", None, None, "a1: no clients/a1-frames.csv"),
    ("router-trace/r-eth1-packets.csv", None, None, "no packet trace of r-eth1"),
    ("traffic/udp-sent.csv", None, None, "traffic udp: no log"),
    ("traffic/tcp.csv", None, None, "traffic tcp: the iperf3 flow failed"),
    ("truth/congestion.csv", None, None, "no congestion labels"),
    ("traffic/tcp.csv", "tcp,0,5,1000", "tcp,error,unable to connect,", "traffic tcp: the iperf3 flow failed"),
    ("traffic/udp-flows.csv", "10000000", "5000000", "traffic udp: sent 5.00 MB of 10.00"),
    ("events.csv", "leave,50,50,51000000000,51000000000,applied,", "leave,50,50,51000000000,51000000000,error,gone", "leave at 50 s: error gone"),
    ("events.csv", "bursts,10,10,", "bursts,10,13,", "bursts at 10 s came 3.0 s late"),
    ("gtq-health.csv", "within5,1.0", "within5,0.2", "r-eth1 kept its planned rate in only 20%"),
    ("gtq-health.csv", "within5,1.0", "within5,nan", ""),                    # no busy window
    ("gtq-health.csv", "idle_min,0.8", "idle_min,0.02", "host CPU idle only 0.02"),
    ("qdiscs.txt", "delay 250us", "delay 250ms", "r -> a1: delay is 250.0, planned 0.25"),
    ("qdiscs.txt", "limit 40p", "limit 41p", "r -> a1: limit is 41.0, planned 40"),
    ("qdiscs.txt", "250us  10ms", "250us", "r -> a1: jitter is 0, planned 10"),
    ("qdiscs.txt", " rate 10Gbit", "", "r -> a1: ordered is False, planned True"),
    ("qdiscs.txt", "loss 0.5%", "", "r -> a1: loss is 0, planned 0.5"),
    ("qdiscs.txt", "rate 1500Kbit ceil", "rate 15Mbit ceil", "r -> a1: bandwidth is 15.0, planned 1.5"),
    ("qdiscs.txt", "limit 40p", "limit 1000p", "r -> a1: limit is 1000.0, planned 40"),
    ("qdiscs.txt", "qdisc pie", "qdisc codel", "r -> a1: queue is codel, planned pie"),
    ("qdiscs.txt", "b ecn", "b", "r -> a2: ecn is False, planned True"),
    ("qdiscs.txt", "min 516281b", "min 30000b", "r -> a2: red min is 30000.0, planned 516281"),
    ("qdiscs.txt", "== a1 a1-eth0", "== a1 other", "a1 -> r: settings not recorded"),
    ("qdiscs.txt", "noqueue 0: root refcnt 2", "netem 10: root refcnt 2 limit 1000 delay 5ms", "pub -> r: delay is 5.0, planned 0"),
    ("publishers/pub/a1-cc.csv", "cubic", "bbr2", "a1: congestion control bbr2, planned cubic"),
    ("publishers/pub/a1-cc.csv", "cubic\n", "", "a1: congestion control (none), planned cubic"),
    ("publishers/pub/a1-abrframes.csv", ",4167,", ",2000,", "a1: video of 480 kb/s, its renditions make 1000"),
    ("publishers/pub/a2-frames.csv", "0,1000000,4167,0\n", "0,1000000,4167,0\n5000,2000000,4167,7\n", "a2: 1 frame(s) neither arrived nor cancelled, first 5000"),
    ("publishers/pub/a2-frames.csv", "0,1000000,4167,0\n", "0,1000000,4167,0\n5000,48000000,4167,7\n", ""),   # 4 s before a2 leaves: may be under way
    ("publishers/pub/a2-frames.csv", "0,1000000,4167,0\n", "0,1000000,4167,0\n5000,2000000,4167,5880\n", ""),   # old, but its last packet left at 49 s
    ("events.csv", "end,60,60,61000000000,61000000000", "end,60,60,61000000000,61050000000", "the wall clock moved 50.0 ms"),
    ("events.csv", "end,60,60,61000000000,61000000000", "end,60,60,61000000000,61000008000", ""),
    ("code.json", None, None, "the code version is not recorded"),
    ("code.json", "abc", "", "the code version is not recorded"),
    ("clients/a1-frames.csv", "1799,60966666\n", "", "a1: 1799 received frames logged, the client counted 1800"),
])
def test_what_is_missing_or_did_not_happen(tmp_path, name, old, new, text):
    make(tmp_path / "r")
    p = tmp_path / "r" / name
    if old is None:
        p.unlink()
    else:
        s = p.read_text()
        assert old in s
        p.write_text(s.replace(old, new))
    f = R.fault(tmp_path / "r")
    assert (f == text) if not text else text in f


@pytest.mark.parametrize("log,side", [("publishers/pub/a1-frames.csv", "the server's last frame is at 30.0 s, not 60.0"),
                                      ("clients/a1-playback.csv", "the client's log ends at 30.0 s, not 60.0")])
def test_a_client_that_dies_early(tmp_path, log, side):
    make(tmp_path / "r")
    p = tmp_path / "r" / log
    lines = p.read_text().splitlines(True)
    p.write_text("".join(lines[:902 if "frames" in log else 32]))
    assert side in R.fault(tmp_path / "r")


def test_warnings(tmp_path):
    run = tmp_path / "r"
    make(run)
    assert R.warnings(run, [(10, 20, ["a1"])]) == []
    assert R.warnings(run, [(10, 20, ["a1", "a2"]), (30, 40, ["a1"])]) == ["not congested at 10-20 s as planned: a2",
                                                                         "not congested at 30-40 s as planned: a1"]
    (run / "code.json").write_text('{"commit": "abc", "changed": ["x.py"]}')
    (run / "truth" / "congestion-clients.csv").write_text(
        "client_id,status,normal_ms,congested_s\na1,normal unknown,,\na2,labelled,51,0\n")
    out = R.warnings(run, [(11, 20, ["a1"])])
    assert out[:2] == ["made with 1 uncommitted file(s)", "a1: normal unknown"] and "a2: normal latency 51 ms on a path of 0 ms" in out[2]
    assert out[3:] == ["still congested from before when the event at 11 s starts: a1"]
    assert R.fault(run) == ""                    # none of it makes the recording bad


def test_the_control_client_should_never_be_congested(tmp_path):
    run = tmp_path / "r"
    make(run)
    for name in ("topology.yaml", "truth/congestion-clients.csv"):
        (run / name).write_text((run / name).read_text().replace("a1", "ctrl"))
    (run / "scenario.yaml").write_text((run / "scenario.yaml").read_text().replace("a1", "ctrl"))
    assert R.warnings(run) == ["ctrl shares no bottleneck but was congested for 1.5 s"]


def test_the_code_version_names_the_commit_and_the_programs():
    code = code_version()
    assert len(code["commit"]) == 40 and json.loads(json.dumps(code)) == code
    assert {"commit", "changed", "diff", "programs"} == set(code)


def test_an_unreadable_run_is_a_fault(tmp_path):
    assert "check failed" in R.fault(tmp_path / "none")


def fake(monkeypatch, script):
    """script: per attempt "ok" / "bad" / "crash" """
    todo, calls = list(script), []

    def run_one(p, kdir):
        calls.append(p.name)
        what = todo.pop(0)
        if what != "crash":
            make(kdir / p.name, holes=[(20, 21)] if what == "bad" else ())
        return what != "crash"
    monkeypatch.setattr(k8.P, "run_one", run_one)
    return calls


def test_a_bad_recording_moves_out_and_is_recorded_once_more(tmp_path, monkeypatch):
    kdir = tmp_path / "camp"
    kdir.mkdir()
    fake(monkeypatch, ["bad", "ok"])
    f = k8.record(SimpleNamespace(name="r1"), kdir)
    assert "pause" in f[0] and f[1] == "" and R.fault(kdir / "r1") == ""
    old, = (tmp_path / "camp-failed_runs").iterdir()
    assert old.name == "r1__bad1" and "pause" in R.fault(old)


def campaign(tmp_path, monkeypatch, script, only="k8-m00"):
    calls = fake(monkeypatch, script)
    monkeypatch.setattr(k8, "wait_for_memory", lambda: True)
    monkeypatch.setattr(k8.shutil, "disk_usage", lambda p: SimpleNamespace(free=500e9))
    monkeypatch.setattr("quiclab.router_trace.compact_traces", lambda d: {"converted": 0, "bytes_csv": 0, "bytes_parquet": 0, "errors": []})
    return k8.main(["--run", "--only", only, "--rep", "1", "--campaign", str(tmp_path / "camp"), "--max-runs", "4"]), calls


def test_three_bad_recordings_in_a_row_stop_the_campaign(tmp_path, monkeypatch, capsys):
    code, calls = campaign(tmp_path, monkeypatch, ["bad", "bad", "bad", "ok", "ok", "ok"])
    assert code == 0 and len(calls) == 6 and len(set(calls)) == 4       # the second run's retry was sound: the count started again
    code, calls = campaign(tmp_path / "b", monkeypatch, ["bad", "crash", "crash", "bad", "ok"])
    assert code == 6 and len(calls) == 4 and not list((tmp_path / "b" / "camp").glob("k8-m*"))


def test_a_resume_records_the_failed_run_again(tmp_path, monkeypatch):
    code, first = campaign(tmp_path, monkeypatch, ["bad", "bad", "ok", "ok", "ok"])
    code, again = campaign(tmp_path, monkeypatch, ["ok"] * 5)
    assert again[0] == first[0] and len(set(again) & set(first)) == 1
