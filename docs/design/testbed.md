# Testbed design: traffic, sizing and stimuli

> Values marked K8 describe the last campaign. Its scripts are kept as the starting point for the new one.

What the emulated scenarios are made of. How to start a run: [README](../README.md). Which scenarios are run: [experiment-matrix.md](experiment-matrix.md). The code is `experiments/k8/k8_suite.py` and `experiments/k8/parts.py`.

## Sender

- One QUIC connection per client, one stream per frame (older frames first), one bitrate per client, which moves on a ladder at keyframes ([bitrate adaptation](abr.md)). K8 and the pilots before 26 December 2026 had fixed bitrates.
- Neighbour (MAC) addresses are written by hand at start, so there is no ARP during a run. ARP requests share the queue with the traffic; under overload they were dropped and a link went silent for a second.
- Frames go straight to QUIC, without a queue of our own. A frame of which no byte has left the sender within `send_buffer_ms` (500 ms) is cancelled in QUIC. A frame that has started is finished. Lost bytes of it are sent again until it is 600 ms old; if a packet of it is lost after that, the frame is cancelled (user, 2026-12-26; 500 ms before).
- Every frame counts by itself (user, 2026-12-25): the frames after a cancelled one are still sent, although a real decoder could not use them before the next keyframe.
- A started frame is not cancelled because on a link that stays too slow every frame would be cut halfway: 26 of 571 frames arrived instead of 268 (BBRv2, 2.5 Mb/s of video on 1.2 Mb/s).
- Before 2026-12-25 a queue in front of QUIC held the frames and the limit covered only the time in that queue; frames reached the client up to 2.5 s late.
- Reason: a live sender does not send stale video, and an unlimited queue is not live streaming.
- Consequence: under long overload part of the video's rate fall is cancelled frames. This shortens the router queue, and harm shows up as missing frames as well as late frames.
- Copa is mvfst's Copa in default mode: no competitive mode, no reaction to loss except persistent congestion, and application-limited sending is not supported. Under Copa, `bbr_bw_bps` is 0 and `phase` is empty in the sender logs.

## Link sizing

For each bottleneck egress separately, with D = the video demand behind it × 1.03 (wire overhead):

- capacity C = D / (s · U), background = D · (1 − s) / s;
- s = the video's share of calm traffic, U = calm load;
- K8 also applies a floor so that no flow exceeds 15 % of a bottleneck (25 % at s ≥ 0.5). A lifted link then has a lower calm load than planned; use the measured load.

Publisher feed: 1000 Mb/s and 5 ms each way by default. Source and sink links are 10 Gb/s in K8, so they are never the bottleneck.

## Background traffic

Always on, at every shaped bottleneck, from its own source to its own sink. It crosses that egress and nothing below it. The path has a base RTT of 20-50 ms, drawn per bottleneck, so that TCP reacts at a realistic speed. All flows of one bottleneck share it.

| Mode | What it is |
|---|---|
| cbr | independent UDP flows of 1200 B packets with Poisson departures, about 2.5 Mb/s each, at least 4 |
| bursty | PPBP: Hurst 0.8, 2 Mb/s bursts, mean burst 0.5 s |
| mix | 50 % rate-limited TCP (half CUBIC, half BBR), 30 % on-off TCP (2 s on, 2 s off), 20 % cbr |
| onoff | UDP sources with exponential on and off times |

UDP background does not react to congestion. Under overload the video is then the only sender that backs off, so overload is harsher for it than with TCP background.

## Congestion events

| Event | What happens |
|---|---|
| surge | extra Poisson flows, (u − U) · C in total, step on and off |
| ramp | the same, rising over 5 s in 0.5 s steps, held 5 s |
| tcp | greedy iperf3 flows (CUBIC or BBR) |
| web | salvos of short CUBIC flows with Pareto sizes, sized to the event's load |
| persist | a surge held for a long time |
| join (sjoin, hjoin) | joining viewers, modelled as one aggregate synchronised video source |
| hchurn | real clients join and leave; nobody comes back (user, 2026-12-25) |

- `u` is the planned load with the video at its calm rate. The video usually backs off, so the measured load is lower. In early gate runs with u = 1.3 the video fell to 0.43–0.66 of its calm rate and the real total load was 1.18–1.24.
- **An event in the plan does not prove that the link was congested or that every client behind it was affected.** Scoring must use the recording. See [ground-truth.md](ground-truth.md).
- Under fq_codel and cake a surge affects only flows above their fair share.

## Queues

| AQM | Setting |
|---|---|
| pfifo | 150 ms of the link's rate, at least 20 packets. No other depth (the baseline papers' scenarios keep the papers' queues) |
| RED | thresholds 15 / 45 ms, limit 150 ms of the link's rate |
| CoDel, PIE | kernel targets (5 ms, 15 ms); the limit is 150 ms of the link's rate, at least 1000 packets |
| fq_codel | kernel defaults, target 5 ms |

ECN is off.

Qdisc chain on a router egress: `htb 5: → class 5:1 → [netem 10:] → AQM 20:`. Client queues under fq_codel and cake: [per-flow-queue-counters.md](per-flow-queue-counters.md).

## Host

- TSO, GSO, GRO and UDP GSO are off on every link and recorded per run in `offloads.csv`.
- One run at a time. Set the CPU governor to performance by hand.
- Checks per run compare the packet trace with the ideal link rate: 99 % of backlogged gaps within max(10 % of the packet time, 15 µs), and bytes per 20 ms window within ±5 %. The 15 µs floor is about three times the measured dequeue jitter (±4.5 µs).

## Capacity traces

`configs/traces/` holds capacity per 200 ms step (`t_s,mbps`) from public cellular traces, prepared by `configs/traces/prepare.py`; `index.json` has source, duration and mean of each file. K8 does not use them. Cite when used:

- **Mahimahi LTE traces** (github.com/ravinet/mahimahi): R. Netravali et al., "Mahimahi: Accurate Record-and-Replay for HTTP", USENIX ATC 2015; recorded for K. Winstein, A. Sivaraman, H. Balakrishnan, "Stochastic Forecasts Achieve High Throughput and Low Delay over Cellular Networks", NSDI 2013.
- **Norway HSDPA commute logs** (datasets.simula.no/hsdpa): H. Riiser et al., "Commute Path Bandwidth Traces from 3G Networks: Analysis and Applications", ACM MMSys 2013, doi:10.1145/2483977.2483991.
