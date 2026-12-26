# Ground truths and scoring

> **Old (user, 2026-12-25):** The congestion ground truth will be written from scratch. Only gt-flowbot and gt-hayes (`evaluation/truth/`) are still computed. The code was removed; it is in git at `985546a` (`git show 985546a:<path>`). This page is kept as a source for the new version.

How we decide whether a client was really congested, and how a detector is scored. Written 2026-12-25 from the code and from spec v1.2 (2026-11-12). It replaces spec v1.2; the old text is in git (`git show 9c25e4f:docs/ground-truth-and-scoring-spec-v1.2.md`).

## Overview

| Name | Question | Source | Status |
|---|---|---|---|
| **GT-L** (latency) | Do the client's frames arrive late for a sustained time? | client frame delay | **main truth** (user, 2026-12-22); `scripts/gt3.py` with source B |
| GT-Q (queue) | Does the queue on the path fail to drain? | per-packet router trace | side truth; `scripts/gtq.py` |
| GT-H (harm) | Do frames miss the playback deadline? | client frame log + GT-Q | side truth; `scripts/gtq.py` |
| gt-flowbot, gt-hayes | the baseline papers' own truths | router queue samples | computed for every run; `evaluation/truth/` |
| GT1 (standing queue), GT2 (demand ≥ capacity) | older queue truths | router counters | to be removed (user, 2026-12-25); still computed after every run |

GT-L is the main truth because GT-Q and GT1 mark too many short episodes.

## GT-L

Per client, on delta frames only; keyframes are left out because their size alone makes them late.

1. Frame delay = arrival time − send time (one shared clock, so it is exact).
2. q = frame delay − the lowest frame delay of the last 10 s. The baseline restarts when the path's own delay changes; ±0.25 s around such a change counts as no data.
3. An episode starts when q stays at or above 10 ms for 0.5 s. The onset is dated back to the start of that window.
4. The state ends when q falls below 5 ms. The episode ends after 0.5 s without an active frame.
5. Outside episodes, a frame is AMBIGUOUS when q stayed at or above 5 ms for 150 ms, otherwise CLEAR. An alarm in ambiguous time is not a false alarm.

Two rules are applied when scoring:

- **Queue on the path:** only episodes that overlap a GT1 or GT2 queue on the client's path count. In the last campaign this removed 2.1 % of the episodes. Removing GT1 and GT2 therefore changes GT-L slightly. **Open decision.**
- **Chains:** consecutive episodes with the same onset count as one. They appear because the sender drops frames, which leaves a gap of 0.5 s or more in the client's log; without this rule the November runs had 2.2 times too many episodes. The code (`gtl_fix.py`) is only on `grouping-v2`.

Known weak points:

- If the sender drops all delta frames, only keyframes arrive and GT-L has no data.
- The 10 s baseline can lose a queue that never drains.
- 15 % of the episodes (last campaign) had their delay only in the sender's queue, not in a router. **Open decision:** show them separately (suggested) or leave them out.
- GT-L uses the same packet timing a delay-based detector reads. Say so in the paper.

`gt3.py` also has a source A (5 ms packet-delay bins plus loss). It is not GT-L.

## GT-Q

From the packet trace ([packet-trace.md](packet-trace.md)), per router egress and client. No hand-picked time constants:

- τ = 8 · 1500 B / C: one packet's transmission time at the current capacity;
- W = max(largest base RTT through that egress, frame interval).

Construction:

1. A packet is busy when its time in the queue exceeds τ. A busy run is a series of consecutive busy packets.
2. A busy run of at least W is a standing queue. Each drop of the client's own packet adds [t, t + W].
3. Intervals closer than W are merged. The client must have at least one packet in the episode.
4. Grey zone, neither right nor wrong: busy runs between W/2 and W without a drop, and episodes that disappear at 2τ.

Shared queues use all packets; fq_codel uses the client's own sub-queue. Drops always count per client.

Choices in the code that the definition leaves open:

- A busy run ends at min(next packet's dequeue, last busy packet's dequeue + τ). Otherwise a lightly loaded link would count the idle gap.
- A fixed netem delay on the egress is subtracted per packet. Egresses with loss or jitter are not traced.
- cake's hash is not reproduced; only the client's own packets are used. dualpi2 is treated as one queue.
- If the AQM changes during a run, the AQM at t = 0 decides, and the run is flagged.

## GT-H

GT-Q episodes in which at least one frame misses its deadline. The harm time is production time + budget, not the later arrival. Budgets: 600 ms (main), 300 and 1000 ms. A frame the sender dropped is a miss. A frame that never arrived counts only if its deadline is before the end of the client's log.

Do not use the player's `late_us`: its schedule slides after every stall, so it counts far fewer late frames.

## The papers' truths

`evaluation/truth/gt_flowbot.py` and `evaluation/truth/gt_hayes.py` run at the end of every testbed and simulation run and write `<run>/gt-flowbot/` and `<run>/gt-hayes/`. By hand:

```bash
.venv/bin/python evaluation/truth/gt_flowbot.py RUN [RUN ...] [--out DIR]
.venv/bin/python evaluation/truth/gt_hayes.py RUN [RUN ...] [--out DIR]
.venv/bin/python -m pytest -q evaluation/truth
```

| | gt-flowbot | gt-hayes |
|---|---|---|
| Source | Song et al. 2023 §IV-F and the authors' code | Hayes et al. 2020 §VI-B.2 |
| Signal | mean queue of the last 50 ms | the queue does not empty within 350 ms |
| Label | the path's largest queue if it has ≥ 50 packets, else none | the stable bottleneck on the path (≥ 50 % of the last 15 intervals), else none |
| Time step | 5 ms, plus 1.5 s intervals | 350 ms |

On testbed links with a netem delay, the packets waiting out that delay are removed from the queue count (`delay_line_packets` in `meta.json`).

**Why FlowBot's truth does not fit low-latency video:** 50 packets is a count, not a delay (about 600 ms at 1 Mb/s, 7 ms at 100 Mb/s). It has no minimum duration, so keyframes create very short episodes. It reads the total queue, which is wrong under fq_codel. It says which queue is larger, not whether the client is delayed. We keep it as a comparison.

## Scoring

Decided:

- **One scorer** for all experiments: check the run, compute the truth, score detectors, score grouping. No new scorer per experiment (user, 2026-12-25). Not written yet; see [TODO](../TODO.md).
- **Truth comes from the recording, not from the scenario plan.** A planned event may not congest the link, or may reach only some clients.
- A detector's alarm is timed when the sender receives the ACK, not when the packet arrived at the client.
- Report false alarms, precision, recall and delay together. Confidence intervals resample runs, not episodes. Repetitions are shown side by side.
- Grouping tables show multi-leaf and single-leaf runs separately, next to trivial baselines (all together, all alone).
- fq_codel and cake: grouping is scored on "same link", i.e. clients constrained together at the same egress.

Mistakes found in the old scorers (audit of 2026-12-23). The new scorer must avoid them and test for them:

- An alarm that starts before the onset is not a fast detection. Report four things separately: associated before the onset, new alarm after the onset, already on at the onset, any overlap.
- Do not set negative delays to zero.
- An earlier alarm must not hide a later, real alarm in the same episode.
- An alarm that ended before the onset is not "already on".
- Keep the state "unknown". It is not "congested".
- Scale features on the training runs only, never on the held-out run.
- When alarms are shifted in time for the chance level, an alarm that wraps around the end must not become two alarms.
- The old GT-Q precision counted grey starts as wrong, although the text said they are ignored.
- Alarms per episode and false alarms per hour have different counting units. Do not subtract one from the other.

Open, to be decided with the user before the scorer is written:

- When does a link count as congested, and a client as affected?
- How early may an alarm start before the onset: 0.5 s or 1 s? The old code disagreed with itself.
- How are groups scored when only part of a leaf was affected?

Existing scorers, kept until the new one works: `scripts/det_eval.py`, `gt_score.py`, `gt_score_v2.py`, `gtq_score.py`, `grouping_score.py`.
