# Testbed capabilities inventory (quiclab, read-only survey 2026-12-18)

Paths below are relative to `/home/ubuntu/Research/Repos/multirelay/quiclab/` unless absolute. "file:line" citations point at the local code or report. **EXISTS** = implemented and has been run; **KNOB ONLY** = in code/schema but never run in a campaign; **NEEDS IMPL** = not in code.

Note on the brief: the brief named `quiclab/config/schema.py` and `quiclab/config/scenario.py`; they live one level deeper, at `quiclab/quiclab/config/schema.py` and `quiclab/quiclab/config/scenario.py`. `docs/scenario-catalog.md` was generated before suites v3/v4. It describes the old "detector/grp" campaigns (base 17.5 Mb/s, load 0.65) and not the v3/v4 operating points used by the paper runs. For current defaults, use `scripts/v3_suite.py` / `scripts/v4_suite.py` and the specs `reports/v3-suite/spec.md` and `reports/v4-suite/spec.md`.

## 1. Defaults and knobs (video, sender, CC, ABR, AQM, jitter, loss, background)

### Takeaway
The testbed uses one mvfst QUIC publisher with a synthetic GOP video stream and fixed-rendition clients. The default is BBR (v1); Copa has been run, and bbr2/cubic/newreno can be selected but were never run. There is no BBRv3 in mvfst. There is no real ABR, only an optional sender-side CC-driven rate scaling (`adapt_x`). Five AQMs plus CAKE have been run (pfifo, CoDel, PIE, RED, fq_codel, CAKE). dualpi2 is in the schema but the suite planner cannot emit it. Jitter, loss, delay and capacity changes are live `tc change` events. The background modes are CBR (Poisson UDP), PPBP-bursty, MIX (TCP+on/off+CBR) and ON-OFF.

### Cited Findings
**Video / sender defaults (EXISTS)**
- Publisher defaults: `cc_algo="bbr"`, ladder `[500,1000,2500,5000,8000,12000]` kb/s, `fps=30`, `gop_ms=1000`, `ip_ratio=4.0` (mean I / mean P), `size_sigma=0.2` (lognormal frame-size noise), `send_buffer_ms=1000`, `adapt_x=0.0` (off), `adapt_floor=0.3` — [quiclab/config/schema.py:84-106](quiclab/config/schema.py)
- GOP = 30 frames at 30 fps, no B-frames. The I-frame is about 12 % of a second of data (GOP/33 x 4). Keyframe sizes run from 7.6 kB (500 kb/s) to 181.8 kB (12 Mb/s) — [docs/scenario-catalog.md:17-29](docs/scenario-catalog.md)
- The video is sent as one QUIC connection per client and one unidirectional stream per GOP, with pacing on. Clients have a 600 ms playback buffer, a QUIC PING every 50 ms, and one fixed rendition each ("no ABR") — [docs/scenario-catalog.md:17-32](docs/scenario-catalog.md); subscriber `buffer_ms=600`, `rate_kbps` must be on the ladder — [schema.py:119-132, 339-345](quiclab/config/schema.py)
- Keyframe phase per client (`phase_ms`). Default since 2026-11-13 is **sync** (all phase 0). Staggered phases have been run as a variant (M6 / "stag") — [docs/scenario-catalog.md:34](docs/scenario-catalog.md); [schema.py:124-125](quiclab/config/schema.py)
- **Sender queue param:** `send_buffer_ms` (server flag `--send_buffer_ms`, units = **ms of media time**, GOP-aware head drop: an older frame is dropped together with the rest of its GOP; 0 = unlimited; default 1000; range 0-60000) — [qvideo/src/Server.cpp:47](qvideo/src/Server.cpp); [schema.py:100-102](quiclab/config/schema.py). Frames are handed to QUIC while unsent bytes < cwnd — [docs/scenario-catalog.md:31](docs/scenario-catalog.md)
- Sender-queue levels run: 0, 600, 1000 (default), 3000 ms (K5 campaign blocks S1/A1/P1/G1-G3) — [scripts/k5_suite.py:14-22, 70-80](scripts/k5_suite.py); usable runs: 1000 ms 787+54, 3000 ms 56, 0 ms 16, 600 ms 16 — [reports/paper-v1-2026-11-27/S1-scenarios.md:726-730](reports/paper-v1-2026-11-27/S1-scenarios.md)
- Values that have been run: fps 15/30/60; GOP 500/1000/2000 ms; I/P 1.2/2/4/6/8 — [S1-scenarios.md:701-706, 768-772](reports/paper-v1-2026-11-27/S1-scenarios.md)

**Congestion control**
- Schema allows `bbr`, `bbr2`, `bbr2modular`, `copa`, `cubic`, `newreno` (mvfst names) — [quiclab/config/schema.py:58-59](quiclab/config/schema.py); server flag `--cc` — [qvideo/src/Server.cpp:38](qvideo/src/Server.cpp)
- mvfst (the vendored build) also has `StaticCwnd` and `None`. There is **no BBR3/BBRv3 type**. `Bbr2` is a BBRv2-style controller: states Startup, Drain, ProbeBw_Down/Cruise/Refill/Up; startup pacing gain 2.885; ProbeBW up gain 1.25 — [qvideo/build/_deps/mvfst-src/quic/QuicConstants.cpp:17-57](qvideo/build/_deps/mvfst-src/quic/QuicConstants.cpp); [.../congestion_control/Bbr2.h:24-30](qvideo/build/_deps/mvfst-src/quic/congestion_control/Bbr2.h); [Bbr2.cpp:27-37](qvideo/build/_deps/mvfst-src/quic/congestion_control/Bbr2.cpp). The sender already logs BBR2 phase names — [qvideo/src/Server.cpp:131-146](qvideo/src/Server.cpp)
- Runs have used **only bbr (827 usable runs) and copa (102)**. BBRv2, CUBIC and mixed controllers are "parked, never planned in detail" — [S1-scenarios.md:773-774, 898](reports/paper-v1-2026-11-27/S1-scenarios.md)
- The cross-traffic TCP flows (iperf3) use kernel CC `cubic|reno|bbr` — [quiclab/config/scenario.py:157-162](quiclab/config/scenario.py)

**ABR / adaptation**
- There is no client ABR: every client keeps one rendition. The optional **sender-side CC-driven rate scaling** sets video rate = min(nominal, adapt_x x CC estimate) (BBR bw estimate; Copa cwnd/srtt), with a floor of adapt_floor x nominal. It is continuous frame-size scaling, not rendition switching. Off by default (`adapt_x=0`) — [qvideo/src/Server.cpp:55-58, 517-521, 611](qvideo/src/Server.cpp); [schema.py:103-106](quiclab/config/schema.py)
- When it was run ("adapt on"), it used adapt_x=0.85 and floor 0.3, in 64 usable runs (K5 A1/G1/P1) — [scripts/k5_suite.py:8-11, 39](scripts/k5_suite.py); [S1-scenarios.md:731-732](reports/paper-v1-2026-11-27/S1-scenarios.md)

**Operating point / sizing (EXISTS)**
- Each bottleneck egress is sized as C_e = D_e/(s·U) with background BG_e = D_e(1-s)/s. Here D_e = sum of client rates x 1.03, s = video share and U = calm load — [scripts/v3_suite.py:14-18, 44](scripts/v3_suite.py)
- Points: DEF (s 0.30, U 0.50) is the default; EXT (0.30, 0.70); HS50 (0.50, 0.50); HS70 (0.50, 0.70). v3's default was s 0.30 / U 0.70. Values also run: s 0.10/0.65; U 0.85 (calm only) and 0.8 (TEACUP) — [scripts/v4_suite.py:40](scripts/v4_suite.py); [scripts/v3_suite.py:43, 88-92](scripts/v3_suite.py); [S1-scenarios.md:742-755](reports/paper-v1-2026-11-27/S1-scenarios.md)
- Constraints: every shaped link ≤ 100 Mb/s; total through router egresses ≤ 300 Mb/s; any one instrumented flow ≤ 15 % of its bottleneck (25 % allowed at s ≥ 0.5 and in the literature blocks) — [scripts/v3_suite.py:51-52](scripts/v3_suite.py); [reports/v4-suite/spec.md:27-29](reports/v4-suite/spec.md)

**RTTs / delays (EXISTS)**
- Feed pub→first router: 5 ms each way at 1000 Mb/s. One-way access delays: the narrow set (5, 7.5, 12.5, 20 ms) is the default; the wide set is (5, 15, 30, 45) ms — [scripts/v3_suite.py:56-58](scripts/v3_suite.py). Default base RTT set 20/25/35/50 ms (893 usable runs) — [S1-scenarios.md:733](reports/paper-v1-2026-11-27/S1-scenarios.md)
- RTT sets also run: x0.5 (15-30 ms), x4 (50-170 ms), wide (20-100 ms), LEAF16W (20-200 ms), TEACUP (100 ms), FB-LAG (up to ~425 ms) — [S1-scenarios.md:734-741](reports/paper-v1-2026-11-27/S1-scenarios.md)
- sub-ctrl control client (2500 kb/s, 50 Mb/s, 20 ms link) sits on its own egress in every topology — [scripts/v3_suite.py:59](scripts/v3_suite.py); [docs/scenario-catalog.md:10](docs/scenario-catalog.md)

**Queues / AQMs**
- Schema AqmKind: `dualpi2, red, pie, fq_codel, codel, cake, pfifo`. Other knobs: `queue_limit_packets`, `queue_limit_bdp` (exists, "no scenario sets it"), RED min/max bytes, `ecn`, per-egress overrides — [quiclab/config/scenario.py:35-83](quiclab/config/scenario.py); [schema.py:46-55](quiclab/config/schema.py)
- Suite queue rule: pfifo limit = max(20 pkts, 50 ms x C) ("1 BDP"); CoDel/PIE/fq_codel use the kernel default limits with ECN off; RED min 15 ms, max 45 ms, limit 150 ms, ECN off; CAKE `unlimited besteffort`. Any other name, **dualpi2 included, raises ValueError in the planner** — [scripts/v3_suite.py:49-50, 384-396](scripts/v3_suite.py)
- The pfifo depth has been varied: 25/50/100/200/300 ms (M1 q100/q300, M4 RTT cells) and TEACUP 0.5/1/2 BDP — [scripts/v3_suite.py:868-873](scripts/v3_suite.py); [reports/v4-suite/spec.md:84](reports/v4-suite/spec.md)
- Usable runs per queue (families total): pfifo is the majority. CoDel is broad. PIE/RED/fq_codel are moderate. CAKE appears only in S-BURST (7 runs). `mixab` (pfifo + fq_codel per leaf) has 2 runs — [S1-scenarios.md:624-695, 899](reports/paper-v1-2026-11-27/S1-scenarios.md)
- Kernel AQM params (codel target 5 ms / interval 100 ms; pie target 15 ms) — [docs/scenario-catalog.md:505-512](docs/scenario-catalog.md)

**Jitter / loss / link events (EXISTS)**
- Per-direction netem: `delay_ms`, `jitter_ms`, `jitter_distribution` (uniform/normal/pareto/paretonormal), `jitter_keep_order` (prevents netem reordering), `loss_pct` — [quiclab/config/schema.py:202-227](quiclab/config/schema.py)
- Live link events change bandwidth/delay/jitter/loss in place with `tc change` (queues survive). An AQM swap is also a live event — [quiclab/config/scenario.py:110-147](quiclab/config/scenario.py)
- Jitter levels run: forward access 2/5/10 ms (T2, normal, order kept); 5/10/20 ms (J1 old); reverse 5/10/20 ms (M3/M12) — [scripts/v4_suite.py:75](scripts/v4_suite.py); [reports/paper-v1-2026-11-27/R-detection.md:91-104](reports/paper-v1-2026-11-27/R-detection.md)
- Loss: random loss of 0.5/1/2 % for 10 s on one client access link at a time (N-LOSS / NEG-LOSSH) — [scripts/v3_suite.py:68](scripts/v3_suite.py); [reports/v3-suite/spec.md:179](reports/v3-suite/spec.md)

**Background modes (EXISTS)**
- BG-CBR (default): Poisson UDP flows of 2.5 Mb/s, n = max(4, BG/2.5). BG-BURSTY: PPBP (Hurst 0.8, 2 Mb/s bursts, mean 0.5 s). BG-MIX: 50 % TCP (half cubic / half bbr), 30 % on/off TCP (2 s/2 s), 20 % CBR — [scripts/v3_suite.py:424-463, 47, 69-76](scripts/v3_suite.py)
- BG-ONOFF: n = max(4, BG/2.5) UDP sources, exponential on/off with mean 1 s, at twice the mean rate while on — [reports/v4-suite/spec.md:90-92](reports/v4-suite/spec.md); [scripts/v4_suite.py:59](scripts/v4_suite.py)
- Usable runs: cbr 835, bursty 62, mix 16, onoff 10, none 6 — [S1-scenarios.md:775-779](reports/paper-v1-2026-11-27/S1-scenarios.md)

**Stimulus generators (EXISTS)**
- surge: extra CBR at (u-U)·C_e on the target's background path, on for d. ramp: linear 5 s up (0.5 s steps), hold 5 s. tcp: n ∈ {2,4} iperf3 flows, cubic/bbr. join: ASV (aggregate synchronized video), 15 s up / 15 s hold / 10 s down. capdrop: capacity set to U·C_e/u. revburst: UDP on the ACK path. loss — [reports/v3-suite/spec.md:166-180](reports/v3-suite/spec.md)
- v4 adds persist (surge held 30/60/120 s), shorttcp (salvos of 10 cubic flows, Pareto mean 500 kB, plus an RFC 8867 variant), pause (one client stops receiving for 5 or 20 s), and cold (surge already on at t=0, 45 s run) — [reports/v4-suite/spec.md:94-103](reports/v4-suite/spec.md); [scripts/v4_suite.py:52-58](scripts/v4_suite.py)
- Grids: u3 = {1.05, 1.15, 1.3}; d3 = {2, 5, 10} s; warm-up 15 s, gaps U(10, 15) s, tail 10 s — [scripts/v3_suite.py:53-54](scripts/v3_suite.py)

### Inferences
- BBRv2 can be selected in mvfst today by setting `cc_algo: bbr2` in the topology publisher (via the suite `opts={"cc": ...}`, as Copa does). It has never been run, so a gate/smoke check would be needed. BBRv3 in the testbed would need a new mvfst controller (NEEDS IMPL). The only BBRv3-like code in the project is picoquic's `bbr` in the ns-3 simulation.
- A "rendition-switching ABR on/off" factor is NEEDS IMPL. The closest existing factor is adapt on/off (sender-side scaling).
- dualpi2/L4S: KNOB ONLY in the schema. The planner `queue()` would need a case, and ECN would have to be enabled end to end.

### Gaps
- I did not verify which kernel default limit CoDel/PIE/fq_codel actually got in each run, or whether dualpi2 is available on the host kernel.
- I did not check whether `bbr2modular` builds and runs in the current qvideo binary.

## 2. Topologies

### Takeaway
The v3/v4 suites define about 14 named topologies, from a single bottleneck (T-BASE) through 2- and 3-level trees (T-SPLIT4(L), T-TREE16), parallel leaves (T-PARk), uneven leaves (T-UNEVEN(L)), a router chain (T-CHAIN3), literature shapes (T-HAYES, T-TEACUP, SB/NSB) and an ACK-path bottleneck (T-REV). Client count scales in T-LEAFn (4-40), T-SPLITn (n per leaf), T-PARk (k leaves) and T-PAR4x8. In emulation it is capped by the 100 Mb/s per-link and 300 Mb/s total limits, and in practice at about 40 clients.

### Cited Findings
| topology | structure | leaves x clients | scalable? | source |
|---|---|---|---|---|
| T-BASE | pub - router -[main]- switch - 4 clients (std 1000/2500/2500/5000 or low 500/1000/1000/2500); at DEF C=75.5, BG=26.4 Mb/s | 1 x 4 | clients via rates only | [reports/v3-suite/spec.md:104-122](reports/v3-suite/spec.md); [v4 spec:46](reports/v4-suite/spec.md) |
| T-ACCESS | T-BASE plus one access router per client (25 Mb/s access egress, used for private capdrops) | 1 x 4 | no | [v3 spec:124-125](reports/v3-suite/spec.md); [scripts/v3_suite.py:61](scripts/v3_suite.py) |
| T-SPLIT4 | pub - r1 -[up]- r2 -[a]/[b]- 2 x 4 clients (std set; 1000,1000,2500,5000 per leaf); EXT only; variants noroot (up unshaped), mixab | 2 x 4 | no | [v3 spec:127-140](reports/v3-suite/spec.md); [v4 spec:37](reports/v4-suite/spec.md) |
| T-SPLIT4L | T-SPLIT4 with low set 500/1000/1000/2500 per leaf; DEF leaf C/BG 34.3/12.0, up 68.7/24.0 | 2 x 4 | no | [v4 spec:41-49](reports/v4-suite/spec.md) |
| T-SPLITn | T-SPLIT4 shape, two leaves of n x 500 kb/s; n ∈ {8, 12}, EXT | 2 x n | **yes (n)** | [v4 spec:70](reports/v4-suite/spec.md) |
| T-PARk | pub - r1 -(unshaped)- r2 -[leaf 1..k]-, 4 low-set clients per leaf, no shared bottleneck; k ∈ {2,4,6}; T-PAR4x8 = 8 clients per leaf | k x 4 (or 4 x 8) | **yes (k, per-leaf n)** | [v4 spec:53-55](reports/v4-suite/spec.md) |
| T-LEAFn | T-BASE shape, n identical 500 kb/s clients, EXT, C = n x 2.452 Mb/s; n ∈ {4,8,16,24,32,40}; run: 4/8/16/24/40 | 1 x n | **yes (n ≤ 40)** | [v4 spec:57-66](reports/v4-suite/spec.md); [scripts/v4_suite.py:42-44](scripts/v4_suite.py); [S1-scenarios.md:712-718, 756-761](reports/paper-v1-2026-11-27/S1-scenarios.md) |
| T-LEAF16W | T-LEAFn n=16 with one-way delays 5..95 ms (RTT 20-200 ms) | 1 x 16 | no | [v4 spec:66](reports/v4-suite/spec.md); [scripts/v4_suite.py:45](scripts/v4_suite.py) |
| T-TREE16 | pub - rr -[root]- r0 -[X]/[Y]- r1/r2 -[A,B]/[C,D]-; 4 low-set clients per leaf; 3 shaped levels; EXT only | 4 x 4 | no | [v3 spec:142-149](reports/v3-suite/spec.md) |
| T-UNEVEN | r1-r2 unshaped; leaves A/B/C of 2/5/9 clients (std mix) | 3 x 2/5/9 | no | [v3 spec:151-158](reports/v3-suite/spec.md) |
| T-UNEVENL | T-UNEVEN with the low set; DEF C = 24.0/37.8/68.7 | 3 x 2/5/9 | no | [v4 spec:49](reports/v4-suite/spec.md) |
| T-CHAIN3 | pub - r1 - r2 - r3 - switch - 4 clients; exactly one of the 3 hops shaped (first/mid/last), the others unshaped 1000 Mb/s | 1 x 4, 3 routers in series | no | [scripts/v4_suite.py:83-87](scripts/v4_suite.py); [S1-scenarios.md:789-791](reports/paper-v1-2026-11-27/S1-scenarios.md) |
| T-TEACUP | T-SPLIT4L shape, uniform 100 ms base RTT; leaf C 21.5, up = 2.5 x leaf (53.6); calm 0.80; pfifo 0.5/1/2 BDP; variant rev (ACK path 10 Mb/s at 90 % UDP) | 2 x 4 | no | [v4 spec:82-84](reports/v4-suite/spec.md); [scripts/v4_suite.py:48-50](scripts/v4_suite.py) |
| T-HAYES | 4 groups x 2 clients through 4 stages of parallel links (L12/L34, L13/L24, L14/L23, L1234); 7 candidate bottlenecks; s 0.20, U 0.50; forced per-subscriber `path` | 4 groups x 2 (8 clients) | no | [v4 spec:72-80](reports/v4-suite/spec.md); [schema.py:128-132](quiclab/config/schema.py) |
| T-REV | T-BASE with r0 in front; reverse (ACK) target r1→r0 at 10 Mb/s | 1 x 4 | no | [v3 spec:160-161](reports/v3-suite/spec.md); [scripts/v3_suite.py:62](scripts/v3_suite.py) |
| SB / NSB | SB = the 8 clients of T-PAR2 behind one link; NSB = T-PAR2 | 1 x 8 vs 2 x 4 | no | [v4 spec:123](reports/v4-suite/spec.md) |

- Usable runs per shape (measured): T-BASE 515, T-SPLIT4L 151, T-PARk 89, T-ACCESS 41, T-SPLIT4 41, T-UNEVENL 19, T-CHAIN3 18, T-UNEVEN 12, T-TREE16 11, T-REV 9, T-SPLITn 9, T-TEACUP 8, T-HAYES 6 — [S1-scenarios.md:785-805](reports/paper-v1-2026-11-27/S1-scenarios.md)
- Clients per run that have been run: 4 (550 runs), 8 (238), 16 (122), 24 (11), 32 (2), 40 (6). The largest testbed run has 40 clients — [S1-scenarios.md:756-761](reports/paper-v1-2026-11-27/S1-scenarios.md)
- T-TREE16 and T-SPLIT4 do not fit at DEF (100 Mb/s cap) and exist only at EXT — [reports/v4-suite/spec.md:37](reports/v4-suite/spec.md); [S1-scenarios.md:895](reports/paper-v1-2026-11-27/S1-scenarios.md)
- "Move" churn (a client keeps its identity behind another leaf) is not possible: a host stays behind its switch — [S1-scenarios.md:893](reports/paper-v1-2026-11-27/S1-scenarios.md); [scripts/v4_suite.py:735](scripts/v4_suite.py)

### Inferences
- In emulation, scaling client count is cheapest with T-LEAFn / T-SPLITn / T-PARk using 500 kb/s clients. Going above ~40 clients would hit the 100 Mb/s shaped-link cap (T-LEAF40 is already 98.1 Mb/s at EXT) unless the constraint or the rates change. Larger groups belong in the ns-3 simulation (100/300/1000 clients).
- Generic T-TREEn deeper or wider than T-TREE16, and arbitrary DAG shapes beyond T-HAYES, would need new builder code in `v4_suite.py` (NEEDS IMPL), though the schema supports arbitrary wiring and per-client forced paths.

### Gaps
- The v4 smoke `nmax.json` result was not found by the sim notes. The existence of the n40 cells suggests n_max = 40, but I did not open the smoke report — [reports/sim-paper-setup/README.md:39](reports/sim-paper-setup/README.md)

## 3. Event families

### Takeaway
About 30 event families exist, all built from the surge/ramp/tcp/join/capdrop/revburst/loss/persist/shorttcp/pause/cold stimuli. Most are **shared** (the stimulus sits on a router egress that ≥ 2 clients share). The only private congestion is A-MIXED's and NEG-PRIV's access capdrops, plus per-client loss/pause. FB-*, SB-NSB nsb and H-CONC f100 congest all leaves at the same instant ("together" runs, a stated limitation).

### Cited Findings
Durations are approximate emulated seconds from the specs. Shared/private status comes from the stimulus target.
| family (code) | definition | ~duration s | shared vs private | source |
|---|---|---|---|---|
| CALM | no events | 120 (NEG-CALM 600) | none | [v3 spec:187](reports/v3-suite/spec.md); [v4 spec:131](reports/v4-suite/spec.md) |
| sburst (S-BURST) | surge on main, u3 x d3, each cell twice (18 events) | 350 | shared (1 leaf) | [v3 spec:188](reports/v3-suite/spec.md) |
| sramp (S-RAMP) | ramp on main, u3, 3 times each (9) | 230 | shared | [v3 spec:189](reports/v3-suite/spec.md) |
| stcp (S-TCP) | 2/4 greedy TCP (cubic/bbr), d 5/10, twice (16) | 345 | shared | [v3 spec:190](reports/v3-suite/spec.md) |
| sjoin (S-JOIN) | ASV "viewer join" ramp, u 1.05/1.15, twice (4) | 235 | shared | [v3 spec:191](reports/v3-suite/spec.md) |
| sstress (S-STRESS) | u 2.0 x d 2/5; u 1.3/2.0 x d 0.2/0.5 (16) | 280 | shared | [v3 spec:200](reports/v3-suite/spec.md) |
| ssparse (S-SPARSE) | 9 surges, gaps 45-75 s | 620 | shared | [v3 spec:201](reports/v3-suite/spec.md) |
| sdense (S-DENSE) | surge u3 x d=2, 60 events, gaps 2-4 s | 300 | shared | [v4 spec:136](reports/v4-suite/spec.md) |
| smild (S-MILD) | on/off overload: on U(1,4) s (15 % U(10,20) s), off U(5,20) s, one level per run u ∈ {1.05,1.10,1.15} | 330 | shared | [v4 spec:137](reports/v4-suite/spec.md); [scripts/v4_suite.py:73](scripts/v4_suite.py) |
| spersist (S-PERSIST) | persist d ∈ {30,60,120} x u ∈ {1.1,1.3}, 30 s calm between | 600 | shared | [v4 spec:126](reports/v4-suite/spec.md) |
| sshort (S-SHORT / RFC) | shorttcp salvos on main, u3, d 10 s, 3 times each; RFC 8867 variant 10 flows 30-50 kB | 350 / 300 | shared | [v4 spec:134](reports/v4-suite/spec.md); [scripts/v4_suite.py:52-57](scripts/v4_suite.py) |
| spause (S-PAUSE) | S-BURST plus 6 client pauses (5/20 s) | 400 | private (no load change) | [v4 spec:135](reports/v4-suite/spec.md) |
| D-CLEAN | no background for 60 s, then background; S-BURST plan from 90 s | 420 | shared | [v4 spec:139](reports/v4-suite/spec.md) |
| nloss (N-LOSS) / NEG-LOSSH | 0.5/1/2 % loss for 10 s, one client at a time | 220 / 300 | private, non-congestive | [v3 spec:179](reports/v3-suite/spec.md); [v4 spec:133](reports/v4-suite/spec.md) |
| rrev (R-REV) / R-REVASYM | 9 forward surges + 9 ACK-path revbursts; asym variant | 320 | shared fwd / ACK-path | [v3 spec:198](reports/v3-suite/spec.md); [v4 spec:138](reports/v4-suite/spec.md) |
| hhier (H-HIER / HIERL) | single targets up/a/b u3 x d3 (27) + combos a+b simultaneous, a+b with b +0.5 s, a+b with b +2 s, a+up (24); 51 events | 950 | shared; up = all 8, leaf = 4 | [v3 spec:192](reports/v3-suite/spec.md); [v4 spec:110](reports/v4-suite/spec.md) |
| hdepth (H-DEPTH) | T-TREE16 cells A,B,C,D,X,Y,root,A+C, u {1.15,1.3} x d3 (48) | 900 | shared, 3 levels | [v3 spec:193](reports/v3-suite/spec.md) |
| hindep (H-INDEP / L) | independent exponential timing (mean 15 s, min 5 s) per target up/a/b; overlaps allowed | 600 | shared | [v3 spec:194](reports/v3-suite/spec.md) |
| huneven (H-UNEVEN / L) | same independent timing on leaves A/B/C (2/5/9) | 600 | shared | [v3 spec:195](reports/v3-suite/spec.md) |
| amixed (A-MIXED) | 9 shared surges on main + 12 private access capdrops (u 1.3, d3); sub-d joins at 60 s | 410 | **shared + private** | [v3 spec:196](reports/v3-suite/spec.md) |
| NEG-PRIV | private capdrops only (24) | 410 | **private only** | [v4 spec:132](reports/v4-suite/spec.md) |
| llong (L-LONG / LONG2) | surge on up/a/b, u {1.15,1.3} x d {10,30} (12 / 24 events) | 415 / 830 | shared | [v3 spec:197](reports/v3-suite/spec.md); [v4 spec:113](reports/v4-suite/spec.md) |
| hshift (H-SHIFT) | 60 s phases, one target per phase (a, up, b, a+b, ...), surges u {1.15,1.3}, d 5 s every 10-15 s; variant sustained (40 s persist per phase) | 650 | shared, moving | [v4 spec:125](reports/v4-suite/spec.md) |
| hchurn (H-CHURN) | H-INDEPL timing; per leaf one client stays, one joins at 120 s, one leaves at 450 s, one leaves at 300 s and rejoins at 600 s | 900 | shared | [v4 spec:127](reports/v4-suite/spec.md) |
| hconc (H-CONC) | T-PAR2, 40 surges (u {1.15,1.3}, d {5,10}); fraction f ∈ {0, .25, .5, 1} hit both leaves at once | 600 | shared per leaf; f100 = "together" | [v4 spec:128](reports/v4-suite/spec.md) |
| hsparse (H-SPARSE) | up/a/b, u {1.05,1.15} x d {5,10} (12), gaps 45-75 s | 900 | shared | [v4 spec:129](reports/v4-suite/spec.md) |
| hjoin (H-JOIN) | join stimulus in the hierarchy (N7) | — | shared | [v4 spec:186](reports/v4-suite/spec.md) |
| gsize / gsize2 (G-SIZE) | S-BURST plan on T-LEAFn / T-LEAF16W; up/a/b u3 x d3 on T-SPLITn | 350 / 520 | shared | [v4 spec:114-115](reports/v4-suite/spec.md) |
| ppar (P-PAR) | H-INDEP timing per leaf on T-PARk | 600 | shared per leaf | [v4 spec:116](reports/v4-suite/spec.md) |
| fb* (FB-LOAD/CROSS/LAG/SCALE/COLD) | persist 30 s on **all leaves at once**, 30 s calm; levels 1.0-2.5 or 1.1/1.2; BG-BURSTY; COLD = 45 s run | 750/520/520/520/45 | shared, all leaves together | [v4 spec:117-121](reports/v4-suite/spec.md) |
| HY-COMBO (+cap) | each of the 7 T-HAYES links surged (28) | 520 | shared, overlapping sets | [v4 spec:121](reports/v4-suite/spec.md) |
| HY-TB | surge a/b/up on T-TEACUP, BG-ONOFF | 600 | shared | [v4 spec:122](reports/v4-suite/spec.md) |
| SB-NSB | 18 surges; NSB hits both leaves at once | 350 | shared; NSB together | [v4 spec:123](reports/v4-suite/spec.md) |

- Measured timing: share of stimulus windows that overlap a window on another link: hhier 0.64, hindep 0.70, huneven 0.73, hconc 0.52, hshift 0.34, hdepth 0.22, amixed/llong/hayes/teacup 0.00, fb* 1.00 — [S1-scenarios.md:811-882](reports/paper-v1-2026-11-27/S1-scenarios.md); [S1/s1-part2d-timing.csv](reports/paper-v1-2026-11-27/S1/s1-part2d-timing.csv)
- Known holes: shared + private congestion **in the same instant** on T-ACCESS. The generator `scripts/v3_access_pairs.py` is prepared (9 runs, ~1.7 h) but was never run, and existing A-MIXED runs have n=0 such cases. The held-out set N1-N5 (hindep, huneven, n3cross, n4trace LTE traces, n5churn; seeds 101-105) was never run. CAKE has no grouping runs — [S1-scenarios.md:887-901](reports/paper-v1-2026-11-27/S1-scenarios.md)
- "Together" runs (fb*, SB-NSB nsb, H-CONC f100): every leaf is congested in every planned episode and no upstream is shaped. They are kept apart as a stated limitation — [S1-scenarios.md:934-936](reports/paper-v1-2026-11-27/S1-scenarios.md)

### Inferences
- Truly private per-client congestion only exists on T-ACCESS (capdrops). Any matrix factor "shared vs private" beyond A-MIXED/NEG-PRIV needs T-ACCESS-style access routers on the other topologies (NEEDS IMPL in the builder; the schema already supports it).
- Older-catalog families (K1-K6/M/N stag campaigns, e.g. trace, part105, revcross) exist but pre-date v3 and use load 0.65 without background.

### Gaps
- I did not open `plan_type4` for the exact H-JOIN and NEG-* event counts.

## 4. Run duration and wall cost

### Takeaway
A run lasts its emulated duration (45 s to ~1270 s) plus about 10 % overhead, and runs serially. A ~10 h campaign holds ~76-83 runs. Disk is 0.08-0.8 GB per run.

### Cited Findings
- Durations are emulated seconds. The old catalog states wall clock ≈ 1.04-1.2 x emulated — [docs/scenario-catalog.md:597](docs/scenario-catalog.md)
- K6 campaign: 76 runs, 9.87 h planned emulated. The run-folder mtimes span 10.86 h, so wall/emulated ≈ 1.10 (measured now from `.runs/2026-11-27_0036_v4-K6/run.log` "== name (N s)" lines and folder mtimes). K7: 83 runs, 8.68 h planned, span 9.53 h — measured from `.runs/2026-12-01_0527_v4-K7/run.log`
- Planned budgets: v3 20.5 emulated h — [scripts/v3_suite.py:78](scripts/v3_suite.py); v4 K1 23.7, K2 23.9, K3 21.1 h — [scripts/v4_suite.py:79](scripts/v4_suite.py); K5 ~21 h — [scripts/k5_suite.py:100](scripts/k5_suite.py); K7 ~9 h — [scripts/k7_suite.py:66](scripts/k7_suite.py). Per-block hours in v4 (e.g. A4 H-HIERL 20 runs 5.3 h; A2 S-BURST 30 runs 2.9 h; G1 30 runs 2.9 h) — [reports/v4-suite/spec.md:150-200](reports/v4-suite/spec.md)
- Each campaign starts with a gate block (one CALM per topology plus new stimuli) and stops automatically on failure — [reports/v4-suite/spec.md:209-212](reports/v4-suite/spec.md)
- Disk per run (measured du): calm T-BASE 82 MB; H-SHIFT T-SPLIT4L 772 MB — `.runs/2026-12-01_0527_v4-K7/`
- Total corpus: 1057 run folders, 929 usable, 383 campaign cells. 274 of the 383 cells have fewer than 3 usable runs — [S1-scenarios.md:9-22, 903-905](reports/paper-v1-2026-11-27/S1-scenarios.md)

### Inferences
- Rule of thumb for planning: wall hours ≈ 1.1 x sum(emulated durations) + gate. Typical cells: S-BURST 350 s ≈ 6.5 min wall; H-HIERL 950 s ≈ 17.5 min; 600 s families ≈ 11 min.
- User rules apply: the user starts campaigns, and disk checks (warn below 50 GB, no run below 20 GB) are needed (memory notes).

### Gaps
- There is no per-run wall log of start/end. The overhead estimate comes from folder mtimes, so per-run setup/teardown cost is approximate.

## 5. Simulation (ns-3)

### Takeaway
The ns-3.48 simulation runs real picoquic (`bbr1` = BBRv1) with the same video/sender code, plan code, detector and truths. Stage C has 100/300/1000 clients on L10/L50/L100/uneven trees and T4/T3u, uses pfifo and CoDel only (pfifo only at 1000), and supports only surge stimuli. A 1000-client 600 s run costs 2.2-2.8 h to simulate plus 2.5 h to score.

### Cited Findings
- picoquic CCs available at the pinned commit: `newreno` (default), `cubic`, `dcubic`, `fast`, `bbr` (BBRv3-like), `bbr1` (BBRv1), `prague`, `c4` — [simulation/quic/third_party/picoquic/picoquic/*.c `_ID` defines: cubic.c:572-573, bbr1.c:1357, bbr.c:2493, newreno.c:313, c4.c:1359, fastcc.c:336, prague.c:528](simulation/quic/third_party/picoquic/picoquic/); default — [picoquic.h:1881](simulation/quic/third_party/picoquic/picoquic/picoquic.h)
- Stage C uses `bbr1`. `bbr` (BBRv3-like) was tried first and dropped because it re-enters startup after every surge (12-60 re-entries per client; startup 38-77 % of calm time). `cc` accepts "alg[:option]" — [simulation/quic/README.md:106](simulation/quic/README.md); [simulation/quic/quicsimq/video_quic.h:56, 631-639](simulation/quic/quicsimq/video_quic.h)
- Largest model difference: under app-limited video the bbr1 bandwidth estimate is almost frozen (1-22 distinct values vs 222-953 on the testbed), so the sender hardly backs off. Delay, harm and FA are not to be taken from the sim — [reports/sim-paper-setup/README.md:66-67, 138-140](reports/sim-paper-setup/README.md)
- Same as the testbed: video model, sender queue (1000 ms), sizing rule, background generators, the surge grids u3/d3, access delays, pfifo limit max(20, C x 50 ms) — [reports/sim-paper-setup/README.md:42-57](reports/sim-paper-setup/README.md)
- **Only surges are modelled.** Salvos, pauses, TCP background, jitter, loss and delay changes are refused by `plan.py` — [reports/sim-paper-setup/README.md:52](reports/sim-paper-setup/README.md)
- Queues: ns-3 Fifo / CoDel (5/100 ms) / PIE (15 ms) / RED (unused). Stage C uses pfifo + CoDel; C3-C5 pfifo only. Stage C client rates are 500/1000 kb/s alternating — [reports/sim-paper-setup/README.md:73-75](reports/sim-paper-setup/README.md)
- Layouts: C1-C4 = one upstream r1→r2 plus per-leaf egresses; L10/L50/L100 or uneven 2-200. C5 = T4 (4 x 250) and T3u (280/330/390), leaf-only congestion, single-leaf share ~0.85. No client has a private bottleneck. Runs are 600 s (C5 840-1200 s), 2 seeds — [reports/sim-paper-setup/README.md:78-81, 161-177](reports/sim-paper-setup/README.md)
- Cost (3 in parallel): 100 clients 600 s: 0.14-0.28 h sim + 0.25-0.56 h scoring, ~5 GB. 300 clients: 0.47-0.68 h + 1.5-2.5 h, 12-18 GB, GT-Q peak 28-36 GB RAM. 1000 clients: 2.2-2.8 h + 2.5-2.7 h, 14.5 GB. C5 1000 x 1200 s: 3.4-3.8 h, 25.8 GB. 10 000 clients is judged not practical (disk, ≥ 20 h, scoring memory) — [reports/sim-paper-setup/README.md:193-214](reports/sim-paper-setup/README.md)
- Agreement with emulation (B2, 22 scenarios): GT3 precision/recall agree. Delay p50 (108 vs 161 ms), onset spread and calm F1 do not — [reports/sim-paper-setup/README.md:110-136](reports/sim-paper-setup/README.md)

### Inferences
- To add a CC factor in the sim, only the `--cc` string needs to change (picoquic `bbr`, `cubic`, `prague`, ...). Each new CC needs a B2-style agreement check before use, and none of them is mvfst's code.

### Gaps
- I did not verify whether PIE or RED ever ran in the stage C sim, or the gate status of the "byte-identical regeneration" of stageB2 (README says "Not done yet" as of 2026-11-20).

## 6. Prior factor-effect findings

### Takeaway
In matched-pair analysis, the large effects come from **fq_codel** (grouping collapses, FA up), **PIE** (onset recall down), **event family** (sjoin/hjoin, llong2, hindep, hchurn hurt onset recall), **forward jitter** (delay up 2.6-5x), **video share s=0.65** and **rate per client** (bw4x8/12), and **H-CONC f100** (grouping exact 0). CC (BBR vs Copa), GOP, I/P, chain position, queue depth and stagger matter little. A large sender queue (≥ 1000 ms, or adaptation on) turns onset detections into "alarm already on".

### Cited Findings
- AQM vs pfifo (123 matched groups): PIE onset R 0.725 (Δ-0.229). fq_codel: alarm-on R Δ-0.080, P(C) Δ-0.082, ton50 +112 ms, FA/h +11.9, grouping F1 0.761 (Δ-0.238), exact 0.143 (Δ-0.833). CoDel and RED are about neutral — [reports/paper-v1-2026-11-27/R/factor-effects.md:5-13](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Copa vs BBR (57 groups): all |Δ| below threshold (ton50 +19 ms) — [factor-effects.md:15-20](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Sender queue/adaptation: b0-off / b600-off onset R 0.915/0.922 vs b1000-on 0.651, b3000 ~0.66. FA is small — [factor-effects.md:22-31](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Base RTT: rttx4 ton50 +121 ms; rttx05 FA +4.9/h — [factor-effects.md:33-40](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Jitter: forward jitter delays detection strongly (jit2 +48, jit5 +253, jit10 +620 ms ton50). Reverse jitter barely changes delay — [factor-effects.md:42-51](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Background: bgbursty onset R Δ-0.117 and FA +1.18/h; bgmix FA +1.78/h — [factor-effects.md:53-59](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Per-client bitrate: bw4x12 onset R Δ-0.106, alarm-on Δ-0.063; bw4x8 Δ-0.054/-0.068; ton50 +106-170 ms — [factor-effects.md:61-68](reports/paper-v1-2026-11-27/R/factor-effects.md)
- fps15: alarm-on Δ-0.055, ton50 +120 ms; fps60 neutral — [factor-effects.md:70-76](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Queue limit q100/q300: onset R up (+0.05); GOP 500 vs 2000: neutral; I/P: only ip8 ton50 +41 ms; chain position: neutral; stagger and sparse: neutral — [factor-effects.md:78-130, 167-187](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Clients per bottleneck n: onset R rises with n (n4 0.887 → n16+ ≈ 1.0) — [factor-effects.md:132-140](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Mild overload u105→u115: FA falls 10.7→4.7/h — [factor-effects.md:142-148](reports/paper-v1-2026-11-27/R/factor-effects.md)
- H-CONC f100: grouping F1 0.667, exact 0.000 (f0-f50 all 1.0) — [factor-effects.md:158-165](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Video share in S-BURST: s065 onset R 0.809 (Δ-0.170), alarm-on Δ-0.146, ton50 +370 ms; hs50/hs70 ton50 +51/+185 ms — [factor-effects.md:103-109, 202-208](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Event family vs sburst: sjoin onset R 0.006 and FA 60/h; hjoin 0.020; llong2 0.449; hindep 0.772 (Δ-0.169); hchurn 0.807 (grouping exact 0.25); sramp Δ-0.056 (FA +3.8); stcp ton50 +183 ms; hshift Δ-0.051 — [factor-effects.md:220-236](reports/paper-v1-2026-11-27/R/factor-effects.md)
- TEACUP BDP: bdp05→bdp1 grouping F1 0.720→0.933, exact 0.25→0.75; bdp2 ton50 +145 ms. TEACUP overall onset R ~0.55 — [factor-effects.md:238-244, 264](reports/paper-v1-2026-11-27/R/factor-effects.md)
- Marginals (confounded): FQ-CoDel F1 0.759 / exact 0.161; PIE onset R 0.727; T-TEACUP worst (onset R 0.552) — [factor-effects.md:246-309](reports/paper-v1-2026-11-27/R/factor-effects.md)
- **Sender queue (R-DET §4):** share of GT-L episodes detected as "onset": bbr-b0-off 0.904, b600-off 0.917, b1000-off 0.999 (FEW, 2 runs), b1000-on 0.759, b3000-off 0.746, b3000-on 0.451. Copa is similar (b1000-off 0.573, b3000-on 0.427). onset + "on before" ≥ 0.997 everywhere. A large sender queue yields more GT-L episodes per window (2.2-2.4 for b3000-on vs 1.1 for b0/b600), and the later episodes start while the alarm is still on — [reports/paper-v1-2026-11-27/R-detection.md:111-141](reports/paper-v1-2026-11-27/R-detection.md)
- Weak spots: persistent overload gives onset 0.124 (one window splits into ~7.6 GT-L episodes). Random loss causes false starts through the loss term. fq_codel false starts happen when other flows are congested while the flow's own sub-queue stays below threshold — [R-detection.md:145-240](reports/paper-v1-2026-11-27/R-detection.md)
- Jitter detail: T2 forward 10 ms onset R 0.818, delay p50 644 ms vs 156 ms without jitter — [R-detection.md:91-109](reports/paper-v1-2026-11-27/R-detection.md)

### Inferences
- The factors worth a full crossing in a new matrix are AQM (pfifo / CoDel / PIE / fq_codel), event family, sender queue (b0/b600 vs b1000+/adapt), forward jitter, video share s, and per-client rate. Factors with near-zero effect (GOP, I/P, chain position, CC Copa vs BBR, stagger) could be held at their defaults.
- Many factor contrasts rest on only 2-5 matched groups (FEW). The new matrix should give the high-effect factors ≥ 3 seeds per cell.

### Gaps
- factor-effects.md uses "old" scoring settings in some places (the loss-window/floor detector edit of 2026-12-01 makes old scores "old detector" per memory). I did not check which detector version produced pcfg.csv.
