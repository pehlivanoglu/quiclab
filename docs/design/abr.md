# Sender-side bitrate adaptation (ABR)

The user's spec, draft 3 of 26 December 2026, as it is built. Code: the rule in `qvideo/src/Abr.h`, used unchanged by the testbed (`Server.cpp`) and the simulator (`video_quic.h`); settings in `AbrConfig` (`quiclab/config/schema.py`); checks of every run in `quiclab/abr_log.py`; measures in `evaluation/abr.py`; tests of single clients in `experiments/abr.py`.

**Aim.** Every client gets a quality its path can carry, with a simple rule that reacts to delay and not to loss alone, and that knows nothing of the congestion controller. The rule is not a detector and is not evaluated as one. It runs in the server; the client does nothing.

## 1. SKIP

- A frame that has waited 500 ms and of which no byte has left is dropped, reason `expired`. **Only that frame** (user, 26 December 2026): the client does not decode video, so every frame counts by itself, as in the [ground truth](ground-truth.md), section 7. The frames behind it are judged one by one; keyframes follow the same rule.
- The sender looks every 5 ms and before every decision. So a frame can still start up to about 5 ms after the 500 ms.
- A frame that has started is finished.
- **Lost packets of a started frame** (user, 26 December 2026): lost bytes are sent again until the frame is 600 ms old, the delivery target. Once all its bytes have left and it is older than that, they are not sent again: they would arrive too late. If a packet is lost then, the frame is dropped, reason `lost`. The spec (5.4, 8.3) never drops a started frame; this is the one difference.
- Until 26 December 2026 this limit was 500 ms too. With it, in the four runs of the Copa test, 38-47 % of the frames of the congested clients were lost this way during the 10 s event, 41-51 % never left, and 11-15 % arrived.

## 2. Measurements

A **tick** is the moment a new frame is ready, just before it goes to QUIC (every 33 ms). Per client:

| Value | Meaning |
|---|---|
| **Late** | The newest frame that was ready at least minRTT + HIGH ago is not fully acknowledged, or was dropped |
| **On time** | The newest frame that was ready at least minRTT + CLEAR ago is fully acknowledged. With no frame that old yet: on time and not late |
| **D** | Age of the oldest frame that is not fully acknowledged, less minRTT, at least 0. Dropped frames do not count. Used only by HOLD and in the logs |
| **Q** | Age of the oldest frame of which no byte has really left, 0 if there is none |
| **R** | Video bytes acknowledged for the first time, per second, over the latest unbroken run of late ticks: from its 6th tick on, at most its last 500 ms. |
| **minRTT** | Lowest RTT sample since the start of the connection |

The congestion window, the controller's bandwidth estimate and the smoothed RTT are logged and never used.

## 3. Parameters

| Name | Value | Pilot alternatives |
|---|---|---|
| SKIP_AT (`send_buffer_ms`) | 500 ms, decided | 350, 400 |
| HIGH | 100 ms | 75, 150 |
| CLEAR | 50 ms | 30 |
| HOLD | 6 ticks | 4, 10 |
| ON_TIME | 4 of the last 6 ticks | 3, 5 |
| SAFETY | 0.8 | 0.7, 0.9 |
| WAIT | 3-6 GOPs, after a failed UP 6-12, after more 12-24 (random whole number; user, 26 December 2026; before: 10-30 and 20-60) | 5-15 at first |
| TRIAL | 3 GOPs | |
| STABLE | 30 GOPs | |
| START | 3 GOPs (user, 26 December 2026) | |

Each client starts at its highest quality, which must fit its path without other traffic. `start_kbps` starts it lower (tests only).

## 4. Decision at every GOP boundary

At the tick of a new keyframe, for the whole GOP that begins. State:

- **Congested**: all of the last 6 ticks are late, or there was a SKIP since the last boundary
- **Clean**: not congested, and at least 4 of the last 6 ticks on time
- **Unclear**: anything else

The first matching row counts:

| Row | When | What |
|---|---|---|
| 1 | Congested, and the last UP was at most 3 boundaries ago | **FAILED UP**: back to the quality before it, WAIT moves to its next range, the UP is forgotten |
| 2 | Congested, and the previous boundary was DOWN, FAILED UP or HOLD | **HOLD** if the current bitrate is at most 0.8 R and, after a HOLD, D is lower than it was there. Otherwise DOWN |
| 3 | Congested | **DOWN** |
| 4 | Clean | Count it. When the count reaches the drawn wait and a higher quality exists: **UP** by one step |
| 5 | Unclear | Stay |

- **START**: a client's first two boundaries, 1 and 2 s after its first frame, never lower the quality. The controller is still speeding up then; the ground truth leaves out the first 3 s too. Logged as row 0, action `START`.
- After rows 1, 2, 3 and 5 and after every UP the count is 0 and a new wait is drawn.
- 30 boundaries after an UP without a congested one, WAIT is 3-6 again. It applies from the next draw.
- **DOWN** goes to the highest quality of at most 0.8 R, at least one step down; to the lowest if none fits; one step if R is not known; it stays if it is the lowest already.

| Current, R (Mb/s) | 5, 3.5 | 10, 4 | 5, 2.2 | 5, 7 | 2, 0.9 | 0.8, 0.5 |
|---|---|---|---|---|---|---|
| New | 2 | 2 | 0.8 | 2 | 0.8 | 0.8 |

Modes: `full`; `no_up`, never goes up (tests); `fixed`, the rule only writes its logs. The random numbers come from the seed of the run and the client's name, so they are the same on the testbed and in the simulator.

## 5. Logs

In `publishers/<server>/`:

| File | One row per | Columns |
|---|---|---|
| `<client>-abrframes.csv` | Frame, when it is settled | number, GOP, keyframe, quality, size, ready, first byte sent, last byte acknowledged, dropped, reason (`expired`, `lost`) |
| `<client>-abrticks.csv` | Tick | late, on time, D, Q, smoothed, lowest and latest RTT, acknowledged video bytes, window, bytes in flight, app-limited |
| `<client>-abr.csv` | GOP boundary | state, row, action, old and new quality, R, D, clean count, drawn wait, range of the next wait, SKIP, seed |

The recording check of every run looks at them: the quality changes only at a keyframe; an UP is one step; no frame starts to leave after 500 ms; every dropped frame has a reason; an `expired` one had waited 500 ms and no byte of it had left; a `lost` one was 600 ms old; no UP before the drawn number of clean GOPs; the video has the bitrate of its qualities.

## 6. Tests

- **Rule tests A1 to A20** in `qvideo/src/SelfTest.cpp`; they run at every build.
- **Real server over loopback** with BBR, Copa and CUBIC on a link that falls from 15 to 3 Mb/s (`tests/unit/test_qvideo_transport.py`).
- **B1 to B10**, single clients on their own links, `run.py start abr --repeat 3`: all ten tests and three controllers side by side in a run of 3 minutes. `python -m evaluation.abr <campaign>` says for every client whether it did what the test asks. `abr-sim` has nine of them for BBR in the simulator, which has no random loss.

The expected results are starting points, not exact targets (spec, draft 3). Trial in the simulator on 26 December 2026 with draft 3 (BBR, three repetitions, 27 clients): 21 were right. Not right:

- **B5** (1 Mb/s for 0.3 s), 2 of 3: right when the change starts 0.3 s after the keyframe, DOWN from 5 to 0.8 Mb/s when it starts after 0.4 or 0.5 s. BBR cuts its window from about 360 to 28 KB, so the frames are still late at the next keyframe (D 367 and 467 ms, R 1.4 and 1.6 Mb/s). The rule does what the spec says; the video was on time again 0.4 s after that keyframe. With UP off the client stays at 0.8 Mb/s.
- **B8** (5 Mb/s of video on 5.5 Mb/s), 3 of 3: DOWN at the first boundary, one second after the start, while the controller was still speeding up. With UP off the client stays there. So "no DOWN" is not tested yet for the time after the start.
- **B9** (4 Mb/s for 30 s), 1 of 3: back at 5 Mb/s after more than the expected 37 s. Two UPs can fail inside the 30 s, and the wait is then 20-60 GOPs. The limit of 37 s holds only for one failed UP.

**Testbed, 26 December 2026** (`.runs/2026-12-26_2041_abr`, 15 repetitions, BBRv3, Copa and CUBIC, 450 clients; all 15 runs sound). Right, of 15:

| Test | BBR | Copa | CUBIC | What happened when it was wrong |
|---|---|---|---|---|
| B1 | 15 | 15 | 15 | |
| B2 | 15 | 14 | 15 | a second DOWN one GOP later |
| B3 | 15 | 15 | 15 | |
| B4 | 14 | 15 | 15 | three failed UPs, not four: long random waits |
| B5 | 10 | 10 | 10 | always when the 0.3 s start 0.5 s after the keyframe; right after 0.3 and 0.4 s |
| B6 | 6 | 1 | 0 | no SKIP: the window has room for about 0.5 s of video or more, so the frames leave the sender although the link is closed. CUBIC did not go down in 5 runs: the closed second lay between two keyframes |
| B7 | 15 | 0 | 15 | stays at 0.8 Mb/s, but Copa has no SKIP (below) |
| B8 | 0 | 0 | 0 | DOWN at the first boundary in 41 of 45; two CUBIC clients kept 5 Mb/s for over 40 s and then went down after a loss |
| B9 | 10 | 11 | 11 | two failed UPs: back after up to 57 s. Median 24 s; within 17 s in 19 of 45 |
| B10 | 0 | 0 | not asked | DOWN at the first boundary in all 45 |

- **Start-up.** A connection starts with a small window. With an RTT of 200 ms (B10), or a link that is hardly faster than the video (B8), the first GOP is late, and the first boundary lowers the quality. So B8 and B10 did not test what they are for. This led to START (section 4). In the simulator (BBR, 3 of 3) B8 now goes down at the third boundary instead: the link is only 0.5 Mb/s faster than the video, so what piled up at the start is not gone after 3 s. In the emulation campaign (seed 1) 24 of 442 clients have a path RTT of 120 ms or more.
- **Copa on a link that is too slow (B7), without any other traffic:** it sends 1.65 Mb/s into 0.5 Mb/s; BBR and CUBIC send 0.49. Its frames leave at once, so none waits 500 ms, and then lose packets: 16 % arrive, against 55 % with the other two. After a DOWN to a quality that fits (B2, B3) Copa is as good as the others.
- **Expectations changed after these runs** (user, 26 December 2026): B5 one DOWN is allowed; B6 without the SKIP; B7 without the SKIP for Copa; B9 within 60 s instead of 37 s. The table shows the old ones. With the new ones all of B5 and B7 are right, B9 44 of 45, and B6 33 of 45; where the closed second lies between two keyframes, some clients keep 5 Mb/s or stop at 2 Mb/s.
- **Changed after that** (user, 26 December 2026): shorter waits; B8 has 6.5 Mb/s, because the rule itself lets the video use only 0.8 of the rate and 5.5 Mb/s is too little for 5 Mb/s of video (in the simulator, with a normal start, 12 of 15 went down later; with 6.5 Mb/s none); B6: one DOWN at most; B4: 8-12 failed UPs.
- **Room in the campaign:** in the 26 scenarios and the 6 simulations no client's highest quality needs more than 52 % of what the calm traffic leaves on any link (limit 80 %; repetitions 1 to 3).
- **Shorter waits, simulator only** (BBR, 15 repetitions): with WAIT 3-6, 6-12, 12-24 the median return in B9 is 9 s instead of 33 s, and 13 of 15 are back within 17 s instead of 3. In B4 there are 10 failed UPs in 3 minutes instead of 5, each a short congestion of the client's own making.

**Second time with all changes, 26 December 2026** (`.runs/2026-12-26_2219_abr`, 15 repetitions, all sound): 411 of 435 judged clients are right. **Copa and CUBIC are right in every test they are judged in.** All 24 wrong ones are BBR: B10 15 of 15, B8 7 of 15, B4 and B9 one each. In B8 and B10 the start-up is no longer the reason. BBR goes down once, 8 to 168 s after the start (B10: one client twice), and these two tests do not allow an UP, so the client stays there. Not examined yet: why BBR's frames are late at those moments. The campaign differs in three ways: UP is on, the video needs at most 52 % of the free rate, and the loss for BBR is at most 0.5 %.

## 7. Pilot and campaign

- The results describe frame delivery, not what a viewer sees: the client does not decode, and every frame counts by itself. The paper must say so.
- All flows of a run use the same mode. Single controllers are compared only in runs where all flows use the same one.
- When a SKIP drops one frame, a congestion can last longer than when it drops the rest of the GOP (spec, rough simulation: median 5.1 s against 1.8 s).
- All scenarios use `full`. The suite `emulation-fixed` repeats some with fixed quality and the same seeds. The spec asked for Q1 to Q5 if they have every kind of congestion and all three controllers. They have all controllers and queues, but only one kind of congestion (UDP with greedy TCP). So S8 (greedy TCP, a line whose rate falls), S11 (many small TCP flows) and N5 (UDP only) are added.
- Tune one parameter at a time, the same for every controller, by late frames, SKIPs and mean bitrate, without looking at router data. Then freeze.
- `evaluation/abr.py` reports per controller and mode: share of frames over 600 ms or dropped, mean bitrate, quality changes, SKIPs and failed UPs per minute, congestions per hour; and whether a client has its quality back before its next planned congestion (gaps of at least 25 s).
- A congestion that starts within 3 s after its client went up is marked `after_up`. The detector table leaves those out; two columns count them too. The grouping tables do not have it yet; the pilot shows first how many there are.
