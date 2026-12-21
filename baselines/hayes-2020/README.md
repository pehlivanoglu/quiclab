# Hayes-2020 scenarios

Hayes et al., *Online Identification of Groups of Flows Sharing a Network Bottleneck*, IEEE/ACM ToN 2020. [Paper](../../papers/Online_Identification_of_Groups_of_Flows_Sharing_a_Network_Bottleneck.pdf). Everything for this baseline (code, configs, data, runs, reports) lives in this folder; no shared QuicLab file is changed.

Scope: the paper's emulation (Section VI-A, TEACUP testbed) and simulation (Section VI-B, NS-2) experiments. The NorNet Internet experiment (VI-C) is out of scope.

## TEACUP (Figs. 1-2), Mininet

From `quiclab/`:

```bash
.venv/bin/python baselines/hayes-2020/scenarios.py list
.venv/bin/python baselines/hayes-2020/scenarios.py validate
.venv/bin/python -m pytest -q baselines/hayes-2020/test_scenarios.py
.venv/bin/python baselines/hayes-2020/scenarios.py smoke Hayes-2020-TEACUP-1bdp-reverse    # 40 s (user starts)
.venv/bin/python baselines/hayes-2020/scenarios.py run Hayes-2020-TEACUP-1bdp-reverse      # 400 s (user starts)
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

Each server sees only its own two flows: SBD has to run per server (the analysis pipeline reads one publisher per run; a per-server reader is still to be written here).

## NS-2 simulation (Figs. 3-8), QUIC simulation

Runs in the project's QUIC simulation through `../papersim` (several servers, forced paths, Tmix TCP replay). From `quiclab/`:

```bash
.venv/bin/python baselines/hayes-2020/sim.py list                       # 18 settings
.venv/bin/python baselines/hayes-2020/sim.py prepare CASE [--seed N]    # plan folder configs/sim/<case>/s<seed> (no run)
.venv/bin/python baselines/hayes-2020/sim.py commands CASE [--seed N]   # papersim command (user starts it)
.venv/bin/python baselines/hayes-2020/sim.py check CASE [--seed N]      # after a run: frames, Tmix, queues per episode
.venv/bin/python -m pytest -q baselines/hayes-2020/                     # TEACUP + simulation tests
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
