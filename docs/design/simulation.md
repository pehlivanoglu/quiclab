# Simulation

ns-3 simulation of the testbed for many clients (100 to 1000). Written 2026-12-25 from the old spec, notes and patch descriptions (in git: `9c25e4f`, `docs/simulation-spec.md`, `simulation/NOTES.md`, `simulation/patches/README.md`). The variant with real QUIC is in [simulation-quic.md](simulation-quic.md). **The new campaign uses the real QUIC variant.** The TCP model described below still has the old sender (send queue with GOP drops) and is not equal to the testbed any more.

## What it may be used for

| Use | Not for |
|---|---|
| grouping with many clients | false-alarm rates |
| detection precision, recall and median delay (TCP model; for QUIC see its page) | harm at the player |
| compute cost | the size of keyframe queues |
| | BBR's own reaction time (2.5 times too late) |
| | fq_codel, cake, Copa |

## How it works

One simulation run takes a testbed plan (`topology.yaml` + `scenario.yaml`) and writes the same run-folder files, so the analysis tools read it unchanged.

| Part | Where |
|---|---|
| plan reader, runner, checks | `simulation/simlab/` (`plan.py`, `run.py`) |
| network and TCP model | `simulation/ns3/quicsim/` |
| real QUIC (picoquic) | `simulation/quic/` |
| runs | `.sim-runs/` |
| build | `simulation/build_ns3.sh`, `simulation/quic/build_quic.sh` |
| changes to ns-3 | `simulation/patches/*.patch` |

Frame sizes, playback, the rule for missing frames (`qvideo/src/Missing.h`) and background departures are the testbed's own C++ headers.

## Model

| Item | Value |
|---|---|
| Transport | TCP with ns-3's BBRv1 as a stand-in for QUIC |
| Segment | 1208 B (same IP packet size as the testbed's QUIC packets) |
| ACKs | every 10 packets or max(10, min(25, RTT / 4)) ms, as mvfst |
| Initial window, minimum RTO | 10 segments, 200 ms |
| Socket buffers | 16 MiB; the real queue is in the application |
| Unshaped links | 10 Gb/s; 100 Gb/s at scale (`--fast-links`: every direction for which the scenario gives no rate), because sources would otherwise drop traffic themselves |
| Queue limits | from the scenario; a shaped queue without a limit is refused |
| Links without a rate | 100 Gb/s and a queue of 1,000,000 packets, so they never drop. With 1000 packets (until 27 December 2026) the frames of 1000 clients, which leave at the same moment, lost 3-4 % of all packets in SIM4 and SIM5. The runs with 300 clients or fewer were not affected |
| pfifo when the link rate changes | the limit changes with it, so the queue stays the same time (at least 10 packets) |
| RED | thresholds and limit from the scenario; drop probability from `quiclab/orchestrator/shaping.py`; the averaging weight that `tc` derives from the burst; drops spread as in Linux (ns-3's `Wait` off, otherwise it drops a third as often). A rate change is refused |

Differences from the testbed that can change a result:

- TCP instead of QUIC: head-of-line blocking at the receiver, cumulative ACKs.
- Receive times are ideal.
- mvfst and ns-3 mark application-limited sending differently. ns-3's bandwidth estimate follows the video rate more closely (1.5–1.7 × against 5–6 ×).
- The HTB burst is not modelled. Switches are IP nodes. Delay is added after the queue, not before it.
- ns-3's PIE and CoDel, not Linux's.

Since 30 December 2026 a link can have its own delay, random loss and jitter in each direction, also changed during a run (`NetemChannel` in `router.h`; ns-3 itself is not patched). Jitter: normal, cut at three deviations, order kept. Only links that need it use it; all other runs give the same files as before. Packets and losses of these links: `router-metrics/netem.csv`.

Not supported (`plan.py` refuses): other kinds of jitter, fq_codel, cake, dualpi2, AQM changes, ECN, TCP background, forced paths, several publishers. `evaluation/baselines/papersim` adds the last two and TCP bursts for the paper baselines.

## Patch to ns-3

`ns3-tcp-app-limited-before-add.patch` is the only change to ns-3, and the paper must mention it. ns-3 checks for application-limited sending after new data is added to the send buffer; Linux checks before. With ns-3's order a frame-by-frame video is never marked as application-limited, so BBR takes the video rate for the path rate. The patch moves the check.

A second patch tried to copy mvfst's rule. It had no effect and was dropped (in git at `6ddd358`, `simulation/patches/dropped/`); the build refuses a tree that contains it.

## Rules for a correct run

- Every random variable has a fixed stream, so a run repeats byte for byte.
- After a change to the code, repeat at least one run per queue type (pfifo, CoDel, PIE; RED if used) plus a surge, a hierarchy and a large-leaf scenario, and compare byte for byte. Two pfifo runs are not enough: a change in PIE once went unseen that way.
- `late_arrivals` in `sim/meta.json` must be 0. Anything else is a finding, not something to tune away.
- `--ports reuse` only for runs without GT-Q and with pfifo or fifo queues.
- Every run report contains a table of client disconnects.

## Third-party sources

| What | Source | Licence / permission |
|---|---|---|
| ns-3.48 | https://www.nsnam.org/releases/ns-allinone-3.48.tar.bz2, sha256 `0dc88d6a4fbee6e8fd1b446e281fd564f394d4ccf8f7ef55d77a604488e25f01` | GPL-2.0-only |
| `evaluation/baselines/flowbot-2023/third_party/config_generator.py`, sha256 `e5ec964800c3fdca1beda8bd2a0eeab10e6dd7094b3b179a2cc4ba47deb5604a` | https://github.com/PrinceS17/flowbot, commit a7a21fa, `ns3/script/`, unmodified | no licence file; the authors allowed use and changes (user, 2026-11-17) |
| `evaluation/baselines/flowbot-2023/third_party/inflator.py`, sha256 `28139efa890e1c2b8c3e6aaf37422bc1a11bc9cd7a98d4571b6b192b756032b9` | same | same |

Our changes never go into these copies.
