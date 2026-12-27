# Scenarios of the new campaign

> **Status, 26 December 2026.** Approved by the user: the sources (section 12), the ladder with 10 Mb/s on some large screens, keyframes of 4 x a normal frame (first 5 x, changed by the user the same day), RED at 30 / 100 ms, the topologies with the 10 Mb/s clients (section 3), the emulation scenarios (section 5), and the simulation (section 6). The code is in `experiments/emulation.py` and `experiments/simulation.py`, with the common parts in `experiments/parts.py`; `tests/unit/test_emulation_suite.py` and `test_simulation_suite.py` check it against this page.


**Use 26 emulation configurations and 6 simulation scenarios.** The 26 are 8 matched runs around one base story, 12 further stories, 5 controls with a known answer and 1 separate robustness case. With 10 repetitions for the matched runs and 5 for the rest, this is **170 runs and about 29 testbed hours** (run length plus 35 s). Small named scenario lists are normal in this field: the IETF test document for interactive media has eight basic cases ([RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.txt)), and its wireless companion groups correlated factors into categories instead of testing each one alone ([RFC 8869](https://www.rfc-editor.org/rfc/rfc8869.txt)). Stories show that a method works under realistic conditions, but they do not show which factor caused a result. That is why the queue, the keyframe timing and the controller are also tested in matched sets. The largest open risk is bitrate adaptation: when the video backs off, congestion can end by itself, above all behind CoDel, PIE, RED and fq_codel. A short pilot must settle this before the campaign. No design guarantees acceptance; this one answers the objections we could find in published critiques.

**How to read the evidence labels.** A link is a source whose relevant part was read and checked a second time; section 12 says how far each one can be used in the paper. **[own]** is our own measurement (pilot and audit runs, fixed video bitrates). **[A]** is an assumption.

**Changed on 26 December 2026 (user):** 12 congestions per run instead of 4, in three rounds, and at least 25 s between them instead of 17 s (section 4, the common clock). The emulation table names the links of the first round.

## 1. The total is 170 runs and 29 hours

| Block | Configurations | Repetitions | Runs | Hours |
|---|---|---|---|---|
| Matched sets around the base story (Q1-Q5, K1, C1, C2) | 8 | 10 | 80 | 13.7 |
| Other stories (S1-S12) | 12 | 5 | 60 | 10.6 |
| Known-answer controls (N1-N5) | 5 | 5 | 25 | 4.0 |
| Robustness, reported apart (R1) | 1 | 5 | 5 | 0.9 |
| **Emulation total** | **26** | | **170** | **29** |
| Simulation (SIM1-SIM6) | 6 | 10 | 60 | not known; needs a timing run |

Check: 8 + 12 + 5 + 1 = 26. The run length is 580 s, but 620 s for S2, 640 s for S7, 725 s for S5 and 360 s for N3. Runs that fail the health check and are recorded again come on top.

## 2. What was removed, changed and added

Compared with the old design, K8 ([experiment matrix](experiment-matrix.md)). K8 varied nine factors with 800,000 possible combinations and ran 137 designs.

### Removed

| Variable or level | In K8 | Why it is gone |
|---|---|---|
| Client count | 4, 8, 12, 16, 20 | Fixed at 16. Scale moves to the simulation |
| Free client bitrate | One fixed rate per client, 2-15 Mb/s | Replaced by the quality ladder |
| Runs without bitrate adaptation | All except 12 planned twins | Every client adapts now. Eight scenarios (Q1-Q5, S8, S11, N5) run again with fixed quality, suite `emulation-fixed` |
| BBRv2 and BBRv3 as two levels | Two of four controllers | One "BBR": BBRv3 (user, 26 December 2026) |
| Path delay above 100 ms, jitter with a standard deviation of 10 ms | Up to 150 ms; 10 ms | User's limit of 100 ms; one jitter level is enough |
| pfifo of 50 and 100 ms | Two sizes | Always 150 ms |
| Video share as a free factor | 30, 40, 50, 55 % | Follows from topology and capacity |
| Calm load of 70 and 80 % as levels | 60, 70, 80, 85 % | 60 % everywhere, except the mild loads in S6 and N1 |
| Background type as a factor | Constant, bursty, mixed, on/off | One calm mix for all runs |
| "Ramp" and "web" events | Two of five event kinds | Web transfers are now part of the calm traffic. No event grows slowly any more |
| Capacity computed per run | From demand, share and load, with a limit per flow | Fixed capacities per topology |

### Changed

| Variable | K8 | Now |
|---|---|---|
| Topology | LEAF, SPLIT2, U3, U4, PAR3 | T1 region tree (two levels), T2 two exits (one level), T3 network edge (two levels) |
| Controllers in a run | One for all clients | Mixed inside every group |
| Events | One kind per run, targets rotate | Four slots per run: short, medium, long (35 s), change of groups. Surge became MIX and UDP120, "tcp" became TCP, "persist" became the long slot |
| Path delay | Five profiles | Near (8-40 ms) and far (40-100 ms) |
| Random loss | 1 % twins with every controller | 0.1 % in S12, 0.5 % in N2, 1 % only in R1. Never with CUBIC outside R1 |
| Jitter | Two of five profiles, every controller | S10 and N2, 5 ms. Never with Copa outside R1 |
| Different queues in one run | Its own queue level, "mix" | Only in S9, where each place has its own queue |
| RED | 15 / 45 ms, drop probability 0.02, limit 150 ms | 30 / 100 ms, 0.1, limit 200 ms |
| Run length | 600 s | 580 s (360-725 s) |
| Repetitions | 2 seeds | 10 for the matched sets, 5 for the rest |

### Added

| New variable | Values | Where |
|---|---|---|
| Quality ladder and highest quality per client | 0.8 / 2 / 5 Mb/s, and 10 Mb/s on some large screens | All runs |
| Adaptation rule | From the delay of the frames, at every keyframe ([abr.md](abr.md)) | All runs |
| Controller assignment | Mixed; one per group; swapped twin | Mixed by default; C1, C2 |
| Keyframe moment | Same for all, or spread over the second | K1 against Q1 |
| Links congested at the same moment | 1 to 4, always with different clients | All stories |
| Links of different levels congested together | The neighbourhood link and the phone links | S10 |
| Start offset between those links | 0, 2 or 4 s | Slots B, C; S1 |
| Clients with a queue of their own | Phone links whose rate falls | T3: S8, S10, N2 |
| Floor load | Load that remains when all video is at its lowest quality | Sizes MIX and UDP120 |
| Many small TCP flows | One per 0.6 Mb/s | S11 (fq_codel) |
| Delay step without congestion | +60 and +120 ms | N3 |
| Viewer pause | 5 s | S7 |
| Role of a scenario | Development or held out | All scenarios |

**Kept:** the five queue types, BBR, CUBIC and Copa, 30 fps, one keyframe per second, at most 500 ms of waiting at the sender, viewers who join and leave, ECN off.

## 3. Three topologies cover nested, parallel and uneven sharing

Every rate-limited link carries its queue and **no** added delay, because the router trace works only there. Path delay, jitter and loss sit on each client's unshaped last link. `ctrl` leaves at r0 and shares no limited link.

**T1, region tree** (nested; one core link above four leaves)

```
servers --- r0 ==CORE 200==> r1 ==L1 50==> 4 clients
            |                 |==L2 50==> 4 clients
           ctrl               |==L3 50==> 4 clients
                              |==L4 50==> 4 clients          (Mb/s)
```

**T2, two exits** (parallel; two large groups)

```
servers --- r0 ==P1 200==> 8 clients
            |==P2 200==> 8 clients         (100 each in S2)
           ctrl
```

**T3, network edge** (nested; uneven groups, and single clients beside the tree)

```
servers --- r0 ==NB 120==> r1 ==H 45==> 4 clients   one home line
            |               |==V 50==> 6 clients   one venue access point
            |               |==O 25==> 3 clients   one small office
            |==M1 12==> 1 client    phone, own queue
            |==M2 12==> 1 client    phone, own queue
            |==M3 12==> 1 client    phone, own queue
           ctrl
```

NB is the neighbourhood link. Its 120 Mb/s are the sum of the three links behind it, as in T1 **[A]**. The phones do not pass it. So NB and the phones can be congested at the same moment, which T1 cannot offer: there, a congested core reaches every client. NB is never congested together with H, V or O, because a client would then have two congested links on its path. T2 stays at one level as the simplest case.

Phones get one queue each because base stations keep separate buffers per user ([PBE-CC](https://arxiv.org/pdf/2002.03475)). The home rate follows the measured VDSL average of 46 Mb/s, 45 at peak ([Measuring Broadband New Zealand, 2025](https://www.comcom.govt.nz/assets/Uploads/Measuring-Broadband-New-Zealand-Report-24-June-2025.pdf)). The phone rate lies inside the 6-34 Mb/s driving medians ([driving study, IMC 2023](https://ranger.uta.edu/~jmeng/pubs/imc23-driving.pdf)). All other capacities are scaled-down slices **[A]**: we keep the ratio of demand to capacity and the buffer in milliseconds, and say so. RFC 8867 itself asks to scale capacities when another bitrate range is used.

## 4. Common settings

### Video, controllers and paths

| Item | Value | Basis |
|---|---|---|
| Ladder | 0.8 / 2 / 5 Mb/s, plus 10 Mb/s on some large screens | The first three are the live example in the [MoQ track-switching draft](https://wilaw.github.io/dts4moq/snk-usecases/draft-wilaw-moq-dts4moq.txt) (an individual draft). 10 Mb/s is what [YouTube Live](https://support.google.com/youtube/answer/2853702?hl=en) recommends for 1080p30 with AV1 or H.265 (14 with H.264). That is the rate a broadcaster **uploads**, not what a viewer receives |
| Highest quality per client | T1, every leaf: 5, 5, 2, 2. T2, every port: 10, 10, 5, 5, 2, 2, 2, 2. T3: H 10, 5, 2, 2; V 5, 5, 5, 2, 2, 2; O 5, 2, 2; phones 5, 2, 2 | [A]: large and small screens. No 10 Mb/s in T1: one client would take a fifth of a leaf, and the matched sets stay simple |
| Frames | 30 fps, one keyframe per second | Owner. AWS allows 1 s for lower latency ([AWS IVS](https://docs.aws.amazon.com/ivs/latest/LowLatencyUserGuide/streaming-config.html)) |
| Keyframe size | 4 x a normal frame, in the testbed and the simulator | Owner. Smaller than the measured 5-10 x ([PDStream](https://arxiv.org/pdf/2502.04691)); state it in the paper |
| Keyframe moment | Same for all clients; K1 shifts them | Viewers of one stream share one encoder output. This is an inference, not a measurement |
| Sender wait | At most 500 ms | Owner |
| Controllers, default mix | 8 BBR, 4 CUBIC, 4 Copa. In T1 and T2 every four clients are BBR, BBR, CUBIC, Copa. In T3: H 2/1/1, V 3/2/1, O 1/1/1, phones BBR, BBR, Copa | BBR-heavy because a 2023 classifier study found BBR at Twitch and YouTube, live included ([thesis, ch. 6](https://www.comp.nus.edu.sg/~bleong/publications/phd-ayush.pdf)). Copa is documented for one service's live **upload** only ([Meta](https://engineering.fb.com/2019/11/17/video-engineering/copa/)) |
| Assignment | Quality, delay and controller are rotated over the groups, with a fixed seed | Otherwise one of them would label the group |
| One-way path delay, "near" | 8 / 15 / 25 / 40 ms in every group (RTT 16-80 ms) | Half of the sessions at a large edge network are below 39 ms RTT, 80 % below 78 ms ([IMC 2019](https://datatracker.ietf.org/meeting/interim-2021-mnqeuws-01/materials/slides-interim-2021-mnqeuws-01-sessa-brandon-schlinker-internets-performance-from-facebooks-edge-00.pdf)) |
| One-way path delay, "far" | 40 / 60 / 80 / 100 ms | Up to 200 ms RTT in developing regions ([IMC 2018](https://people.cs.umass.edu/~phillipa/papers/imc18-final60.pdf)); 100 ms is the owner's limit |
| Jitter, loss | 0 unless the row says otherwise | [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.txt) default loss is 0 % |

Mixed controllers in one service are real. A large CDN picks CUBIC or BBR per connection, and its authors swapped the two client groups to prove that the controller caused the effect ([NSDI 2025](https://ennanzhai.github.io/pub/nsdi25fall-aliccs.pdf)). That is the precedent for our swapped twin.

**Bitrate adaptation.** The rule is in [abr.md](abr.md): decided once per second, at the keyframe, from the delay of the client's own frames; down to what the path delivered, up one step after 3-6 clean seconds. It does not use the controller's estimate. Going down when frames wait follows a production system that asks for a lower bitrate when the queue keeps building ([LiveNet](https://tysong.github.io/files/LiveNet22.pdf)). One warning: live senders often send less than the path allows, so many controllers underestimate the bandwidth ([MoQ transport draft](https://www.ietf.org/archive/id/draft-ietf-moq-transport-14.txt)). That is why the rule goes up by trying.

### Queues

| Queue | Setting now | Proposal |
|---|---|---|
| pfifo | 150 ms at the link rate | Keep. It lies between vendor defaults of 100 and 500 ms ([Juniper](https://www.juniper.net/documentation/us/en/software/junos/cos/topics/concept/hw-cos-trio-scheduler-delay-buffering.html)) and below the 300 ms of RFC 8867 |
| CoDel | Target 5 ms, interval 100 ms | Keep ([RFC 8289](https://www.rfc-editor.org/rfc/rfc8289.txt)) |
| fq_codel | 5 ms / 100 ms, 10,240 packets | Keep ([RFC 8290](https://www.rfc-editor.org/rfc/rfc8290.txt)) |
| PIE | Target 15 ms | Keep 15 ms everywhere ([RFC 8033](https://www.rfc-editor.org/rfc/rfc8033.txt)). Cable modems use 10 ms ([RFC 8034](https://www.rfc-editor.org/rfc/rfc8034.txt)), so do not call ours "DOCSIS-PIE" |
| RED | 15 / 45 ms, drop probability 0.02, limit 150 ms | **30 / 100 ms, probability 0.1, limit 200 ms** (approved, to be tried in the pilot). Thresholds: default of a Cisco router family (*Cisco IOS XR Modular Quality of Service Command Reference for the Cisco CRS Router, Release 4.0*, OL-23235-03, p. 77). Probability: [Floyd's advice](https://www.icir.org/floyd/REDparameters.txt); the Cisco router uses 1, so do not call the whole setting "Cisco's". Limit: must exceed the upper threshold plus the burst, about 153 ms ([tc-red](https://man7.org/linux/man-pages/man8/tc-red.8.html)) |

The hard limit of CoDel and PIE stays at the larger of 1000 packets and 150 ms, because the kernel default filled up on fast links **[own]**. If a phone link changes its rate, its pfifo must be replaced at the same moment so that it stays at 150 ms.

### Background and the sizing rule

**Calm load is 60 % of capacity, video at top quality included.** This is our own choice **[A]**; it equals the "moderate" level of the [TCP evaluation suite](https://www.ietf.org/archive/id/draft-irtf-iccrg-tcpeval-01.txt), an expired draft. The background part consists of about 80 % paced on/off TCP (chunked video and downloads), 15 % short web transfers and 5 % steady UDP (calls). **N1 and N2 have no web transfers** (user, 27 December 2026); the paced TCP has their share too, and its flows start evenly spread, because two at once congested the line of a phone in N2. In the first night the web transfers congested links for 0.3-0.8 s at a time: real congestions, but these two must have none. These shares are rounded from fixed-network traffic categories with live video removed ([Sandvine 2024](https://www.sandvine.com/hubfs/Sandvine_Redesign_2019/Downloads/2024/GIPR/GIPR%202024.pdf)). Web transfers start only after 15 s **[A]**, so that the first 10 s stay calm. Every background path has a base RTT of 20-50 ms. Background enters just before its link and leaves just after it, so it loads no other link.

**Overload must hold even when all video has backed off.** The old load numbers counted the video at a fixed bitrate. With adaptation, the four videos behind a 50 Mb/s leaf fall from 14.7 to 3.4 Mb/s on the wire, which is 23 % of the link. An overload planned at 120 % would then drop to 97 %. So we define the **floor load**: background plus video at its lowest quality, divided by capacity.

| Recipe | What it is | Use |
|---|---|---|
| **MIX** | Extra Poisson UDP lifts the floor load to **110 %**, plus long TCP flows, one per 12 Mb/s of capacity, 3 CUBIC to 1 BBR | Sustained congestion under every queue |
| **TCP** | Only greedy TCP flows, one per 3 Mb/s of capacity, 3 CUBIC to 1 BBR | Purely responsive load |
| **MANY** | As TCP, but one flow per 0.6 Mb/s | fq_codel only: the fair share falls below the lowest quality |
| **UDP120** | Poisson UDP only, floor load 120 % | Known answer |

The 110 % level is close to the 1.1-1.2 used in the nearest earlier work ([FlowBot](https://doi.org/10.1109/ICNP59255.2023.10355638)), and in our tests it congested 86-100 % of the clients (57-100 % with RED) **[own]**. The flow counts are assumptions. The UDP part does not back off; it stands for many unseen users arriving at once **[A]**.

| Link | Video, top / lowest (Mb/s on the wire) | Video share | Calm background | Extra UDP in MIX | Demand before the video backs off |
|---|---|---|---|---|---|
| T1 leaf, 50 | 14.7 / 3.4 | 29 % | 15.3 | 36.3 | 133 % |
| T1 core, 200 | 58.8 / 13.4 | 29 % | 61.2 | 145.4 | 133 % |
| T2 port, 200 | 39.9 / 6.7 | 20 % | 80.1 | 133.2 | 127 % |
| T2 port, 100 (S2) | 39.9 / 6.7 | 40 % | 20.1 | 83.2 | 143 % |
| T1 leaf, 100 (S6) | 14.7 / 3.4 | 15 % | 45.3 | 61.3 | 121 % |
| T3 neighbourhood, 120 | 51.5 / 10.9 | 43 % | 20.5 | 100.5 | 144 % |
| Home, 45 | 19.9 / 3.4 | 44 % | 7.1 | 39.1 | 147 % |
| Venue, 50 | 22.1 / 5.0 | 44 % | 7.9 | 42.0 | 144 % |
| Office, 25 | 9.5 / 2.5 | 38 % | 5.5 | 19.4 | 138 % |
| Phone, 12 | 5.3 or 2.1 / 0.8 | 44 or 18 % | 2.0 or 5.1 | none, the rate falls | - |

**Common keyframes fill the queue even in calm times.** If all clients behind a link get their top-quality keyframe at once and nothing is paced, the burst alone needs 34 ms on a T1 leaf, 23 ms on a T2 port (46 ms at 100 Mb/s), and 44-51 ms on the T3 links. This is an upper bound, because senders pace. The pilot must check it (section 11).

A share of 15-20 % is close to a normal day, since live streaming is 14 % of fixed downstream traffic ([Sandvine 2024](https://www.sandvine.com/hubfs/Sandvine_Redesign_2019/Downloads/2024/GIPR/GIPR%202024.pdf)). The shares of 29-44 % are assumptions for a big event.

### The common clock

A run has three **rounds** of the same four slots: A1, B1, C1, D1, A2, ... D3. The standard run lasts 580 s.

| Slot | Round 1 | Round 2 | Round 3 | Purpose |
|---|---|---|---|---|
| A | 20-30 s | 207-217 s | 394-404 s | Short, usually one link |
| B | 58-73 s | 245-260 s | 432-447 s | Medium, usually two links at the same moment |
| C | 101-136 s | 288-323 s | 475-510 s | **Long, 35 s**, two or more links |
| D | 164-179 s | 351-366 s | 538-553 s | Change of groups |

**Every round congests other links** (`turned` in `experiments/parts.py`): each link moves one place on, L1 to L2 to L3 to L4 to L1, P1 and P2 change places, home to venue to office to home, M1 to M2 to M3. Links that carry every group (CORE, NB) and slots with all links stay as they are.

Nothing congests before 20 s. Each repetition moves every slot by a random 0-3 s, so at least 25 s remain between events. The longest congestion we saw lasted 9 s after its event **[own]**, and a client needs up to about 12 s to climb from 0.8 to 5 Mb/s when no attempt fails. In slot C the links start 2 s apart and stop together, unless the row says otherwise.

## 5. The emulation table

The tests check the slots: no client ever has two congested links on its path, at least 25 s lie between two events, and every client is calm for at least 39 % of its run even if each congestion lasts 9 s longer than its event.

The slots below are those of the first round. Defaults unless a row differs: 16 clients plus `ctrl`, default controller mix, near delays, no jitter, no loss, calm load 60 %, synchronised keyframes, standard clock. "{4}+{4}" means two true groups of four clients. Role: **D** = development, **H** = held out.

### 5a. Matched sets: one base story, one change at a time (8)

Base story **busy_region_evening**, T1, MIX, video share 29 %. Slot A: L1. Slot B: L2 + L3 at exactly the same moment. Slot C: L1 + L2 + L4. Slot D: CORE. Expected groups: {4}, then {4}+{4}, then {4}+{4}+{4}, then {16}. Evening congestion on shared links is documented for 19-23 h, for hours at a time ([interconnect study, SIGCOMM 2018](https://par.nsf.gov/servlets/purl/10111923)); a run is a short window inside it.

| ID | Story name | Only change | Queue on all links | Controllers | What it tests | Role |
|---|---|---|---|---|---|---|
| Q1 | busy_region_evening | Base | pfifo | Default mix | Reference for all pairs | H |
| Q2 | ..._codel | Queue | CoDel | Default mix | Effect of the queue | H |
| Q3 | ..._fqcodel | Queue | fq_codel | Default mix | Shared capacity, separate queues; scored apart. Few or short congestions expected | H |
| Q4 | ..._pie | Queue | PIE | Default mix | Effect of the queue | H |
| Q5 | ..._red | Queue | RED | Default mix | Effect of the queue | H |
| K1 | ..._shifted_keyframes | Keyframes spread evenly over the second | pfifo | Default mix | False alarms and false merges caused by the common keyframe. Shifting cut a GCC-style detector's false alarms from 96-819 to 0-3 per hour **[own]** | H |
| C1 | ..._one_controller_per_group | Controllers | pfifo | L1 Copa, L2 BBR, L3 CUBIC, L4 BBR | Does a method find the link or the controller? | H |
| C2 | ..._controllers_swapped | Controllers | pfifo | L1 BBR, L2 CUBIC, L3 Copa, L4 BBR | Swapped twin of C1 | H |

In slot C of the first round of both C1 and C2 (and of the third round of C1), two BBR groups are congested on different links. A method that groups by controller merges them and fails visibly. L4 keeps BBR in both twins on purpose. One story under all queues is needed because otherwise the queue would be confounded with the place where it is used.

### 5b. Stories (12)

| ID, story name | Topology, links and slots | Event recipe | Path | Queue | Controllers | Video share | Expected groups | What it tests; source; role |
|---|---|---|---|---|---|---|---|---|
| **S1** evening_peering_peak | T2. A: P1. B: P2. C: P1+P2. D: P1+P2, P2 starts 4 s later | TCP | Near | pfifo | Mix | 20 % | {8}; {8}; {8}+{8}; {8}, then {8}+{8} | Clean responsive congestion at two ports. [SIGCOMM 2018](https://par.nsf.gov/servlets/purl/10111923). **D** |
| **S2** derby_night | T2, 100 Mb/s ports. 8 viewers at the start, 8 more join from 12 to 40 s. The first slot starts at 60 s. A: P1. B: P2. C: P1+P2. D: P1+P2. End 620 s | MIX | Near | RED | Mix | 40 % after the joins | {8}; {8}; {8}+{8}; {8}+{8} | Flash crowd, then repeated congestion. From under 10,000 to over 1 million viewers in one hour ([survey](https://arxiv.org/pdf/2310.03256)). **H** |
| **S3** overseas_viewers | T2. A: P1. B: P1+P2. C: P1+P2. D: P2 | MIX | **Far** | CoDel | Mix | 20 % | {8}; {8}+{8}; {8}+{8}; {8} | Long and unequal delays inside a group. [IMC 2018](https://people.cs.umass.edu/~phillipa/papers/imc18-final60.pdf). **H** |
| **S4** cable_evening | T2 as two cable segments. A: P2. B: P1+P2. C: P1 for 35 s, P2 only for the 15 s in the middle. D: P1 | TCP | Near | PIE | Mix | 20 % | {8}; {8}+{8}; {8}, {8}+{8}, {8}; {8} | A group appears and disappears beside a lasting one. PIE in the downstream direction is an assumption **[A]**: [RFC 8034](https://www.rfc-editor.org/rfc/rfc8034.txt) names it for the modem and names no algorithm for the operator's side. **H** |
| **S5** travelling_bottleneck | T1. Five slots per round, so 15 congestions. A (15 s): L1+L2. B: CORE. C: L3+L4. D: CORE. E (15 s): L1+L3. End 725 s | TCP | **Far** | pfifo | Mix | 29 % | {4}+{4}; {16}; {4}+{4}; {16}; {4}+{4} | Clients change groups. A shifting bottleneck was used in [INFOCOM 2016](https://web-backend.simula.no/sites/default/files/publications/files/infocom2016-web_0.pdf). **D** |
| **S6** ordinary_weekday | T1, core 400 and leaves 100. A: all leaves at 85 %. B: L2 at 100 %. C: L1+L3. D: core at 85 % | A, B, D: Poisson UDP to the stated load with top-quality video. C: MIX | Near | RED | Mix | 15 % | None or few; open; {4}+{4}; none or few | Mild load, the important range of levels ([Difficulties in Simulating the Internet](https://www.icir.org/floyd/papers/simulate_2001.pdf)). 85 % is the "high" level of the TCP suite. **H** |
| **S7** half_time_break | T1, 14 viewers at the start. A: L1. B (35 s): L1+L2. C: L3+L4. D: CORE. In the first round one L1 viewer leaves 12 s after the start of B, one L2 viewer pauses for 5 s, and new viewers join L3 and L4 20 and 18 s before C. End 640 s | MIX | Near | CoDel | Mix; the new viewers complete it | 29 % | {4}; {4}+{4}, then {3}+{4}, briefly {3}+{3}; {4}+{4}; {15} | Changing membership. Short visits are real ([IMC 2004](https://conferences.sigcomm.org/imc/2004/papers/p41-sripanidkulchai.pdf)); pause is RFC 8867 case 5.8. **H** |
| **S8** family_and_sports_bar | T3. A: H. B: H+V. C: V+O+M1 (M1 falls from 12 to 0.7 Mb/s). D: NB | TCP; M1 by its rate | Near | pfifo | Mix | 38-44 % | {4}; {4}+{6}; {6}+{3}+{1}; {13} | Uneven groups beside a single client; a small group later becomes part of a large one. [New Zealand 2025](https://www.comcom.govt.nz/assets/Uploads/Measuring-Broadband-New-Zealand-Report-24-June-2025.pdf) for the home line. **D** |
| **S9** mixed_neighbourhood | T3. A: O. B: H+O. C: H+V+O. D: NB | TCP | Near | H PIE, O RED, all others pfifo | Mix | 38-44 % | {3}; {4}+{3}; {4}+{6}+{3}; {13} | Different queues at the same moment. Places follow [RFC 8034](https://www.rfc-editor.org/rfc/rfc8034.txt) and [RFC 7567](https://www.rfc-editor.org/rfc/rfc7567.txt). **H** |
| **S10** train_commuters | T3. A: M1+M2+M3 fall to 0.7 Mb/s. B: V. C: NB+M1+M2+M3 (phones at 0.7). D: M1+M2+M3 dip to 1.5 Mb/s | V and NB: MIX; phones by their rate | Near; jitter on V and the phones: standard deviation 5 ms, cut at 15 ms | pfifo | **BBR and CUBIC only**, as equal as the group size allows | 18-44 % | {1}+{1}+{1}; {6}; {13}+{1}+{1}+{1}; short {1}+{1}+{1} | **Same moment, no shared queue, and different levels at once.** A method that puts everything congested together into one group fails. Rate drops above 10 x exist ([Zhuge](https://chensun-me.github.io/papers/zhuge-sigcomm22.pdf)); jitter from [RFC 8868](https://www.rfc-editor.org/rfc/rfc8868.txt); the 0.7 and 1.5 Mb/s are [A]. **H** |
| **S11** modern_home_routers | T3. A: H. B: H+V. C: H+V+O. D: V | MANY | Near | fq_codel | Mix | 38-44 % | {4}; {4}+{6}; {4}+{6}+{3}; {6}, by link; scored apart | What "shared bottleneck" still means with one queue per flow. fq_codel is the default in OpenWrt ([RFC 8290](https://www.rfc-editor.org/rfc/rfc8290.txt)). **D** |
| **S12** small_office_shaper | T3. A: O. B: V+O. C: H+O. D: H+V+O | TCP | Near; 0.1 % loss on all last links | CoDel | **BBR and Copa only**, as equal as the group size allows | 38-44 % | {3}; {6}+{3}; {4}+{3}; {4}+{6}+{3} | Light loss and short congestions. Firewalls offer CoDel ([pfSense](https://docs.netgate.com/pfsense/en/latest/trafficshaper/altq-scheduler-types.html)). At most 4 % of the subscribers saw 1 % loss or more at peak time ([FCC](https://data.fcc.gov/download/measuring-broadband-america/2023/2023-Fixed-Measuring-Broadband-America-Report.pdf)). **H** |

### 5c. Known-answer controls (5)

| ID, name | Setup | Known answer | Role |
|---|---|---|---|
| **N1** quiet_evening | T1, pfifo, mix, near. Leaves and core move between 60 and 75 % load (Poisson UDP), synchronised keyframes, no web transfers | No congestion, no alarm, no group | D |
| **N2** noisy_air | T3, pfifo, near, 60 % load, no web transfers. V: jitter 5 ms, BBR and CUBIC only. H and O: 0.5 % loss, BBR and Copa only. Phones: rate steps from 12 to 10 Mb/s and back (at 8 Mb/s the load would reach 90 %), BBR only | Any late frames are **not** caused by the network. No group | H |
| **N3** route_change | T2, pfifo, mix, near, 60 % load. All 8 clients of P1 get +60 ms for 10 s, later +120 ms for 10 s, at the same moment. Later 4 clients of each port get +120 ms. Three rounds; P1 and P2 change places. End 360 s | +60 ms is ambiguous, +120 ms is labelled late, but never "network". No group, although delays rise together | H |
| **N4** planned_overload_pfifo | T1 with base slots, UDP120, **calm background UDP only**, pfifo, **all BBR**, near | Every client behind the link is congested by the network. Also the bridge to the simulation | D |
| **N5** planned_overload_pie | As N4, but PIE, and BBR and CUBIC half and half in each group | Same. PIE with CUBIC is where our cause rule was weakest **[own]** | H |

The rule that decides whether the network caused a delay was chosen on the audit runs. **All five controls are therefore new data for that rule**, whatever their role for the detector. Score them first. In N3 the extra delay briefly exceeds the 100 ms path limit; the base path does not.

### 5d. Robustness, never pooled with the rest (1)

| ID, name | Setup | Purpose |
|---|---|---|
| **R1** rough_radio | T1, pfifo, base slots, MIX. Each group holds 2 CUBIC clients with 1 % loss and 2 Copa clients with 5 ms jitter | Shows openly where the controllers fail by themselves. Both cases were congested nearly all the time in our pilot **[own]**, and a 1 ms error in the minimum RTT cut Copa to 8 of 120 Mb/s ([SIGCOMM 2022](https://people.csail.mit.edu/venkatar/cc-starvation.pdf)) |

## 6. The simulation adds scale and very uneven groups

**Approved on 26 December 2026.** Six scenarios, 16 to 1000 clients, with one or two levels of limited links. Real groups are not all the same size, so every scenario except the bridge has groups of very different sizes.

### What the simulator can and cannot do

| Can | Cannot |
|---|---|
| Real QUIC (picoquic) with BBR; pfifo, CoDel, PIE, RED; changing link rates; joins and leaves | Copa, fq_codel, jitter, loss, changing delay, TCP background, several servers |

So all six scenarios use one server, **BBR only** and **UDP background only**. The controllers, fq_codel, jitter and loss are tested in the emulation. The simulator's BBR is not the testbed's BBR; absolute numbers are never compared across the two, except in the bridge.

### Common settings

| Item | Value |
|---|---|
| Video | Ladder 0.8 / 2 / 5 Mb/s, half of a leaf's clients up to 5, half up to 2 Mb/s; no 10 Mb/s, to save computing time. Keyframes, sender wait and adaptation as in the testbed |
| Leaf capacity | Video at top quality / 0.45, at least 12 Mb/s. So the video share is 45 % on every leaf, whatever its size **[A]** |
| Region capacity | Sum of its leaves, as in T1 and T3 |
| Load | Calm 60 %. Events use UDP120: Poisson UDP, floor load 120 %. In our tests this level congested every client (81-95 % with RED) **[own]** |
| Paths, clock | Near delays; three rounds as in the emulation, 580 s. **SIM4 and SIM5 have only the first round, 205 s**: 1000 clients need about 0.1 MB per client and second, and 45 GB is the limit |
| Repetitions | 10 seeds, 60 runs in total |

### The six scenarios

The table shows the first round; in rounds 2 and 3 other leaves are congested (`CITY_SLOTS` in the code; in SIM6 the leaves of A and D and the 20 lines change). Numbers in braces are group sizes. "Region" is an upper link, "leaf" a lower one.

| ID, name | Levels | Clients and links | Slot A | Slot B | Slot C | Slot D | Queue | Question |
|---|---|---|---|---|---|---|---|---|
| **SIM1** bridge | 2 | Copy of N4: 16 clients, 4 leaves | {4} | {4}+{4} | {4}+{4}+{4} | {16} | pfifo | Does the simulator agree with the testbed? |
| **SIM2** city_final_100 | 2 | 100 clients, 2 regions (48, 52), 10 leaves of 2-22 | {10} | {3}+{18} | {2}+{6}+{15}+{22} | {48}+{10} | pfifo | First point of the scale curve |
| **SIM3** city_final_300 | 2 | The same city x 3, leaves of 6-66 | {30} | {9}+{54} | {6}+{18}+{45}+{66} | {144}+{30} | pfifo | Second point |
| **SIM4** city_final_1000 | 2 | The same city x 10, leaves of 20-220 | {100} | {30}+{180} | {20}+{60}+{150}+{220} | {480}+{100} | pfifo | Third point |
| **SIM5** many_neighbourhoods | 2 | 1000 clients, 5 regions (80, 140, 200, 260, 320), 50 leaves of 2-55 | 3 groups: 5, 24, 51 | 6 groups: 2, 8, 14, 18, 32, 40 | 12 groups: 3, 4, 6, 7, 11, 17, 20, 25, 27, 33, 42, 46 | 7 groups: region of 140, and 2, 8, 12, 34, 37, 48 | Leaves: pfifo, CoDel, PIE, RED, balanced over leaf sizes, 3 of each in slot C. Regions: pfifo | Many small and large groups at once |
| **SIM6** coincidence_night | 1 | 300 clients: leaves of 5, 12, 28, 55; 100 clients with a private 12 Mb/s line; 100 behind no limited link | {28} | 100 private lines, **no group** | {5}+{12}+{28}+{55} and 100 private lines | {55} and 20 private lines | pfifo | Are clients grouped only because they suffer at the same moment? |

In slot D of SIM2 to SIM5 a whole region and single leaves of **other** regions are congested together. So the groups come from different levels, and no client has two congested links on its path. A private line is congested by lowering its rate to 0.7 Mb/s, as for the phones in T3.

In slot C the links start 0, 2 or 4 s after the slot, in turn, and stop together, as in the emulation. The private lines all fall at the start of their slot. The plans are in `experiments/simulation.py`.

SIM2 to SIM4 keep the same shape, number of groups and share of clients. Only the size changes, so the curve shows the effect of scale alone. Compare SIM4 with the first round of SIM2 and SIM3.

Leaf sizes: city R1 2, 4, 8, 12, 22 and R2 3, 6, 10, 15, 18 (x 1, 3, 10). SIM5: R1 2, 4, 8, 12, 20, 34; R2 2, 3, 5, 9, 14, 22, 33, 52; R3 3, 4, 6, 8, 12, 17, 24, 32, 42, 52; R4 2, 3, 5, 7, 10, 14, 19, 25, 32, 40, 48, 55; R5 2, 4, 6, 8, 11, 14, 18, 22, 27, 32, 37, 42, 46, 51. All sizes are assumptions **[A]**. A script checked the sums, the groups and the rule of one congested link per client; even with 9 s added to every event, each client of SIM2 to SIM6 is calm for at least 60 % of the run (48 % for the 20 private lines of SIM6 that also suffer in slot D).

### The bridge comes first

N4 as planned has TCP in its calm background, which the simulator cannot send. **N4 therefore has a UDP-only calm background** (approved), so that the same plan runs in both. N4 is a known-answer control, so it loses nothing.

Compare the queueing delay and loss first, then the congestion episodes, then the scores. Fix the tolerance beforehand; we propose 20 % **[A]**. If the scores differ, use the simulation for trends only. The large scenarios start only after the bridge.

Throughput alone is not enough. A study of multipath TCP over Wi-Fi and LTE compared ns-3 with a hardware testbed: for downloads through a shared bottleneck, ns-3 gave about 10-15 % less throughput with three of four controllers, but the same order between them ([Sensors 2020](https://www.mdpi.com/1424-8220/20/24/7289)). It supports using the simulation for trends, but only from a distance: other protocol, other links. Our own bridge is the real evidence.

### Why scale matters

A small error grows. With a 1 % false-pair rate and all true pairs found, pair precision is about 96 % for 20 clients in 4 equal groups, but only 66 % for 1000 clients in 50 equal groups (our arithmetic). With uneven groups, pair measures are ruled by the largest group. So report the share of groups given exactly by size class (2-5, 6-20, 21-60, above 60 clients) and B-cubed beside them. For comparison, FlowBot simulated up to 500 flows and 16 bottlenecks. Do not claim "the largest ever".

### Cost, a first estimate

First measurements on 26 December 2026, with the video at a fixed bitrate: SIM1 took 47 s and 0.17 GB, SIM2 4 minutes and 1 GB. SIM4 cut to 10 s took 4.4 minutes, so a full run needs an hour or more. Scaled up, all 60 runs one after another need about 25 to 30 hours and 250 GB, more than the first estimate of 11 hours and 60 GB. The timing run (SIM3, then SIM4) must confirm it.

**Calm keyframes can already count as congestion.** In SIM2 with keyframes of 5 x, 27 of 100 clients had 277 short congestions outside the planned events, median 0.4 s, each right after a keyframe. In the two calm stretches checked (5-20 s and 70-83 s) packets waited at most 37 ms on a region link, without a drop, yet keyframes needed 60-160 ms. So most of that time was spent at the sender, which sends the large keyframe at a limited rate. The number rose late in the run (102 of the 277 after 160 s). The same run with keyframes of 4 x had 111, at 17 clients: fewer, but not gone. SIM1 had none.

**Why keyframes are late in the simulation, measured on 27 December 2026.** SIM2 for 70 s without any event, one thing changed at a time (100 clients, one run each):

| Change | Extra latency of a keyframe, median / p90 | Keyframes over 100 ms | Longest wait on any link |
|---|---|---|---|
| None (video share 45 %, all keyframes together, 4 x) | 40 / 74 ms | 1.41 % | 34 ms |
| Video share 30 % | 32 / 54 ms | 0.07 % | 27 ms |
| Video share 20 % | 26 / 34 ms | 0 | 18 ms |
| No background traffic | 36 / 63 ms | 0.39 % | 39 ms |
| Keyframes spread over the second | 10 / 21 ms | 0 | 34 ms |
| Keyframes as large as the other frames | 3 / 7 ms | 0 | 16 ms |

So the main reasons are the size of the keyframes and that all come at the same moment. The video share makes the longest delays longer. About half of the extra time (20 of 37 ms) passes before the last byte leaves the sender. In these calm 70 s the label finds almost nothing: 1.3 congestions per client-hour, 0.01 % of the time.

In the full runs (first night, without SIM4 and SIM5, which lost packets by a fault of the simulator), at least 12 s after the last event: 1.8-3.5 % of the keyframes are over 100 ms, but only 0.01-0.03 % over the playback deadline of 600 ms, and 0.5-0.8 % of the time is labelled congested. In SIM1, SIM2, SIM3 and SIM6 these congestions begin at a keyframe, and in 83-100 % of their late frames the controller holds the frame back; about half come after the client went up in quality. So they are what is left of an event, not the effect of the keyframes alone. **The scenarios stay as they are**: clients of one live channel do get their keyframes together, and K1 has the pair with shifted keyframes.

## 7. Coverage: what appears with what

| Queue | T1 | T2 | T3 | Event kinds | Links at once | Controllers |
|---|---|---|---|---|---|---|
| pfifo | Q1, K1, C1, C2, S5, N1, N4, R1 | S1, N3 | S8, S9 (V), S10, N2 | MIX, TCP, UDP120, rate drop, none | 1, 2, 3, 4 | Mix; one per group; all BBR; BBR+CUBIC |
| CoDel | Q2, S7 | S3 | S12 | MIX, TCP, churn | 1, 2, 3 | Mix; BBR+Copa |
| fq_codel | Q3 | none | S11 | MIX, MANY | 1, 2, 3 | Mix |
| PIE | Q4, N5 | S4 | S9 (H) | MIX, TCP, UDP120 | 1, 2, 3 | Mix; BBR+CUBIC |
| RED | Q5, S6 | S2 | S9 (O) | MIX, TCP, mild load, joins | 1, 2, 3 | Mix |

| Other factor | Where it appears | What stays confounded |
|---|---|---|
| Far delays | S3 (T2, CoDel, MIX), S5 (T1, pfifo, TCP) | No matched delay pair, so no claim "delay causes X" |
| Video share of 15-20 % | S1, S3, S4 (T2), S6 (T1) | |
| Video share about 29 % | All other T1 runs | Only in T1 |
| Video share of 38-44 % | S2 (T2), T3 | |
| Links of different levels at once | S10 | pfifo only |
| Neighbourhood link NB congested | S8, S9, S10 | Always pfifo |
| Congestion of 30 s or longer | Every story and matched run; N4, N5 and R1 | |
| Two or more links at once | Every story and matched run; N4, N5 and R1 | |
| Same moment, nothing shared | S10; SIM6 at scale | |
| One controller per group | C1, C2 | pfifo only |
| Jitter | S10, N2, R1 | pfifo only, never with Copa outside R1 |
| Loss | S12, N2, R1 | Never with CUBIC outside R1 |

fq_codel is missing in T2 on purpose, because we found no source for it at a peering port. The other gaps limit the claims: only the queue, the keyframe moment and the controller assignment support a causal sentence, and only for the base story.

## 8. Statistics: the run is the unit

**Unit and repetitions.** Repeat at the highest level that varies at random ([benchmarking study](https://kar.kent.ac.uk/33611/45/p63-kaliber.pdf)), which here is the run. Clients, events and seconds inside a run are correlated and never count as *n*. Our three audit seeds gave nearly the same result **[own]**, so each repetition must change something real: background seed, slot offsets, frame sizes and the assignment of clients to groups. Both sides of a pair use the same seeds.

**Why 10 and 5.** We plan six comparisons: four queues against pfifo, shifted keyframes, and C1 against C2. Corrected for six tests, the strictest threshold is 0.05 / 6 = 0.0083. An exact sign test reaches 0.0078 with 8 pairs, so 10 leave a small reserve. Five repetitions for a story show stability only. A pilot may change these numbers before the freeze, not after.

**Means and intervals.** Average inside a run, then over the runs of a configuration, then over configurations. Give a 95 % interval from drawing configurations and then runs again, and call it conditional on our chosen stories. Use Q1 alone for the base story in the overall mean; otherwise the base story counts eight times. Show every configuration and name the worst one. Give each simulation scenario its own interval, with no mean across them.

| Question | Main measure | Beside it |
|---|---|---|
| Detector | Share of network congestions found within 1 s, and false alarms per clear hour | Chance level from shifted alarms, delay, results per controller and queue |
| Grouping | Share of true groups given exactly, only at moments with several congested links | Pair precision and recall, adjusted Rand index, FlowBot's score; for the simulation also B-cubed, a per-client average |
| Moments with one link | Reported apart | "All together" is always right there |
| fq_codel | Reported apart | |

**Trivial baselines in every grouping table:** all together, all alone, random groups of the true sizes, and **group by controller**. The last one must do badly in the default mix; if it does well, the design leaks.

**Development and held-out.** Development: S1, S5, S8, S11, N1 and N4 (6), plus all pilot and audit runs. Held out: the other 20. RED, CoDel, PIE, churn, jitter and mixed queues appear only in the held-out stories. One honest limit: the base story resembles our audit tree, so its result is less independent than that of S2-S4 or S9-S12. Published work does name its held-out cases ([Salsify](https://www.usenix.org/system/files/conference/nsdi18/nsdi18-fouladi.pdf)), and data snooping was at least partly present in 73 % of 30 reviewed security papers ([USENIX Security 2022](https://www.usenix.org/system/files/sec22summer_arp.pdf)).

**Freeze before the campaign, as a dated version:** the scenario list and seeds; roles; ladder and adaptation rule; queue settings; congestion label and cause rule; all method parameters, including those of the baselines; main measures; the six comparisons with their expected direction; rules for discarding a run. If a held-out result changes a method, that scenario becomes development.

## 9. What a reviewer can attack

| Attack | Answer | What remains |
|---|---|---|
| "You picked easy scenarios" | Every value has a source or is marked as an assumption. Expected results are written first, and mild, coincident and noise cases are included | We chose the stories by hand. They are not a random sample of the Internet |
| "Too many things change at once" | Causal claims come only from the matched sets | No interactions, no effect of delay or video share |
| "The controller gives the group away" | Same mix in every group, C1 with its swapped twin, equal controllers on different links, group-by-controller baseline | The pair exists only with pfifo |
| "Everything starts at the same moment" | S10, N3 and SIM6 have common timing without a shared queue; slot B starts two links together | |
| "The background is UDP" | Seven of twelve stories use only TCP as event traffic (S1, S4, S5, S8, S9, S11, S12). Calm traffic is mostly TCP | MIX is mostly UDP during events. Realistic traffic can change conclusions ([ATC 2008](https://www.usenix.org/legacy/event/usenix08/tech/full_papers/vishwanath/vishwanath.pdf)) |
| "Nobody runs plain CoDel or RED" | We call CoDel "a queue without flow separation" and RED "set by the operator" | The IETF calls the use of RED limited ([RFC 7567](https://www.rfc-editor.org/rfc/rfc7567.txt)); we found almost no evidence for plain CoDel |
| "Copa is not used for viewers" | Presented as a delay-based contrast | Documented for upload only. Our Copa has no competitive mode |
| "Capacities are tiny" | Ratios and milliseconds are kept; the simulation reaches 1.8 Gb/s per leaf | Scaling is an assumption |
| "Wi-Fi and cellular are toys" | Phones have their own queues. We say "rate-limited access", not "Wi-Fi" | No contention gaps, no scheduler, no real traces |
| "Clients behind two congested links are missing" | Stated as out of scope. FlowBot and the 2020 shared-bottleneck study ([ToN](https://doi.org/10.1109/TNET.2020.3007346)) also exclude them | A real limitation |
| "Congestion in reality lasts hours" | A run is a window inside the peak | We cannot show behaviour over hours |
| "Emulation is not the Internet" | Claims are limited to detection under controlled truth | Emulation results may not carry over ([Puffer](https://www.usenix.org/system/files/nsdi20-paper-yan.pdf)) |
| "How many viewers of one service share a link?" | No source was found. We say so | Group sizes are assumptions |

## 10. Decisions the owner still has to make

| Decision | Recommendation |
|---|---|
| BBR version | **Decided on 26 December 2026: BBRv3 for all video.** Name the background TCP's BBR separately |
| Adaptation rule | **Decided on 26 December 2026** ([abr.md](abr.md)). Freeze its values after the pilot |
| PIE target | Keep 15 ms, so that one value holds everywhere |
| Mixed controllers | One server process per controller at the same site. It needs no change to the sender, but keyframes must stay aligned |
| Cause: do "recovering" and "slow sender" count as congestion? | Keep network-caused as the main result and show the others beside it |
| fq_codel score | Define it before S11 is used. Suggestion: score by link, and separately show how many clients were affected at all |
| BBR version in the simulation | picoquic's BBRv3 (`bbr` there). `qrun.py` takes it from the plan's `cc_algo: bbr3` |

## 11. Pilot checks that come first

Run these once each, about an hour of testbed time. They are development data.

Q1-Q5, S4, S10, S12 and S6 are held-out scenarios, so the pilot may only change the scenarios (load, flow counts), with seeds that the campaign does not use. No detector or grouping method is scored on the pilot runs.

| Check | Runs | Go on if | Otherwise |
|---|---|---|---|
| **Does congestion survive adaptation?** | Q1-Q5 | Planned clients are congested in most of slot C under pfifo, CoDel, PIE and RED | Raise the floor load to 120 %, then 130 %, for all five queues together |
| **Copa behind CoDel, PIE and RED** | Same runs | Copa clients are calm outside events and are not starved. We found no good source for this | Keep Copa and report it, or move Copa with that queue to robustness |
| CUBIC with RED | Q5 | Calm between events. In the old pilot, with 15 / 45 ms, an 8 Mb/s client was congested for 66 of 92 s **[own]** | Ask the user: other RED values, or CUBIC with RED only in robustness |
| Return to top quality | Q1, S1 | Clients climb back within the 25 s gap (`abr-recovery.csv`) | Shorter waits, or longer gaps |
| Common keyframes at 4 x size | N1, S8 | In calm times no client is labelled congested, with the 10 Mb/s client in the home too | Fewer large screens behind that link |
| Calm part | N1 | No congestion. First night: 92 short ones, from the web transfers; without them 0 | Done. Look at N2 again: it still had 76, 32 of them from two paced TCP flows at once on one phone line |
| TCP recipe | S1, S4, S12 | S1 congests clearly. S4 and S12 may be short | More flows, one count for all TCP rows |
| MANY recipe | S11 | Some congestion with fq_codel | Accept "rarely congested" as the result |
| Several server processes | Q1 | Keyframes of all processes fall together; one clock | One process with a controller per client |
| Phone links | S10 | Rate and queue change together, no unexpected loss | Restart the queue at the new rate |
| Machine load | S6 | CPU has reserve and the 400 Mb/s core reaches its rate | Halve all capacities of S6 |

Change a recipe only for all affected rows at once, and never after seeing a method's score.

## 12. Sources

The part we rely on was read in every source on 26 December 2026, for papers in a freely available copy; most papers are linked here by their DOI. "Yes" means usable as evidence in a networking paper. This is our judgement, not a rule of a venue.

| Source | What it says | Usable |
|---|---|---|
| [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.txt) | Eight basic cases; 300 ms queue; default loss 0 %; case 5.8 is a media pause | Yes |
| [RFC 8868](https://www.rfc-editor.org/rfc/rfc8868.txt) | Jitter with standard deviation 5 ms, cut at 15 ms | Yes |
| [RFC 8869](https://www.rfc-editor.org/rfc/rfc8869.txt) | Groups correlated factors instead of separate cases | Yes |
| [RFC 8289](https://www.rfc-editor.org/rfc/rfc8289.txt), [RFC 8290](https://www.rfc-editor.org/rfc/rfc8290.txt) | CoDel 5 / 100 ms; fq_codel 10,240 packets, default in OpenWrt, Arch Linux and Fedora (section 7) | Yes |
| [RFC 8033](https://www.rfc-editor.org/rfc/rfc8033.txt), [RFC 8034](https://www.rfc-editor.org/rfc/rfc8034.txt) | PIE target 15 ms; 10 ms in cable modems | Yes |
| [RFC 7567](https://www.rfc-editor.org/rfc/rfc7567.txt) | Use of RED in the Internet is limited | Yes |
| [Hayes et al., IEEE/ACM ToN 2020](https://doi.org/10.1109/TNET.2020.3007346); [FlowBot, ICNP 2023](https://doi.org/10.1109/ICNP59255.2023.10355638) | Clients behind several bottlenecks are left out; FlowBot uses congestion levels 1.1 and 1.2 | Yes |
| [Facebook edge, IMC 2019](https://doi.org/10.1145/3355369.3355567) | Half of the sessions below 39 ms RTT, 80 % below 78 ms | Yes |
| [Multi-CDN, IMC 2018](https://doi.org/10.1145/3278532.3278548) | Median latency up to 200 ms in developing regions | Yes. Measured on software-update CDNs |
| [Driving study, IMC 2023](https://doi.org/10.1145/3618257.3624814) | Median cellular rate 6-34 Mb/s | Yes |
| [Interconnect study, SIGCOMM 2018](https://doi.org/10.1145/3230543.3230549) | Congestion peaks at 19-23 h | Yes |
| [PBE-CC, SIGCOMM 2020](https://doi.org/10.1145/3387514.3405880) | Base stations keep a buffer per user | Yes |
| [Zhuge, SIGCOMM 2022](https://doi.org/10.1145/3544216.3544225) | Bandwidth falls 10 x at the 99th percentile | Yes |
| [Starvation, SIGCOMM 2022](https://doi.org/10.1145/3544216.3544223) | 1 ms error: Copa gets 8 of 120 Mb/s | Yes |
| [LiveNet, SIGCOMM 2022](https://doi.org/10.1145/3544216.3544236) | Lower bitrate when the sending queue keeps growing | Yes |
| [PDStream, INFOCOM 2025](https://doi.org/10.1109/infocom55648.2025.11044674) | Keyframes mostly 5-10 x a normal frame | Yes |
| [Alibaba CDN, NSDI 2025](https://www.usenix.org/conference/nsdi25/presentation/zeng) | CUBIC or BBR per connection; client groups swapped | Yes. Short video, not live |
| [MPTCP-SBD, INFOCOM 2016](https://doi.org/10.1109/INFOCOM.2016.7524599) | Shifting bottleneck | Yes |
| [Live workloads, IMC 2004](https://conferences.sigcomm.org/imc/2004/papers/p41-sripanidkulchai.pdf) | Most visits are short, a few very long | Yes, but old |
| [One-second-latency survey, IEEE COMST](https://doi.org/10.1109/comst.2025.3555514) | Under 10,000 to over 1 million viewers in one hour | Yes |
| [Floyd and Paxson, ToN 2001](https://doi.org/10.1109/90.944338) | Explore a wide range of congestion levels | Yes |
| [Background traffic, USENIX ATC 2008](https://www.usenix.org/legacy/event/usenix08/tech/full_papers/vishwanath/vishwanath.pdf) | Constant or Poisson background has less impact than realistic traffic | Yes. Also shows a weakness of MIX |
| [Salsify, NSDI 2018](https://www.usenix.org/system/files/conference/nsdi18/nsdi18-fouladi.pdf); [Arp et al., USENIX Security 2022](https://www.usenix.org/system/files/sec22summer_arp.pdf) | Held-out traces; data snooping in 73 % of the papers | Yes |
| [Kalibera and Jones, ISMM 2013](https://kar.kent.ac.uk/33611/45/p63-kaliber.pdf) | Repeat at the highest level that varies | Yes |
| [Puffer, NSDI 2020](https://www.usenix.org/system/files/nsdi20-paper-yan.pdf) | Results from emulation may not carry over | Yes |
| [Measuring Broadband New Zealand 2025](https://www.comcom.govt.nz/assets/Uploads/Measuring-Broadband-New-Zealand-Report-24-June-2025.pdf); [FCC 2023](https://data.fcc.gov/download/measuring-broadband-america/2023/2023-Fixed-Measuring-Broadband-America-Report.pdf) | VDSL 46 Mb/s, 45 at peak; at most 4 % of subscribers with 1 % loss or more | Yes, regulator reports |
| Cisco CRS command reference, Release 4.0, OL-23235-03, p. 77 ([copy](https://www.manualslib.com/manual/1348523/Cisco-Crs.html?page=83)) | RED defaults 30 and 100 ms, mark probability 1 | Yes. Cite the Cisco document, not the copy. Old release, one router family |
| [Floyd, RED parameters, 1997](https://www.icir.org/floyd/REDparameters.txt) | Upper threshold 3 x the lower; probability 0.1 | Yes, advice from RED's co-author |
| [Juniper](https://www.juniper.net/documentation/us/en/software/junos/cos/topics/concept/hw-cos-trio-scheduler-delay-buffering.html); [pfSense](https://docs.netgate.com/pfsense/en/latest/trafficshaper/altq-scheduler-types.html); [AWS IVS](https://docs.aws.amazon.com/ivs/latest/LowLatencyUserGuide/streaming-config.html); [YouTube Live](https://support.google.com/youtube/answer/2853702?hl=en) | Buffers of 100 and 500 ms; CoDel offered; keyframe every 1 or 2 s; 10 Mb/s for 1080p30 | Yes, as product documentation |
| [Sandvine 2024](https://www.sandvine.com/hubfs/Sandvine_Redesign_2019/Downloads/2024/GIPR/GIPR%202024.pdf) | Live streaming 14 % of fixed downstream traffic | With care, company report |
| [NUS thesis](https://www.comp.nus.edu.sg/~bleong/publications/phd-ayush.pdf) | BBR at Twitch and YouTube | With care; look for the published paper |
| [Sensors 2020](https://doi.org/10.3390/s20247289) | See section 6 | With care, distant setting |
| [Meta blog 2019](https://engineering.fb.com/2019/11/17/video-engineering/copa/) | Copa tested for live upload | Weak; nothing found for the viewer direction |
| [MoQ track switching](https://wilaw.github.io/dts4moq/snk-usecases/draft-wilaw-moq-dts4moq.txt), [MoQ transport](https://www.ietf.org/archive/id/draft-ietf-moq-transport-14.txt), [TCP evaluation suite](https://www.ietf.org/archive/id/draft-irtf-iccrg-tcpeval-01.txt) | Example ladder; bandwidth underestimated by live senders; 60 and 85 % load | Only as examples, "work in progress"; the last one has expired |

**Dropped after the check:** CellReplay (does not say that buffers are per user), the IETF 123 chat log (not citable), the Cisco IOS page (could not be opened; Floyd covers the value).

**No source, so always marked as our assumption:** group sizes, core, port, venue and office capacities, video shares of 29-44 %, the number of background flows, the three seconds before going up.

## Check against the fixed requirements

| Requirement | Result |
|---|---|
| Three topologies, one client count, at most 30 configurations | Met: 3, 16 + 1, 26 |
| At most 5-6 simulation scenarios, one or two levels, uneven groups, nothing the simulator lacks | Met: 6; only the bridge has equal groups. Adaptation must still be built |
| All five queues, pfifo 150 ms, one story under all five | Met: Q1-Q5 |
| Same mix in most stories, one per group plus swapped twin, two equal groups | Met. In T3 the mix is only approximately equal, because group sizes differ |
| Path delay at most 100 ms, sender wait 500 ms, shifted twin | Met. N3 adds a temporary step on purpose |
| No CUBIC with loss, no Copa with jitter in the main set | Met: only in R1 |
| No client behind two congested links at once | Met by plan: the core is never congested together with a leaf. The recording must confirm it |
| Two or more links at once, and 30 s or more | Met in all stories and matched runs |
| Next event only after the previous congestion | Gaps of at least 25 s. In S4 the second link overlaps inside one planned event, on purpose |
| First 10 s calm; runs of 3-6 minutes | First event at 20 s. Runs are longer now, about 10 minutes, for 12 congestions (user, 26 December 2026) |
| No cell as one shared queue | Met |

## Conclusion

The hard part of this campaign is no longer the number of factors but the interaction between adaptation and the queue. A planned overload used to be a property of the background alone; with adaptive clients it is a property of the background **and** the lowest quality. That is why the floor load, not the nominal load, should be the number in the paper.

Two results would be new relative to the papers we read: grouping when controllers are mixed inside a group, and grouping when flows share capacity but not a queue. The search was not exhaustive, so write "we are not aware of" rather than "nobody has". If the pilot shows that adaptive video is rarely congested behind a short queue, that is a finding to report, not a scenario to tune away.
