"""Short runs of the simulator (needs simulation/quic/build_quic.sh): frames obey the testbed's 500 ms rule, the record
files have the testbed's columns, and a repeated run is the same byte for byte."""
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

QUICLAB = Path(__file__).resolve().parents[2]
BINARY = QUICLAB / "simulation/quic/ns-3.48/build/scratch/quicsimq/ns3.48-quicsimq-optimized"
pytestmark = pytest.mark.skipif(not BINARY.is_file(), reason="build the simulator first")
MBPS = 12          # the shared link; three clients of 2.5 Mb/s


def packets(mbps: float, ms: float) -> int:
    return max(10, round(mbps * 1e6 / 8 * ms / 1000 / 1500))


def queue(aqm: str, mbps: float) -> dict:
    if aqm == "pfifo":
        return {"aqm": aqm, "queue_limit_packets": packets(mbps, 150)}
    if aqm == "red":
        return {"aqm": aqm, "queue_limit_packets": packets(mbps, 200), "ecn": False,
                "red_min_bytes": round(mbps * 1e6 / 8 * 0.03), "red_max_bytes": round(mbps * 1e6 / 8 * 0.1)}
    return {"aqm": aqm, "queue_limit_packets": 1000, "ecn": False}


def simulate(tmp: Path, name: str, aqm="pfifo", burst=0.0, fall=None, own_link=False, clients=3, env=None) -> Path:
    """30 s; overload by cross traffic of `burst` Mb/s or a fall to `fall` Mb/s from 10 to 18 s"""
    cl, mbps = [f"c{i}" for i in range(clients)], MBPS * clients / 3
    metrics = {"queue_metrics": {"enabled": True, "queue_interval_ms": 5}}
    topo = {"publishers": {"p": {"cc_algo": "bbr3", "ip_ratio": 4}}, "routers": {"r0": metrics, "r1": metrics},
            "subscribers": {c: {"connects_to": "p", "rate_kbps": 2500} for c in cl},
            "links": [{"from": a, "to": b} for a, b in [("p", "r0"), ("r0", "r1"), ("t", "r0"), ("r1", "u")] + [("r1", c) for c in cl]],
            "traffic": {"senders": [{"id": "t"}], "receivers": [{"id": "u"}], "routes": {"x": {"path": ["t", "r0", "r1", "u"]}}}}
    far = {c: {"delay_ms": 10} for c in cl}
    routers = {"r0": {"egress": {"r1": queue(aqm, mbps)}}}
    if own_link:
        far[cl[0]] = {"delay_ms": 10, "bandwidth_mbps": 6}
        routers["r1"] = {"egress": {cl[0]: queue(aqm, 6)}}
    events = []
    if burst:
        events = [{"at_s": 0, "type": "bursts", "id": "b", "route": "x", "process": "poisson", "seed": 3,
                   "bursts": [{"start_s": 10, "duration_s": 8, "rate_mbps": burst * clients / 3}]}]
    if fall:
        events = [{"at_s": t, "type": "link", "from": "r0", "to": "r1", "bandwidth_mbps": m} for t, m in ((10, fall), (18, mbps))]
    scen = {"duration_s": 30, "routers": routers, "events": events,
            "links": [{"from": "r0", "to": "r1", "forward": {"bandwidth_mbps": mbps}},
                      *({"from": "r1", "to": c, "forward": far[c], "reverse": {"delay_ms": 10}} for c in cl)]}
    plan, run = tmp / f"plan-{name}", tmp / name
    plan.mkdir()
    (plan / "topology.yaml").write_text(yaml.safe_dump(topo))
    (plan / "scenario.yaml").write_text(yaml.safe_dump(scen))
    done = subprocess.run([sys.executable, QUICLAB / "simulation/quic/qrun.py", plan, run, "--seed", "1", "--no-health"],
                          capture_output=True, text=True, env=os.environ | (env or {}))
    assert done.returncode == 0, done.stdout + done.stderr
    return run


def digest(run: Path) -> dict:
    own = ("sim/meta.json", "sim/source.txt", "logs/")           # names and times of the run itself
    return {n: hashlib.sha256(p.read_bytes()).hexdigest() for p in run.rglob("*")
            if p.is_file() and not (n := p.relative_to(run).as_posix()).startswith(own)}


CASES = {"pfifo": {"burst": 8}, "codel": {"aqm": "codel", "burst": 8}, "pie": {"aqm": "pie", "burst": 8},
         "red": {"aqm": "red", "burst": 8}, "rate-fall": {"fall": 3}, "two-levels": {"burst": 8, "own_link": True},
         "large-group": {"burst": 8, "clients": 55}}


@pytest.mark.parametrize("name", CASES)
def test_frames_arrive_or_are_cancelled(tmp_path, name):
    run = simulate(tmp_path, name, **CASES[name])
    # random variables created elsewhere must not change a draw
    again = simulate(tmp_path, f"{name}-again", **CASES[name], env={"QUICSIM_EXTRA_RVS": "7"})
    assert digest(run) == digest(again)
    cancelled = 0
    for f in sorted((run / "clients").glob("*-frames.csv")):
        sid = f.name.removesuffix("-frames.csv")
        pub = run / "publishers" / "p"
        sent, drops, got = pd.read_csv(pub / f"{sid}-frames.csv"), pd.read_csv(pub / f"{sid}-drops.csv"), pd.read_csv(f)
        settled = set(sent["index"][sent.send_us < sent.send_us.max() - 2_000_000])
        assert not settled - set(got["index"]) - set(drops["index"]), "a frame neither arrived nor was cancelled"
        assert len(set(drops["index"]) & set(got["index"])) <= 0.05 * len(drops) + 1
        assert drops.age_us.ge(500_000).all()                          # nothing is given up before the limit
        assert drops.age_us[drops.sent == 1].ge(600_000).all()          # lost bytes are sent again until then
        assert drops.age_us[drops.sent == 0].le(505_100).all()         # no byte left: cancelled at the next check
        cancelled += len(drops)
        play = pd.read_csv(run / "clients" / f"{sid}-playback.csv").iloc[-1]
        assert play.frames == len(got)                                 # a last sample when the client stops
        lost_or_late = play.skipped_frames
        assert abs(lost_or_late - len(drops)) <= 0.05 * len(drops) + 3
    assert cancelled > 0


def test_a_calm_network_delivers_every_frame(tmp_path):
    run = simulate(tmp_path, "calm")
    for c in ("c0", "c1", "c2"):
        pub = run / "publishers" / "p" / c
        sent = pd.read_csv(f"{pub}-frames.csv")
        assert len(pd.read_csv(f"{pub}-drops.csv")) == 0
        assert len(sent) - len(pd.read_csv(run / "clients" / f"{c}-frames.csv")) <= 3    # still on the way at the end
        assert pd.read_csv(f"{pub}-applimited.csv").app_limited.isin([0, 1]).all()
        assert set(pd.read_csv(f"{pub}-cc.csv").cc) == {"bbr3"}


def test_the_record_files_have_the_testbeds_columns(tmp_path):
    source = "".join((QUICLAB / "qvideo" / "src" / f).read_text() for f in ("Server.cpp", "Client.cpp", "Abr.h"))
    joined = re.sub(r'"\s*\n\s*"', "", source)                         # string pieces on several lines
    run = simulate(tmp_path, "columns")
    files = [*(run / "publishers" / "p").glob("c0-*.csv"), *(run / "clients").glob("c0-*.csv")]
    assert len(files) == 14
    for f in files:
        assert f.open().readline().strip() + "\\n" in joined, f.name


def test_a_campaign_of_the_simulator(tmp_path, monkeypatch):
    """experiments/simulation.py through the one runner: a sound recording, and the planned clients are congested"""
    monkeypatch.syspath_prepend(str(QUICLAB))
    from experiments import simulation as S
    from quiclab import campaign as Q
    monkeypatch.setattr(Q, "LOCK", tmp_path / "lock")
    net = S.Net("small", 1, (), {"A": (15, 21)}, 34)
    net.region("r1", "r0", (2, 4))
    net.slot("A", ("r1-4",))
    plan = net.plan({"scenario": "small"})
    plan.info["seed"] = 1
    assert Q.Campaign(tmp_path / "c", [plan]).run() == 0
    run = tmp_path / "c" / "small"
    assert (run / "code.json").exists() and not list((run / "router-trace").glob("*-packets.csv"))
    hit = pd.read_csv(run / "truth" / "congestion.csv")
    assert set(hit.client_id[hit.t_onset.between(15, 25)]) == set(plan.expect[0]["expect"])
    # going on with the campaign does not make it again, and the evaluation reads it like a testbed run
    made = (run / "events.csv").stat().st_mtime_ns
    assert Q.Campaign(tmp_path / "c", [plan]).run() == 0 and (run / "events.csv").stat().st_mtime_ns == made
    from evaluation import campaign as E
    data = E.evaluate(tmp_path / "c", 1, say=lambda x: None)
    assert [h["status"] for h in data["health"]] == ["sound"] and data["events"][0]["missing"] == data["events"][0]["unexpected"] == ""
    assert {"hayes", "flowmate", "dcw-oracle"} <= {r["method"] for r in data["grouping"]} and {r["size"] for r in data["grouping_sizes"]} == {"2-5"}


WAY = {"delay_ms": 30, "jitter_ms": 8, "jitter_distribution": "truncnormal", "jitter_keep_order": True, "loss_pct": 5}


def way_back(tmp: Path, name: str, reverse: dict, events=(), upload=0.0) -> tuple[Path, pd.DataFrame]:
    """One client for 30 s behind r1, whose way back is `reverse`; upload: Mb/s of UDP from its home over a line of 5 Mb/s. Its ACKs"""
    routers = {r: {"queue_metrics": {"enabled": True}} for r in ("r0", "r1")}
    topo = {"publishers": {"p": {"cc_algo": "bbr3"}}, "subscribers": {"c": {"connects_to": "p", "rate_kbps": 2500}}, "routers": routers,
            "links": [{"from": a, "to": b} for a, b in (("p", "r0"), ("r0", "r1"), ("r1", "c"), ("r1", "u"), ("r0", "i"))],
            "traffic": {"senders": [{"id": "u"}], "receivers": [{"id": "i"}], "routes": {"up": {"path": ["u", "r1", "r0", "i"]}}}}
    burst = [{"at_s": 10, "type": "bursts", "id": "b", "route": "up", "process": "poisson", "seed": 3,
              "bursts": [{"start_s": 0, "duration_s": 10, "rate_mbps": upload}]}] if upload else []
    scen = {"duration_s": 30, "events": [*events, *burst], "routers": {"r1": {"egress": {"r0": queue("pfifo", 5)}}},
            "links": [{"from": "r0", "to": "r1", "reverse": {"bandwidth_mbps": 5}},
                      {"from": "r1", "to": "c", "forward": {"delay_ms": 10}, "reverse": reverse}]}
    plan, run = tmp / f"plan-{name}", tmp / name
    plan.mkdir()
    (plan / "topology.yaml").write_text(yaml.safe_dump(topo))
    (plan / "scenario.yaml").write_text(yaml.safe_dump(scen))
    done = subprocess.run([sys.executable, QUICLAB / "simulation/quic/qrun.py", plan, run, "--seed", "1", "--no-health"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    a = pd.read_csv(run / "publishers/p/c-acks.csv")
    a["t"], a["back"] = a.mono_us / 1e6 - 1_000_002, (a.rtt_us - a.owd_us) / 1000        # the stream starts at 1,000,002 s of the simulator's clock
    return run, a[a.t > 2]


def test_each_direction_has_its_own_delay_and_a_changed_one(tmp_path):
    step = [{"at_s": t, "type": "link", "from": "r1", "to": "c", "direction": "reverse", "delay_ms": ms} for t, ms in ((10, 90), (20, 30))]
    run, a = way_back(tmp_path, "step", {"delay_ms": 30}, step)
    assert abs(a.owd_us.median() / 1000 - 10) < 2                                    # the way there is untouched
    calm, high = a[(a.t < 9.8) | (a.t > 20.2)].back.quantile(0.1), a[a.t.between(10.3, 19.8)].back.quantile(0.1)
    assert abs(calm - 30) < 2 and abs(high - calm - 60) < 1


def test_jitter_and_loss_of_the_way_back(tmp_path):
    run, a = way_back(tmp_path, "radio", WAY)
    n = pd.read_csv(run / "router-metrics/netem.csv").set_index("hop")
    back, there = n.loc["c->r1"], n.loc["r1->c"]
    assert there.lost == 0 and there.packets > 5000 and abs(back.lost / back.packets - 0.05) < 4 * (0.05 * 0.95 / back.packets) ** 0.5
    plain = way_back(tmp_path, "plain", {"delay_ms": 30})[1]
    assert abs(a.owd_us.median() - plain.owd_us.median()) < 1000
    low = plain.back.quantile(0.05)
    assert low - 24.5 < a.back.min() < low - 8 and a.back.std() > plain.back.std() + 2      # cut at three deviations
    again = way_back(tmp_path, "radio-again", WAY)[0]
    assert digest(run) == digest(again)


def test_an_upload_fills_the_queue_of_the_way_back_only(tmp_path):
    _, a = way_back(tmp_path, "upload", {"delay_ms": 10}, upload=5.5)
    calm, full = a[a.t < 9.8], a[a.t.between(15, 19.8)]
    assert full.back.median() - calm.back.median() > 100 and abs(full.owd_us.median() - calm.owd_us.median()) < 2000
