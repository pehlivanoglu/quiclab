import gzip
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sim  # noqa: E402

CV = sorted((Path(__file__).resolve().parent / "third_party" / "cvec").glob("*.cv.gz"))
pytestmark = pytest.mark.skipif(len(CV) < 9, reason="Tmix traces not converted (tmix.convert_all())")


def build(tmp_path, name, duration=60):
    return sim.plan(sim.catalog()[name], 1, tmp_path, duration)


def test_fig3_memberships_and_paths(tmp_path):
    p = build(tmp_path, "Hayes-2020-sim-lag-0ms")
    links = p["membership"]["links"]
    want = {"A": [1, 2], "D": [3, 4], "B": [1, 3], "E": [2, 4], "C": [2, 3], "F": [1, 4], "G": [1, 2, 3, 4]}
    for x, srcs in want.items():
        assert sorted(int(s.split("c")[1][0]) for s in links["k1" + x]) == srcs, x
    for sid, sub in p["topology"]["subscribers"].items():
        hops = list(zip(sub["path"], sub["path"][1:]))
        crossed = [a[2] for a, b in hops if a.endswith("0") and b == a[:-1] + "1" and len(a) == 4]
        assert "".join(crossed) == sim.PATHS[int(sid.split("c")[1][0])]


def test_schedule_lag_and_buffers(tmp_path):
    p = build(tmp_path, "Hayes-2020-sim-lag-1000ms", duration=1050)
    ev = p["scenario"]["events"]
    a = [(e["at_s"], e["bandwidth_mbps"]) for e in ev if e["from"] == "k1A0"]
    assert a[0][0] == 50 and a[1] == (130, 110.0) and a[2][0] == 750 and 30 <= a[0][1] <= 50
    g = [(e["at_s"], e["bandwidth_mbps"]) for e in ev if e["from"] == "k1G0"]
    assert g == [(650, 75.0), (730, 220.0)]
    assert not [e for e in ev if e["from"] == "k1C0" and e["at_s"] > 950]          # C+F lasts to the end
    q = p["scenario"]["routers"]
    assert q["k1G0"]["egress"]["k1G1"]["queue_limit_packets"] == 200
    assert 133 <= q["k1A0"]["egress"]["k1A1"]["queue_limit_packets"] <= 266
    d = {c["to"]: c["forward"]["delay_ms"] for c in p["scenario"]["links"] if c["from"] == "k1sink"}
    base = {s: d[s] for s in d}
    assert d["k1c4-1"] - 1000 > 0 and d["k1c3-1"] > 600 and d["k1c1-1"] < 20      # 0, LD/3, 2LD/3, LD added


def test_flow_sweep_rebalances_tmix(tmp_path):
    p = build(tmp_path, "Hayes-2020-sim-flows-24")
    assert len(p["topology"]["subscribers"]) == 24 and len(p["topology"]["publishers"]) == 4
    rate = {t["id"]: t["mbps"] for t in p["papersim"]["tmix"]}
    assert rate["k1tmx1"] == pytest.approx(25 - 5 * 1.6) and rate["k1tmx3"] == pytest.approx(25 - 5 * 0.8)


def test_tmix_follows_source_paths(tmp_path):
    p = build(tmp_path, "Hayes-2020-sim-lag-0ms")
    subs = p["topology"]["subscribers"]
    for t in p["papersim"]["tmix"]:
        src = int(t["id"][-1])
        flow = next(s["path"] for s in subs.values() if s["connects_to"] == f"k1src{src}")
        assert t["path"][1:-1] == flow[1:-2] and t["path"][0] == t["acc"] and t["path"][-1] == t["init"]
        assert t["path"][-2] == "k1G1"            # leaves after G, not over the sink link


def test_parallel_instances_and_tmix_bytes(tmp_path):
    p = build(tmp_path, "Hayes-2020-sim-parallel-2", duration=30)
    assert len(p["topology"]["publishers"]) == 8 and len(p["papersim"]["tmix"]) == 8
    lines = gzip.open(tmp_path / "tmix" / "k2tmx1.cv.gz", "rt").read().splitlines()
    got = sum(int(a.split(":")[1]) for ln in lines for a in ln.split()[7:])
    assert got >= 25e6 / 8 * 30 and all(0 <= float(ln.split()[0]) < 30 for ln in lines)
