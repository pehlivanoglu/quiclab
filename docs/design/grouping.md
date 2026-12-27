# Grouping: ground truth and scoring

Rules by the user, 26 December 2026. Code: `evaluation/truth/groups.py`, `evaluation/scoring/grouping.py`.

**Question:** which clients are congested on the same link right now?

**Definition:** a group is all clients that are congested at the same moment on the same link.

| Question | Source |
|---|---|
| Who is congested, and when? | the congestion ground truth ([ground-truth.md](ground-truth.md)); there is no second definition of congestion |
| Where? | the router's packet records: the link that made the client's late frames late |

Nothing comes from the plan of the run.

1. **Only congestion caused by the network counts** (the `network` parts, ground-truth.md, section 6). At a given moment, clear, ambiguous, recovering and slow-sender clients count neither for nor against a method, whatever group it gives them.
2. **A client is congested at one link at a time.** The scenarios guarantee it: links congested at the same moment affect different clients. So every network part gets one link: that of most of its late frames.
3. **Groups change over time**: a client can be congested at a leaf link now and at the core link a minute later. A client alone on its link is a group of its own.
4. **Only moments with at least two such clients are scored.**
5. **Moments with two or more congested links are the main result.** Moments with one link are reported apart: "all in one group" is always right there.
6. **Second question, reported beside:** over the whole run, which clients were congested on the same link at least once?

## The link of a late frame

It follows from the cause of the frame (`cause.py`):

| Cause | Link |
|---|---|
| drop | where its packets were dropped |
| queue | where its last packet waited longest |
| wait (the frame waited at the server because of the network) | the link of its path that was congested for the largest part of that wait |

Rule 2 is applied to the whole part, not to each frame, since a check on the pilot: when a congestion ends, small queues of 5-9 ms at another link looked like a second congestion.

## Check on the pilot (`2026-12-25_2249`, 9 runs, 587 client-seconds)

- During the planned overloads (`mild` is none) the link differs from the plan for about 3 client-seconds
- No moment has two congested links, as planned
- The queue lengths sampled apart from the packet records are longest on the same link in 82-100 % of the moments, by run; lowest with PIE and RED. Not looked into further
- In 5 of 202 parts less than 80 % of the late frames point to the same link; the lowest is CUBIC with RED (`p8`, a4, 53 %)
- Two links at once could only be tested on made-up cases; it needs the new scenarios

## Output

`python -m evaluation.truth.groups RUN` writes to `<RUN>/truth/`:

- `congestion-links.csv`: `run_id, client_id, t_start, t_end, link` (the congested link of each client)
- `congestion-groups.csv`: `run_id, t_start, t_end, link, clients` (one row per link while its members stay the same)

## Scoring

`python -m evaluation.scoring.grouping RUN... --methods hayes,flowmate --out DIR`. An answer file has `t_s, window_s, client, label`; clients with the same label in a window are one group. A method does not have to answer at regular times.

- **Which answer counts:** at every moment the latest one. An answer is known at the end of its window. Before the first answer every measure is 0, and the share of that time is reported
- **Example:** a, b, c are congested on one link from 10 s, f, g, h on another from 20 s. At 10 s the only true group is {a,b,c}; a method that gives it is 100 % right, whatever it says about f, g, h. If f, g, h are still alone in its answer at 20 s, it is 50 % right from then on
- **Means are over time**, so a method that answers more often does not weigh more; then the mean over configurations
- Moments with one congested link and with several are kept apart

| Measure | Meaning |
|---|---|
| `exact` (main) | share of the true groups given exactly |
| `ari` | adjusted Rand index: 1 = right, 0 = as good as chance. Only with several congested links; with one it is 0 or 1 whatever the size of the mistake |
| `fb_p`, `fb_r`, `fb_f1` | FlowBot (Song et al. 2023, eq. 2-3). `fbx_*`: without the clients the method left alone |
| `bc_p`, `bc_r`, `bc_f1` | B-cubed (Bagga and Baldwin 1998): precision and recall of each client's group, mean over the clients. Beside the others for large groups, which rule pair measures |
| `groups_ratio` | groups given / true groups: above 1 = split too much |
| `found`, `delay_s` | share of the true groups found, and how long after the group appeared |
| `answers` | the same delay counted in answers of the method: 1 = its first answer after the group appeared, 0 = an older answer was right already |
| `right_share` | share of the group's time in which it was right |

A group is found when the method has it right for 1 s without a break, or until the group ends. The second part holds for long groups too: right only in the last moments also counts as found (user, 26 December 2026); `right_share` shows how short that was. Without the 1 s, 6 ms were enough on the pilot: at the start only two clients are congested, and a method is right by chance.

Beside every method: all in one group, all alone, and random groups of the true sizes (mean of 20 draws).

Files: `moments.csv` (every stretch with the same truth and answer, with the number of the answer), `groups.csv` (every true group), `runs.csv`, `sizes.csv` (the true groups by number of clients: 2-5, 6-20, 21-60, more than 60; a group has the size of its largest moment), `summary.csv`.

**Not done yet:** fq_codel needs its own rule (`TODO.md`); the second question (rule 6) has no measure yet.
