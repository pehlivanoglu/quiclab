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
import tempfile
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
            "--workers=2", f"--out_dir={server_dir}", "--logtostderr=1", "--pkt_log",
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
        # the packet log has the arrival of every acked packet, the newest one of an ACK as in the ACK log
        with (server_dir / f"{client_id}-pktacks.csv").open() as f:
            pktacks = list(csv.DictReader(f))
        numbers = [n for r in pktacks for p in r["ranges"].split(";") for a, b in [p.split("-")] for n in range(int(a), int(b) + 1)]
        delays = [x for r in pktacks for x in r["owd_us"].split(";")]
        assert len(numbers) == len(delays) and sum(map(bool, delays)) > 0.95 * len(delays)
        assert len(numbers) > 2 * len(acks), "one value per ACK only"
        assert [r["owd_us"].split(";")[-1] for r in pktacks] == [r["owd_us"] for r in acks]
        if cc.startswith("bbr"):
            assert any(row["phase"] != "unknown" for row in acks), "missing BBR phase"
        rows(server_dir / f"{client_id}-sent.csv")
        limited = rows(server_dir / f"{client_id}-applimited.csv")
        states = [row["app_limited"] for row in limited]
        assert all(a != b for a, b in zip(states, states[1:])), "one row per change"
        # loopback is far faster than the video: almost always nothing left to send, for every controller
        t = [int(row["mono_us"]) for row in limited]
        share = sum(b - a for a, b, s in zip(t, t[1:], states) if s == "1") / (t[-1] - t[0])
        assert share > 0.9, f"{cc}: app-limited only {share:.0%} of an idle path"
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


@pytest.mark.parametrize("cc", get_args(CcAlgo))
def test_old_frames_are_cancelled_on_a_narrow_lossy_link(cc, tmp_path):
    """2.5 Mb/s of video over 1.8 Mb/s with 1 % loss: every frame has its own stream, older frames go first, a frame of
    which no byte has left within 500 ms is cancelled, and every other frame arrives."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = (tmp_path / "server.log").open("w")
    server = subprocess.Popen([str(SERVER), "--host=127.0.0.1", f"--port={port}", f"--cc={cc}", "--workers=1", "--pkt_log",
                               "--send_buffer_ms=500", f"--out_dir={tmp_path / 's'}", "--logtostderr=1"], stdout=log, stderr=log)
    link = Link(port, 1.8, 0.01)
    try:
        time.sleep(1)
        link.start()
        subprocess.run([str(CLIENT), "--host=127.0.0.1", f"--port={link.port}", "--id=c", "--duration_s=12", "--rate_kbps=2500",
                        f"--out_dir={tmp_path / 'c'}"], check=True, timeout=25, capture_output=True)
    finally:
        link.on = False
        server.terminate()
        server.wait(timeout=10)
        log.close()
    sent, got = rows(tmp_path / "s" / "c-frames.csv"), rows(tmp_path / "c" / "c-frames.csv")
    drops = rows(tmp_path / "s" / "c-drops.csv")
    stream = {r["stream"]: int(r["index"]) for r in sent}
    assert len(stream) == len(sent) > 50, "one stream per frame"
    size = {int(r["index"]): int(r["size"]) for r in sent}
    produced = {int(r["index"]): int(r["send_us"]) for r in sent}
    # the packet log runs on the monotonic clock, the frame log on the wall clock
    offset = int(time.time_ns() / 1000 - time.monotonic_ns() / 1000)
    carried, first, last = {}, {}, {}
    for r in rows(tmp_path / "s" / "c-pkts.csv"):
        for s in filter(None, r["streams"].split(";")):
            if s in stream:
                i = stream[s]
                carried[i] = carried.get(i, 0) + int(r["size"])
                first.setdefault(i, int(r["send_mono_us"]))
                last[i] = int(r["send_mono_us"])
    received = {int(r["index"]) for r in got}
    assert all(carried[i] >= size[i] for i in received)
    order = sorted(first, key=lambda i: (first[i], i))
    assert order == sorted(order), "a newer frame started before an older one"
    # the limit holds (checked every 5 ms, plus scheduling noise): every frame starts in time or is cancelled unsent
    assert len({r["index"] for r in drops}) == len(drops), "a frame is given up once"
    given_up = {int(r["index"]): r for r in drops if r["sent"] == "0"}
    lost = {int(r["index"]) for r in drops if r["sent"] == "1"}
    assert given_up and len(drops) > 20
    assert all(first[i] + offset - produced[i] < 520_000 for i in first)
    assert not set(given_up) & set(first), "a cancelled frame was sent"
    assert all(500_000 <= int(r["age_us"]) < 520_000 and r["stream"] in stream for r in given_up.values())
    # once every byte of a frame has left, lost bytes are sent again until it is 600 ms old, not later
    assert all(int(r["age_us"]) >= 600_000 for r in drops if r["sent"] == "1")
    whole = {}
    seen = {}
    for r in rows(tmp_path / "s" / "c-pkts.csv"):
        for s in filter(None, r["streams"].split(";")):
            if s in stream:
                i, t = stream[s], int(r["send_mono_us"])
                assert i not in whole or t < max(whole[i] + offset, produced[i] + 600_000) + 20_000, f"frame {i} resent late"
                seen[i] = seen.get(i, 0) + int(r["size"])
                if i not in whole and seen[i] >= size[i] * 1.05 + 60:
                    whole[i] = t
    assert lost <= set(first)
    # with 1 % loss some frames lose a packet and are too old to send again: about 150 with Copa, only 0-10 with the others
    assert lost or cc != "copa", "no frame was given up after it had left"
    # each frame counts by itself: frames after a cancelled one in the same second are still sent
    assert any(i + 1 in received and (i + 1) % 30 for i in set(given_up) | lost)
    produced_all = set(size)
    # the link is used: a frame cut halfway would waste it. Copa keeps losing packets here, so most of its frames
    # start in time, lose a packet and are not resent: 15-20 % arrive (measured 2026-12-25; 67 % with resending, but
    # only 7 % within 600 ms)
    assert cc == "copa" or sum(size[i] for i in received) * 8 / 12e6 > 0.6 * 1.8
    # every frame given to QUIC arrived or was given up, but for the last ones
    end = max(produced_all)
    assert not {i for i in size if i < end - 45} - received - set(given_up) - lost
    # the client moves past every given-up frame: its count matches the sender's
    skipped = int(rows(tmp_path / "c" / "c-playback.csv")[-1]["skipped_frames"])
    missing = {i for i in set(given_up) | lost if min(received) < i < max(received)} - received
    assert abs(skipped - len(missing)) <= 20, f"playback skipped {skipped}, missing {len(missing)}"
    # the path is too slow, so the connection is rarely app-limited, whatever the controller
    limited = rows(tmp_path / "s" / "c-applimited.csv")
    t = [int(r["mono_us"]) for r in limited] + [max(last.values())]       # the last state holds to the end
    share = sum(max(0, b - a) for a, b, r in zip(t, t[1:], limited) if r["app_limited"] == "1") / (t[-1] - t[0])
    print(cc, "app-limited", round(share, 2), "latest first byte ms", max(first[i] + offset - produced[i] for i in first) // 1000, "given up", len(given_up),
          "skipped", skipped, "missing", len(missing), "in both", len(set(given_up) & received), "lost late", len(lost), "of them received", len(lost & received))
    assert share < 0.5


def test_the_player_goes_on_when_frames_were_cancelled_before_the_first_one_was_complete(tmp_path):
    """A slow start: the first keyframe needs over 500 ms, so the frames behind it are cancelled, and the client hears of
    it before the first frame is there. The player model must move past them (its buffer stayed at 0 for the whole run
    until 2026-12-26: client a4 of every pilot run)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = (tmp_path / "server.log").open("w")
    server = subprocess.Popen([str(SERVER), "--host=127.0.0.1", f"--port={port}", "--cc=bbr2", "--workers=1", "--send_buffer_ms=500",
                               f"--start_unix_us={int((time.time() + 2.5) * 1e6)}",      # after the connection, as in a run: frame 0 comes first
                               f"--out_dir={tmp_path / 's'}", "--logtostderr=1"], stdout=log, stderr=log)
    link = Link(port, 0.6, 0)
    try:
        time.sleep(1)
        link.start()
        threading.Timer(2.5, lambda: setattr(link, "rate", 20e6 / 8)).start()
        subprocess.run([str(CLIENT), "--host=127.0.0.1", f"--port={link.port}", "--id=c", "--duration_s=6", "--rate_kbps=8000",
                        f"--out_dir={tmp_path / 'c'}"], check=True, timeout=20, capture_output=True)
    finally:
        link.on = False
        server.terminate()
        server.wait(timeout=10)
        log.close()
    got = [int(r["index"]) for r in rows(tmp_path / "c" / "c-frames.csv")]
    missing = set(range(got[0], max(got))) - set(got)
    assert got[0] == 0 and 1 in missing, f"no frame was cancelled at the start: {got[:5]}"
    play = rows(tmp_path / "c" / "c-playback.csv")
    late = [int(r["buffer_ms"]) for r in play if int(r["t_us"]) > int(play[-1]["t_us"]) - 2_000_000]
    assert min(late) > 200, f"buffer {late}"
    assert abs(int(play[-1]["skipped_frames"]) - len(missing)) <= 3


@pytest.mark.parametrize("cc", ["bbr3", "copa", "cubic"])
def test_the_bitrate_goes_down_on_a_slower_link(cc):
    """15 Mb/s, then 3 Mb/s for 6 s, then 15: the logs follow the rule (quiclab/abr_log.py) and agree with the client's.
    The logs are in memory, as in a campaign: writing them to a busy disk stopped the server for up to 0.7 s"""
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        _slower_link(cc, Path(folder))


def _slower_link(cc, tmp_path):
    import pandas as pd

    from quiclab import abr_log
    from quiclab.config.schema import AbrConfig, PublisherConfig, SubscriberConfig
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = PublisherConfig(cc_algo=cc, ladder_kbps=[800, 2000, 5000], abr=AbrConfig(mode="full"))
    log = (tmp_path / "server.log").open("w")
    server = subprocess.Popen([str(SERVER), "--host=127.0.0.1", f"--port={port}", f"--cc={cc}", "--ladder_kbps=800,2000,5000", "--abr=full",
                               f"--abr_params={config.abr.text()}", f"--out_dir={tmp_path / 's'}", "--logtostderr=1"], stdout=log, stderr=log)
    link = Link(port, 15, 0)
    try:
        time.sleep(1)
        link.start()
        for at, mbps in ((5, 3), (11, 15)):
            threading.Timer(at, lambda mbps=mbps: setattr(link, "rate", mbps * 1e6 / 8)).start()
        subprocess.run([str(CLIENT), "--host=127.0.0.1", f"--port={link.port}", "--id=c", "--duration_s=20", "--rate_kbps=5000", "--start_kbps=2000",
                        f"--out_dir={tmp_path / 'c'}"], check=True, timeout=35, capture_output=True)
    finally:
        link.on = False
        server.terminate()
        server.wait(timeout=10)
        log.close()
    pub = tmp_path / "s"
    assert abr_log.faults(pub, "c", config, SubscriberConfig(connects_to="p", rate_kbps=5000, start_kbps=2000)) == []
    f, steps = abr_log.frames(pub, "c"), abr_log.boundaries(pub, "c")
    print(steps[["boundary", "state", "row", "action", "new_kbps", "r_kbps", "d_us"]].to_string())
    assert f.rate_kbps.iloc[0] == 2000 and {"UP", "DOWN"} <= set(steps.action.replace("FAILED_UP", "DOWN"))
    slow = steps[steps.action.isin(["DOWN", "FAILED_UP"])]
    assert (slow.r_kbps[slow.r_kbps > 0] < 3300).all()                  # R sees the link, not more
    # a frame is acknowledged once it is there, about one way later
    got = pd.read_csv(tmp_path / "c" / "c-frames.csv").set_index("index").recv_us
    both = f.join(got, how="inner")
    wait = both.acked_us - both.recv_us
    assert both.acked_us.notna().mean() > 0.95 and wait.dropna().between(-1000, 60_000).mean() > 0.98, wait.describe()
    # the same frames as in the older logs
    sent, drops = pd.read_csv(pub / "c-frames.csv").set_index("index"), pd.read_csv(pub / "c-drops.csv")
    assert list(f.index) == list(sent.index) and (f["size"] == sent["size"]).all()
    assert set(drops["index"]) == set(f.index[f.dropped_us.notna()])
    # bytes in the tick log: what was acknowledged, once
    ticks = pd.read_csv(pub / "c-abrticks.csv")
    assert 0.9 < ticks.acked_bytes.iloc[-1] / f["size"][f.acked_us.notna()].sum() < 1.1 and ticks.acked_bytes.is_monotonic_increasing
