import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
QL = HERE.parents[1]
sys.path.insert(0, str(HERE))
import pooled  # noqa: E402

det_eval = pooled.det_eval
TESTBED = QL / ".runs" / "2026-11-16_0105_v4-K1" / "v4-A1-calm-base-codel-r2"
HAYES = QL / "baselines" / "hayes-2020" / "runs" / "quic-sim" / "Hayes-2020-sim-lag-0ms-smoke-s1-bbr1"
FLOWBOT = QL / "baselines" / "flowbot-2023" / "runs" / "quic-sim" / "FlowBot-2023-left-4bn-50flows-s1-bbr1"


@pytest.mark.skipif(not TESTBED.exists(), reason="testbed reference run not on disk")
def test_single_server_testbed_run_unchanged():
    patched = det_eval.Run(TESTBED)
    orig = det_eval.Run.__new__(det_eval.Run)
    det_eval.Run.__init__.__wrapped_original__(orig, TESTBED)
    for k in ("pub", "subs", "aqm", "duration", "epoch_mono_ns", "epoch_unix_ns", "topology"):
        assert getattr(patched, k) == getattr(orig, k), k
    for s in orig.subs:
        assert patched.sender_file(s, "acks") == orig.path / "publishers" / orig.pub / f"{s}-acks.csv"
        assert det_eval.path_hops(patched, patched.pub, s) == pooled._ORIG_PATH_HOPS(orig, orig.pub, s)


@pytest.mark.parametrize("run", [HAYES, FLOWBOT], ids=["hayes", "flowbot"])
def test_all_flows_with_their_own_server(run):
    if not (run / "sim" / "meta.json").exists():
        pytest.skip("smoke run not on disk")
    r = det_eval.Run(run)
    servers = pooled.servers(run)
    assert len(servers) == 4 and sorted(r.subs) == sorted(s for v in servers.values() for s in v)
    assert r.aqm in ("pfifo", "pie", "codel")
    for pub, subs in servers.items():
        for s in subs:
            assert r.sender_file(s, "acks") == run / "publishers" / pub / f"{s}-acks.csv"
            assert r.sender_file(s, "acks").exists()
            hops = det_eval.path_hops(r, r.pub, s)
            assert hops[0][0] == pub and hops[-1][1] == s


def test_detector_runs_per_server():
    """Each server's detector output in the pooled replay equals that server's replay on its own flows."""
    if not (FLOWBOT / "sim" / "meta.json").exists():
        pytest.skip("smoke run not on disk")
    r = det_eval.Run(FLOWBOT)
    ev = det_eval.replay(r, det_eval.TUNED)
    key = lambda e: (e["t"], e["subscriber"], e["variant"], e["event"], e["evidence"])  # noqa: E731
    for pub in pooled.servers(FLOWBOT):
        v = pooled.server_view(r, pub)
        alone = pooled._ORIG_REPLAY(v, det_eval.TUNED)
        assert sorted((e for e in ev if e["subscriber"] in v.subs), key=key) == sorted(alone, key=key)
