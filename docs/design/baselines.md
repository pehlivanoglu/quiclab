# Paper baselines

The methods and scenarios of other papers. Code stays in `evaluation/baselines/<paper>/`; nothing of ours goes in there.

| Folder | What it is |
|---|---|
| `evaluation/baselines/hayes-2020/` | scenarios of Hayes et al. 2020 (RFC 8382 style detection), emulation and simulation |
| `evaluation/baselines/flowbot-2023/` | scenarios of FlowBot (Song et al. 2023), simulation |
| `evaluation/baselines/papersim/` | the QUIC simulation both use |
| `evaluation/baselines/run_reader.py` | reads a recorded run for the methods |
| `evaluation/baselines/sbd/` | the algorithms DCW, rmcatSBD (RFC 8382) and dcSBD; `sbdfix.py` = corrected versions |
| `evaluation/baselines/flowmate/` | FlowMate (delay-correlation grouping); clients of several servers are grouped together |

The papers' own ground truths (gt-flowbot, gt-hayes) are described in [ground-truth-obsolete.md](ground-truth-obsolete.md); the code is in `evaluation/truth/`.

## Hayes 2020

Hayes et al., *Online Identification of Groups of Flows Sharing a Network Bottleneck*, IEEE/ACM ToN 2020. [Paper](../papers/Online_Identification_of_Groups_of_Flows_Sharing_a_Network_Bottleneck.pdf). Everything for this baseline (code, configs, data, runs) lives in `evaluation/baselines/hayes-2020/`.

Scope: the paper's emulation (Section VI-A, TEACUP testbed) and simulation (Section VI-B, NS-2) experiments. The NorNet Internet experiment (VI-C) is out of scope.

### TEACUP (Figs. 1-2), Mininet

From `quiclab/`:

```bash
.venv/bin/python experiments/run.py plan hayes-2020                                  # 6 cases, 400 s each
.venv/bin/python -m pytest -q evaluation/baselines/hayes-2020/test_scenarios.py
.venv/bin/python experiments/run.py start hayes-2020-smoke --background              # 40 s each (user starts)
.venv/bin/python experiments/run.py start hayes-2020 --background                    # about 44 min (user starts)
```

| Item | Paper | Here |
|---|---|---|
| Topology | 2 sources, access links A, B 10 Mb/s, common link C 25 Mb/s to one sink | Same. Two video servers `src1`, `src2` (one per source); 4 client hosts behind the sink router `rs`. Links symmetric (10 / 25 Mb/s both directions). |
| Delay | 50 ms one-way base, source to sink | 50 ms each way on every client link (base RTT 100 ms). |
| Measured flows | 2 greedy TCP NewReno flows (iperf) per source, 1000 B packets | 2 QuicLab video flows per server (QUIC, frame by frame, system defaults), CCA **NewReno** (paper's). 1.4 Mb/s each: rate-targeted, not greedy. Independent sources: own video seed per server, own random keyframe phase per flow (0-990 ms, seeded). |
| Background | 4 exponential UDP flows + 1 Pareto-ON / exponential-OFF UDP source per access link to the sink, ~80 % average fill | Same structure, 1000 B packets: 6 Mb/s Poisson (4 flows) + ON/OFF source (peak 4 Mb/s, mean ON 2 s Pareto shape 1.5, mean OFF 2 s; seed 1: 1.9 / 2.1 Mb/s mean). The split and burst parameters are not published. |
| Queues | BDP at A, B, C; also 0.5 and 2 BDP | pfifo, 0.5 / 1 / 2 BDP in 1000 B packets (A, B: 62/125/250; C: 156/312/625), both directions. |
| Reverse path | Extra background on the ACK path at C, 90 % on average; Figs. 2a and 2b are the same run, so this is the paper's configuration | `-reverse` cases: 22.5 Mb/s Poisson on C reverse (distribution not published). Plain cases: identical except no reverse background (paired seed and schedules). |
| Duration | Fig. 2 spans 50-400 s | 400 s. |
| Ground truth | probed queue sizes | router queue samples every 5 ms on all routers; `membership.yaml` lists the flows of A, B, C, C-reverse. |

Each server sees only its own two flows: the detector input is per server (the methods read each client's files from its own server, see [below](#sbd-on-the-baselines)).

### NS-2 simulation (Figs. 3-8), QUIC simulation

Runs in the project's QUIC simulation through `evaluation/baselines/papersim` (several servers, forced paths, Tmix TCP replay). From `quiclab/`:

```bash
.venv/bin/python evaluation/baselines/hayes-2020/sim.py list                       # 18 settings
.venv/bin/python evaluation/baselines/hayes-2020/sim.py prepare CASE [--seed N]    # plan folder configs/sim/<case>/s<seed> (no run)
.venv/bin/python evaluation/baselines/hayes-2020/sim.py commands CASE [--seed N]   # papersim command (user starts it)
.venv/bin/python evaluation/baselines/hayes-2020/sim.py check CASE [--seed N]      # after a run: frames, Tmix, queues per episode
.venv/bin/python -m pytest -q evaluation/baselines/hayes-2020/                     # TEACUP + simulation tests
```
`--smoke`: 150 s plans (first episode only).

| Item | Paper | Here |
|---|---|---|
| Topology | Fig. 3: 4 test sources; A {1,2}, D {3,4}; B {1,3}, E {2,4}; C {2,3}, F {1,4}; G {1,2,3,4} | Same; paths 1: A B F G, 2: A E C G, 3: D B C G, 4: D E F G, forced (several equal-length routes exist). Each source is its own video server; one sink router, clients behind it. |
| Rates | A-F 110 Mb/s, 30-50 Mb/s as bottleneck; G 220 / 75; Tmix links 100; other 110 | Same; bottleneck rate per link and run uniform 30-50 Mb/s. |
| Delays | every run N(6 ms, 2 ms) per link | Same, floor 0.5 ms, symmetric. |
| Buffers | bottlenecks uniform 133-266 packets, last link 200 | Same, drop-tail (pfifo) on the forward direction of A-G. |
| Test flows | generic UDP, 400 pps (1.6 Mb/s) from sources 1, 2, 200 pps (0.8 Mb/s) from 3, 4 | QuicLab video (system defaults) at 1.6 / 0.8 Mb/s, own seed per server, random keyframe phase per flow. CC: none in the paper, so the system default (picoquic BBRv1, `--cc bbr1`). |
| Background | Tmix, TCP NewReno, TCP evaluation suite traces, start times scaled to ~25 Mb/s per Tmix source and shuffled, different subset per run; > 90 % of bottleneck bytes; "bottlenecks are instantiated by reducing the capacity of the nominated link, depending on the traffic sources traversing that link" | One Tmix source per test source, entering with it and following its forced path through G (it leaves right after G, so the 110 Mb/s sink link is not an unplanned bottleneck; found with gt-hayes on the first smoke run), so A..F carry 2 x 25 Mb/s and G 4 x 25 Mb/s against 30-50 / 75 Mb/s bottlenecks (placement inferred from that sentence and Table III; first version with one pair per link gave only ~66 % load on A). TCP NewReno; connections drawn without replacement from a trace chosen by the run seed, uniform start times, 25 Mb/s average (bytes both ways). Acceptors on the source side, so responses (89 % of trace bytes) flow towards the sink. Each connection keeps its trace MSS and receive window. Not modelled: Tmix's per-connection RTT and loss (DelayBox). |
| Bottleneck schedule | capacity reductions; times not published | Read from Fig. 4 (1050 s): A, B, C, D, E, F, G for 80 s each from 50 s with 20 s gaps, then A+D, B+E, C+F. |
| Sweeps | lag LD {0..1000} ms after the bottlenecks (0, LD/3, 2LD/3, LD); 4-24 flows, background balanced; 2-10 parallel instances | Same: lag on the client links; flows split equally over the 4 sources, each source's Tmix rate lowered by its added test load; parallel = independent copies of the whole setup, same schedule. |
| Runs | 50 per setting | Seeds 1..N, user's choice. Plan size ~24 MB per instance (Tmix files). |
| Ground truth | queue does not empty within T = 350 ms | 5 ms queue samples on every router egress; `membership.yaml` has flows per link, episodes, traces used. |

## FlowBot 2023

Song et al., *FlowBot: A Learning-Based Co-bottleneck Flow Detector for Video Servers*, 2023. [Paper](../papers/FlowBot_A_Learning-Based_Co-bottleneck_Flow_Detector_for_Video_Servers.pdf). Everything for this baseline lives in `evaluation/baselines/flowbot-2023/`, plus the shared `evaluation/baselines/papersim/`.

Scope: the paper's ns-3 simulation test sets (Section VI-B, Table V, Figs. 3-8). The real-world experiments (Section VI-C: GCP / CloudLab / GENI, iperf, DASH, partial bottlenecks) are out of scope. The paper has no emulation experiment.

### Use (from `quiclab/`)

```bash
.venv/bin/python evaluation/baselines/flowbot-2023/sim.py list                        # 55 settings
.venv/bin/python evaluation/baselines/flowbot-2023/sim.py prepare [CASE ...] [--seed N]
.venv/bin/python evaluation/baselines/flowbot-2023/sim.py commands [CASE ...] [--seed N] [--cc bbr1]   # user starts the runs
.venv/bin/python evaluation/baselines/flowbot-2023/sim.py check CASE [--seed N]        # after a run
.venv/bin/python -m pytest -q evaluation/baselines/flowbot-2023/test_scenarios.py
```

Plans: `configs/sim/<case>/s<seed>/`. Runs: `.sim-runs/flowbot-2023/<case>-s<seed>-<cc>/`. The paper aggregates 4 runs per setting (seeds 1-4).

### Settings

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

### Differences from the paper

- **Measured flows:** QuicLab video (QUIC, frame by frame, system defaults) at the user's bitrate, not rate-limited TCP. CCA: the paper says TCP without naming one, so the system default (picoquic BBRv1, `--cc bbr1`).
- **Senders:** every left leaf is its own video server (several servers in the lag and left-scalability sets, one in the others). Each server sees only its own flows.
- **Cross traffic CCA:** not stated; TCP NewReno (stock default of the authors' ns-3.27), MSS 1448, 16 MB buffers.
- **Independent flows:** own video seed per server, random keyframe phase per flow.
- **Flow counts:** as the authors' generator, users per (sender leaf, receiver leaf) pair = users per bottleneck / leaf pairs, drawn from N(n, 0.15 n) and rounded up (lag, cross, link load) or rounded up (scalability, users per bottleneck = int(flows / bottlenecks)). The real count is close to, not exactly, the nominal one (e.g. lag 120 -> 122-127, right 16 x 100 -> 96); `flows.json` in each plan has both.
- **Not reproduced:** the authors' small cross traffic on non-bottleneck middle links (0-5 %, generator only, not in the paper); a possible sixth path-lag setting (Section V: 24 runs for this set, Fig. 3 shows 5).

### Other files

- `scenarios.py`: the plans.
- `third_party/`: two files of the authors' generator, the source of our values ([origin](simulation.md#third-party-sources)); not imported.
- `mininet.py`: export of a plan to QuicLab's topology / scenario format (used by `sim.py` and by the testbed suite: `experiments/run.py plan flowbot-2023`, 36 runs, about 39 min; four cases need more than 254 addresses and are left out).

## papersim: QUIC simulation for both papers

Shared by `evaluation/baselines/hayes-2020` and `evaluation/baselines/flowbot-2023`. It runs paper scenarios in the project's QUIC simulation (picoquic over ns-3) with three additions the simulator does not have: several video servers, forced per-flow paths, and TCP PPBP background bursts. Nothing under `simulation/` is written; the simulator's code is used as it is now.

### How it stays consistent with the simulator

- **C++:** `build.py` generates `build/papersim.cc` from `simulation/quic/quicsimq/quicsimq.cc` on every build and adds `papersim_ext.h` through 10 small source edits. Each edit must match exactly once, so a simulator change at one of those places stops the build with a message. Video sender, QUIC, queues, monitors and UDP background are compiled from the simulator's own headers. The program links against the simulator's ns-3 / picoquic libraries with the compiler flags of the simulator's own `quicsimq` target (read from its `build.ninja`).
- **Rebuild on change:** `build/stamp.json` holds a hash of every input (simulator sources, these files, libraries, build flags). `simrun.py` rebuilds before a run when any of them changed.
- **Python:** `simrun.py` imports the simulator's `plan.py`, `run.py` and `qrun.py` unchanged. Only `plan.build` is recompiled in memory from its current source with three edits (several publishers, path records, one `videoparams` per publisher); same exactly-once rule.
- **Equivalence:** without the additions papersim must reproduce the simulator exactly. Checked 2026-12-17: the edited `plan.build` gives identical plans for all 23 stage B2 testbed runs. Byte-for-byte output check: `selftest.py` (about 10 s; last passed 2026-12-25).
- **Provenance:** every run's `sim/meta.json` gets `build.papersim` = {stamp, plan_edits}, next to the simulator's own build ids.

### Use

From `quiclab/`:

```bash
.venv/bin/python evaluation/baselines/papersim/build.py            # build if stale (also done by simrun.py)
.venv/bin/python evaluation/baselines/papersim/build.py --check
.venv/bin/python evaluation/baselines/papersim/selftest.py         # byte for byte against the simulator, and the additions
.venv/bin/python3 evaluation/baselines/papersim/simrun.py <plan folder> .sim-runs/<set>/<run> --seed N --cc newreno|bbr1|cubic [qrun.py options]
```

Batches (user starts them): pipe the `commands` output of a baseline into `batch.sh JOBS LOG`; it skips finished runs, restarts interrupted ones and checks the disk before each run:

```bash
.venv/bin/python evaluation/baselines/flowbot-2023/sim.py commands --seed 1 | bash evaluation/baselines/papersim/batch.sh 4 .sim-runs/flowbot-2023/batch-s1.log
```

`<plan folder>`: `topology.yaml` + `scenario.yaml` (QuicLab format). Optional `papersim.yaml`:

```yaml
tcp_bg:                       # PPBP events sent as one TCP connection per burst, application-paced at the burst rate
  <ppbp event id>: {cc: TcpNewReno, mss: 1448}
```

Forced paths: a subscriber's `path` in `topology.yaml` (forward and reverse routes). Several publishers: as in `topology.yaml` for Mininet; each publisher runs its own QUIC server with its own `publishers/<id>/` records.

TCP bursts write `traffic/<id>-bursts.csv` and `traffic/<id>-tcp.csv` (bytes received); they have no per-packet records.

### SBD on the baselines

As in both papers (FlowBot's evaluation code runs every detector, its own and Hayes', on all flows of a run; Hayes groups at the sink, which sees all flows), SBD groups all flows of a run together, while each flow's detector input stays its own server's (sender-side) measurement. Decided by the user 2026-12-17 (only this mode). `evaluation/baselines/run_reader.py` does this for every method: it finds each client's files at the client's own server.

Runs of the TEACUP scenarios go to `.runs/hayes-2020/`, simulation runs to `.sim-runs/hayes-2020/` and `.sim-runs/flowbot-2023/`.

## SBD algorithms: DCW, rmcatSBD, dcSBD

General shared-bottleneck detection baselines, not FlowBot (FlowBot is a
separate baseline). The code is taken from the FlowBot repository, where they
are FlowBot's comparison methods (https://github.com/PrinceS17/flowbot,
commit a7a21fa, `src/`):

- DCW: wavelet-denoised OWD cross-correlation (Kim et al.)
- rmcatSBD: RFC 8382 summary statistics and its threshold-based grouping
- dcSBD: RFC 8382 statistics grouped by graph clustering (Chinese Whispers)

Run them on quiclab runs with `evaluation/baselines/sbd/sbd_baselines.py`. File names below are relative to `evaluation/baselines/sbd/`.

| file | origin | changes |
|---|---|---|
| `sbd.py` | `src/sbd.py` | import paths; one-line label fix in `rmcat_clustering` (below) |
| `denoise.py` | `src/denoise.py` | none |
| `cluster.py` | `src/siamese/cluster.py` | `import torch` made optional (only its batched branch, unused here, needs it) |
| `chinese_whispers.py` | `src/siamese/chinese_whispers.py` | none |
| `preprocess.py` | `measure_time` from `src/siamese/preprocess.py` | verbatim function only (rest of the module needs torch) |
| `detector.py` | `CobottleneckDetector` from `src/detector.py` | methods copied verbatim (AST-extracted); own `__init__` |

`detector.py` cannot be imported from the FlowBot repo as is: it imports
`models.Pipeline`, which does not exist in that snapshot (`src/models/` holds only
`.pt` files), plus torch and pytorch_lightning. The original `__init__` also needs
ground-truth labels and unpickles a scikit-learn 0.24 classifier; DCW and SBD use
neither, so `__init__` here only sets the attributes the copied methods read.

The one algorithm-side change: rmcatSBD labelled a non-bottlenecked flow with its
flow number while bottleneck groups are numbered 0..k-1, so the two collided (a
non-bottlenecked flow looked grouped with a bottleneck group; 12 % of
non-bottlenecked flow-windows on a test run). It now gets `max(flow) + 1 + flow`,
the same idea dcSBD already uses (`f_max + ri + 1`). Decisions are unchanged; only
label numbers move.

Known behaviour kept as is:
- `classify()` needs a `label` column for DCW (it reads `tmp_df` only when present).
- DCW's threshold comes from `model_th` (fallback 0.5; FlowBot's evaluation
  pipeline passes 0.2 unless configured; the paper uses 0.8, our default).
- DCW filters the delays of every client once per window instead of once per pair of clients; the answers are the same (`test_sbd_baselines.py` keeps the original).
- Written for pandas 1.5: needs pandas < 3 (pandas 3 drops grouping columns in
  `groupby().apply`); pandas 2.2 prints FutureWarnings.

## How the code differs from the papers

Checked against both papers and RFC 8382 on 2026-11-29. `evaluation/baselines/sbd/` is FlowBot's reimplementation, not the original authors' code.

**dcSBD and RFC 8382, as in FlowBot's code:**

- The weighted average gives full weight to the oldest intervals; the RFC gives it to the newest.
- The loss statistic looks at future intervals, and counts 5 ms steps with a loss instead of lost packets.
- Hayes's "one step back" (split off the furthest flow of each group) is missing.
- Up to 10 rounds in random order without a seed; the paper uses 2.
- Decisions start at the first interval; the paper waits 10.5 s.
- The distance limit 0.6 and the loss limit 0.05 are FlowBot's values. Neither source gives a number.
- RFC grouping: another order of the statistics, and groups are intersected instead of subdivided.

Call these rows "as reimplemented in FlowBot's code". `sbdfix.py` holds the corrected versions; report them beside the unchanged ones.

**Corrected versions (`sbdfix.py`), read again against the texts on 2026-12-25:**

- RFC 8382: sections 3.2, 3.3 and 4.1-4.2 are followed. The RFC gives no value for the loss limit p_l; we use 0.05.
- Hayes: fixed on 2026-12-25: clustering now starts after M intervals (10.5 s), as in the paper. It started at time 0, on immature statistics, and could put separate bottlenecks into one group that never split again.
- Hayes: the steps of Algorithm 2 are followed. Two things are not in the paper, so an exact copy is not possible: the distance at which a flow is "too distant" (we use FlowBot's 0.6), and the unit of the variability. We use seconds, as FlowBot's code does (the user decided on 2026-12-26 to keep FlowBot's setup for both); the variability then counts for almost nothing in the distance, and groups come from skewness, oscillation and loss.

**FlowBot, released model against the paper:**

| Item | Paper | Released code |
|---|---|---|
| Inputs | OWD and loss | OWD, RTT, loss, cwnd |
| Radius | 0.4 | 0.2 by default |
| Stage 1 | 4 features | 6 features |
| Neighbours | min(9, 10 % of all flows) | 10 % of the flagged flows, rounded down: below 10 flagged flows nothing is grouped |
| DCW threshold | 0.8 | 0.2 by default; we use 0.8 |

The paper never tests fewer than 40 flows. On our video flows cwnd is constant within most windows, unlike in FlowBot's own data. The released 4-input model was dropped from the paper (user, 2026-11-29); use the 2-input model.

**FlowMate:** no congestion gate, history of the whole run, new partition every 6 s, as published. The input is the one-way delay per ACK.

