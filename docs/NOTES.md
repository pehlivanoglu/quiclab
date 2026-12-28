# Notes

Decisions, working rules and facts that the code does not show. Newest decisions first. Work to do is in [TODO.md](TODO.md); design is in [design/](design/).

## Decisions

| Date | Decision |
|---|---|
| 2026-12-25 | The values of the congestion ground truth are approved as they are (user, after the second pilot): 100 / 50 / 200 ms, 10th percentile, first 3 s left out. Every episode also has `t_rise`, the time its latency started to rise. |
| 2026-12-25 | New scenarios: an event starts only when the congestion of the one before is over, without making the runs much longer (user). |
| 2026-12-25 | Repository layout (user): `experiments/` starts runs, `evaluation/` reads them (truth, detector, baselines). Testbed runs are in `.runs/`, simulation runs in `.sim-runs/`. Removed code is in git at `6ddd358`. The capacity traces (`configs/traces/`) and the old ground-truth page stay for now. |
| 2026-12-25 | Our own detectors (shadow, cusum and their variants) are no longer used. What stays: the GCC-based detector and the detectors of other papers. |
| 2026-12-25 | Our own grouping algorithms (ECG, SETS, NPR, v2, HDBSCAN) are no longer used. What stays: the baselines of other papers. |
| 2026-12-25 | After the pilot (user): the first 3 s of every connection are not labelled (`STARTUP`); no CUBIC with random loss and no Copa with jitter in the main campaign. |
| 2026-12-25 | Pilot of the congestion ground truth (`experiments/pilot.py`, `.runs/2026-12-25_1932_gt-pilot`), 6 sound recordings, 129 episodes before the 3 s rule, all found again by a separate calculation. In p1, p2, p3 and p6 all 44 expected client-events were labelled, 90 % load never was, and ctrl only at the start of p6. Most of the delay is at the sender (waiting and resending), not in router queues. A 150 ms burst at 300 % gives episodes of 0.3-3 s, except with CUBIC and the 100 ms queue. BBRv2 ProbeRTT (window cut for about 0.25 s) gave two short episodes without congestion. p5 (CUBIC, 1 % loss) and most of p4 (Copa, jitter) are congested all the time, so their normal latency is wrong. |
| 2026-12-25 | Scenarios are designed so that every client has enough calm time to measure its normal latency; the Hayes scenarios will be changed a little for this too (user). |
| 2026-12-25 | Longest one-way path delay in the new scenarios: 100 ms (user). With the 500 ms sender queue limit this gives the 600 ms target. Mild scenarios will be reviewed and reduced. |
| 2026-12-25 | Congestion ground truth defined by the user and implemented: [spec](design/ground-truth.md), `evaluation/truth/congestion.py`. Per client, from frame latency only; GT-Q only validates it after the labels are frozen. The decision time never goes back, also at the end of an episode. Six frames at 30 fps always fill the 200 ms. A server pause is a frame produced more than 1000/fps ms late. The sender now opens one QUIC stream per frame, so new recordings are not comparable with older ones. |
| 2026-12-25 | K8 is no longer run, but its scenario code is kept as the starting point for the new campaign. The user writes the congestion ground truth and the scenarios from scratch. The old code (own detectors and grouping, older campaigns, GT1, GT2, GT3 / GT-L, GT-Q, scorers) was removed; it is in git at `985546a`. Old design: [ground truth](design/ground-truth-obsolete.md), [experiment matrix](design/experiment-matrix.md). |
| 2026-12-25 | One scorer for all experiments. Truth comes from the recording, not from the scenario plan. No code written for a single report. |
| 2026-12-25 | All documentation is in `docs/`: one README, one TODO, one NOTES, and design pages. |
| 2026-12-25 | All recordings of the K8 campaign were deleted by the user. |
| 2026-12-21 | Random loss is 1 % only. The 12 ABR runs are skipped: the sender has no ABR. |
| 2026-12-17 | Baselines, emulation, simulation and our own solution stay in separate folders. Baseline code goes only into `evaluation/baselines/<paper>/`. |

## Working rules

- The user starts all testbed runs, simulation batches and heavy analysis.
- While an emulation run is in progress: no analysis batch and no simulation. Batches run between runs, through `simulation/batch_guard.py`.
- A batch may use all cores but 2. State its cores and peak memory before it starts. The machine has 62 GB; simulation may use up to 45 GB.
- Python is `.venv/bin/python`, version 3.12 or newer.
- Do not edit code that a running campaign uses.
- No run starts with less than 20 GB free; warn below 50 GB. Do not delete, move or compress anything in this repository to free space.
- A run that failed a health check while a batch overlapped it is not reliable and is recorded again.

## Verified facts

### Scenario preparation of K8 (checked 2026-12-25)

- The 250 scenarios match the design: 958 links without a mismatch, and generating the plans again gives identical files.
- In the recordings (since deleted), events started at most 0.59 s late.
- Share of events whose measured load reached the link's capacity: surge u = 1.05: 65 %, u = 1.30: 100 %; ramp u = 1.05: 3 %, u = 1.30: 83 %. A planned event is therefore no proof of congestion.
- The kernel's 1000-packet limit was too small for PIE and CoDel on fast links (fixed 2026-12-25: 150 ms of the link's rate, at least 1000 packets): the queue was full for 0.53 % of the run on average below 150 Mb/s and 11.14 % above 400 Mb/s.
- 31 load checks (19 of them Copa) and 47 surge checks failed because the background traffic fluctuates. These are not set-up errors.
- The four congestion-control groups are not matched pairs: each group has different scenarios. A difference between them is not only the controller's effect.

### Congestion control

- mvfst is pinned to v2026.12.14.00 (`qvideo/CMakeLists.txt`).
- mvfst's Copa runs in default mode, without competitive mode, and does not support application-limited sending. On paths with 10 ms jitter it limits itself to about 7 Mb/s.
- The BBR in the QUIC simulation is picoquic's, not mvfst's. Do not compare their absolute numbers.

### Insights for the paper: how robust the congestion label is

The user wants these in the paper. Measured on pilot `.runs/2026-12-25_2249_gt-pilot` from frame logs and planned events, without router data. One run per setting, so **measure them again on the final campaign and quote those numbers**.

**1. The label depends little on the chosen limits.** Seven runs (without p5, 1 % loss, and p8, RED), 77 (client, event) pairs that should be congested. One value changed at a time; `CLEAR` is half of `LATE` unless it is the one changed. "Outside" are episodes that overlap no event expected to congest that client; 30 of the 41 follow a deliberate 150 ms burst at 300 % load.

| Setting | Pairs labelled | Episodes | Outside | On ctrl | Time congested | Time ambiguous |
|---|---|---|---|---|---|---|
| **as used** (`LATE` 100, `CLEAR` 50, `HOLD` 200 ms, 10th pct., 3 s) | 75 | 120 | 41 | 1 | 12.3 % | 1.27 % |
| `LATE` 50 ms | 77 | 158 | 71 | 4 | 13.1 % | 3.07 % |
| `LATE` 75 ms | 75 | 133 | 54 | 4 | 12.6 % | 1.86 % |
| `LATE` 150 ms | 74 | 94 | 17 | 0 | 11.6 % | 0.97 % |
| `LATE` 200 ms | 74 | 90 | 14 | 0 | 11.3 % | 0.74 % |
| `CLEAR` 25 ms | 75 | 119 | 40 | 1 | 12.4 % | 3.38 % |
| `CLEAR` 75 ms | 75 | 121 | 42 | 1 | 12.2 % | 0.44 % |
| `HOLD` 100 ms | 77 | 148 | 60 | 4 | 12.3 % | 1.17 % |
| `HOLD` 300 ms | 74 | 94 | 20 | 0 | 12.1 % | 1.45 % |
| `HOLD` 500 ms | 74 | 82 | 8 | 0 | 12.1 % | 1.55 % |
| normal = 5th percentile | 75 | 120 | 41 | 1 | 12.3 % | 1.32 % |
| normal = 25th percentile | 75 | 119 | 40 | 1 | 12.2 % | 1.16 % |
| normal = median | 75 | 114 | 35 | 0 | 12.1 % | 1.06 % |

- What changes is the number of short episodes, not which events are found or how much time is congested.
- The two pairs not labelled: fq_codel, 2.5 Mb/s clients; 90 % of their frames were less than 60 ms late, so nothing was there to label.

**2. Random loss alone rarely gives a label, and it depends on the congestion control.** ctrl shares no bottleneck. In the pilot (BBRv2, 1 % loss, 170 ms round trip) 14.5 % of its frames were more than 100 ms late, but it had no episode: late frames stand alone, and an episode needs 200 ms of them in a row. The audit runs of 2026-12-26 correct this: with 1 % loss ctrl was labelled 13 times with BBRv2 and 9 times with CUBIC, never with BBRv3 and Copa. The network is empty there; the sender slows down by itself.

**3. The label can be recomputed.** A separate program written from the text of the spec gives the same 179 episodes for 65 clients, within 1 us.

**4. Timing.** Median time after the start of an overload event: latency starts to rise 0.14 s, label 0.44 s (90th percentile 0.72 and 0.89 s). An alarm in between is early, not false.

**5. Keyframes at the same moment cause most false alarms of GCC.** Audit runs: when the keyframes of the clients are shifted, the false alarms per hour of clear time fall from 819 to 3 (BBRv2), 809 to 0 (BBRv3), 132 to 0 (Copa) and 96 to 0 (CUBIC).

**What the labelled congestions do to the viewer** (27 December 2026; 26 emulation runs, one repetition; computed for a player that shows every frame 600 ms after production):

- Nearly all missed frames (99.9 % or more) lie inside labelled congestions, so the label misses almost no harm
- A frame was missed in 68 % of the 3883 network congestions, in 11 % of the 422 of a slow sender, and in 1-2 % of the episodes shorter than 1 s
- From the rise of the latency to the first missed frame: median 0.9 s
- GCC finds 92 % of the harmful network congestions and 77 % of the others. Where it finds a harmful one, the first frame is missed 0.7 s after the alarm (median)

**What is there at GCC's false alarms** (same runs, 9576 alarms): a real but short router queue. It grew by 42 ms in the 0.5 s before (median), and by 30 ms or more at about 80 % of the alarms, against 12 % of random clear moments. In 72 % a frame was 50 ms or more late, against 30 %. None came without a growing queue.

### To disclose in the paper

- GT-L uses the same packet timing that a delay-based detector reads.
- The window that matches alarms to episodes changed from 10 s to 2 s on 2026-11-19/20, and the headline recall measure changed on 2026-11-21, both after results had been seen.
- The simulation contains one change to ns-3 ([simulation](design/simulation.md#patch-to-ns-3)).
- The four controllers were not tested on matched scenarios.

## What earlier work showed

Taken on 2026-12-25 from the old reports before they were deleted. Two sources, not comparable with each other:

- **November:** up to 946 emulation runs with BBRv1 and Copa. These recordings and the report files no longer exist here.
- **December pilots:** 12 K8 runs (100 clients, seed 1), plus 6 Copa runs. Exploratory. Some recordings contained sender pauses that were found later.

Quote none of these numbers in the paper without a new run. They say what to expect and what to check.

### GCC-based detector

The detector is libwebrtc's delay-based overuse detector with default values (`evaluation/detector/gcc.py`). Call it that, not "GCC": there is no rate control.

- **Alarm time.** Time an alarm when the ACK reaches the sender. Older GCC delays used the arrival at the client and are too early by the return path (10–73 ms, by RTT).
- **It marks starts, not duration.** An alarm lasts 0.3 s at the median and covers 5–6 % of the congested time. A separate rule must hold the alarm.
- **Onsets (pilot, GT-L):** a new alarm in 76 % of the episodes, but the same alarms shifted in time already reach 50 %. Always quote the chance level too. Median delay 0.4–0.45 s.
- **False alarms:** 305 per hour of calm time in the pilot. 97 % start within 300 ms after a keyframe, and clients with the same keyframe phase alarm together without a shared cause.
- **Why it is late:** its 20-update window spans about 0.4 s. **Why it misses:** the smoothing flattens the slope (65 % of the misses).
- **It cannot see a high but flat delay.** This is most of what it misses under Copa.
- Removing the smoothing makes it faster, only at an unusable false-alarm rate. Subtracting the expected keyframe bump helps where the bump repeats.

Holding the alarm on top of GCC (pilot, D0–D6):

- Comparing the delay with a reference from before the alarm works well on a clean long queue (coverage 0.99, precision 0.94), and poorly on short or wandering queues.
- Without a fallback reference, 23 of 100 clients got an alarm that never ended. The fix: use the clean samples before the alarm until a full reference block exists.
- A receiver clock drift of 20 ppm already hurts the hold rule. The testbed has one clock and does not show this.
- Even a perfect release after each GCC alarm reaches only IoU 0.53 against GT1, because GCC does not announce the rest.
- In November, GCC with a fixed hold of 3–6 s kept the alarm on at the moment of harm in 72–78 % of the cases (12 runs).

### Limits for any sender-side detector

- The first affected measurement is back about one RTT after the onset. An alarm within 300 ms is out of reach for most clients above 200 ms RTT.
- Most of the latency is decision time, not waiting.
- 10 ms of path jitter hides small queues.

### Sender queue as a signal

- It does not prove network congestion. Copa on jitter paths fills it while the router is empty: 29–81 % of the dropped frames fell outside GT1, against 0–4 % without jitter.
- It is not earlier than the packet delay, and it separates congested from normal time worse (AUC 0.61–0.89 against 0.95–0.99).
- It is useful as its own output: "the controller does not serve the video".
- After a drop the queue is empty until the next keyframe, so zero does not mean healthy.

### Baselines of other papers

Grouping in November (246 runs, 90 configurations; mean over configurations, read at our own detector's events):

| Method | F1 | ARI | Exact groups |
|---|---|---|---|
| FlowMate | 0.949 | 0.853 | 0.810 |
| DCW | 0.708 | 0.230 | 0.255 |
| Hayes et al., corrected | 0.706 | 0.258 | 0.222 |
| dcSBD (FlowBot's code) | 0.648 | 0.190 | 0.116 |
| RFC 8382, corrected | 0.599 | 0.178 | 0.095 |
| FlowBot | 0.414 | 0.004 | 0.000 |
| all clients in one group | 0.625 | 0.000 | 0.000 |

- **The Hayes row was made with a bug** (clustering started too early, fixed on 2026-12-25). Do not cite it; compute it again on the new recordings.
- **FlowMate** is the strongest rival. It needs time: 0.301 exact after a group's first event, 0.793 after ten. It splits a single leaf of 100 clients into 2–3 groups.
- **FlowBot** never groups when fewer than 10 flows are flagged. Retraining on our data, and giving it the true congested flows, did not help: its vectors do not separate the leaves (AUC 0.47–0.79). At 1000 clients one 1.5 s window takes about 1.5 s on one core.
- **Leaves that are always congested at the same time** cannot be separated by event timing. In the FlowBot-style scenarios with all leaves loaded together, DCW was best (exact 0.76 in the cold-start runs).
- **fq_codel** has no shared queue, so clients behind it do not show a common delay. Score it separately.

Our own dropped methods, for the record: the CUSUM detector had fewer false alarms than GCC (1.4 against 17.5 per calm hour in November) and was faster, but in the December pilot it raised a new alarm in only 35 % of the GT-L episodes. Our grouping v2 reached 0.838 exact on the 246 runs above, and HDBSCAN on delays 0.906.

### Delay shape (Hayes, Ferlin, Welzl 2014)

Tested on 30 runs. The rule "negative skew means congestion" holds for pfifo, and for CoDel when its queue is full. It is weak for RED and PIE and fails for fq_codel and cake.
