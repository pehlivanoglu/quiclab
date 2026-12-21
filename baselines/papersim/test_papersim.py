import json
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402
import simrun as W  # noqa: E402

QL = HERE.parents[1]
REF_RUNS = sorted({json.loads(m.read_text())["testbed_run"]
                   for m in (QL / "simulation/quic/runs").glob("quic-*/*/sim/meta.json")})


def test_generated_source_applies_every_edit():
    s = B.generate()
    assert '#include "papersim_ext.h"' in s and "papersim::installPaths" in s and "tcp-ppbp" in s
    assert "one publisher expected" not in s


@pytest.mark.skipif(not REF_RUNS, reason="no stage B2 reference runs")
def test_plan_unchanged_for_simulator_plans():
    new, _ = W.paper_build()
    for tb in REF_RUNS:
        assert new(Path(tb), Path("/x"), 2, ack="matched") == W.P.build(Path(tb), Path("/x"), 2, ack="matched"), tb


def write_plan(tmp, topo, scen, extra=None):
    (tmp / "topology.yaml").write_text(yaml.safe_dump(topo))
    (tmp / "scenario.yaml").write_text(yaml.safe_dump(scen))
    if extra:
        (tmp / "papersim.yaml").write_text(yaml.safe_dump(extra))
    return tmp


def toy(path=False, ppbp=False):
    links = [{"from": a, "to": b} for a, b in (("p1", "r1"), ("p2", "r1"), ("r1", "r2"), ("r2", "c1"), ("r2", "c2"))]
    topo = {"publishers": {"p1": {"seed": 1}, "p2": {"seed": 2}}, "routers": {"r1": {}, "r2": {}}, "links": links,
            "subscribers": {"c1": {"connects_to": "p1"}, "c2": {"connects_to": "p2"}}}
    if path:
        topo["subscribers"]["c1"]["path"] = ["p1", "r1", "r2", "c1"]
    scen = {"duration_s": 10, "links": [{"from": "r1", "to": "r2", "forward": {"bandwidth_mbps": 10}}], "events": []}
    if ppbp:
        topo["links"] += [{"from": "tx", "to": "r1"}, {"from": "r2", "to": "rx"}]
        topo["traffic"] = {"senders": [{"id": "tx"}], "receivers": [{"id": "rx"}],
                           "routes": {"x": {"path": ["tx", "r1", "r2", "rx"]}}}
        scen["events"] = [{"at_s": 0, "type": "ppbp", "id": "cross", "route": "x", "duration_s": 10, "mean_mbps": 3,
                           "burst_mbps": 10, "mean_burst_s": 0.547, "hurst": 0.7, "seed": 1}]
    return topo, scen


def test_two_servers_paths_and_tcp_bursts(tmp_path):
    topo, scen = toy(path=True, ppbp=True)
    d = write_plan(tmp_path, topo, scen, {"tcp_bg": {"cross": {"cc": "TcpNewReno"}}})
    new, _ = W.paper_build()
    lines = W.with_tcp_bg(new)(d, Path("/x"), 1, ack="matched")
    vp = [ln for ln in lines if ln.startswith("videoparams ")]
    assert [ln.split()[1] for ln in vp] == ["pub=p1", "pub=p2"] and "vseed=2" in vp[1]
    assert [ln for ln in lines if ln.startswith("path ")] == ["path nodes=p1,r1,r2,c1"]
    bg = [ln for ln in lines if ln.startswith("bg ")]
    assert len(bg) == 1 and " process=tcp-ppbp " in bg[0] and bg[0].endswith("tcp_cc=TcpNewReno tcp_mss=1448")


def test_unknown_tcp_id_refused(tmp_path):
    topo, scen = toy(ppbp=True)
    d = write_plan(tmp_path, topo, scen, {"tcp_bg": {"nope": {}}})
    new, _ = W.paper_build()
    with pytest.raises(W.P.Unsupported):
        W.with_tcp_bg(new)(d, Path("/x"), 1, ack="matched")
