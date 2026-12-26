# Simulation with real QUIC (picoquic in ns-3)

> On 2026-12-25 the old batch and analysis scripts named below (`stagec.py`, `frozen.py`, `qstageb.py`, `qcompare.py`, ...) were removed; they are in git at `985546a`. The simulator, `run.py`, `plan.py` and `qrun.py` stay. The smoke batch (`smoke.sh`, `smoke_check.py`) needed deleted inputs and was removed too (in git at `6ddd358`); `evaluation/baselines/papersim/selftest.py` is the short check now. Runs go to `.sim-runs/`.

General simulation design: [simulation.md](simulation.md). Paths below are relative to `simulation/quic/` unless they start with `simulation/`.

Task of 2026-11-19 (user). A second video transport for the ns-3 simulation: real QUIC (picoquic, through the
picoquic-ns3 module) instead of the TCP BBR stand-in. Everything else is the same: plan, topology, queues, stimuli,
router trace, GT-Q, records and scoring.

**FLAG, to be stated in every report: picoquic's BBR is not mvfst's BBR.** `qrun.py` takes the controller from the plan:
`bbr3` runs picoquic's `bbr` (its BBRv3), `bbr` its `bbr1`, `cubic` its CUBIC. The user chose BBRv3 for the new campaign
(2026-12-26), so the `bbr1` rows in the table below are about the old runs.

## Frames (2026-12-26, as in the testbed)

Every frame goes to QUIC when it is produced, on its own stream. After 500 ms:

- no byte sent: the stream is reset;
- partly sent: the frame is finished;
- every byte sent once: nothing is sent again, and the stream is reset when a byte is lost.

The reset code is the frame number, and the client treats it as the testbed's client does (`qvideo/src/Missing.h`).
Two small differences from mvfst remain, both in picoquic, which cannot switch off resending for one stream:

- a retransmission timeout may repeat one packet of such a frame;
- after a reset, picoquic still repeats a lost packet that holds the start of the frame. In the 30 s test runs with CoDel,
  PIE and RED that was 6 to 12 packets per client.

The record files have the testbed's columns. The controller is written with the testbed's name (`bbr3`).
`tests/unit/test_sim_run.py` checks all of this.

## Isolation

- Everything is in `simulation/quic/`. The stage C tree is never modified, rebuilt or relinked: that is
  `simulation/third_party/ns-3.48`, `simulation/patches`, `simulation/simlab` and `simulation/ns3/quicsim`, plus their
  binaries.
- Three things from it are used read-only:
  - `simulation/patches/*.patch` is applied to this copy;
  - `simulation/ns3/quicsim/{common,flow,plan,router,traffic}.h` and `qvideo/` are reached through links in
    `quicsimq/`;
  - `simulation/simlab/run.py` and `plan.py` are imported by `qrun.py`.
- `ns-3.48/` is a fresh extract of the same `ns-allinone-3.48.tar.bz2`
  (source and checksum in [simulation.md](simulation.md)) plus the same app-limited patch. User 2026-11-19: keep the patch,
  so this tree is identical to the stage C tree and the transport is the only difference in a side-by-side run.
  - Checked 2026-11-19 with `diff -rq` against the stage C tree, excluding build outputs and `scratch/quicsim`: no
    differences.
  - The only additions are `contrib/picoquic/` (the module) and `scratch/quicsimq` (a link to `quicsimq/`).
- Gate (user), after K5 and before any QUIC result is used: regenerate one stageB2-streams run with the untouched
  stage C build and confirm it is byte-identical. Not done yet.

## Pins

| what | commit | note |
|---|---|---|
| picoquic-ns3 | `5811c5b4e952439eec22584ee85ae3e477f63f8b` (main, 2026-11-09) | https://gitlab.com/nitk8030113/picoquic-ns3 |
| picoquic | `77fa50201a2897a1aa90f9d0ff43e8d2fd39d182` (master, 2026-11-08) | last first-parent master commit before picoquic-ns3 main (user: date-matched) |
| picotls | `e446233b4100ebcdec60901c05bfb7f4cd369c5d` | picoquic's own `PICOQUIC_FETCH_PTLS_DEFAULT_TAG` at that commit, fetched by its build |

The clones are in `third_party/`, and `build_quic.sh` refuses any other commit.

## Patches (`patches/`; all recorded, applied idempotently by `build_quic.sh`)

1. **`picoquic-fixed-ack-policy.patch`** (picoquic, 4 files, +28 lines)
   - Adds `picoquic_set_fixed_ack_policy(cnx, gap, delay_us)`. With it, `picoquic_compute_ack_gap_and_delay` returns
     a fixed gap and delay; with gap 0 it does not.
   - The fields start at 0 (the connection is `memset` to 0), so **with the flag off picoquic is unchanged**: one
     added branch, never taken.
   - Why it is needed: picoquic's receiver ACK policy adapts by itself even without the ack-frequency extension.
     - gap = max(2, packets per RTT / 4), at least 4 or 10 at high rates;
     - delay = min(RTT / 4, 10 ms);
     - recomputed on RTT updates (`frames.c:2915-3010`).
   - **User decision 2026-11-20 (replaces the 2026-11-19 rows below): only `matched` is run.** The whole QUIC
     qualification (Q0-Q7, the B2 comparison, disconnect tables, near-miss comparison, BBR phase table), the scaling
     runs and, if QUIC is chosen, stage C use `--qack matched` (`qrun.py`'s default since then). The `picoquic`
     (flag off) and `fixed` B2 sets are not run. Wording for the paper: **"picoquic with the ACK policy matched to the
     testbed"**, not "unmodified picoquic": the ACK policy is this recorded patch, set to mvfst's (ACK after 10
     packets, otherwise the per-client timer).
   - User 2026-11-19 (superseded): both settings stay selectable.
     - Main row of the QUIC experiment: flag off ("an unmodified second QUIC stack").
     - Comparison row: the ACK profile of the stage C TCP stand-in. That is `matched` (`simlab/stagec.py:376`): ACK
       after 10 packets, else a per-client timer max(10 ms, ceil(min(25 ms, RTT / 4))) from the base RTT.
       Modes in `qrun.py --qack`:
       - `picoquic`: flag off;
       - `fixed`: 2 packets / 25 ms (plan profile `spec`);
       - `matched`: the plan's per-client mvfst-matched values.
       Both fixed modes use the plan's values, so they stay identical to what the TCP stand-in gets.
       FLAG: like the TCP stand-in, `matched` uses a timer fixed from the base RTT, while mvfst uses its live srtt.
     - With the flag on, the client advertises min_ack_delay 0, so the ack-frequency extension is not negotiated and
       the sender cannot override the policy. It also advertises max_ack_delay 25 ms.
2. **`picoquic-ns3-port-and-hooks.patch`** (the module, applied to `ns-3.48/contrib/picoquic`, which is a copy of
   `third_party/picoquic-ns3/src/picoquic`)
   - (a) Port to ns-3.48, which has no top-level `third-party/` directory. The module's CMake includes upstream's
     `third-party/CMakeLists.txt` verbatim (`find-picoquic.cmake`); its default search path is
     `contrib/picoquic/picoquic`, a link to the pinned picoquic tree.
   - (b) Two observation hooks in `QuicTransport`:
     - `SetSendHook`: runs on each outgoing datagram just before the UDP send;
     - `SetRecvHook`: runs on each arriving datagram before picoquic parses it.
     - The app uses them only to add or read an ns-3 `FlowTag`. That is packet metadata: it is not serialized and
       changes no byte, size or timing on the wire. The smoke report verifies this.
   - (c) The per-packet `NS_LOG_INFO` string building in `PumpPackets` is compiled only with ns-3 logging on. It ran
     even in optimized builds, where the log line is compiled out. This is a CPU-only change.

3. **`picoquic-initial-mtu.patch`** (picoquic, `picoquic.h`, one line)
   - `PICOQUIC_INITIAL_MTU_IPV4` 1252 -> 1232: the start size of every IPv4 path is the testbed packet size (1232 B UDP
     payload, 1260 B of IP).
   - Why it is needed: picoquic starts each path at this hard-coded size, has no API for it, and path-MTU discovery
     never goes below the start. The first smoke (2026-11-20) found every data packet 20 B larger than the testbed's.
     Together with `picoquic_set_mtu_max(1260)` (an IP size) no probe goes above 1232 either.
   - Still ≥ 1200 B, the RFC 9000 minimum for Initial packets. Also used by `picosocks.c` (socket loop; not used here).

## Deviations from picoquic's defaults (for the paper)

All are settings through picoquic's public API, except the ACK patch.
- **Server**: `video_quic.h` `QuicVideoServer::create`.
- **Both ends**: `setTransportParams`.
- **Client**: `QuicVideoClient::connect`.

| setting | picoquic default | here | reason |
|---|---|---|---|
| half-open threshold before Retry (`picoquic_set_max_half_open_retry_threshold`) | 128 | number of clients + 1 | All initial clients connect at the same instant (connect_lead_s). Above 128 half-open connections picoquic forces a Retry (an extra round trip and extra packets) as DDoS protection, so clients 129 and up would get a different handshake from the first 128 |
| cookie mode (`picoquic_set_cookie_mode`) | 0 | 0 (set explicitly) | No forced token check and no tokens issued |
| source-port blocklist (`picoquic_disable_port_blocking`) | on (reflection ports: 53, 1399, 1692, 1900, 2021, 2022, 3774, 5353, 9000, 11211, 20800, 27005, 27015) | off | Our client ports (40000 + i) are not on the list. It is off so that no future port layout can hit it |
| packet size: initial path MTU (`PICOQUIC_INITIAL_MTU_IPV4`, patch `picoquic-initial-mtu.patch`) and `picoquic_set_mtu_max` | start 1252 B UDP payload (hard-coded); mtu_max unset, path MTU discovery up to 1440 | start 1232 B; mtu_max 1260 (IP size: picoquic subtracts 28 B, so max_udp_payload_size 1232 and no probe above it) | The testbed's QUIC packet size (1232 B UDP payload, 1260 B of IP), as in the TCP stand-in. The first smoke (2026-11-20) found every data packet 20 B larger (1280 B of IP): picoquic starts at 1252 and never goes below its start, and mtu_max is an IP size, not a payload size |
| initial_max_data / max_stream_data_uni / max_streams_uni | picoquic defaults | 4 GiB / 1 GiB / 2^20 | The receiver never limits the sender. One unidirectional stream per frame for the whole run. FLAG: mvfst's defaults are not copied |
| close conditions (unchanged picoquic; listed for the disconnect report, user 2026-11-20) | - | - | Idle timeout 30 s on both ends, the testbed's value and picoquic's default, so no deviation (it was 3600 s until 2026-11-20). (1) idle timer: max(30 s, 3 x current RTO) after the last received packet (`sender.c:3353`); (2) CORRECTED 2026-11-21: more than 9 retransmission timeouts in a row with no ACK do **not** close the connection at this picoquic commit: the path's first tuple is marked failed and path demotion requested (`picoquic_fail_path_first_tuple`, `loss_recovery.c:297-307, 466-487`), the "disconnect" branch (`loss_recovery.c:490-511`) only logs and stops the retransmit loop; the close that remains is the idle timer (1). Seen in the QUIC 300-client run: sub-221 reached 11 in a row and recovered; the backed-off timer is capped at idle timeout / 16 = 1.875 s (`timing.c:59-62`); (3) handshake not done within 30 s; (4) a stateless reset from the peer. No reconnect: the server's sender stops for good (`QuicFlowSender::onClosed`), the client logs the close (`quicsim close:` lines in `logs/quicsim.log`), as the testbed client stops for good (`qvideo/src/Client.cpp:156-157`). Timeout chains of 5 or more are logged (`quicsim rto_chain:`) for the near-miss count |
| receiver ACK policy | adaptive (`frames.c:2915-3010`) | **recorded patch `picoquic-fixed-ack-policy.patch`, set to the testbed's mvfst policy (`--qack matched`, the only mode run, user 2026-11-20): ACK after 10 packets, otherwise a per-client timer max(10 ms, ceil(min(25 ms, base RTT / 4)))**, the plan's values, identical to the TCP stand-in's. FLAG: the timer is fixed from the base RTT; mvfst uses its live srtt | The testbed's ACK behaviour is a detector input (Q6 b). Paper: "picoquic with the ACK policy matched to the testbed", not "unmodified picoquic". (`picoquic` = unchanged policy and `fixed` = 2 packets / 25 ms exist in `qrun.py` but are not run) |
| ack-frequency extension | negotiated | off (client min_ack_delay 0; with the matched policy) | So that the sender cannot override the matched policy |
| congestion control | newreno | **`bbr1` (picoquic's BBRv1), to match the testbed's mvfst BBRv1** (user 2026-11-21; was `bbr` = BBRv3, which re-enters startup after every surge: 12-60 re-entries per client, startup 38-77 % of calm time) | FLAG: not mvfst's BBR. Differences in the code: probe_bw pacing cycle order (1,1,1,1,1,1,1.25,0.75, random start), ProbeRTT every 10 s, no restart-from-idle (compiled out), extra start-up exits, long-term bandwidth estimate, long-RTT start-up, rate-based send quantum |
| bbr1 bandwidth estimate under app-limited video (measured, B2 bbr1 set 2026-11-21) | - | estimate almost frozen at its start-up value (1-22 distinct values per client in 325 s vs testbed 222-953): 99-100 % of ACK samples in surges are app-limited (testbed 29-52 %); cwnd ~46 kB constant | Consequences, all measured: video rate in a surge 0.93-0.97 of nominal (testbed 0.59-0.88); lost packets per client-minute in surges 3,078 (testbed 1,356); sender backlog p90 548 B (testbed 56,833 B); no sender frame drops (testbed drops under backlog); D1-bw: no episode in 4 of 14 pairs, 0 / 10 within limit; retransmissions 14-24 % of sent bytes in surges (testbed 12-18 %); health-lite item 8 flagged in 6 / 22 runs |
| PRNG (`picoquic_public_random_seed_64`) | seeded from the system | the run seed | Repeatable runs |
| crypto random provider (`picoquic_register_crypto_random_provider_fn`) | OpenSSL's generator | one splitmix64 sequence from the run seed (`video_quic.h` qrand), registered before any context | picoquic reseeds its public generator from this provider at context creation and at every handshake completion, and draws connection IDs and picotls client randoms / nonces from it. With the system generator the packet-number holes (`sender.c:844`) differed between repeats (smoke 2026-11-20). Still from OpenSSL: the key exchange and RSA-PSS signing, which change key and signature values only (fixed sizes), never sizes or timing (Q1a). FLAG: not secure, simulation only |
| cipher | picoquic default suite list: TLS_AES_128_GCM_SHA256 first (OpenSSL provider; `picoquic_ptls_openssl.c:431`, both ends picoquic, so that suite is negotiated; from the registration order, not from a run log) | unchanged | No null cipher (user 2026-11-20). Every AEAD has a 16 B tag, so sizes do not depend on the cipher |

## Logging: direct, not a qlog converter

The app writes the same per-client files as `ns3/quicsim/video.h` and the testbed, directly during the run:

- publisher: `-acks`, `-sent`, `-frames`, `-drops`, `-cc`, `-pkts`, `-pktacks`, `-owd`;
- client: `-frames`, `-playback`.

Why not qlog:

1. **Packet identity.** The router trace and GT-Q identify a client's packets by an ns-3 `FlowTag`, and the
   receiver's exact one-way delay comes from the same tag. A qlog file cannot put a tag on a packet in flight, so the
   hooks are needed anyway.
2. **Cost.** Per-packet JSON for every connection of a large run would cost far more disk and CPU than the records
   themselves, plus a conversion step per run.
3. **One code path.** The records are produced by the same code that video.h uses: frame schedule, send queue, OWD
   bins, playback.

The sources are three read-only seams:

- picoquic's unified-log callbacks on the server context:
  - `log_outgoing_packet`: the packet number of each 1-RTT packet;
  - `log_packet` (receive): the decrypted ACK frames, parsed into ranges;
  - `log_packet_lost`: losses;
- a congestion-control wrapper that forwards every call to picoquic's `bbr` and keeps the per-ACK `is_app_limited`;
- picoquic's path state, read after each ACK has been processed: `rtt_min`, `smoothed_rtt`, `cwin`,
  `bytes_in_transit`, and the BBR state and bandwidth through `alg_observe`.

How the record columns are filled:

- `send_bps` / `ack_bps`: the RFC delivery-rate sample (as TcpRateLinux and picoquic), computed by the observer from
  per-packet state.
- `owd_us`: exact, from the tag, as in the TCP stand-in.
- `phase`: picoquic states mapped onto mvfst's four names (`video_quic.h` `bbrPhase`).
- QUIC unsent: the stream bytes written minus picoquic's per-stream `sent_offset`.

## How the analysis tools read the QUIC output (2026-11-20)

Nothing breaks: no consumer assumes contiguous packet numbers or TCP header sizes. Each finding and how it is handled
(existing tools untouched):

1. **Tick-cache key** (`simlab/frozen.py:43`, `<parent folder name>/<run name>`). A QUIC run with the same folder and
   run name as a TCP run would get the TCP ticks. `qrun.py` refused such a folder name; the cache and the rule are gone since 2026-12-25.
2. **`bytes_acked_total` is acked datagram bytes**, as on the testbed (mvfst `totalBytesAcked`, `qvideo/src/Server.cpp:347`).
   The TCP stand-in counts acked payload, about 2-3 % lower. So this is a known stand-in bias that QUIC removes;
   features built on delivered bytes move by that much in a QUIC-TCP comparison.
3. **`retx_bytes`** is stream bytes retransmitted, as on the testbed (mvfst `totalBytesRetransmitted`,
   `Server.cpp:712`). It counts STREAM frame bytes below a stream's highest offset already sent (`video_quic.h`
   `streamSent`). With it, `det_eval.demand_bps`'s overhead, (bytes_sent - retx) / app_bytes, is about 1.03, like the
   testbed's (datagram bytes); the TCP stand-in's is about 1.00.
4. **Only ack-eliciting 1-RTT packets are packet records** (`-pkts`, `-sent`, OWD bins), as on the testbed (mvfst
   "new outstanding packets", `Server.cpp:268-280, 388-396`). ACK-only packets would have entered `v3_emission`'s
   per-packet overhead and P-frame span.
5. **Phase names.** picoquic states are mapped to mvfst's four names; states 7 and 8 (startup variants) map to
   `startup`. To check in the smoke: the phase leaves `startup` after warm-up.
6. **GT-Q match rate.** Handshake datagrams are router rows without a `-pkts` row, so they lower `match_rate` a
   little. They are counted and reported in Q4.

## Files

- `build_quic.sh`: builds picoquic (with picotls) and the copy (modules internet, point-to-point, traffic-control,
  nix-vector-routing, picoquic) and `quicsimq`. Run it through the guard, with 1 core and nice 19.
- `quicsimq/quicsimq.cc`: generated from `ns3/quicsim/quicsim.cc` by `gen_quicsimq.py` (pieces in `quicsimq/gen/`).
  Only the transport sections differ; `gen_quicsimq.py --check` detects drift.
- `quicsimq/video_quic.h`: the publisher (one QUIC server on port 4433, one `QuicFlowSender` per client) and the
  clients (one connection each, opened at the client's join time).
- `qrun.py`: one run (`simlab/run.py` unchanged, pointed at the quicsimq binary); `--cc`, `--qack` (default `matched`).

Crypto: picoquic offers AES-128/256-GCM, ChaCha20-Poly1305 and AEGIS (not built); there is no null cipher.
- Every one of these AEADs has a 16-byte tag, so packet sizes do not depend on the choice.
- Crypto CPU time never changes simulated timing (ns-3 time), only wall-clock time.
- Measured AES-128-GCM speed: 8.6 GB/s on 1232 B packets (`openssl speed`). That is about 45 s of CPU for a
  1000-client, 600 s run at 2.5 Mb/s, about 1-2 % of the TCP run's 47-63 min. A null cipher would need a picotls
  change and saves at most that much.

## Status

The set-up was accepted and used for the scale runs of November 2026. Those runs and reports are deleted. Open work is in [TODO](../TODO.md).
