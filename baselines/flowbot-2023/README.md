# FlowBot-2023 scenarios

Song et al., *FlowBot: A Learning-Based Co-bottleneck Flow Detector for Video Servers*, 2023. [Paper](../../papers/FlowBot_A_Learning-Based_Co-bottleneck_Flow_Detector_for_Video_Servers.pdf). Everything for this baseline lives in this folder (plus the shared `../papersim`); no shared QuicLab file is changed.

Scope: the paper's ns-3 simulation test sets (Section VI-B, Table V, Figs. 3-8). The real-world experiments (Section VI-C: GCP / CloudLab / GENI, iperf, DASH, partial bottlenecks) are out of scope. The paper has no emulation experiment.

## Use (from `quiclab/`)

```bash
.venv/bin/python baselines/flowbot-2023/sim.py list                        # 55 settings
.venv/bin/python baselines/flowbot-2023/sim.py prepare [CASE ...] [--seed N]
.venv/bin/python baselines/flowbot-2023/sim.py commands [CASE ...] [--seed N] [--cc bbr1]   # user starts the runs
.venv/bin/python baselines/flowbot-2023/sim.py check CASE [--seed N]        # after a run
.venv/bin/python -m pytest -q baselines/flowbot-2023/test_scenarios.py
```

Plans: `configs/sim/<case>/s<seed>/`. Runs: `runs/quic-sim/<case>-s<seed>-<cc>/`. The paper aggregates 4 runs per setting (seeds 1-4).

## Settings

Source of every value: the paper, and where the paper is silent the authors' released test-set generator (`flowbot/ns3/script/config_generator.py`: `generate_path_lag_scan`, `generate_cross_load_scan`, `generate_overall_load_scan`, `generate_large_flow_num_for_left`; bitrates `inflator.py`).

| Test set | Settings here | Source |
|---|---|---|
| Path lag (Fig. 3) | 4 left bottlenecks N(200, 5) Mb/s, 4 right non-bottlenecks, ~120 users (30 per bottleneck), right leaf delay 10 ms (2 gateways) or N(10 + L, 1) ms (2 gateways), L = 40..200; cross U(0.3, 0.4) of capacity; 1 leaf per gateway | Table V, text, generator |
| Cross load (Fig. 4) | 1 left, 4 right bottlenecks, 20 users each; cross = ratio x users' rate (ratio 0.3..1.5, i.e. ~30..150 Mb/s); capacity N((cross + users) x 0.9, 2) | Fig. 4, text, generator (Table V's 60-120 Mb/s cannot hold with these) |
| Link load (Fig. 5) | 1 left, 4 right bottlenecks, 10 users each, cross 100 Mb/s, capacity N(60..180, 2) Mb/s | Fig. 5, text, generator |
| Scalability (Figs. 6-8) | full grid per side: left 1-4 bottlenecks x 50-250 flows; right 4-16 bottlenecks x 100-500 flows (20 settings each; Figs. 6, 7, 8 are slices); capacity = users x 2.6 / 0.7 x 0.8, cross 0.3 of capacity (load ~1.18) | Table V, Section V (80 runs = 20 settings x 4), generator (left; right uses the same formula) |
| User bitrates | lag / cross / link load: 2.5, 5 or 8 Mb/s; scalability: YouTube played-bitrate distribution (0.08..40 Mb/s, mean 2.6) | generator, paper ref. [38] |
| Topology | extended dumbbell, 5 layers; non-bottleneck links 2000 Mb/s; one-hop delays N(0.5, 0.1) ms, core LogNormal(2.5, 1) ms; leaves per gateway: 1 left, 1-2 right (lag: 1) | Section IV-B/C, generator (`max_leaf [2, 3]`, exclusive bound) |
| Queues | bottlenecks PIE or CoDel, 100..500 packets in steps of 100 | Section IV-C, generator |
| Cross traffic | PPBP per bottleneck: Poisson arrivals, Pareto durations, mean 547 ms, H ~ U(0.5, 0.9), every burst one TCP connection at 10 Mb/s | Section IV-E |
| Duration | 30 s, users join in the first 3 s, leave in the last 3 s | Sections IV-D, VI-A |
| Ground truth | 5 ms queue samples on every bottleneck (paper: 5 ms, threshold 50 packets) | Section IV-F |

## Differences from the paper

- **Measured flows:** QuicLab video (QUIC, frame by frame, system defaults) at the user's bitrate, not rate-limited TCP. CCA: the paper says TCP without naming one, so the system default (picoquic BBRv1, `--cc bbr1`).
- **Senders:** every left leaf is its own video server (several servers in the lag and left-scalability sets, one in the others). Each server sees only its own flows.
- **Cross traffic CCA:** not stated; TCP NewReno (stock default of the authors' ns-3.27), MSS 1448, 16 MB buffers.
- **Independent flows:** own video seed per server, random keyframe phase per flow.
- **Flow counts:** as the authors' generator, users per (sender leaf, receiver leaf) pair = users per bottleneck / leaf pairs, drawn from N(n, 0.15 n) and rounded up (lag, cross, link load) or rounded up (scalability, users per bottleneck = int(flows / bottlenecks)). The real count is close to, not exactly, the nominal one (e.g. lag 120 -> 122-127, right 16 x 100 -> 96); `flows.json` in each plan has both.
- **Not reproduced:** the authors' small cross traffic on non-bottleneck middle links (0-5 %, generator only, not in the paper); a possible sixth path-lag setting (Section V: 24 runs for this set, Fig. 3 shows 5).

## Other files

- `scenarios.py`: the plans (also for the native ns-3 TCP runner `network.cc`: TCP flows instead of video, used for reference only; buffers 16 MB, MSS 1448 since 2026-12-17).
- `mininet.py`: export of a plan to QuicLab's topology / scenario format (used by `sim.py`).
