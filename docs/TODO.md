# TODO

The only to-do list. Delete an item when it is done; git keeps it. Decisions and facts are in [NOTES.md](NOTES.md). "User" means the user starts it or decides it.

The old campaigns before K8, our own detectors and grouping, and the GT1 / GT2 / GT3 (GT-L) / GT-Q code were removed on 2026-12-25. They are in git at `985546a`.

## 1. Rewrite (user writes these from scratch)

- [ ] Congestion ground truth ([spec](design/ground-truth.md), `evaluation/truth/congestion.py`): values approved 2026-12-25. Open: is a slowdown of the CCA itself congestion (`repo-clean-fix.md`)
- [ ] GT-Q validation table (section 6 of the spec), only after the labels are frozen
- [ ] Sender rule (user, 2026-12-25; the user adds it): when a connection stops being app-limited, lower the video bitrate. Reason: BBRv2 sometimes cuts its own window, the frames then wait in the sender, and the client is labelled congested although the network is not (section 2). Open points:
  - how much to lower the bitrate, how long to wait first, and when to raise it again
  - the rule also acts in real congestion: the clients then send less, so episodes become shorter or disappear. Compare the labels with and without it on the same scenario
  - today every client has one fixed bitrate. The sender logs when the connection is app-limited, for every controller (`<client>-applimited.csv`). An earlier rate adaptation (`qvideo/src/Adapt.h`, share of the congestion controller's estimate) is in git at `6ddd358`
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
- [ ] Pilot of the 26 scenarios: the checks of [scenarios](design/scenarios.md), section 11, and the open decisions of section 10. The suite is written (`experiments/emulation.py`, suite `emulation`, 2026-12-26); it waits for the user's bitrate adaptation
- [ ] Remove K8 (`experiments/k8/`) when the new campaign works

## 2. Before the first campaign

- [ ] Congestion truth, BBRv2: short episodes without congestion in the network. The sender cuts its window to about half (probably ProbeRTT), and a keyframe then waits in the sender; no loss, smoothed RTT below 1.2 x minimum. 14 of 43 episodes in the K8 `e-tcp` check run, 18 of 66 in `e-mix`, 9 of 75 in `e-hjoin`, 0 of 20 with CUBIC. The sender rule in section 1 is meant to solve this; check these counts again after it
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
- [ ] Controlled pairs, same path: Copa with and without jitter; synchronised and shifted keyframes
- [ ] Copa: the user wants both settings tested (2026-12-26), mvfst's default and `copaUseRttStanding`. Suite `copa`: 4 runs of 80 s, with and without jitter, everything else the same. The user starts it; then choose one for the campaign (server option `copa_rtt_standing`)
- [ ] Run the baselines on the new recordings
- [ ] User runs the Hayes and FlowBot scenarios again: their sender limit went from 1 s to 500 ms

## 4. Simulation

The plan is in [scenarios](design/scenarios.md), section 6. The order below is the order of work. Start it when the user has approved the plan; no simulation runs before step 6.

**Make the simulator equal to the testbed** (changes the build identity, so do them in one rebuild)

- [x] 1. Sender: one QUIC stream per frame and the testbed's 500 ms rule; record files with the testbed's columns (2026-12-26)
- [x] 2. Queues: every shaped queue needs a limit in the scenario; RED with the testbed's probability (0.1, one constant for both), averaging weight and drop spacing. Keyframe size, queue limits and background RTT come from the scenario files (step 6)
- [x] 3. The limit of a pfifo follows the link rate, so it stays 150 ms (at least 10 packets)
- [ ] 4. Bitrate adaptation with the same rule as the testbed. **Waits for the user's adaptation in the testbed.** Until then nothing here can be a final result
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

- [ ] ABR in sender and client
- [ ] ECN and L4S
- [ ] Fixed client player for QoE
- [ ] Live detector on the server (today everything is replayed offline)
- [ ] Scenario designer in the browser
