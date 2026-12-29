# Learned congestion detector

Version: draft, 29 December 2026. The model is not frozen; nothing here is from the final test (26 emulation and 6 simulation scenarios). Recordings: [training.md](training.md). Truth: [ground-truth.md](ground-truth.md). Scoring: [detector-scoring.md](detector-scoring.md).

## Inputs

Computed for every client on a 50 ms clock from what the sender knows at that moment. Never used: bitrate adaptation, frame type, GOP, frame rate, anything of the client or the router. The labels do use the client's and the router's records, for training and scoring only.

Three time scales:

| Scale | Value | Reason |
|---|---|---|
| Now | 100 ms | CoDel's default interval ([RFC 8289](https://www.rfc-editor.org/rfc/rfc8289.txt)) |
| Recent | 500 ms | Between the two; no value from the literature, supported by the test below |
| Normal for this client | 10 s | BBR keeps its minimum RTT over 10 s |

## Sensitivity to the time scales

**For the paper:** The time scales were chosen close to typical values in the literature. Halving or doubling each of them changed the cross-validated result by less than about one percentage point.

CatBoost with 12 inputs, trained again for every row. Draws 1-3 are cross-validated by draw; draw 4 is the validation set. Testbed and simulator together, mean over the kinds of scenario.

| Changed | Score on draws 1-3 (1) | Found, draws 1-3 (2) | Found, draw 4 (2) |
|---|---|---|---|
| Nothing (mean of three seeds) | 88.9 % | 90.6 % | 89.5 % |
| 100 to 50 ms | 88.8 % | 90.6 % | 86.1 % |
| 100 to 200 ms | 88.7 % | 90.6 % | 88.7 % |
| 500 to 250 ms | 89.1 % | 91.1 % | 90.7 % |
| 500 ms to 1 s | 89.1 % | 91.0 % | 86.9 % |
| 10 to 5 s | 89.1 % | 90.7 % | 89.8 % |
| 10 to 20 s | 88.0 % | 90.6 % | 91.7 % |

(1) Share of all congestions found, mean over 0.1 to 1 false alarms per client and clear hour. (2) With the alarm rule that finds most on draws 1-3 at no more than 0.5 false alarms per client and clear hour.

Draw 4 moves more (86-92 %) and in no clear direction. Its result must be reported beside the sentence above.

## Known limits

- The way back (client to server) is perfect in all recordings of 29 December 2026: no loss, jitter, limit or traffic. The time from write to ACK contains the way back, so false alarms on a bad one are not tested yet. Scenarios with a bad way back will be recorded (user, 29 December 2026; [TODO](../TODO.md), section 3).
- All recordings have 30 frames per second and a GOP of 1 s.

## Which delay: one-way, round trip or only write to ACK

CatBoost, 12 inputs each. On a clean way back the three sets are equal within the noise of the seeds (found on draw 4 at no more than 0.5 false alarms per hour: 89.5 %, 88.5 % and 87.1 % without OWD, with OWD, with RTT). The set with OWD was trained with client clocks that drift by up to 200 ppm and jump by 10-50 ms; drift of 100 and 500 ppm and jumps of 20-50 ms hardly change its result.

A bad way back was put on the recorded ACKs: they arrive later or their news comes with the next one. The video and the labels stay. **This is a trial on changed recordings**: the sender's own reaction is not in it. Testbed, draw 4, alarm rule for at most 0.5 false alarms, two seeds; found / false alarms per client and clear hour:

| Set, trained with a bad way back in half of the clients | Clean | Upload queue of 150 ms |
|---|---|---|
| Without OWD | 78-80 % / 0.1 | 76-77 % / 10-13 |
| With RTT | 81 % / 0.1-0.3 | 75 % / 16-17 |
| **With OWD** | 86-87 % / 0.1-0.5 | 87 % / 1.2-1.6 |

Without that training every set gives 63-89 false alarms with the 150 ms queue. OWD needs the arrival time of the packets from the client, which a standard QUIC ACK does not carry.

### Taking the way back out of the delay

Next to the one-way delay the model gets the write-to-ACK time minus the extra delay of the way back (RTT minus one-way delay, over its usual low). Same trial, same rule, three seeds for 22, 12 and 8 inputs:

| Set | Clean | Upload queue of 150 ms |
|---|---|---|
| With OWD, 33 inputs | 88.8 % / 0.13 | 88.4 % / 0.40 |
| With OWD, 22 inputs | 86.2-88.9 % / 0.27-0.47 | 86.2-89.3 % / 0.40-0.54 |
| With OWD, 12 inputs | 85.5-86.2 % / 0-0.13 | 85.6-86.5 % / 0-0.13 |
| With OWD, 8 inputs | 86.1-87.0 % / 0.07-0.20 | 86.3-86.8 % / 0.07-0.20 |
| Without OWD, 12 inputs | 81-82 % / 0 | 78-79 % / 9-14 |

Draw 4 has 699 congestions and 14.9 clear hours, so 0.07 is one false alarm. Without OWD the server cannot tell a queue on the way back from one on the way to the client.
