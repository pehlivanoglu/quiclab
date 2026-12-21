"""Exercise built qvideo binaries over loopback, including detector telemetry.

QVIDEO_TEST_SERVER_DIR / QVIDEO_TEST_CLIENT_DIR can select saved binaries for
dependency-upgrade and mixed-version checks. No root or Docker is required.
"""

import csv
import os
from pathlib import Path
import socket
import subprocess
import time
from typing import get_args

import pytest

from quiclab.config.schema import CcAlgo


BUILD = Path(__file__).resolve().parents[2] / "qvideo" / "build"
SERVER = Path(os.environ.get("QVIDEO_TEST_SERVER_DIR", BUILD)) / "qvideo-server"
CLIENT = Path(os.environ.get("QVIDEO_TEST_CLIENT_DIR", BUILD)) / "qvideo-client"
pytestmark = pytest.mark.skipif(
    not SERVER.is_file() or not CLIENT.is_file(), reason="build qvideo first"
)


def rows(path):
    with path.open() as stream:
        result = list(csv.DictReader(stream))
    assert result, f"empty telemetry: {path}"
    return result


@pytest.mark.parametrize("cc", get_args(CcAlgo))
def test_video_and_telemetry(cc, tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server_dir = tmp_path / "server"
    server_log = tmp_path / "server.log"
    clients = []
    with server_log.open("w") as output:
        server = subprocess.Popen([
            str(SERVER), "--host=127.0.0.1", f"--port={port}", f"--cc={cc}",
            "--workers=2", f"--out_dir={server_dir}", "--logtostderr=1",
        ], stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 10
            while "qvideo-server listening" not in server_log.read_text():
                assert server.poll() is None, server_log.read_text()
                assert time.monotonic() < deadline, server_log.read_text()
                time.sleep(0.05)
            for index in range(2):
                client_dir = tmp_path / f"client{index}"
                log = tmp_path / f"client{index}.log"
                with log.open("w") as output:
                    process = subprocess.Popen([
                        str(CLIENT), "--host=127.0.0.1", f"--port={port}",
                        f"--id=client{index}", "--duration_s=3",
                        "--rate_kbps=2500", f"--out_dir={client_dir}",
                        "--logtostderr=1",
                    ], stdout=output, stderr=subprocess.STDOUT)
                clients.append((process, client_dir, log, f"client{index}"))
            for process, _, log, _ in clients:
                assert process.wait(timeout=15) == 0, log.read_text()
                assert "duration reached" in log.read_text(), log.read_text()
            assert server.poll() is None, server_log.read_text()
        finally:
            for process, _, _, _ in clients:
                if process.poll() is None:
                    process.kill()
                process.wait()
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
                pytest.fail("server did not shut down within 10 seconds")
        assert server.returncode == 0, server_log.read_text()

    for _, client_dir, _, client_id in clients:
        frames = rows(client_dir / f"{client_id}-frames.csv")
        assert len(frames) >= 30, "less than one second of video received"
        indices = [int(row["index"]) for row in frames]
        assert indices == sorted(set(indices)), "duplicate or out-of-order frames"
        playback = rows(client_dir / f"{client_id}-playback.csv")
        assert int(playback[-1]["frames"]) == len(frames)
        assert any(int(row["goodput_bps"]) > 0 for row in playback)
        stats = rows(server_dir / f"{client_id}-cc.csv")
        assert {row["cc"] for row in stats} == {cc}
        assert any(int(row["cwnd_bytes"]) > 0 for row in stats)
        # Zero is valid when loopback's tiny RTT makes the pacer non-limiting.
        assert all(int(row["pacing_bps"]) >= 0 for row in stats)
        acks = rows(server_dir / f"{client_id}-acks.csv")
        assert any(row["owd_us"] for row in acks), "no ACK receive timestamps"
        if cc.startswith("bbr"):
            assert any(row["phase"] != "unknown" for row in acks), "missing BBR phase"
        rows(server_dir / f"{client_id}-sent.csv")
        owd = rows(server_dir / f"{client_id}-owd.csv")
        assert sum(int(row["packets_timed"]) for row in owd) > 0
