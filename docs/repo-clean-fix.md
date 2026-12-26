# Pipeline check (temporary file)

We check every step of the testbed in order. Each step goes theory, code, test, and only then the next one starts. When all is done this file is deleted and the lasting decisions move to `NOTES.md`.

## Status

| # | Step | Theory | Code | Test |
|---|---|---|---|---|
| 3 | Run: network, video sending, background traffic | done (bitrate rule open) | **written** | **done**: unit tests and 9 pilot runs |
| 4 | Recording | done | done (two small fixes) | **done**: 9 pilot runs |
| 5 | Health check | done | done | **done**: 27 broken copies of a run, and all runs on disk. The recording of the settings and the code version waits for the next run |
| 6 | Ground truth | done (CCA question postponed) | done | **done**: independent calculation, pilot runs |
| 7 | Detector (GCC only) | done | done | **done**: same states as libwebrtc, pilot runs |
| 8 | Detector scoring | done | done | **done**: hand-made cases, copy of the pilot |
| 9 | Grouping: rules and ground truth, no method of our own | done | done | **done**: made-up cases, pilot runs; two links at once waits for the new scenarios |
| 10 | Grouping scoring | done (fq_codel later) | done | **done**: made-up cases, copy of the pilot; two links at once waits for the new scenarios |
| 11 | Report | done | done | browser, pretend runs and the pilot recordings; a real campaign is still missing |
| 1-2 | Scenario design and preparation (**last**, user) | first look done | - | - |
| - | Simulation: same changes as the testbed (**very last, must be done**, user) | - | - | - |

## Step 3: Run

**Done and tested** (pilot `.runs/2026-12-25_2138_gt-pilot`, 9 sound recordings)
- [x] Base RTT of 20-50 ms on the TCP paths (one value per bottleneck, from the seed)
- [x] No send queue of our own; frames go straight to QUIC. A frame of which no byte has left within 500 ms is cancelled; no waiting for the ACK, and the frames after it are still sent (user: no GOP rule). A started frame is finished, otherwise a slow link delivers almost nothing (measured)
- [x] App-limited log for every CCA: `<client>-applimited.csv`
- [x] pfifo is always 150 ms (K8 and pilot; Hayes and FlowBot keep the queues of their papers)

**Good to know**
- A frame that has started is finished, so it can still arrive later than 500 ms plus the path delay
- If a link gets slower during a run, a pfifo queue becomes longer in ms, because the limit is in packets. K8 has no such event. The pilot has one, and its queue is sized for the slow rate. The Hayes simulation has them too, as in the paper

**What the pilot showed**
- The 500 ms rule holds for every client and CCA: the latest first byte left after 505 ms, and no cancelled frame reached a client
- The app-limited log works for all 4 CCAs: close to 1 on a calm network, close to 0 in congestion
- pfifo queues reached 125 ms, not 150: the limit counts 1500 B packets and ours are smaller. One Copa run reached 147 ms (TCP on the link)
- Every expected client was labelled in every event, except the two 2.5 Mb/s clients under fq_codel, which protects small flows. ctrl never was
- Frames can still arrive 1-3 s late. Most of that time comes after all bytes have left once: lost packets are resent (mean 0.5-1.2 s in the frames over 1 s)

**To decide**
- [ ] CUBIC with RED: the 8 Mb/s client was congested for 66 of 92 s, starting before any event. Cause: all clients send their keyframe at the same moment, the burst makes RED drop a few packets (31 in 20 s, all within 71 ms of a keyframe, at 48 % load), and CUBIC on a 160 ms RTT can carry 8 Mb/s only with less than about 1 loss in 4000 packets
- [ ] BBRv2 with 1 % loss on long paths: clients congested for 25-59 s, many short episodes without an event. Cause: BBRv2 lowers its rate estimate after rounds with loss. In calm time after an event the estimate stayed below the video rate (1.6-2.2 for 2.5 Mb/s) with no queue in the network
- [ ] BBRv3 with 10 ms jitter: 6 short episodes that no event explains, all at a ProbeRTT. Cause: ProbeRTT cuts the window to half of rate x minimum RTT, and jitter makes the minimum far too small (13 ms, typical RTT 47 ms), so almost nothing is sent for 0.2-0.4 s
- [x] Late resends (user, 2026-12-25): when a frame is older than 500 ms and all its bytes have left once, nothing of it is sent again; if a packet of it is lost, the frame is cancelled. Tested on a loopback link for 6 CCAs and in 9 pilot runs (`.runs/2026-12-25_2249_gt-pilot`): frames later than 1 s fell from 1954 to 20, frames that arrive went down by 0.2-6 points, frames within 600 ms changed by -3.1 to +1.3 points. Cost on a link that stays too slow (1.8 Mb/s for 2.5 Mb/s of video): fewer frames arrive, 37-67 % instead of 58-70 %, Copa 15-20 % instead of 67 %. Within 600 ms the difference is 0-10 points, and Copa gains (6-7 % to 15-20 %)

- [x] Keyframes of all clients stay at the same moment (user, 2026-12-25); shifted keyframes are for the scenario design
- [x] No client comes back after leaving (user, 2026-12-25). A scenario with a second join is refused, and the code for second sessions is gone

**Open**
- [ ] Bitrate rule: lower the quality when the connection has not been app-limited for X ms. Open: X, how much lower, when to go up again. X is needed because the connection leaves the app-limited state for a moment with every frame, also on a calm network

**Not a problem (decided)**
- The same seed does not give exactly the same run
- A short queue (RED, CoDel, PIE) alone does not pass the 100 ms "late" limit. The rest of the delay comes from waiting in the sender and from resends

**To state in the paper**
- BBRv2 in mvfst is a mix of v2 and v3; Copa has no competitive mode
- The client sends an ACK every 10 packets or after 25 ms at the latest
- The return path of the ACKs is never congested

**Found sound:** frame timing (at most 5.5 ms late), one clock, the control client, leaving out the first 3 seconds

## Step 4: Recording

**Question:** does a run write down everything the later steps need, on one clock, without gaps?

**Checked on the 9 pilot runs**
- [x] One clock: the wall clock and the monotonic clock moved at most 8 us against each other during a run
- [x] Every frame a client logs has the same size and send time as in the sender's log; no packet or frame is logged twice
- [x] Every ACK carries the client's receive time, so one-way delay is known for 96-100 % of the packets; the others were lost or had no ACK yet
- [x] No gaps: one-way delay has a row every 5 ms, sender state every 50 ms (longest gap 53 ms)
- [x] The router trace's packet counts match the kernel's counters (a health check of every run)
- [x] RTT and window of iperf3 flows were empty when a flow had several TCP connections: fixed (mean RTT, summed window)

**Good to know**
- The client notes a frame when its program reads it, not when its last packet reaches the network card
- `app_limited` in `-acks.csv` is the CCA's own flag, always 0 with CUBIC and Copa. Use `-applimited.csv`

**Tested in the pilot** (`.runs/2026-12-25_2249_gt-pilot`)
- [x] RTT of the TCP flows (40 ms without a queue): 48-53 ms with PIE after the first second, 150-184 ms with the 150 ms pfifo queue
- [x] No frame disappears: each one arrived or is in `-drops.csv`
- [x] The new client `b3` has all its files
- [x] `-sent.csv` of the cross traffic missed the last 100 ms (a third of a 150 ms burst; the traffic itself was right). Fixed, unit tests only

## Step 5: Health check

**Question:** does the check notice a run that did not go as planned or was not written down completely?

`quiclab/recording.py` is the one check for all experiments. It never judges the result: a congested or strange run is sound.

- [x] Before: 18 copies of a sound run, each broken in one way; the check noticed 2 (all clients silent, lost tracer events)
- [x] Now it notices all 18. New: failed or late events, a client or server log that is missing or ends early, cross traffic that was not sent, a wrong link rate, an incomplete router trace, a busy host CPU, missing labels
- [x] No false alarm: all 9 runs of the new pilot are sound. Older runs fail only for what they really lack (no app-limited log, a client that comes back, the old sender)
- [x] Five more checks (user, 2026-12-25): the network settings that `tc` reports are the planned ones; the CCA and the video rate are the planned ones; every frame arrived or was cancelled; the wall clock did not move; the code version is written down. Nine more broken copies, all noticed, and no false alarm on the pilot. The settings of 13 plans were also installed with the real `tc` on dummy interfaces: all the same as planned
- [x] Warnings, apart from the check: ctrl was congested, a client without a normal latency, an expected client that was never congested, uncommitted code. They never cause a new recording, because that would pick the results. The pilot prints them
- [ ] Next run: look at `qdiscs.txt` (now both ends of every link, with the link rates) and `code.json`. Older runs have neither, so the check now calls them faulty for that
- [x] Every runner prints the warnings (`quiclab/campaign.py`)
- The limits are in the file, with the normal values next to them. They are set by hand, far from the normal values
- [x] The Hayes and FlowBot runners call the check (`quiclab/campaign.py`)

## Step 6: Ground truth

**Question:** does the label mean what we say, and does it depend much on the values we chose?

Theory pass, measured on pilot `2026-12-25_2249` from the frame logs and the planned events only (no router data). "Normal runs" are the 7 without p5 (1 % loss) and p8 (RED), one run per setting.

- In the normal runs 75 of 77 expected (client, event) pairs are labelled. In the other two (fq_codel, 2.5 Mb/s clients) 90 % of the frames were less than 60 ms late, so there was nothing to label
- 41 episodes of the normal runs lie outside the events that should congest: 30 follow the 150 ms burst at 78 s (0.2-3 s long), 10 are in the BBRv3 run with jitter, 1 is during the mild load
- The values matter little: `LATE` 75-200 ms finds 74-75 of 77 and gives 11.3-12.6 % congested time (12.3 % now). `BASE_PCT` 5-50 changes almost nothing. `LATE` 50 or `HOLD` 100 label ctrl more often (4 instead of 1). `HOLD` 300 halves the episodes outside events (20) and loses one pair
- Random loss alone gives no label: ctrl with 1 % loss has 14 % late frames and no episode
- An episode ends at most 0.5 s after its last late frame. Ambiguous time is 1.3 %

Decided (user, 2026-12-25), coded and tested:
- [x] All values of section 3 stay. The full table and the random-loss result are in `NOTES.md` for the paper
- [x] Every episode has `t_rise`, the time the latency started to rise. Step 8 uses it: an alarm between `t_rise` and `t_onset` is early, not false
- [x] The health check warns when a client's normal is more than 50 ms above its planned path delay (pilot: 0-24 ms), and when a client is still congested from before as the next event starts
- [x] A separate calculation from the text of the spec gives the same 179 episodes for 65 clients

Open:
- [ ] 14 of 179 episodes start less than 1 s after the previous one. In 13 of them no new event started between the two: one congestion paused and came back. Once (p4, BBRv3 with jitter) an event started 0.4 s after a slowdown of the CCA itself. More time between events (`TODO.md`) cannot remove these, so step 8 decides whether the scorer joins them
- [ ] The question about the CCA (below) and the renewed event table in `TODO.md`

## Step 7: Detector

**Question:** does the GCC-based detector work correctly? Its performance matters less for now (user, 2026-12-25). Our own detector is not decided.

- [x] `evaluation/detector/gcc.py` reads a run and writes `<RUN>/detector/gcc.csv` (every alarm, timed when the ACK reaches the sender)
- [x] Compared with libwebrtc's own source, compiled and fed the same packets: no difference in 213,496 updates of 65 recorded clients and 38,036 updates of 200 made-up traces. Before that, 2 recorded clients differed by one update each, from rounding at exactly 5 ms; the detector now counts in whole us
- [x] First look on pilot `2026-12-25_2249` (not the final scorer). Six runs without jitter, loss or RED: an alarm in 91 of 94 episodes (chance 29-48 % per run, alarms shifted in time), a median of 0.2-0.3 s after the latency starts to rise; 28 came before the label starts. 300 false alarms per hour of calm time; about a third fall in or just after a load event, more than a third within 300 ms of a keyframe. ctrl: none
- With jitter, loss or RED (p4, p5, p8) an alarm in only 38 of 85 episodes. Most of the extra episodes there come from the CCA itself
- An alarm lasts 0.1-0.2 s and covers 2-20 % of the congested time. GCC marks the start only. Step 8 must decide what is scored: the start, or also the duration
- [ ] Our log gives GCC one packet per ACK, about 13 % of the packets; libwebrtc sees all. With one value per 5 ms of sending (from `-owd.csv`) false alarms fall from 279 to 195 and those near a keyframe from 105 to 24, with the same episodes found (92 of 94). Proposal: log the receive time of every packet and use it. Needs new runs

## Additions to steps 3-7 (approved by the user, coded and tested 2026-12-25)

- [x] The server logs the arrival of every packet (`owd_us` in `-pktacks.csv`), and GCC uses all of them. Tested on loopback with 6 CCAs. The effect on a real run is still to be seen; older runs are read as before
- [x] `evaluation/truth/cause.py`: the cause of every episode from the router records, for scoring only
- [x] `quiclab/campaign.py`: the one way to start a run, check it, print the warnings and record a bad one once more. Pilot, K8, Hayes and FlowBot use it. Not tried with a real run yet

First causes, pilot `2026-12-25_2249` (one run per setting, so a first indication for the postponed CCA question):

| Runs | Episodes | Caused by the CCA | Share of the congested time |
|---|---|---|---|
| 7 runs without p5 and p8 | 120 | 12 (9 of them BBRv3 with jitter) | 4 % |
| p5: BBRv2, 1 % loss | 44 | 34 | 70 % |
| p8: CUBIC, RED | 15 | 5 | 37 % |

GCC against the cause, 7 runs: an alarm within 0.5 s of the rise in 96 % of the 108 network episodes (chance 7 %) and in 17 % of the 12 CCA episodes (chance 10 %). It sees queues, not a slow sender.

## Step 8: Detector scoring

- [x] Rules approved by the user (2026-12-25) and written in [detector-scoring](design/detector-scoring.md): found = an alarm within 1 s of the rise; a later one is neither found nor false; episodes less than 1 s apart are one; network congestions are the main result
- [x] `evaluation/scoring/detector.py`, the one scorer. Tested on hand-made cases and on a copy of pilot `2026-12-25_2249`
- [x] The cause is written for every part of an episode (user): network, recovering, slow sender, other

First result, GCC on the pilot (one run per setting; one packet per ACK, as recorded then). Mean over the 9 runs:

| Started by | Congestions | Found within 1 s | Chance | False alarms per clear hour |
|---|---|---|---|---|
| Network | 136 | 87 % | 12 % | 319 |
| Slow sender | 27 | 0 % | 5 % | |
| Other | 2 | 0 % | 10 % | |

In the 7 runs without p5 and p8: 104 of 109 network congestions (chance 14 %).

Share of the congested time in those 7 runs: network 79 %, **recovering 20 %**, slow sender 0.4 %. So the CCA rarely starts a congestion there, but often makes it longer. With p5 (BBRv2, 1 % loss) recovering is 114 of 237 s and slow sender 42 s; random loss probably slows the recovery there. With p8 (CUBIC, RED) recovering is 52 of 133 s.

Open:
- [ ] Do recovering and slow sender count as congestion? Decided with their share in the real runs (user)
- [ ] Why the CCAs recover so slowly (see "find out why" below)

## Step 9: Grouping

**Goal of this step (user, 2026-12-26):** set the rules and the theory right, not develop a method. We have no grouping method of our own; the methods of other papers (DCW, RFC 8382, Hayes, FlowMate, FlowBot's dcSBD) are in `evaluation/baselines/`.

Theory set by the user on 2026-12-26, coded and checked on the pilot. Rules, values and the check: [design/grouping.md](design/grouping.md).

- [x] A group = the clients congested on the same link at the same moment. Who and when: the congestion ground truth. Where: the router records
- [x] A client is congested at one link at a time; the scenarios must guarantee it (`TODO.md`)
- [x] Code `evaluation/truth/groups.py` with tests; the cause results did not change
- [x] Clients that come and go: DCW, RFC 8382, Hayes and dcSBD stopped with an error in `p6` and `p7`. Now every client takes part from its own start to its own end (`run_reader.Run.span`). The methods themselves are unchanged. In the 7 runs where nobody comes or goes, DCW, both RFC 8382 versions and Hayes give the same files as before; dcSBD draws at random without a seed, and with a fixed seed it is the same too (3 runs)
- Scenarios need two or more links congested at the same moment and some congestions of 30 s or more (Hayes's method gives its first answer after 10.5 s of data, RFC 8382 as we run it after 21 s). Both are in `TODO.md`

## Step 10: Scoring of the grouping

Rules approved by the user on 2026-12-26, code `evaluation/scoring/grouping.py` with tests. Everything is in [design/grouping.md](design/grouping.md).

- [x] Tested on made-up cases and on a copy of the pilot with 6 methods. `exact` computed a second time in another way: 36 values, largest difference 0.0014
- [ ] **fq_codel needs a different scoring** (user, 2026-12-26: later). It is in `TODO.md`
- [ ] The second question (who shared a link during the whole run) has no measure yet
- The pilot has one congested link at a time, so "all in one group" gets 100 %. Its numbers say nothing about how good a method is

## Step 11: report (2026-12-26)

Theory (rules agreed with the user):

- [x] Every number says how many runs or configurations it comes from
- [x] From 8 configurations on a mean has a 95 % interval. It comes from drawing the configurations again, not single congestions, because the congestions of one run are not independent
- [x] The share found by chance and the answers that know nothing stand beside the results
- [x] Faulty runs are left out, but listed with the reason
- [x] The version of the code is shown, and whether it had uncommitted changes
- [x] fq_codel stands apart; "one congested link" and "several congested links" are never mixed
- [x] The reader sees first what limits the numbers (few configurations, no repeats, only one link)

Code:

- [x] `experiments/run.py` and `quiclab/campaign.py`: the one runner. The loops of the pilot, Hayes and FlowBot are gone
- [x] `evaluation/campaign.py`: all steps for a campaign, one `results.json` and CSV tables
- [x] `evaluation/viewer/`: campaign results, one run, runs beside each other
- [x] Score button in the viewer (`evaluation/viewer/job.py`): same as `python -m evaluation.campaign`, one campaign at a time, refused while runs are recorded; pressed in Chrome on a copy of two pilot runs
- [x] Added to what the user asked: planned events against the labels, jump from a number to the moment in the run, a second campaign beside the first

Test:

- [x] Runner with a pretend `docker`: background, status, stop, stop at once, going on, a second campaign refused. Unit tests for faulty runs, disk and memory
- [x] Evaluation of the 9 pilot recordings: 25 s, 0.5 s when nothing changed. The grouping table equals the scorer's own (dcSBD draws random numbers)
- [x] Viewer in Chrome: 80 checks, among them shown values against the recorded ones, zoom, links, broken and missing runs, narrow window
- [x] Every number once more (user, 2026-12-26), with separate code that starts from the recordings and uses nothing of `evaluation/` (the packet matching of the router trace, the GCC alarms and the methods' answers were taken as they are). On the 9 pilot runs: labels 846 values, causes and links 1,739, detector, grouping, intervals and planned events 7,005, the numbers on the results page 3,681, chart points about 400,000. Four numbers changed on purpose were all noticed. Faults found and corrected:
  - The chart "Frames that never arrived" counted cancelled frames twice
  - An alarm that came too late was listed as "none"
  - The false alarms had no interval in the rows of rare causes
  - **Player buffer:** the client forgot frames that were cancelled before its first frame was complete. Its player model then stood still and wrote 0 for the whole run (15 clients in 9 pilot runs, a4 in all). Corrected in `qvideo/src/Client.cpp`, with a test. No label or score uses this buffer. The viewer leaves these series out in older recordings
- [ ] A real campaign with `run.py` (the next pilot)

Good to know:

- Pilot, planned events: 29 of 45 went exactly as planned. 9 of the other 16 are the event `short` (150 ms at 300 %): the plan expected no congestion, but the queue it leaves lasts longer than 200 ms, so the clients are congested. That was a wrong expectation, not a wrong label. The other 7 are jitter (1), random loss (1), CUBIC with RED (3) and fq_codel (2). For the new scenarios: expect congestion from `short`, or make it shorter
- The player buffer is a model in the client: the first frame plays `buffer_ms` (600 ms) after it arrived, every next one a frame interval later; a late frame stops the picture and moves everything after it. No video is decoded
- Recordings from before 26 December have no network settings and no code version. They count as sound when nothing else is wrong, with a note
- [ ] The viewer and the evaluation do not read simulation runs (simulation step, user 2026-12-26)

## Audit runs (the test night)

Runs whose right answer is known before they start, to check everything done under "clean" and "fix", the runner included (user, 2026-12-26). The user starts them, then every step is checked with them. They are no results for the paper. Suite: `experiments/audit.py`; the plans are tested with a separate calculation in `tests/unit/test_audit.py`.

1. `run.py start audit-quick`: one run of each main kind, 10 runs, about 20 minutes. Checked before the night starts
2. `run.py start audit --repeat 3`: 169 runs, about 8 h 05 min

| Kind | What happens | Checks | Right answer |
|---|---|---|---|
| calm | Nothing, 240 s, 4 CCAs | CCA slowing down by itself, false alarms | no congestion |
| delay | Path delay +30 to +200 ms for 3 s, 0.6 s, 0.1 s | the label's limits and its timing | clear below 50, ambiguous to 100, congested above; 0.1 s is too short |
| load | Two leaves at 80-150 % | from which load on there is congestion | none up to 90 %, all from 120 % on; 100 and 110 % are open |
| noise | Only loss (0.1, 1 %) or jitter (10 ms) | cause of a label, detector | nothing caused by the network |
| group | One, two, three links at once, shifted, one for 35 s; 5 queues, also with TCP and with keyframes at different moments | links, groups, grouping scores | the clients behind each link |
| churn | Clients leave, join, pause during congestion | labels and groups with changing clients | as planned |
| fast | A leaf of 400 Mb/s: 64 TCP flows, then UDP at 120 %; 5 queues, CoDel and PIE also with the old limit of 1000 packets | the queue limit on fast links | CoDel and PIE not full with TCP; with the old limit they are |
| traffic | Every kind of background traffic, a queue swap | sending and recording it | all of it is sent |
| long | 600 s | drift, missing data | as planned |
| fault | Client killed, server stopped 1 s, tracer killed, traffic killed, in the first recording only | health check, second recording | first faulty, second sound |
| others | Hayes smoke runs, 6 FlowBot plans (37-168 clients) | other topologies, many clients | recorded and evaluated |

- [x] Quick audit `2026-12-26_0135_audit-quick`, 10 of 10 runs sound, checked on a copy:
  - **Found and corrected:** the evaluation failed on every new recording. The ACK log begins one packet before the packet log (one per client, 119 of 4 million), and the GCC reader did not expect that
  - **Found and corrected:** `run.py start --background` said "started" after 5 s, before the plans were checked; `status` then said "no campaign yet"
  - The two runs broken on purpose were reported, put aside and recorded again
  - Labels: +110 to +200 ms for 3 s gives 3.0-3.1 s congested at the median, +60 to +90 ms gives 2.9-3.0 s ambiguous, +30 and +40 ms clear
  - Groups with one, two and three links at once are as planned in `group-bbr3-pfifo`
  - CoDel at 400 Mb/s with 64 TCP flows: at most 2584 packets (limit 5000); 27 % of the samples were at 950 or more, where the old limit would have been full
  - All kinds of background traffic sent the planned amount
  - To look at with the night runs: in `delay-bbr2` 5 short episodes that the added delay does not explain, at clients with a short path; BBRv2 probably slows down when the delay rises. 4 of them are called `network`, although only the path delay changed (the keyframes of all clients make a short queue every second)
  - Known: FlowBot 60 Mb/s has no normal latency for any client, so the methods give no answer; FlowMate cannot read two servers (Hayes)
- [x] Night run `2026-12-26_0159_audit`: 169 runs in 7.5 h, 168 sound, all recorded with the same code. Checked:
  - **Recomputed separately from the text of the specs, 0 differences:** labels of all 157 own runs (25,266 values), causes and links of 12 runs (5,545), detector, congestion and grouping scores of 10 runs (18,362)
  - Runner: the 4 runs broken on purpose were reported, put aside and recorded again. 600 s runs: no drift, no missing data
  - calm: no congestion in 4 x 240 s. delay: every expected congestion found, 0.14-0.15 s after the change. load: 80-90 % congests 0-14 % of the clients (RED up to 29 %), 100 % 30-80 %, 110 % 86-100 % (RED 57-100 %), from 120 % all (RED 81-95 %)
  - group, churn, long: links and clients as planned, joins and pauses exact. Exceptions explained: 8 TCP flows under CoDel give only short congestion (24-67 % of the time); 3 small clients under fq_codel are congested although their average rate fits; RED misses small clients
  - fast: with TCP the new queue limit is never reached; the old limit of 1000 was. traffic: all of it sent
  - **Found: the cause `network` is given too easily.** In the runs without any network congestion (87 runs: noise, delay, calm, fault), 6.6 % of the congested time is called `network` and 20 % `recovering`; in single noise runs with little congestion it is more than half. The keyframes of all clients come at the same moment and make a short queue every second, and that is enough for the "waiting at the server" rule. Under PIE the opposite happens: with BBRv3 or CUBIC a planned overload is often called `recovering`
  - **Corrected (approved by the user, 2026-12-26):** a frame that waited at the server is `network` when one link on its path was congested for at least half of that wait ([spec](design/ground-truth.md), section 6). The night was scored again; the labels did not change:
    - no network congestion: `network` falls from 6.6 % to 1.0 % of the congested time, `recovering` from 20 % to 4.7 %
    - time with exactly the planned groups, PIE: BBRv2 72 to 90 %, BBRv3 65 to 81 %, CUBIC 55 to 64 %
    - **price:** with CUBIC more of a planned overload is called `recovering`: CoDel 5 to 14 %, RED 1 to 5 %. PIE with CUBIC stays the weakest (28 %)
    - GCC finds 77 % of the network congestions (was 76 %; chance 18 %)
    - groups on several links exactly right: FlowMate 61 %, DCW 45 %, RMCAT 25 %, Hayes 14 %, RFC 8382 and dcSBD 13 %; random groups 12 %
    - a separate program finds the same causes and links in 12 runs
  - **Found and corrected:** five grouping methods gave no answer on every FlowBot run, because all clients join during the run and the reader then had no start time
  - **Found and corrected:** FlowMate refused runs with more than one server (all Hayes runs, some FlowBot runs)
  - **Corrected (approved by the user, 2026-12-26):** two limits of the health check were too tight. A sending pause may now last 0.25 s (was 0.15; a Hayes run with 4 clients was rejected for 0.153). A frame that is still leaving in the last 5 s no longer counts as lost (FlowBot 60 Mb/s). The rejected Hayes run and the second FlowBot one are now sound; the 4 runs broken on purpose are still rejected. The first FlowBot one stays rejected: a client had no video in its first 5 s
  - `test_old_frames_are_cancelled_on_a_narrow_lossy_link[cubic]` failed once while the machine was busy, then passed 29 times. The message was not seen; the likely reason is its 20 ms margin for scheduling
  - The three seeds of a configuration are nearly the same
- [x] Cause rule and health limits corrected, evaluation repeated

## Notes for later steps

- Step 6: the event table in `TODO.md` (section 1) comes from the first pilot, before the sender and queue changes. Renew it. The parameters are still proposals
- [ ] Step 6, **postponed** (user, 2026-12-25): is it congestion when the CCA slows down by itself and the network is not congested? Options: yes; no; keep the label and mark the cause as "CCA". First measure in the real runs how often it happens (share of episodes and of congested time, per CCA), then decide
- [ ] Step 6: find out why the CCAs slow down by themselves. Known so far, from the pilots: BBRv2 lowers its rate estimate after rounds with loss; BBRv3's ProbeRTT with jitter; CUBIC after a few RED drops on a long path (see "To decide" in step 3)
- Step 6: BBRv3's ProbeRTT gave even ctrl, whose path is empty, a congested label once (0.2 s, 10 ms jitter, second pilot)
- Step 6: BBRv2 sometimes slows down by itself and the client is labelled congested on a calm network. The bitrate rule will probably not solve this
- Step 7: sparse ACKs can affect the detector

## Notes for the scenario design (nothing decided unless it says so)

1. Two bottlenecks are almost never congested at the same time (2 of 125 plans). The main gap for grouping
2. The same scenario should run with all 4 CCAs; today background and load differ
3. Only 25 different combinations. Proposal: 50 scenarios x 4 CCAs x 1 seed
4. 105 % load often gives no congestion. Try 100, 110 and 120 % first
5. No Copa with jitter breaks the balance. Proposal: jitter in a block of its own
6. Most background is UDP that does not react. Proposal: a mix with mostly TCP
7. The video's share (30-55 %) is optimistic. Proposal: a few runs at 10 %
8. Bitrates are random. Proposal: 4-5 fixed qualities
9. The path delay goes up to 150 ms; the limit is 100 ms
10. The client's own last link is never the bottleneck
11. Router queues: pfifo always 150 ms (decided). The rest as today: RED 15-45 ms, CoDel target 5 ms, PIE target 15 ms
