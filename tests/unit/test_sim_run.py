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
    topo = {"publishers": {"p": {"cc_algo": "bbr3", "ip_ratio": 5}}, "routers": {"r0": metrics, "r1": metrics},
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
        assert drops.age_us.gt(500_000).all()                          # nothing is given up before the limit
        assert drops.age_us[drops.sent == 0].le(505_100).all()         # no byte left: cancelled at the next check
        cancelled += len(drops)
        lost_or_late = pd.read_csv(run / "clients" / f"{sid}-playback.csv").skipped_frames.iloc[-1]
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
    source = "".join((QUICLAB / "qvideo" / "src" / f).read_text() for f in ("Server.cpp", "Client.cpp"))
    joined = re.sub(r'"\s*\n\s*"', "", source)                         # string pieces on several lines
    run = simulate(tmp_path, "columns")
    files = [*(run / "publishers" / "p").glob("c0-*.csv"), *(run / "clients").glob("c0-*.csv")]
    assert len(files) == 11
    for f in files:
        assert f.open().readline().strip() + "\\n" in joined, f.name
