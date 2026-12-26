"""simulation/batch_guard.py: a batch pauses during a testbed run and its claim is always released."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "simulation"))
import batch_guard as G  # noqa: E402


@pytest.fixture(autouse=True)
def quick(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "SLOT", tmp_path / "slot")
    monkeypatch.setattr(G, "POLL_S", .05)
    monkeypatch.setattr(G, "testbed_run", lambda: "")
    monkeypatch.setattr(G.signal, "signal", lambda *a: None)


def test_exit_code_and_release():
    assert G.guard([sys.executable, "-c", "raise SystemExit(3)"], 1, "x") == 3
    assert G.SLOT.read_text() == ""


def test_waits_for_and_pauses_during_a_run(tmp_path, monkeypatch, capfd):
    out = tmp_path / "ticks"
    code = f"import time\nfor i in range(20):\n    open({str(out)!r}, 'a').write('x'); time.sleep(.02)"
    seen, sizes = [], []

    def run():      # before the batch: one run; then free, a run for 10 polls, free
        seen.append(1)
        n = len(seen)
        if 6 <= n <= 14:
            sizes.append(out.stat().st_size if out.exists() else 0)
        return "r1" if n == 1 or 4 <= n <= 14 else ""
    monkeypatch.setattr(G, "testbed_run", run)
    assert G.guard([sys.executable, "-c", code], 1, "x") == 0
    err = capfd.readouterr().err
    assert "waiting for the testbed run r1" in err and "paused" in err and "running" in err
    assert len(set(sizes)) == 1 and out.stat().st_size == 20      # no progress while paused, complete afterwards


def test_claims_respect_the_core_budget():
    assert G.claim(G.MAX_CORES, "all") and not G.claim(1, "one more")
    G.release()
    G.SLOT.write_text("pid=999999999 cores=99 what=dead guard\n")
    assert G.claim(1, "x") and "dead" not in G.SLOT.read_text()


def test_finds_a_testbed_run_by_its_command_line(monkeypatch):
    monkeypatch.undo()
    import subprocess
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)", "-m", "quiclab", "run", "--run-id", "guard-test"])
    try:
        assert G.testbed_run()
    finally:
        p.kill()
        p.wait()
