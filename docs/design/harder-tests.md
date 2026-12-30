# Harder tests: a bad way back and harder simulations

30 December 2026, user. Two suites, for testing only: `emulation-wayback` (`experiments/wayback.py`) and `simulation-hard` (`experiments/simulation_hard.py`). SIM1 to SIM6 were too easy: a plain limit of 50 ms on the extra delay finds 99.8 % of their congestions without a false alarm. The reason is the plan, not the simulator: N4, the same plan as SIM1, is as easy on the testbed.

## A bad way back on the testbed

Plan and seed of a scenario of the campaign; only the way from the clients to the server differs, so the recording of the same seed is its twin.

| Run | Way back |
|---|---|
| N1w quiet evening | l1 upload (20 Mb/s, queue of 250 ms), l2 delay steps of 40-80 ms, l3 jitter 8 ms, l4 loss 2 %. No congestion |
| N4w planned overload | l1 upload of UDP, l2 delay steps, l3 jitter 5 ms, l4 loss 2 % |
| Q1w busy region evening | upload in all four groups, 20 Mb/s, 250 ms |
| S6w ordinary weekday | l1 upload behind CoDel, l2 jitter 3 ms, l3 loss 0.5 %, l4 clean |
| S8w family and sports bar | upload at home and in the venue, 10 Mb/s, 250 ms |
| S10w train commuters | venue and phones: jitter 8 ms and loss 1 % |

An upload lasts 5-20 s: two CUBIC flows, or UDP at 105 % of the line. Uploads and delay steps come in turn during an event and in clear time. With jitter the way back is at least three deviations long, so these clients can have a longer RTT than their twins. The values are assumptions; only the 250 ms are near a published measurement (cable modem without queue management, arXiv 2107.13968).

## Harder simulations

| Run | Clients | Seconds | |
|---|---|---|---|
| SIM1w | 17 | 580 | N4w in the simulator: is the simulator right? |
| SIM2h | 100 | 580 | six kinds of event, clean way back |
| SIM2w | 100 | 580 | SIM2h with a bad way back for 6 of 10 leaves |
| SIM3h | 300 | 580 | as SIM2w |
| SIM4h | 1000 | 205 | as SIM2w |
| SIM5h | 1000 | 205 | four queue types, two regions 40-100 ms away, bad way back |
| SIM6h | 300 | 580 | lines of single clients fall at the same moment as groups; 50 clients without a limited link have uploads |

Events: strong (floor load 110-125 %, 10-25 s), short (120-150 %, 0.8-3 s), borderline (95-108 % with top quality), slow growth (15-30 s), pulses (2-5 s on, 1-3 s off), fall of the rate to 30-70 %. In clear time the links move between 60 and 80 % load, and the leaves get short bursts in place of web transfers.
Upload lines have 30 % of the leaf's rate, because they carry the ACKs of the whole leaf.

The difficulty was set with a plain limit and the ground truth, never with a learned detector. The kinds of event resemble the training, so these runs test scale and not new kinds.

## Difficulty of SIM2h

Set with the ground truth and a plain limit on the extra one-way delay, never with a learned detector. Last trial (30 December 2026): 3 runs of 205 s, seeds 11 to 13, 792 congestions started by the network. Clear time then had a burst every 3 s on average, at most 0.4 s long, with 30-50 % load.

| | Goal | SIM2h | SIM1 to SIM6 | 26 emulation scenarios |
|---|---|---|---|---|
| Found by a limit of 50 ms | 80-90 % | 87 % | 99.8 % | 85.6 % |
| Its false alarms per clear hour | none set | 2.2 | 0.0 | 7.0 |
| Delay rises by less than 200 ms | 5-15 % | 20 % | 0.1 % | 8 % |
| Shorter than 1 s | 10-20 % | 32 % | 0 % | 15 % |
| Rises over 30 ms that are no congestion, per client and hour | 100-300 | 82 | 0.6 | 196 |

Three goals are missed: more short and small congestions than wanted, and fewer harmless rises. A third of the congestions (252) start outside the planned events of the client's own links, and most of these are short; weaker bursts did not change their number much, so the bursts are not the whole reason. The settings stay (user's runs of 30 December). The other harder simulations were not measured before their first run.
