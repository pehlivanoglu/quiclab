# Detector scoring

Version 2, 26 December 2026. Rules approved by the user. Code: `evaluation/scoring/detector.py`, the one scorer for every detector and experiment.

**Question:** do the alarms of a detector fit the congestion that the ground truth labels?

    python -m evaluation.detector.gcc RUN ...                              # the alarms
    python -m evaluation.scoring.detector RUN ... --detector gcc --out DIR

A detector writes `<RUN>/detector/<name>.csv` with `run_id, client_id, t_on, t_off` (run time in s). An alarm is timed when the sender can know it.

## Rules

| Rule | Reason |
|---|---|
| Episodes with less than 1 s between the end of one and the start of the next are one congestion | It paused and came back; the labels themselves stay as they are |
| **Found:** a new alarm within 1 s after `t_rise`, before the congestion ends | A later alarm is of little use to the viewer, and more likely to be chance |
| A later alarm during the congestion is **late**: not found, but not false either | There is congestion at that moment |
| **False alarm:** a new alarm in clear time | |
| Not counted: ambiguous time; between `t_rise` and the start of the label; up to 0.5 s after the end | Early, borderline or just after the end is not false |
| An alarm that was on before the rise is not new | Otherwise a detector that is always on finds everything |
| Congestions that start within 3 s after their client went up a quality (`after_up`) are left out of all measures; `congestions_all` and `found_all` are with them (user, 26 December 2026) | The bitrate adaptation of the sender may have caused them. They are easy to find: in the 15 runs of the suite `abr` 98 % were, and 71 % of the others |
| Clients named `ctrl` are reported on their own | They share no bottleneck |

## Measures

- **Found:** share of the congestions that were found
- **Chance:** the same share when the client's alarms are shifted in time (mean over 30 shifts). A detector with many alarms finds a lot by chance
- **False alarms** per hour of clear time
- **Delay** after `t_rise` and after the start of the label
- **Covered:** share of the congested time with an alarm on. Information only: GCC marks the start, not the duration

Repeated runs of a configuration (`-r1`, `-r2`) are added up. The result is the mean over configurations, in total, per congestion controller and per queue type.

## Second detector: GCC + 30 ms

Approved by the user, 28 December 2026. `evaluation/detector/gcc_30ms.py`. It stands beside GCC, which is not changed, and both are scored by the same rules for every run. The CSV tables have the column `detector_name`; the main detector is `gcc`.

- An alarm of GCC counts only when, at most 1 s later, the one-way delay has been 30 ms or more above the lowest delay of the last 10 s for 100 ms
- The alarm starts at that moment, not at GCC's: waiting for the confirmation costs time in the score
- Reason: about 70 % of GCC's false alarms are short delays that never become a congestion
- **30 ms was chosen on repetition 1 of the emulation**, where 40 and 50 ms were tried as well. That repetition is no independent test of it. Report repetition 2 and later, and the simulation. Near 50 ms the rule would only copy the label's own limit

## By harm

Approved by the user, 27 December 2026. `evaluation/scoring/harm.py`, part of the campaign evaluation: `harm.csv` has the means over configurations, `harm-runs.csv` every run. The levels are in the [ground truth](ground-truth.md), 4.10.

- **Main result:** share of the *harmful* network congestions that were found, and the **warning time**: from the alarm to the moment the first missed frame should have been shown
- **Found in time:** found, and the alarm came before that moment
- Mild and serious congestions stand in rows of their own
- Beside every false alarm: how much of the buffer was used up around it (`buffer_used`)

## By cause

The scorer splits the congestions by what started them (`evaluation/truth/cause.py`, [ground truth](ground-truth.md) section 6). **Network** congestions are the main result. **Slow sender** and **other** stand beside it: there is no queue that a delay-based detector could see.

## What was there at a false alarm

`evaluation/scoring/false_alarms.py`, part of the campaign evaluation. It explains the false alarms and changes no score. The facts come from the client's own packets that the sender learned about in the 0.5 s before the alarm. Every false alarm gets the first kind that is true:

| Kind | When |
|---|---|
| early | the latency started to rise (`t_rise`) at most 1 s later |
| short delay | a frame sent up to 0.5 s before or after the alarm was 50 ms or more over normal, but no congestion followed |
| router queue | the waiting time in routers grew by 5 ms or more |
| other delay | the packets' delay grew by 5 ms or more, but not in a router: jitter |
| nothing | none of these |

Queues are common, also without an alarm. So every share stands beside the same share at random clear moments of the same clients, three for each false alarm. Only what is more frequent at the alarms explains them. `false-alarms.csv` has every alarm, `false-alarms-runs.csv` the numbers of every run, `false-alarms-summary.csv` the means over configurations.
