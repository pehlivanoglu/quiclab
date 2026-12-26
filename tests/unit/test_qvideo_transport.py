"""Exercise built qvideo binaries over loopback, including detector telemetry.

QVIDEO_TEST_SERVER_DIR / QVIDEO_TEST_CLIENT_DIR can select saved binaries for
dependency-upgrade and mixed-version checks. No root or Docker is required.
"""

import csv
import os
from pathlib import Path
import random
import socket
import subprocess
import threading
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


class Link(threading.Thread):
    """UDP relay in front of the server: rate limit, 50 ms tail-drop queue and random loss towards the client."""

    def __init__(self, server_port, mbps, loss):
        super().__init__(daemon=True)
        self.a, self.b = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2))
        self.a.bind(("127.0.0.1", 0))
        self.b.connect(("127.0.0.1", server_port))
        for s in (self.a, self.b):
            s.setblocking(False)
        self.port, self.rate, self.loss, self.on = self.a.getsockname()[1], mbps * 1e6 / 8, loss, True

    def run(self):
        rng, client, queue, busy = random.Random(1), None, [], 0.0
        while self.on:
            now = time.monotonic()
            for source in (self.a, self.b):
                try:
                    while True:
                        data, addr = source.recvfrom(2048)
                        if source is self.a:
                            client = addr
                            self.b.send(data)
                        elif rng.random() >= self.loss and busy - now < 0.05:
                            busy = max(busy, now) + len(data) / self.rate
                            queue.append((busy, data))
                except (BlockingIOError, ConnectionRefusedError):
                    pass
            while queue and queue[0][0] <= now:
                self.a.sendto(queue.pop(0)[1], client)
            time.sleep(0.0005)


def test_one_stream_per_frame_on_a_narrow_lossy_link(tmp_path):
    """2.5 Mb/s of video over 1.8 Mb/s with 1 % loss: every frame has its own stream, older frames go first, and the
    packet and discard logs say which frame is which."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = (tmp_path / "server.log").open("w")
    server = subprocess.Popen([str(SERVER), "--host=127.0.0.1", f"--port={port}", "--cc=cubic", "--workers=1", "--pkt_log",
                               "--send_buffer_ms=500", f"--out_dir={tmp_path / 's'}", "--logtostderr=1"], stdout=log, stderr=log)
    link = Link(port, 1.8, 0.01)
    try:
        time.sleep(1)
        link.start()
        subprocess.run([str(CLIENT), "--host=127.0.0.1", f"--port={link.port}", "--id=c", "--duration_s=8", "--rate_kbps=2500",
                        f"--out_dir={tmp_path / 'c'}"], check=True, timeout=20, capture_output=True)
    finally:
        link.on = False
        server.terminate()
        server.wait(timeout=10)
        log.close()
    sent, got = rows(tmp_path / "s" / "c-frames.csv"), rows(tmp_path / "c" / "c-frames.csv")
    stream = {r["stream"]: int(r["index"]) for r in sent}
    assert len(stream) == len(sent) > 50, "one stream per frame"
    # every packet's streams are known frames, every delivered frame was carried by packets
    carried, first = {}, {}
    for r in rows(tmp_path / "s" / "c-pkts.csv"):
        for s in filter(None, r["streams"].split(";")):
            if s in stream:
                carried[stream[s]] = carried.get(stream[s], 0) + int(r["size"])
                first.setdefault(stream[s], int(r["send_mono_us"]))
    size = {int(r["index"]): int(r["size"]) for r in sent}
    assert all(carried[int(r["index"])] >= size[int(r["index"])] for r in got)
    order = sorted(first, key=lambda i: (first[i], i))
    assert order == sorted(order), "a newer frame started before an older one"
    # a discarded group: first frame expired; younger ones went with it
    drops = rows(tmp_path / "s" / "c-drops.csv")
    assert {r["reason"] for r in drops} == {"expired", "previous_frame_discarded"}
    assert all((r["reason"] == "expired") == (int(r["age_us"]) > 500000) for r in drops)
    heads = {}
    for r in drops:
        heads.setdefault(r["gop"], r["reason"])
    assert set(heads.values()) == {"expired"}
    assert not {int(r["index"]) for r in drops} & set(size), "a frame is either sent or discarded"
