# Pipeline check (temporary file)

We check every step of the testbed in order. Each step goes theory, code, test, and only then the next one starts. When all is done this file is deleted and the lasting decisions move to `NOTES.md`.

## Status

| # | Step | Theory | Code | Test |
|---|---|---|---|---|
| 3 | Run: network, video sending, background traffic | done (bitrate rule open) | **written** | **done**: unit tests and 9 pilot runs |
| 4 | Recording | - | - | - |
| 5 | Health check | - | - | - |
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
- Once a frame has left, lost packets are resent without a time limit. A frame can therefore still arrive later than 500 ms plus the path delay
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
- [ ] Resends have no time limit. Proposal: once all bytes of a frame have left, stop resending it when it is older than 500 ms. In the pilot these late resends were 0.1-2.5 % of all bytes, and 93 % of the frames they repaired still arrived after the 600 ms target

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

## Notes for later steps

- Step 4: `rtt_us` and `snd_cwnd_bytes` are empty in the iperf3 result (`traffic/leaf-over.csv`), so the RTT of the TCP flows is set but not measured
- No client comes back after leaving (user, 2026-12-25): whoever joins later is a new client with its own name. To do: K8's hchurn plan, then remove the code for second sessions (`<client>_2`)
- Step 6: the event table in `TODO.md` (section 1) comes from the first pilot, before the sender and queue changes. Renew it. The parameters are still proposals
- Steps 7-10: only the GCC algorithm and the baselines of other papers exist. No reader for GCC, no scorer, no grouping of our own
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
