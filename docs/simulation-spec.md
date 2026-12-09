# Simulation for the scale experiment: spec (for the coding agent)

Status: 2026-11-17, revision 1. Decisions in section 8 are the user's. Nothing frozen (detector v2-owd, SETS, scorers) is changed by this work.

## 0. Rules that come before everything else

**Do not disturb the running emulation.** K2 is running and K3 starts automatically after it.
- Every build, test and simulation run: `nice 19`, at most 2 cores (`-j2`), no real-time priority.
- No change to anything the campaign uses: Docker, Mininet, `tc`, sysctl, kernel modules, network namespaces, the quiclab Python environment, `scripts/` files that the campaign imports, plan files, `.runs/`.
- Never stop, restart or reconfigure the campaign.
- Keep memory below 16 GB for simulation work and check free disk before large runs; a full disk would kill the campaign.
- After any batch longer than 10 minutes, add the overlapping campaign runs to the campaign's `batch-overlap.md` with their health values, as before. If a campaign run's CPU idle falls below the gate limit while your batch is running, pause the batch.
- If any step would need more than this, stop and ask.

**Location.** Everything lives under `quiclab/simulation/`, including any FlowBot simulation code that is reused: copy it to `quiclab/simulation/third_party/flowbot-sim/` unmodified, with a `PROVENANCE.md` (source path, remote, commit, licence status: the repo has no licence, so internal use only until the authors answer). Our changes go in separate files or patches, never edited into their tree. Outputs go to `quiclab/simulation/runs/` and reports to `reports/`. Nothing is written inside `.runs/`. You do not commit; prepare commit messages.

**Method rules as always.** No tuning; constants tagged (T)/(M)/(P)/(FLAG); every deviation listed; reps side by side, never pooled silently; unexplained disagreement marked "not reliable".

## 1. What the simulation is for

| It will show | It will not show |
|---|---|
| Detector and grouping accuracy at about 1000 clients | Harm at the player (head-of-line blocking differs under TCP; harm stays a testbed result) |
| Behaviour with large groups (50-200 clients) | Copa (testbed only) |
| Compute cost and memory of the grouping | Anything specific to QUIC |
| Comparison with FlowBot and the other baselines in one environment | Per-flow-queue AQMs (stated limitation) |

Transport is TCP with BBR as a stand-in. The method reads only transport-agnostic signals (per-packet one-way delay, loss, delivery rate, sender backlog).

## 2. Three stages

- **A. Inspect** the FlowBot simulation environment the user has. Report, then continue with B unless A leaves a choice open.
- **B. Calibrate** against the testbed at small scale. Report and stop.
- **C. Scale** to 100 / 300 / 1000 clients. Plan only, then the user starts it, after the emulation campaigns.

C does not start until B has passed and the user has said go.

## 3. Stage A: FlowBot environment inspection

Answer from the code, no long runs:
1. ns-3 version; build system; does it build here under the rules of section 0 (time, memory)?
2. TCP congestion controls available. Is BBR present and which model? Pacing?
3. Queue discs available and how they configure PIE / CoDel / FIFO / RED; ECN setting.
4. Their topology generator (extended dumbbell): can it express our trees (publisher, shaped upstream link, N leaves, per-client access links)? What would have to be added?
5. Cross traffic: PPBP module present? Other generators?
6. What they trace (owd, rtt, slr, cwnd, drops, queue occupancy), at what granularity, and where the bottleneck labels come from.
7. What is needed to add (a) our video source application, (b) per-packet send / arrival records in our CSV format, (c) BBR state columns.
8. Their largest scenario (flows, links) and its run time and memory on this machine for a short test.
9. Can the released FlowBot models be run on traces from this environment without the missing `models.Pipeline` problem, and is the scenario generator usable to re-create their published blocks?
10. Recommendation: build on it, or use current mainline ns-3 with the same design. If their ns-3 has no BBR, the answer is mainline ns-3; then say which of their pieces (topology generator, PPBP, scenario files) are still worth copying.

Output: `reports/sim-stageA-<date>/README.md`, first line: usable or not, and why.

## 4. Simulation design (same in either code base)

**Transport**
- TCP, one connection per client, BBR, pacing on, SACK on.
- Delayed ACK: every 2 segments, at most 25 ms (M; close to mvfst).
- Segment size equal to the testbed's QUIC packet payload (M).
- TCP send buffer about one congestion window; the real queue is in the application.

**Video source application (new)**
- 30 fps, GOP 1 s, I/P size ratio 4, lognormal frame-size noise sigma 0.2, no B-frames; keyframes synchronised across all clients (phase 0).
- Application send queue holds at most 1000 ms of video; when a frame is older than that, drop from that frame to the next keyframe. Hand data to TCP only up to what the window allows, as the testbed sender does.
- Options kept but off: staggered phases; other frame rates; other send-buffer limits.

**Client:** sink that records per-packet arrival time (before reordering) and per-frame completion time.

**Network**
- Tree: publisher -> upstream link -> leaf links -> one access link per client. Upstream shaped or unshaped per scenario.
- One-way access delays 5 / 7.5 / 12.5 / 20 ms cycling (base RTT 20-50 ms), publisher to first router 5 ms.
- Sizing per bottleneck egress as on the testbed: `C_e = D_e / (s * U)`, `BG_e = D_e * (1 - s) / s`, with `D_e` = sum of client bitrates behind it x 1.03.
- Background per bottleneck egress, crossing only that egress, independent of the video clock: Poisson UDP flows as BG-CBR; PPBP (Hurst 0.8) as BG-BURSTY.

**Queues:** pfifo with a 50 ms limit; CoDel (target 5 ms, interval 100 ms); PIE (target 15 ms, tupdate 15 ms); RED (15 / 45 ms thresholds, 150 ms limit). ECN off. State every ns-3 attribute and where it differs from the Linux qdisc the testbed uses (FLAG).

**Stimuli:** surge = extra Poisson load on the target egress's background path, intensity u in {1.05, 1.15, 1.3}, duration d in {2, 5, 10 s}. Per-leaf independent timing (exponential gaps, mean 15 s, minimum 5 s) unless a scenario fixes the plan; upstream events and simultaneous two-leaf events as listed per scenario.

**Records (so that frozen code runs unchanged)**
- Sender side, per client, in the testbed's file formats: per-ACK rows with packet send time, packet arrival time at the receiver (this replaces the QUIC receive-timestamp extension; FLAG as an idealisation), RTT, bytes acked, bytes in flight, newly lost, application backlog, and BBR mode, bandwidth estimate, cwnd, pacing rate, application-limited flag. The detector's mask column is derived from the BBR mode exactly as on the testbed.
- Router side: per bottleneck egress, queue length over time and every drop with its flow. Per-packet per-flow queue records (for GT-Q) in stage B only; in stage C only if affordable, otherwise say so.
- `windows.json` and event plan as on the testbed.

**Truths**
- GT1-style standing queue per egress and the stimulus windows, as on the testbed.
- GT3 computed with the testbed rule from per-packet one-way delay at arrival (not from frame completion, which TCP head-of-line blocking distorts). FLAG.
- GT-Q in stage B. No GT-H headline from the simulation.

**Seeds:** rep index = seed; same plan across queue types for a seed.

## 5. Stage B: calibration against the testbed

Same plans and operating points as the named testbed runs; default point s 0.30, U 0.50.

| Scenario | Clients | Queues | Testbed counterpart |
|---|---|---|---|
| CALM | 4 and 8 | pfifo, CoDel | K1 A1 |
| S-BURST on T-BASE | 4 | pfifo, CoDel, PIE | K1 A2 |
| H-HIERL on T-SPLIT4L | 8 | pfifo, CoDel | K1 A4 |
| G-SIZE on T-LEAFn | 16 and 24 | pfifo | K1 G1 |

Two seeds. Run with the frozen detector and frozen SETS. Compare with the testbed cell by cell:

| Measure | Agreement required |
|---|---|
| Keyframe queue peak in calm time (and against 0.121 s U minus spread) | within 20 % |
| Detector's calm mean and sigma of F1 | within 30 % |
| Detection delay p50 | within 30 % |
| GT3 precision | at least 0.98 |
| GT3 recall | within 0.05 |
| Spread in time of the alarm onsets of one leaf in one stimulus (p50, p90) | within 30 % |
| Reaction time of BBR's bandwidth estimate (baseline D1-bw) | within 30 % |

All limits (P). Also report, without a limit: delay p90, false alarms per minute, GOP drops per client-minute, video rate under overload, grouping scores (leaf F1, pair precision / recall, time to group).

For every measure that fails: the most likely cause, and whether it is the BBR model, ACK behaviour, the queue model, or the idealised timestamps. Do not adjust parameters to pass.

Output: `reports/sim-stageB-<date>/README.md`, first line: which measures agree, which do not. **Stop here.**

## 6. Stage C: scale (plan now, runs later)

| Variable | Values |
|---|---|
| Clients | 100, 300, 1000 |
| Group layout | equal leaves of 10, of 50, of 100; uneven leaves from 2 to 200 |
| Client bitrates | 500 and 1000 kb/s mixed (user decision) |
| Operating point | default (s 0.30, U 0.50); one extra row at U 0.70 for 1000 clients |
| Queues | pfifo, CoDel |
| Events | per-leaf independent surges; a share of events hitting two leaves at once; a share on the upstream link |
| Duration, seeds | 600-900 s, 2 seeds |

Before running: `--plan-only` (run list, capacities, expected events per leaf), one short smoke run per layout with wall-clock time and memory against simulated time and N, and a gate (calm run per layout, measured load and share against target). Give the total hours on 2 cores and on all cores, and the start / resume commands. The user starts it.

## 7. After implementation is finished and stage B has passed: baselines

On the stage C runs, and on stage B runs for reference, same outputs and same scorers:
- Detector: frozen v2-owd next to the frozen baselines D1-bw, D2-gcc, D3-fixed (definitions frozen on 2026-11-16).
- Grouping: frozen SETS; SETS on the selected event formation; NPR if it has passed its replay steps; FlowBot (both released models, no selection); rmcatSBD (RFC 8382); dcSBD; DCW. Common scorer; "common instants" view and accuracy by congestion-episode index as specified for R6.
- Cost: update time per event, read time, memory, against N and group size, for every grouping method; for pairwise methods also the number of pairs evaluated.

## 8. Decisions already taken (user, 2026-11-17)

1. Scale runs use 500 and 1000 kb/s clients mixed.
2. Default operating point; U 0.70 only as one 1000-client row.
3. Queues: pfifo, CoDel, PIE in calibration; pfifo, CoDel at scale.
4. Client counts and layouts as in section 6.
5. If the FlowBot environment is not usable: current mainline ns-3, same design.
6. Agreement limits as in section 5.
7. Timing: inspection and coding now; stage B runs now under section 0; stage C after the emulation campaigns.
8. NPR joins the scale experiment only if it passes its replay tests.
9. TCP only for now; the old QUIC module for ns-3 is not tried.

## 9. Reporting

Report simulation results the way emulation campaigns are reported: README leading with the answer; a validity part (runs planned / completed / failed, measured load and share against target, events delivered against plan, wall-clock time); tables per block with reps side by side and `*` / "not reliable" marks; deviations and decisions taken on the user's behalf; constants table with tags; what the runs cannot tell. Run names `sim-<stage>-<block>-<scenario>-<queue>-r<seed>`.

## 10. Flag rather than decide

- Any ns-3 model whose behaviour differs from the Linux / mvfst counterpart in a way that could move a result (BBR version, pacing, delayed ACK, PIE / CoDel details).
- Anything in the FlowBot code whose licence status blocks reuse.
- A stage C layout that cannot run in reasonable time; propose the reduction, do not apply it silently.
- Any new constant.