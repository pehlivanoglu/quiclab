import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
QL = HERE.parents[1]
sys.path.insert(0, str(HERE))
import pooled  # noqa: E402

run_reader = pooled.run_reader
TESTBED = QL / ".runs" / "2026-11-16_0105_v4-K1" / "v4-A1-calm-base-codel-r2"
HAYES = QL / "baselines" / "hayes-2020" / "runs" / "quic-sim" / "Hayes-2020-sim-lag-0ms-smoke-s1-bbr1"
FLOWBOT = QL / "baselines" / "flowbot-2023" / "runs" / "quic-sim" / "FlowBot-2023-left-4bn-50flows-s1-bbr1"


@pytest.mark.skipif(not TESTBED.exists(), reason="testbed reference run not on disk")
def test_single_server_testbed_run_unchanged():
    patched = run_reader.Run(TESTBED)
    orig = run_reader.Run.__new__(run_reader.Run)
    run_reader.Run.__init__.__wrapped_original__(orig, TESTBED)
    for k in ("pub", "subs", "aqm", "duration", "epoch_mono_ns", "epoch_unix_ns", "topology"):
        assert getattr(patched, k) == getattr(orig, k), k
    for s in orig.subs:
        assert patched.sender_file(s, "acks") == orig.path / "publishers" / orig.pub / f"{s}-acks.csv"
        assert run_reader.path_hops(patched, patched.pub, s) == pooled._ORIG_PATH_HOPS(orig, orig.pub, s)


@pytest.mark.parametrize("run", [HAYES, FLOWBOT], ids=["hayes", "flowbot"])
def test_all_flows_with_their_own_server(run):
    if not (run / "sim" / "meta.json").exists():
        pytest.skip("smoke run not on disk")
    r = run_reader.Run(run)
    servers = pooled.servers(run)
    assert len(servers) == 4 and sorted(r.subs) == sorted(s for v in servers.values() for s in v)
    assert r.aqm in ("pfifo", "pie", "codel")
    for pub, subs in servers.items():
        for s in subs:
            assert r.sender_file(s, "acks") == run / "publishers" / pub / f"{s}-acks.csv"
            assert r.sender_file(s, "acks").exists()
            hops = run_reader.path_hops(r, r.pub, s)
            assert hops[0][0] == pub and hops[-1][1] == s
