# Recordings to train a learned detector on

Approved by the user on 28 December 2026. Code: `experiments/training.py`, suite `training`. Tests: `tests/unit/test_training_suite.py`.

**Rule: the 26 emulation and 6 simulation scenarios of the campaign are the test and are never used for training or for settings.** Many rows of one run look alike, so the unit is the run, not the row.

## The runs

15 kinds, each drawn 4 times: 60 runs of 300 s, about 5.6 hours. The seed is the draw, so `-r1` and `-r2` are different scenarios, not repetitions. Draws 1 to 3 are for training (45 runs), draw 4 is for validation (15 runs): the settings of the model and the alarm threshold. Every fourth draw after that is for validation too.

| Kind | What happens | What the model should learn |
|---|---|---|
| E1 | Load grows for about 20-60 s to a floor load of 105-125 % | A slow start; the test has none |
| E2 | Poisson UDP, floor load 105-140 % | A hard, fast start |
| E3 | 1-3 long downloads | A queue that rises and falls |
| E4 | Many TCP flows, one per 0.6-1.5 Mb/s, at most 100 | A crowded link |
| E5 | UDP to 90-115 % and TCP, one flow per 8-20 Mb/s | The usual mix |
| E6 | 90-105 %, with the video at top quality | Mild and serious congestion, where the rules are weak |
| E7 | The rate falls to 10-70 % | A phone's link |
| E8 | The rate changes every 2-4 s between 15 and 70 %; outside the events between 85 and 100 % | A phone that moves |
| E9 | A third of the viewers at first, the others in waves; all at top quality need 110-140 % | Congestion by the video alone |
| E10 | CoDel, PIE or RED under TCP, one flow per 1-3 Mb/s | Little delay, much loss |
| E11 | Every link moves by itself up to 85 % | Short queues are no congestion |
| E12 | Video alone, 35-60 % of the link; three viewers join later | The queue of the keyframes |
| E13 | The path delay steps by 20-120 ms | Delay without a queue |
| E14 | Half of the clients with 0.1-0.5 % loss or 2-8 ms jitter | Loss without congestion |
| E15 | The rate changes to 78-130 % | A harmless change |

The labels come from the recording ([ground truth](ground-truth.md)), never from this table. E13 steps the delay, so late frames can be labelled there, but not with the cause `network`.

## What is drawn

| Item | Values |
|---|---|
| Links | 1-4 (E9: 1-2), beside each other; in some runs with 2 or more also a core link above them |
| Rate | 8-300 Mb/s, core up to 400; from the video share (15 % up to 10 points below the calm load). Never the rate of a link in the test |
| Calm load | 50-65 % with the video at top quality; E9 45-60 % without the video |
| Clients | 8-16 and `ctrl`; top quality 2, 5 or, at most two per link, 10 Mb/s |
| Path delay | 5-100 ms one way, for each client |
| Queue | One per run, settings as in the [scenarios](scenarios.md); the draws of a kind take different ones. fq_codel only in E4, E7, E8, E9 and the calm kinds: elsewhere it protects the video. No RED in E7 and E8, because its thresholds do not follow the rate |
| Controllers | Each client: BBR 50 %, CUBIC 25 %, Copa 25 %. Never CUBIC with loss or Copa with jitter |
| Keyframes | Together in half of the runs, at drawn moments in the others |
| Events | 4-6 of 3-30 s (E1: 3-4 of 25-65 s), fewer when they do not fit. At least 25 s between two; no client has two congested links |

E11 to E15 have no web transfers in the background: these congest a link for a moment.

## In the simulator

Added on 29 December 2026: suite `training-sim`, 9 kinds, 4 draws, 36 runs of 300 s. The simulator has no TCP, one controller per run, no fq_codel, no RED on a link whose rate changes, and no change of delay, jitter or loss. So E3, E4, E5, E10, E13 and E14 are left out. The others follow the tables above with these differences: BBR for every client, UDP alone as background, and other draws than on the testbed. Draw 4 is for validation. SIM1 to SIM6 stay the test. Only the ground truth is written (`--truth-only`).

## Recordings unlike the training

Suite `robustness`, code: `experiments/robustness.py`, tests: `tests/unit/test_robustness_suite.py`. **Test only: never for training or settings.** All training recordings have 30 frames per second, a GOP of 1 s, bitrate adaptation, and a perfect way back from the client to the server. Does a detector trained on them work without that?

E1, E4, E7, E9 and E11, each in eight versions, without E9 `fixed`: 39 runs of 300 s, about 3.6 hours. Everything else, also every random number, is the same in the eight. The draws start at 101; the training counts from 1.

| Version | What differs |
|---|---|
| `reference` | nothing |
| `reference2` | nothing: the same plan once more, to see how much two recordings differ by themselves |
| `fps60` | 60 frames per second, same bitrate. The bitrate adaptation counts frames, so it gets 12 and 8 instead of 6 and 4: the same time |
| `gop2s` | GOP of 2 s. The bitrate adaptation decides once per GOP, so it is slower too. The keyframes of the clients lie in the first half of the GOP |
| `fixed` | every client stays at its top quality; events are heavier. Not in E9: its link would be full from the third wave to the end, and who joins then has no normal latency to compare with |
| `ackloss` | 2 % loss on the way back of every client |
| `ackjitter` | jitter on the way back: normal, 5 ms, cut at 15 ms, order kept. The way back is at least 16 ms long |
| `upload` | the clients of a link share an upload line of 10 Mb/s (pfifo, 150 ms). Two CUBIC uploads of 5-20 s fill it, in turn during an event and in clear time; in E11 4 to 6 times |

2 %, 5 ms and 10 Mb/s are assumptions, not measured values. The upload line is behind a home router of its own, so the background traffic and `ctrl` do not use it.

Judged with the models and alarm rules as they were before these recordings, by the one scorer. A version holds when at most 5 points fewer congestions are found than in the reference, with at most 1 false alarm per client and clear hour. Every difference is reported beside that of the two references: a smaller one says nothing. One run of each has about 5 clear hours per version, so one false alarm is 0.2: large changes show, small ones do not.

Also in the report: `ackjitter` by controller, because the training never gave Copa jitter; for `upload` how often the bitrate went down and why the congestions started, because the server reduces the quality although the video arrives in time. `gt-hayes` and `gt-flowbot` are not comparable between `upload` and the others: the home router is one more queue for them. Not covered: loss of many ACKs in a row, delayed or thinned ACKs, two things at once.

## Is it enough?

Not known beforehand. Train with 15, 30 and 45 runs and compare on the validation runs. When 45 is still clearly better than 30, record more draws in the same folder: `--repeat 8`.
