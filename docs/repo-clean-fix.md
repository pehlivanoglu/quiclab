# Pipeline check (temporary file)

We check every step of the testbed in order. Each step goes theory, code, test, and only then the next one starts. When all is done this file is deleted and the lasting decisions move to `NOTES.md`.

## Status

| # | Step | Theory | Code | Test |
|---|---|---|---|---|
| 3 | Run: network, video sending, background traffic | done (bitrate rule open) | **written** | **done**: unit tests and 9 pilot runs |
| 4 | Recording | done | done (two small fixes) | **done**: 9 pilot runs |
| 5 | Health check | done | done | **done**: 27 broken copies of a run, and all runs on disk. The recording of the settings and the code version waits for the next run |
| 6 | Ground truth | - | - | - |
| 7 | Detector | - | - | - |
| 8 | Detector scoring | - | - | - |
| 9 | Grouping | - | - | - |
| 10 | Grouping scoring | - | - | - |
| 11 | Report | - | - | - |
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
- [ ] The campaign runner should print the warnings too
- The limits are in the file, with the normal values next to them. They are set by hand, far from the normal values
- [ ] The Hayes and FlowBot runners do not call the check yet. Do it with the campaign runner

## Notes for later steps

- Step 6: the event table in `TODO.md` (section 1) comes from the first pilot, before the sender and queue changes. Renew it. The parameters are still proposals
- Steps 7-10: only the GCC algorithm and the baselines of other papers exist. No reader for GCC, no scorer, no grouping of our own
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
