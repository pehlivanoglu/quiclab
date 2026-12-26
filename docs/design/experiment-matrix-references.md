# References for the v3 experiment matrix (for the paper)

> **Reference (user, 2026-12-25):** K8 is no longer run. This page and `experiments/k8/k8_suite.py` are kept as the starting point for the new campaign.

Companion to [experiment-matrix.md](experiment-matrix.md). One entry per design value: what we use, the source, the exact place in it, and how directly the source supports our value.

Support levels:
- **direct**: the source gives the value we use;
- **derived**: computed from the source's values (the rule is stated);
- **context**: the source supports the range, not the exact value;
- **ours**: our choice, no source.

Checked on 2026-12-21. RFC 8867 and RFC 8868 were read in full. The tcpeval draft was read verbatim through §4.4.3. The Apple and YouTube tables were read verbatim. Entries marked "not re-read" come from the research notes in [research/](research/) and should be checked before citing.

## 1. Path delay and jitter (path profiles D1–D5)

| Value | Support | Source and place |
|---|---|---|
| D2 / D4: one-way delay 50 ms, every client | direct | RFC 8867 §4.2: "One-way propagation delay: 50 ms." |
| D3: one-way delays 10, 25, 50, 100, 150 ms across flows | direct | RFC 8867 §5.5 (Round Trip Time Fairness): "10 ms for S1-R1, 25 ms for S2-R2, 50 ms for S3-R3, 100 ms for S4-R4, and 150 ms S5-R5." |
| D1: 10–25 ms spread | context | RFC 8867 §5.5 (its two lowest values); RFC 8868 §4.1 "Very low latency: 0-1 ms", "Low latency: 50 ms" |
| D5: 100–150 ms spread | context | RFC 8867 §5.1 "[50 ms, 100 ms]", §6.3 "Between S1 and R1: 100 ms", §5.5 (150 ms); RFC 8868 §4.1 "High latency: 150 ms" |
| No 300 ms level | ours | RFC 8868 §4.1 lists "Extreme latency: 300 ms"; left out as beyond a live viewer's path to a CDN edge |
| Jitter model: truncated Gaussian, no reordering | direct | RFC 8868 §4.5: NR-BPDV "must be used in the evaluation"; §4.5.3: "z(n) is distributed according to a truncated Gaussian" |
| D4: σ 5 ms, bounds ±3σ (±15 ms) | direct | RFC 8868 §4.5.3: "std = 5 ms", "N_STD = 3" (±15 ms is N_STD × std; the RFC does not write "±15 ms") |
| D5: σ 10 ms, bounds ±30 ms | derived | RFC 8867 §4.2: "Maximum end-to-end jitter: 30 ms." With RFC 8868's N_STD = 3, a 30 ms bound gives σ = 10 ms |
| Real-world context: fixed ~8 ms, mobile ~25 ms idle RTT (median) | context, second-hand | Ookla Speedtest Global Index, mid-2025, as reported by news sites; not read from Ookla |
| Real-world context: 4G / 5G base RTT ~56 ms | context | Narayanan et al., "A First Look at Commercial 5G Performance on Smartphones", arXiv:1909.07532 (not re-read) |

## 2. Video bitrates (client rates 2–15 Mb/s)

| Value | Support | Source and place |
|---|---|---|
| Low end ~2 Mb/s | direct | Apple HLS authoring spec, rule 1.25, H.264 table: 960x540 at 2000 kb/s |
| 1080p 6–8 Mb/s (H.264) | context | Apple rule 1.25 H.264: 1920x1080 at 6000 and 7800 kb/s |
| 1080p 10–17 Mb/s (live, H.264) | context | YouTube "Choose live encoder settings" (answer 2853702), recommended: 1080p30 14, 1080p60 17 Mb/s; AV1/H.265 10 and 12 Mb/s |
| UHD up to 15 Mb/s | direct | Apple rule 1.34: "some UHD variants SHOULD be less than or equal to 15 Mbit/s"; HEVC table 3840x2160 at 11600 and 16800 kb/s |
| Uniform draw over 2–15 Mb/s | ours | Range from the sources above; the uniform shape is our choice (no source gives a viewer-rate distribution) |
| Simulation ≤ 1 Mb/s | ours | Scaling choice; context: RFC 8867 §4.3 media "Bit rate range: 150 Kbps - 1.5 Mbps" |

Sources:
- Apple, "HLS authoring specification for Apple devices", General authoring requirements, Video, rules 1.25 and 1.34. https://developer.apple.com/documentation/http-live-streaming/hls-authoring-specification-for-apple-devices
- YouTube Help, "Choose live encoder settings, bitrates, and resolutions", table "Recommended bitrate setting ranges". https://support.google.com/youtube/answer/2853702

## 3. Load, video share and link capacities

| Value | Support | Source and place |
|---|---|---|
| Calm load U 0.60, 0.70, 0.80, 0.85 | direct (0.60, 0.85), steps between | draft-irtf-iccrg-tcpeval-01 §4.2: "three offered loads are tested: moderate (60%), high (85%), and overload (110%)"; load is relative to the bottleneck link (§4.2, §3.1) |
| Busy-hour utilization of real links is about 0.3–0.5 (so our calm loads are on the busy side) | context | Feamster et al. 2016, "Revealing Utilization at Internet Interconnection Points" (arXiv:1603.03656): median ISP 95th-percentile peak ingress utilization about 50 %; Interconnection Measurement Project: 28–35 % at peak since mid-2021 (interconnects, not access links) |
| Event overload u 1.05–1.3 | context | tcpeval §4.2 "overload (110%)"; RFC 8867 §5.1 capacity ratios 1.0, 2.5, 0.6, 1.0 |
| Video share s 0.30, 0.40, 0.50, 0.55 | direct anchors (verified) | Sandvine Global Internet Phenomena Report 2024, p. 3: video "responsible for 38% of the traffic" (fixed and mobile; anchor for 0.40); "Over Fixed alone, Video accounts for 39%", "in Mobile, it accounts for 31%" (anchor for 0.30); "On-Demand Streaming ... (54% of total downstream volume)" (anchor for 0.50 / 0.55; a content category that also counts video inside social apps). Read from the PDF on 2026-12-21 |
| Link capacity C = D / (s·U), with a floor | ours | Sizing rule of this testbed (suite v3); no source gives capacities for this rule |
| Capacities in the 100 Mb/s – 1 Gb/s range; per-link cap 1 Gb/s | context | tcpeval §4.4.2 access-link scenario: "The central and edge links are all 100 Mbps"; §4.4.1 data center and §4.4.3 trans-oceanic: 1 Gbps |

Sources:
- D. Hayes, D. Ros, L. Andrew, S. Floyd, "Common TCP Evaluation Suite", draft-irtf-iccrg-tcpeval-01, July 2014 (expired Internet-Draft, cite as such).
- N. Feamster et al., arXiv:1603.03656, 2016.
- Sandvine (now AppLogic Networks), Global Internet Phenomena Report 2024 (April 2024), p. 3 and Tables 1–2 (p. 6).

## 4. Router queues (AQM and buffer)

| Value | Support | Source and place |
|---|---|---|
| pfifo 100 ms ≈ 1 BDP | direct | tcpeval §4.4.2: "The Central link buffer size is 100 ms, which is equivalent to the BDP (using the mean RTT)" |
| pfifo 50 ms | context | Half of the above. RFC 8868 §4.3 "QoS-aware (or short): 70 ms" is the shortest RFC level |
| Drop-tail as the default, AQM optional | direct | RFC 8868 §4.3 (drop-tail; AQM "encouraged but not mandatory"); RFC 8867 §4.2 "Bottleneck queue type: 'tail drop'" |
| CoDel target 5 ms, interval 100 ms | direct (not re-read) | RFC 8289 |
| FQ-CoDel | direct (not re-read) | RFC 8290 |
| PIE (Linux default target 15 ms) | check | RFC 8033; DOCSIS-PIE RFC 8034 (10 ms). The 15 ms default was not re-checked against RFC 8033 |
| RED | context (not re-read) | Floyd and Jacobson, "Random Early Detection Gateways for Congestion Avoidance", IEEE/ACM ToN 1(4), 1993; AQM guidance RFC 7567 |
| RED thresholds 15 / 45 / 150 ms | ours | testbed v3 rule |

## 5. Congestion control and transport

| Value | Support | Source |
|---|---|---|
| BBRv3 | direct | N. Cardwell et al., "BBR Congestion Control", draft-ietf-ccwg-bbr (cite the version used) |
| BBRv2 | context | Google BBR team, BBR v2 presentations at IETF 104 / 105 (ICCRG); no RFC |
| CUBIC | direct | RFC 9438 |
| Copa | direct | V. Arun, H. Balakrishnan, "Copa: Practical Delay-Based Congestion Control for the Internet", NSDI 2018 |
| QUIC | direct | RFC 9000 (transport), RFC 9002 (loss detection and congestion control) |
| Implementation | — | mvfst v2026.12.14.00 (commit 84930a7), controllers bbr2, bbr3, copa, cubic |

## 6. Stimuli, loss and other settings

| Value | Support | Source and place |
|---|---|---|
| Random loss 1 % | direct | RFC 8868 §4.2 lists end-to-end loss rates of 0 %, 1 %, 5 %, 10 %, 20 %; we use 1 %. 5 % was dropped on 2026-12-21: in a smoke run BBRv2 cut the video to a share of 0.13 for a target of 0.30 |
| Web event (short TCP) | context, mismatch | RFC 8868 §5.1: "30 connections start simultaneously fetching small (30-50 KB) amounts of data", idle mean 10 s; RFC 8867 §5.7: "ten (10), short-lived TCP flows". Our web event is load-sized salvos of short CUBIC flows, a different model |
| Long TCP cross traffic | context | RFC 8867 §5.6 (media flows competing with long TCP flows) |
| UDP surges, persistent overload, ramp | ours | testbed stimuli; context: RFC 8867 §5.1 / §5.2 capacity-ratio steps |
| Sender queue 500 ms | ours | context: ultra-low-latency live (MoQ delivery timeout; WebRTC pacer queue limit), from the research notes, not re-read |
| Run length 600 s, warm-up 15 s | ours | — |
| Shared bottleneck detection | direct | RFC 8382, "Shared Bottleneck Detection for Coupled Congestion Control for RTP Media" |

## 7. Experimental design

| Value | Support | Source |
|---|---|---|
| Orthogonal array L25 (5 levels, GF(5)), crossed with a 4-level factor | context (not re-read) | A. S. Hedayat, N. J. A. Sloane, J. Stufken, *Orthogonal Arrays: Theory and Applications*, Springer, 1999; D. C. Montgomery, *Design and Analysis of Experiments* |
| Analysis by run-level ANOVA, blocks = design rows | context (not re-read) | Montgomery; R. Jain, *The Art of Computer Systems Performance Analysis*, Wiley, 1991 |
| Separate AQM block | context | tcpeval keeps AQM evaluation apart from the basic scenarios; RFC 8868 §4.3 treats AQM as optional |

## Suggested wording for the paper

- **Path delay and jitter:** "Per-client one-way propagation delays and jitter follow the IETF RMCAT evaluation levels [RFC 8867 §4.2, §5.5; RFC 8868 §4.1]: 50 ms by default, the RTT-fairness set {10, 25, 50, 100, 150} ms, and the mandatory no-reordering jitter model with a Gaussian truncated at ±3σ, σ = 5 ms [RFC 8868 §4.5]; the long profile uses σ = 10 ms, the 30 ms maximum of [RFC 8867 §4.2] at three standard deviations."
- **Video share:** "The video share of each bottleneck's background-free traffic, s ∈ {0.30, 0.40, 0.50, 0.55}, spans the measured share of video in downstream Internet traffic: 31 % on mobile, 38 % overall and 54 % for on-demand streaming [Sandvine GIPR 2024]."
- **Load:** "Calm load U ∈ {0.60, 0.70, 0.80, 0.85} spans the moderate (60 %) and high (85 %) offered loads of the IETF common TCP evaluation suite [draft-irtf-iccrg-tcpeval-01 §4.2]; its overload level (110 %) is covered by the congestion events (u = 1.05–1.3). Measured busy-hour utilization of ISP links is about 30–50 % [Feamster et al. 2016], so these calm loads are on the busy side."
- **Client rates:** "Each client's video rate is drawn uniformly from 2–15 Mb/s, from Apple's 540p rung (2 Mb/s) to its UHD limit (≤ 15 Mb/s) [Apple HLS authoring specification, rules 1.25 and 1.34]; YouTube recommends 10–17 Mb/s for live 1080p [YouTube live encoder settings]."
- **Capacities:** "Link capacity follows from the video demand D under the link, C = D / (s·U), floored so that no flow exceeds 15 % of a bottleneck (25 % when s ≥ 0.5); shaped links stay at or below 1 Gb/s, the largest link rate of [draft-irtf-iccrg-tcpeval-01 §4.4]."
- **Loss:** "The loss block applies Bernoulli loss of 1 % on every access link, one of the loss rates of [RFC 8868 §4.2]."
- **Queues:** "pfifo buffers are 50 or 100 ms; 100 ms equals one BDP at the mean RTT as in the access-link scenario of [draft-irtf-iccrg-tcpeval-01 §4.4.2]. CoDel [RFC 8289], FQ-CoDel [RFC 8290] and PIE [RFC 8033] use Linux defaults."

## Links

- RFC 8867: https://www.rfc-editor.org/rfc/rfc8867.html
- RFC 8868: https://www.rfc-editor.org/rfc/rfc8868.html
- RFC 8382: https://www.rfc-editor.org/rfc/rfc8382.html
- draft-irtf-iccrg-tcpeval-01: https://datatracker.ietf.org/doc/html/draft-irtf-iccrg-tcpeval-01
- RFC 8289 / 8290 / 8033 / 8034 / 7567 / 9438 / 9000 / 9002: https://www.rfc-editor.org/rfc/rfcNNNN.html
- Feamster et al. 2016: https://arxiv.org/abs/1603.03656
- Interconnection Measurement Project: https://interconnection.cs.uchicago.edu
- Sandvine GIPR 2024: https://www.sandvine.com/hubfs/Sandvine_Redesign_2019/Downloads/2024/GIPR/GIPR%202024.pdf
- Apple HLS authoring spec: https://developer.apple.com/documentation/http-live-streaming/hls-authoring-specification-for-apple-devices
- YouTube live encoder settings: https://support.google.com/youtube/answer/2853702
