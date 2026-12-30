# TODO

The only to-do list. Delete an item when it is done; git keeps it. Decisions and facts are in [NOTES.md](NOTES.md). "User" means the user starts it or decides it.

The old campaigns before K8, our own detectors and grouping, and the GT1 / GT2 / GT3 (GT-L) / GT-Q code were removed on 2026-12-25. They are in git at `985546a`.

## 1. Rewrite (user writes these from scratch)

- [ ] Congestion ground truth ([spec](design/ground-truth.md), `evaluation/truth/congestion.py`): values approved 2026-12-25. Open: is a slowdown of the CCA itself congestion (`repo-clean-fix.md`)
- [ ] **Levels of harm (approved by the user, 2026-12-27):** the label stays, every congestion gets mild / serious / harmful ([ground truth](design/ground-truth.md), 4.10), the detector is scored by level with its warning time ([detector scoring](design/detector-scoring.md)). No new recordings needed
  - [x] Code and tests: levels, scorer, tables, viewer; also for 300 and 400 ms (2026-12-27)
  - [ ] Second measure: the client's own player model, which stops and waits instead of skipping (`Playback.h`)
  - [ ] Small check with a real player: a few runs, missed frames computed against missed frames played
- [ ] GT-Q validation table (section 6 of the spec), only after the labels are frozen
- [ ] Bitrate adaptation ([abr](design/abr.md)), written 2026-12-26:
  - decided: a SKIP drops one frame, not the rest of the GOP
  - decided: lost bytes of a started frame are sent again until it is 600 ms old
  - the 15 runs of the suite `abr` are done and sound (2026-12-26)
  - done: no DOWN in the first 3 s of a client, and new expectations for B5, B6, B7 and B9 (user, 2026-12-26)
  - user (2026-12-26): the adaptation may be a little slow, because the aim is the early signal of the congestion detection and the grouping; it must follow the trend and not keep the quality low for long
  - done (user, 2026-12-26): shorter waits after a failed UP (6-12, then 12-24 GOPs), B8 with 6.5 Mb/s, B6 and B4 with new expectations, the detector's main result without the congestions after an UP
  - done: the suite `abr` again, 411 of 435 right (2026-12-26). Open: why BBR goes down once in B10 (1 % loss, RTT 200 ms, 15 of 15) and B8 (6.5 Mb/s, 7 of 15) without a planned congestion; look for the same in N1 and N2
  - done (user, 2026-12-26): 12 congestions per run and gaps of at least 25 s. Next: smoke of some scenarios, then the rest of repetition 1 and one repetition of the simulation in the same night; later 5 repetitions of everything, 10 of Q, K and C
  - first smoke stopped (2026-12-27): iperf3 gave up 24 of 30 flows of Q1 that started after 120 s, because its servers wait from the start of the run. Fixed: their limit is now a day (`iperf_server_argv`)
  - first night done (2026-12-27): 25 of 26 emulation runs and all 6 simulation runs are sound; 2584 of 2610 planned client congestions happened, the 26 others are in Q3 (fq_codel)
  - S10 was refused four times by mistake: the link check used the window of 12 Mb/s after the fall to 0.7 Mb/s. Fixed in `service_stats`; the four recordings then have at least 99.8 %. Record S10 again
  - **Short congestions that nobody planned**, about 900 of 4091 (median 0.3-0.8 s): the web transfers of the calm background make them. In the 0.3 s before the onset they take about 50 % of the link instead of 5 % (N1: main cause in 47 of 47 moments, N2 in 101 of 120). They are real congestions and the labels are right, but N1 (92) and N2 (198) are no longer controls without congestion. Done (user, 2026-12-27): N1 and N2 without web transfers; record both again
  - **False alarms of GCC** (195 per clear hour): in the testbed mostly real short queues below the label's limit (N1: median 50 ms in the 0.5 s before the alarm, 13 ms at random moments; 71 % with web transfers as the main excess). In SIM2 (no web transfers) the queue is only 8 ms and almost all alarms come 0.1-0.3 s after the keyframe
  - Keyframes in the simulation, answered 2026-12-27 ([scenarios](design/scenarios.md), section 6): late because they are large and all together; the video share only makes the longest delays longer. No change
  - [x] SIM4 and SIM5, congestions with the cause `other`: the simulator dropped packets on links without a rate (queue of 1000 packets, 1000 clients at the same moment). Fixed 2026-12-27; **record SIM4 and SIM5 again**, their first runs are not usable
  - [x] Congestions after an event started as `network` although the sender was slow: only a drop or a long queue counts at the start now ([ground truth](design/ground-truth.md), section 6; user, 2026-12-27). Evaluate all runs again
  - N1 again (0 congestions) and S10 (sound) on 2026-12-27; N2 had 76, so the paced TCP flows of N1 and N2 now start evenly spread; record both once more
  - done (2026-12-27): N1 has 0 congestions and N2 31, of them 30 at the client with 0.5 % loss: both are usable controls. SIM4 and SIM5 are sound, no packet lost in calm time, no cause `other`. Repetition 1 is complete: 26 emulation and 6 simulation runs
  - [ ] Next: repetitions 2-5 of everything in the same campaign folders, later 6-10 of Q, K and C
  - [ ] SIM5 has 401 GCC false alarms per clear hour, the other simulations 21-252: look at `false-alarms-runs.csv` after the new evaluation
  - [ ] In the simulation (BBR) every third congestion or more is a `slow sender`; in SIM5 61 % of those start within 3 s after a quality UP
  - pilot: values of section 3 there, and whether clients have their quality back within the 25 s gaps
- [ ] **Study what the bitrate adaptation does to the results, in the audit night and in the real runs (user, 2026-12-26): what does it change, how much, and how?**
  - The question: an UP that fails makes a congestion that nobody planned (`after_up`). How many are there per scenario, controller and queue, and how long do they last? Do they start in the network or in the sender?
  - Detector: share found, delay and false alarms, with and without them (`detector.csv`: `found` and `found_all`)
  - Grouping: the same comparison. The tables do not have it yet; add it if there are many
  - Labels and stimulus: does a lower bitrate end the planned congestions earlier, are they still long enough for the grouping, and is the quality back before the next one (`abr-recovery.csv`)?
  - **The audit runs with a fixed quality**, so it has none of these congestions. It is the reference: what the pipeline does without adaptation. The effect itself shows only in pairs with the same seeds: suite `emulation` (adaptation) against `emulation-fixed` (8 scenarios: Q1-Q5, S8, S11, N5)
  - First numbers (SIM1 in the simulator, BBR, 5 repetitions): 0 of 200 network congestions after an UP with the old waits, 1 of 201 with the short ones; 28 and 32 in the sender. Found 99.0 and 98.0 %. Copa, CUBIC and long congestions are not looked at yet
- [ ] **Why does the detector (GCC) not find a link that is closed for 1 s?** Test B6 of the suite `abr`, 2026-12-26: 0 of 45 found, with every controller. Guess: nothing arrives in that second, so there is no growing delay to see
- [ ] New scenarios: longest one-way path delay is 100 ms (user, 2026-12-25). 50 of the 137 K8 runs go up to 150 ms (D3, D5): shorten them
- [ ] New scenarios: review the mild ones and reduce them. What the pilot showed (p1, p2, p3, p6; one event of each kind per run, 40 and 60 Mb/s links, so a first indication only):

  | Event | Frame delay above normal | Labelled congested | Use |
  |---|---|---|---|
  | 90 % load, 5 s | 16-26 ms | never | only as a "no congestion" case, a few are enough |
  | 130 % load, 6 s (UDP) | 105-1070 ms | every client behind the link | main congestion case |
  | 8 TCP flows, 6 s (p6 only) | 157-348 ms, no frame discarded | every client behind the link | milder congestion case |
  | Client's own link below its video rate, 5 s | 525-1289 ms | only that client | single-client case |
  | 300 % load for 150 ms | 90-337 ms | 0.3-3 s; not with CUBIC and the 100 ms queue | borderline case |

  Loads in between, from the audit runs: 100 % congests 30-80 % of the clients behind the link, 110 % 86-100 % (RED 57-100 %), from 120 % all of them (RED 81-95 %). Leave at least 10 s after an event: the longest episode went on for 9 s after it (CUBIC, 8 Mb/s client)
- [ ] New scenarios: no CUBIC with random loss, no Copa with jitter in the main campaign (user, 2026-12-25, after the pilot; both are congested all the time). K8 rows to change: CUBIC with loss L06 L07; Copa with jitter M008 M012 M026 M038 M040 M043 M053 M056 M062 M073 F08 F10 J03 L01 (A10 A12: ABR, not run)
- [ ] New scenarios: the next event starts only when the congestion of the one before is over (user, 2026-12-25), and the run must not become much longer. In the second pilot, without p5 and p8, the congestion went on for up to 7.9 s after an event (CUBIC, 8 Mb/s client; Copa up to 3.2 s), so 10 s after an event is enough there. With events of 5 s that is one event per 15 s, about 6 in a run of 100 s. Shorter events save more time than shorter gaps. With CUBIC and RED, or BBRv2 with 1 % loss, no useful gap is long enough (up to 27 s). `recording.warnings` reports a client that is still congested when the next event starts
- [ ] **Rule for new scenarios (user, 2026-12-26): links congested at the same moment must affect different clients.** No client may have two congested links on its path at once, for example its leaf link and the core. The grouping ground truth relies on it (`design/grouping.md`)
- [ ] New scenarios, for grouping: congestion on two or more such links at the same moment, and some congestions of 30 s or more. The pilot never had two links at once, so it cannot test grouping (`repo-clean-fix.md`, step 9)
- [ ] **Grouping score for fq_codel (user, 2026-12-26, later):** it has to differ a little from the other queues. Reason to discuss: every client has its own queue there, so clients on the same congested link do not share a queue and their delays need not move together. Until then look at the `fq_codel` rows apart from the others
- [ ] For the paper, on the final campaign: repeat the robustness table and the random-loss result (NOTES, "Insights for the paper")
- [ ] New scenarios: leave every client enough calm time (more than 10 % of the run), otherwise its normal latency is measured too high and episodes are missed. Check `ambiguous_s` and `clear_s` in `truth/congestion-clients.csv` of the pilot runs. Too little: lower the loss or the bitrate
- [ ] Hayes scenarios (`evaluation/baselines/hayes-2020/scenarios.py`): change them a little so that they have enough calm time too. In an old smoke run the clients were congested 86-93 % of the time. List every difference from the paper in [baselines](design/baselines.md)
- [ ] Pilot of the 26 scenarios: the checks of [scenarios](design/scenarios.md), section 11, and the open decisions of section 10. The suites are written (`emulation`, and `emulation-fixed` without bitrate adaptation, 2026-12-26)
- [ ] Remove K8 (`experiments/k8/`) when the new campaign works

## 2. Before the first campaign

- [ ] Congestion truth, BBRv2: short episodes without congestion in the network. The sender cuts its window to about half (probably ProbeRTT), and a keyframe then waits in the sender; no loss, smoothed RTT below 1.2 x minimum. 14 of 43 episodes in the K8 `e-tcp` check run, 18 of 66 in `e-mix`, 9 of 75 in `e-hjoin`, 0 of 20 with CUBIC. Check these counts again with the bitrate adaptation
- [ ] FlowBot scenario capacity-60Mbps in the testbed: every bottleneck is overloaded from start to end, 25-26 of 37 clients have no normal latency (two runs), so the congestion truth cannot label them. Same problem as Hayes (section 1)
- [ ] Read them: health checks, no sending pauses, no lost trace events, new queue limit in place
- [ ] Check the load of tcp and web events

### Look at again when the real scenarios are scored (user, 2026-12-26)

Seen in the audit runs:

- [ ] Random loss: with 1 % loss BBRv2 and CUBIC slow down on an empty network too, and even ctrl gets labels (NOTES, insight 2). Check the labels of ctrl and the share of `slow sender` in every run with loss
- [ ] False alarms of GCC: most come from the keyframes of all clients arriving at the same moment (NOTES, insight 5). Look at them apart, and compare with a few runs with shifted keyframes
- [ ] Unstable test: `test_old_frames_are_cancelled_on_a_narrow_lossy_link[cubic]` failed once on a busy machine and passed 29 times. If it fails again, write down the message; it may be its 20 ms margin, or a frame that really waited too long. In the real runs, check that no frame starts later than 500 ms

### The cause rule `network` (agreed with the user, 2026-12-26)

The rule stays as it is (`design/ground-truth.md`, section 6). It is a good estimate, not a proof: its values were chosen on the audit runs.

- [ ] New scenarios: add a few runs with a known answer (noise without congestion, planned overload), to test the rule on data it was not chosen on
- [ ] Report the results with 25 % and 75 % beside 50 %
- [ ] Show apart: CUBIC behind PIE, RED and CoDel (the queue is short while CUBIC is still slow, so an overload can be called `recovering`), and fq_codel (the link can be congested by others only)

## 3. Detector and baselines

- [ ] GCC-based detector (`evaluation/detector/gcc.py`): uses every packet since 2026-12-25. Compare the false alarms with the pilot on the next runs. The old rules that hold an alarm are on `grouping-v2` (`analysis/scripts/persistence`).
- [x] **Second detector beside the unchanged GCC: GCC + 30 ms** (approved by the user and built 2026-12-28, `evaluation/detector/gcc_30ms.py`, [rules](design/detector-scoring.md)). First trial on repetition 1: found 86 % instead of 88 %, false alarms 52 instead of 190 per clear hour. The rule was chosen on those runs
  - [ ] Report it on runs that were not used to choose it: repetition 2 and later, and the simulation
  - [ ] Compare with the same rule without GCC: in the trial 50 ms alone found 86 % with 14 false alarms. What does GCC add?
- [ ] **Learned detector (approved by the user, 2026-12-28)** ([training recordings](design/training.md), suite `training`)
  - [ ] User starts the 60 runs (`--repeat 4`, about 5.6 h)
  - [ ] Train a small model of trees on what the sender knows; settings and alarm threshold only on the validation draws
  - [ ] Learning curve with 15, 30 and 45 runs: when 45 is still clearly better than 30, draw more seeds
  - [ ] Only then the test: the 26 + 6 scenarios of the campaign, with the same scorer, beside GCC and GCC + 30 ms
- [ ] **Scenarios with a bad way back, client to server (user, 2026-12-29).** All recordings so far have a perfect one: no loss, jitter, limit or traffic from the client to the server, neither in `training` nor in the 26 + 6 test scenarios (measured on the testbed: at most 0.3 ms of variation). The time from write to ACK, the RTT and missing ACKs all contain the way back, so a detector may alarm although the video arrives in time. Reason and first trials with changed recordings: [learned detector](design/learned-detector.md)
  - [x] Design and code: suite `robustness` ([training recordings](design/training.md))
  - [ ] Some for training, others only as a test. Together with the other frame rates and GOPs, which are missing too
  - [ ] User records them
- [ ] Controlled pairs, same path: Copa with and without jitter; synchronised and shifted keyframes
- [ ] **Check in the pilot (user, 2026-12-26): Copa gets almost no frames through in congestion.** In the Copa test, before the bitrate adaptation, 11-15 % of the congested clients' frames arrived during the 10 s event, in both settings; 41-51 % never left the sender and 38-47 % were sent, lost a packet and were not sent again (the limit for that was 500 ms, now 600 ms). Look again with the adaptation: it lowers the load, but that may not be enough. Found on 2026-12-26 (test B7, `design/abr.md`, section 6): without any other traffic, too, Copa sends 3.3 times what a slow link carries and loses most frames. Whether it also loses its share to UDP and TCP is not examined
- [ ] Copa: the user wants both settings tested (2026-12-26), mvfst's default and `copaUseRttStanding`. Suite `copa`: 4 runs of 80 s, with and without jitter, everything else the same. The user starts it; then choose one for the campaign (server option `copa_rtt_standing`)
- [ ] Run the baselines on the new recordings
- [ ] **SIM1 to SIM6, seeds 3 and 4, have only the ground truth** (user, 2026-12-29). No detector and no grouping method has run on them, so the results are those of seeds 1 and 2; say so in every report. All but RMCAT, about 3.6 h: `.venv/bin/python -m evaluation.partial .sim-runs/2026-12-27_simulation --without rmcat`. RMCAT afterwards, about 4.5 h: the same with `--fill`
- [ ] **`.sim-runs/2026-12-27_simulation` (SIM1 to SIM6, 4 seeds, 179 GB) moves to `/mnt/sbddisk/quiclab-sim-runs/`** (user, 2026-12-30; the user moves it before the runs of `emulation-wayback` and `simulation-hard`). Its `evaluation` folder goes with it, there is no other copy. Commands with the old path, as the one above, need the new one afterwards
- [ ] DC-SBD answers differently each time on the same recording: its clustering (`chinese_whispers.py`) draws without a fixed seed. SIM1, seed 2, several links, share of the right groups found: 0.33 and 0.27. Decide: a fixed seed, or the mean of several draws. A change makes every run be scored again
- [ ] User runs the Hayes and FlowBot scenarios again: their sender limit went from 1 s to 500 ms

## 4. Simulation

The plan is in [scenarios](design/scenarios.md), section 6. The order below is the order of work. Start it when the user has approved the plan; no simulation runs before step 6.

**Make the simulator equal to the testbed** (changes the build identity, so do them in one rebuild)

- [x] 1. Sender: one QUIC stream per frame and the testbed's 500 ms rule; record files with the testbed's columns (2026-12-26)
- [x] 2. Queues: every shaped queue needs a limit in the scenario; RED with the testbed's probability (0.1, one constant for both), averaging weight and drop spacing. Keyframe size, queue limits and background RTT come from the scenario files (step 6)
- [x] 3. The limit of a pfifo follows the link rate, so it stays 150 ms (at least 10 packets)
- [x] 4. Bitrate adaptation: the same code as the testbed (2026-12-26). What a SKIP drops is still open (section 1)
- [x] 5. Comments that named removed pages; byte-for-byte check of one run per queue type, a rate fall, two levels and a large group (`tests/unit/test_sim_run.py`)

**Plans and evaluation**

- [x] 6. Generator for SIM1 to SIM6: suite `simulation` (`experiments/simulation.py`); `run.py` starts the simulator itself, runs go to `.sim-runs/`. N4 of the suite `emulation` is the same plan as SIM1 (2026-12-26). Tests: `tests/unit/test_simulation_suite.py`
- [x] 7. The evaluation and the viewer read simulation runs (`--runs-dir .sim-runs`), also with more than 254 nodes; results by group size and B-cubed. `run.py` evaluates a simulation campaign and writes `disconnects.md` (2026-12-26)
- [x] 8. Memory and time with 1000 clients: about 0.1 MB per client and second, so about 20 GB for SIM4 or SIM5; the evaluation starts only as many runs at once as fit. DCW filters every client once instead of once per pair: 340 s to about 5 s with 100 clients, same answer. Measured on SIM2 (2 min) and on 36 s of SIM4 (6 min). Not measured: a whole run with 1000 clients

**Runs** (the user starts them)

- [ ] 9. Timing run: SIM3 once, then SIM4 once. Check time, memory and disk. Look at the **short congestions at keyframes in calm times**: with keyframes of 4 x SIM2 had 111 outside its events (17 clients, median 0.4 s; with 5 x 277 at 27 clients, all right after a keyframe). SIM1 had none with 5 x. Decide before the campaign
- [ ] 10. Bridge: SIM1 against N4 in the testbed. Tolerance fixed beforehand. Look at BBRv3's phases: on a calm network picoquic is in probe_bw for 98 % of the ACKs, mvfst in startup for 98 %
- [ ] 11. The rest. 10,000 clients last, and only if still wanted

## 5. Later

- [ ] ECN and L4S
- [ ] Fixed client player for QoE
- [ ] Live detector on the server (today everything is replayed offline)
- [ ] Scenario designer in the browser
