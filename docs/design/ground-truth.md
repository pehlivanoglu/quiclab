# Congestion ground truth spec

Version: 5, 25 December 2026

> **Definition:** A flow is congested when, for 200 ms, all of its client's frames arrive at least 100 ms later than that client's normal latency, or never arrive.

## 1. Scope

- Ultra low latency live video sent from one server to many clients. The server works like an edge CDN server: frames arrive ready and the server fans them out. There is no encoder.
- The label is **per flow**. Which flows share a bottleneck is in [grouping.md](grouping.md).
- The label is built only from **latency measured at the client**. Router data (GT-Q) is not part of the label. Its only use is described in section 6.

## 2. Required data

| Field | Source | Purpose |
|---|---|---|
| `client_id`, `frame_id` | Server and client logs | Matching frames |
| `send_us` | Server log | Time the frame is ready at the server. In the testbed this equals its production time |
| `recv_us` | Client log | Time the last byte of the frame reaches the client |
| Cancel time | `drops.csv` | Frames the server gave up |
| Client connect and disconnect times | Server log | So that frames for a client that has left are not counted as late |

In the testbed, `send_us` and `recv_us` come from the same machine clock.

## 3. Parameters

| Name | Value | Origin | Values to sweep |
|---|---|---|---|
| `DEADLINE` | 600 ms | Ahmet's target | 400, 800 |
| `LATE` | 100 ms | Proposal: one sixth of 600 ms | 50, 200 |
| `CLEAR` | 50 ms | Proposal: half of `LATE` | Follows `LATE`/2 |
| `HOLD` | 200 ms | Proposal: 6 frames at 30 fps | 100, 300 |
| `BASE_PCT` | 10th percentile | Proposal | 5th, 25th |
| `MIN_FRAMES` | 30 | Proposal: 1 second at 30 fps | |
| `STARTUP` | 3 s | Pilot of 25 December 2026: the start of a connection was late for up to 1.6 s | |
| `TAIL` | 2 s | Proposal: covers frames still in flight at the end of a run | |

Values marked "Proposal" are not taken from the literature. The user approved all of them after the second pilot, **without looking at GT-Q**. How little the labels depend on them is in [NOTES](../NOTES.md) ("Insights for the paper").

All of these can be changed after the runs by recomputing from the same logs. One caveat: the server discards frames after 500 ms (section 7), so results for an 800 ms `DEADLINE` are only approximate.

## 4. Labelling steps

Each client is processed separately. Frames are sorted by `send_us`.

**4.1 Select valid frames.** Keep the frames sent while the client was connected. Remove the frames sent in the first 3 seconds of the client's connection, counted from its first frame: the CCA is still speeding up, so they can be late on an empty network. They get no label and do not count for normal. Remove frames sent in the last 2 seconds of the run or connection that did not arrive, because they may still be in flight. Frames the server logged as discarded are kept.

**4.2 Latency.** `latency = recv_us − send_us`. A frame that never arrived, or that the server discarded, has infinite latency.

**4.3 Normal.** `normal` = the 10th percentile of the latencies of the frames that arrived. If fewer than 30 frames arrived, mark the client as "normal unknown" and do not label it.

**4.4 Increase.** `increase = latency − normal`. A frame is **late** if `increase ≥ 100 ms`, **clear** if `increase < 50 ms`, and **intermediate** otherwise.

**4.5 Decision time.** The state of a frame becomes known at:

```
k = min(recv_us, send_us + normal + 100 ms)
```

If a frame's `k` is earlier than the previous frame's `k`, use the previous frame's `k`.

**4.6 Start an episode.** An episode starts when consecutive late frames last at least 200 ms. Duration = `last send_us − first send_us + frame interval`. The frame interval is the median difference between consecutive `send_us` values. Half a frame interval of tolerance is allowed, so 6 frames at 30 fps are always enough, whatever the timer jitter. The same holds for the clear frames in 4.7.
`t_onset` = `k` of the first late frame in that run of frames.
`t_rise` = when the latency started to rise: go back from that frame to the first frame after the last clear one; `t_rise` is its `send_us + normal + 50 ms` (not before the end of the previous episode). It does not change the label. It shows whether an alarm before `t_onset` was early or false.

**4.7 End an episode.** The episode ends when consecutive clear frames last at least 200 ms.
`t_end` = `k` of the first clear frame in that run of frames. This is its arrival time, or the `k` of the frame before it if that is later (4.5). If the run ends first, mark the episode as "open at end".

**4.8 Label the timeline.**

| Label | When |
|---|---|
| **Congested** | From `t_onset` to `t_end` |
| **Ambiguous** | Outside an episode, from the `k` of an intermediate or late frame to the `k` of the next frame |
| **Ambiguous** | Server pause: the server produced a frame more than one frame interval (1000/fps ms) after its planned time. The pause lasts from the planned to the real production time |
| **Not congested** | All remaining time |

If a server pause falls inside an episode, the episode is kept, marked `server_pause`, and reported separately.

**4.9 Miss.** If any frame in the episode has `latency > 600 ms` or never arrived, set `miss = 1`. This shows how severe the episode is. It does not change the label.

**4.10 Harm to the viewer** (approved by the user, 27 December 2026). The label stays as it is: it starts early, so that a detector can warn before the viewer notices. Every congestion also gets a level that says what it did to playback.

The player shows every frame `DEADLINE` (600 ms) after it was produced and skips a frame that is not there. So nothing has to be played, the recorded times are enough:

`buffer = 600 ms - latency`, and in calm time `normal buffer = 600 ms - normal`

| Level | When |
|---|---|
| **mild** | less than half of the normal buffer was used up |
| **serious** | half or more, but no frame missed its time |
| **harmful** | at least one frame had `latency > 600 ms` or never arrived (`miss = 1`) |

Mild does not mean unimportant: a lower bitrate may have prevented the harm. The levels depend on the 600 ms, so 300 and 400 ms are reported too. Those are approximate, because the server cancels frames only after 500 ms.

### Example

Normal is 50 ms at 30 fps. Every frame sent from 10.000 s onwards takes 180 ms to arrive. From the frame sent at 12.000 s onwards, latency falls to 70 ms.

- The increase is 130 ms, so the frames are late. They last longer than 200 ms, so an episode starts.
- `t_onset = 10.000 + 0.050 + 0.100 = 10.150 s`, `t_rise = 10.000 + 0.050 + 0.050 = 10.100 s`
- At 70 ms the increase is 20 ms, so those frames are clear. The first one arrives at 12.070 s, but the last late frame (sent at 11.967 s) is decided only at `11.967 + 0.150 = 12.117 s`. By 4.5, `t_end = 12.117 s`
- No frame exceeded 600 ms, so `miss = 0`.

## 5. Output

One row per episode:

```
run_id, client_id, t_rise, t_onset, t_end, normal_ms, max_increase_ms, late_frames, missing_frames, miss, server_pause, open_at_end,
t_miss_600, t_miss_400, t_miss_300
```

`t_miss_600` is the moment the first missed frame should have been shown (4.10), empty when none was missed; the other two are for a player with 400 and 300 ms.

For each client, also record its normal latency and the total time spent congested, ambiguous and not congested.

## 6. GT-Q: when and where it is used

**What is GT-Q?** Queue information taken from the router's packet records: the enqueue, dequeue and drop time of every packet. In this spec GT-Q is **validation data**, not a ground truth.

### Where it is and is not used

| Stage | GT-Q |
|---|---|
| During the runs | **Recorded**, not used |
| Choosing thresholds (section 3) | Not used |
| Producing labels (section 4) | Not used |
| **Validation table in the paper, after the labels are frozen** | **The only place it is used** |
| Real systems without router access | Does not exist and is not needed |

The order matters: thresholds and labels are frozen first, and only then is GT-Q opened. If the labels were changed after seeing GT-Q, the validation would no longer be independent.

### Questions it answers

1. **For what share of the episodes labelled congested was the cause really router queueing or drops?**
2. **How often is delay with another cause labelled congested?** This is measured in runs with deliberately injected random loss or jitter. They are the testbed equivalent of the Wi-Fi limitation.
3. **How often was there a queue while the label was "not congested"?** This is not an error, because the frames were not delayed. It is reported for information only.

### How an episode is confirmed

A late frame is confirmed if one of these is true:

- **Queue:** The total time its last-arriving packet waited in routers is at least half of the increase. Waiting time per packet = dequeue − enqueue − any delay deliberately added at that link.
- **Drop:** One of its packets was dropped because a queue was full or by AQM. Deliberately injected loss does not count.
- **Waiting at the server:** One link on the client's path was congested for at least half of the time the frame waited at the server, or waited there before it was discarded. A link is congested while a packet, of any flow, that waits there for more than 5 ms in total is in its queue, and for 50 ms after a drop. If the frame arrived, its server and router waiting time together must also be at least half of the increase.

An episode is confirmed if at least half of its late frames are confirmed. The 5 ms value is CoDel's target queueing delay ([RFC 8289](https://www.rfc-editor.org/rfc/rfc8289.txt)). "At least half" is a proposal and is also reported at 25% and 75%.

The late frames that are not confirmed get one of two other causes: **cca** (the frame waited at the server while the network was free: the congestion controller held it back) or **other** (injected loss or jitter). `evaluation/truth/cause.py` writes the cause of every episode. It is used for scoring and for the table below, never for the label (user, 2026-12-25).

The same file set gives the cause over time, because one congestion can have several (user, 2026-12-25). Every episode is cut into parts of at least 200 ms:

| Part | Meaning |
|---|---|
| **network** | Queueing, drops, or waiting because of them |
| **recovering** | The network is free again, the sender still slow: a network part, a drop or a long queue came directly before |
| **slow sender** | The network is free and was not congested before: the CCA reacts to random loss or slows down for its own measurement (ProbeRTT) |
| **other** | Injected loss or jitter delayed the frame on the path |

**What started an episode** is the cause of its first part. It is also the network when a frame of the first 200 ms had a drop, or waited in routers for at least half of its increase. *Waiting at the server* alone is not enough there (user, 27 December 2026): a link counts as congested for it from 5 ms, and the keyframes of all clients make such a queue every second. In seven runs this changed 5 of about 1000 planned congestions, but 182 unplanned ones of SIM2 and 33 of N2 from network to slow sender. Packets had waited 20-40 ms at the start of most of them, and about 125 ms where the network stayed the cause.

Whether the last three count as congestion is still open; it depends on their share in the real runs.

"Half of the wait" and the 50 ms were chosen on the audit runs of 26 December 2026, after seeing results (approved by the user). The earlier rule asked for a quarter of the client's other packets; the short queue that the keyframes of all clients make every second was often enough for that. Report the table for a quarter and three quarters too. With fq_codel a link can be congested by others while the client's own queue is short, so there the rule can blame the network too easily.

The stream ID shows which frame a packet belongs to. Runs with an invalid router trace are left out of this table but are still labelled. Episodes that pass through a router output without a trace are listed separately as "could not be checked".

### Table for the paper

| Run type | Congested episodes | Confirmed by router | Not confirmed | Could not be checked |
|---|---|---|---|---|
| Normal runs | | % | % | % |
| Injected random loss or jitter | | % | % | % |
| Per CCA | | % | % | % |

## 7. Experiment rules

- **One QUIC stream per frame.** A loss does not hold back later frames, and the stream ID identifies the frame. Older frames are sent first.
- **The server logs the stream IDs in every packet**, including retransmissions. This is needed only for the GT-Q validation.
- **A frame waits in the sender for at most 500 ms** (15 frames at 30 fps); then it is cancelled. A frame that has started is finished. Lost bytes of it are sent again until it is 600 ms old; a packet lost after that costs the frame. The 500 ms are the 600 ms target minus the longest one-way path delay (OWD, 100 ms). The code uses time, not a frame count. The limit is the same for all clients.
- **Every frame counts by itself.** When a frame is cancelled, the following ones are still sent. I and P frames are not distinguished.
- **The first 10 seconds and at least 10% of every run are free of congestion.** Otherwise normal is measured too high.
- **Raw logs are kept.** `send_us`, `recv_us` and discard records are stored for every frame, so labels can be recomputed with other parameters.
- **Pilot runs come first.** Do a few runs, check the number of episodes per run, fix the parameters, then do the full set.

## 8. Design decisions

| Decision | Reason |
|---|---|
| Per flow | One client can be affected while another is not |
| Client latency only | Broadcasters without router access can use it too |
| Delay, not queue state | What matters is the effect on playback |
| Each client's own normal | A distant client is not labelled congested just for being distant, and a constant clock offset cancels out |
| Milliseconds, not percent | Shows directly how much of the 600 ms budget is lost |
| All frames for 200 ms | One large keyframe or a single loss does not count as congestion |
| Start at 100 ms, end at 50 ms | The label does not flicker around one threshold |
| An "ambiguous" class | Borderline moments are not forced into congested or not congested |
| GT-Q for validation only | The label is the same in systems without routers, and the paper gains independent evidence |

## 9. Known limitations

- **The cause is unknown.** A frame delayed by a weak Wi-Fi signal is also labelled congested, because two timestamps do not show where the delay happened. The paper should say "network delay that affects playback" and report the share from section 6.
- **The result depends on the CCA.** Waiting at the server is part of the latency. Label statistics are reported per CCA.
- **Clocks differ in real broadcasts.** A constant offset cancels when normal is subtracted, but clock drift builds up over a long broadcast. Normal should then be recomputed over a window of a few minutes. Measuring the 600 ms target requires synchronised clocks.
- **In the testbed, the 600 ms budget starts at `send_us`.** In reality, the time a frame takes to reach the edge also comes out of this budget.
- **Constantly congested clients.** If more than 90% of a broadcast is congested, normal is measured too high and episodes can be missed.

## 10. Open items

- Whether a slowdown of the CCA itself, without network congestion, should be called congestion. First its share is measured in the real runs.
