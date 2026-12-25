# Realistic network parameter levels for a QUIC live-video shared-bottleneck (SBD/grouping) testbed

Scope: level choices for an experiment matrix (Mininet emulation + ns-3 simulation). Each section gives cited findings, then recommended 3-4 levels as inferences. Compiled 2026-12-18. Some primary numbers (M-Lab medians, FCC per-technology tables, Pantheon per-path calibrations) could not be retrieved and are listed under Gaps.

## 1. Base RTT for residential / mobile video users (CDN-to-client)

### Takeaway
Idle RTT to a nearby server is now ~8-9 ms (fixed) and ~25 ms (mobile) at the global median. IETF RMCAT, the standard test suite for real-time media congestion control, uses one-way delays of 0-1, 50, 150 and 300 ms (RTT ~2-600 ms), with 50 ms one-way as the default. A defensible RTT matrix is about 10 / 40-50 / 100 / 200-300 ms, with a mixed-RTT (heterogeneous) level for SBD.

### Cited Findings
- Speedtest Global Index (mid-2025): median idle latency 8 ms for fixed broadband and 25 ms for mobile. Global fixed download was ~103 Mbps and mobile ~92 Mbps. These figures are reported second-hand by news aggregators — [Neowin](https://www.neowin.net/amp/ookla-speed-test-report-these-countries-have-the-fastest-internet-in-2025-so-far/); [ISPreview Dec 2025](https://www.ispreview.co.uk/index.php/2025/12/2025-vs-2024-uk-broadband-and-mobile-speeds-vs-the-world.html) (fixed 106.84 Mbps; mobile latency 25 ms). Caveat: Ookla measures to the *nearest* test server, so these are lower bounds on CDN RTT.
- M-Lab treats idle latency <10 ms as "excellent", <20 ms as "good" and <50 ms as "adequate". These are benchmarks, not measured medians — [M-Lab KB](https://kb.mlab-sandbox.measurementlab.net/internet-quality-beyond-speed).
- Commercial 4G vs mmWave 5G (Verizon): base RTT is ~56 ms for both to an east-coast server. The first hop (RAN) is ~28 ms, about 50% of the end-to-end RTT — [Narayanan et al., arXiv 1909.07532](https://arxiv.org/pdf/1909.07532). An early commercial 5G study found end-to-end latency "similar to 4G LTE, dominated by wire-line paths" — [Xu et al. 2020](https://www.cs.princeton.edu/courses/archive/spring21/cos563/papers/5G_measurement.pdf).
- RFC 8867 default one-way propagation delay is 50 ms. Test 5.1 also uses 100 ms. Test 5.5 (RTT fairness) uses 10, 25, 50, 100 and 150 ms, one per flow. Test 6.3 (multiple bottlenecks) uses 100 ms and 40 ms — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html).
- RFC 8868 one-way propagation delay levels are 0-1 ms, 50 ms, 150 ms and 300 ms — [RFC 8868](https://www.rfc-editor.org/rfc/rfc8868.html).
- A long-term RTT trend analysis finds latency falling over the last decade, with important differences between countries — [Martínez et al. 2023, arXiv 2301.07788](https://arxiv.org/abs/2301.07788).

### Inferences
- Recommended base-RTT levels (two-way, propagation only):
  - **10 ms**: nearby CDN edge on fixed broadband (Ookla fixed median 8-9 ms).
  - **40-50 ms**: regional / mobile (Ookla mobile 25 ms plus a typical non-local CDN; 5G/4G 56 ms).
  - **100 ms**: RFC 8867 default 50 ms one-way; continental.
  - **200-300 ms**: intercontinental or satellite-like stress (RFC 8868 150 ms one-way).
- For SBD, RTT *heterogeneity* among flows sharing a bottleneck is a factor in its own right. RFC 8867 §5.5 gives a ready-made mixed set: {10, 25, 50, 100, 150} ms one-way.

### Gaps
- No primary M-Lab/RIPE Atlas/Akamai *distribution* (percentiles) of CDN-to-client minRTT was retrieved. The M-Lab BigQuery table `measurement-lab.ndt.ndt7` (MinRTT) would need to be queried directly.
- The Puffer (Yan et al. NSDI 2020) min-RTT distribution was not retrieved ([paper](https://www.usenix.net/system/files/nsdi20-paper-yan.pdf)).

## 2. Access and shared-bottleneck bandwidths

### Takeaway
Real access rates are now around 100 Mbps median (fixed and mobile alike). Video-CC test suites, however, use small bottlenecks (1-4 Mbps) so that a handful of 0.15-1.5 Mbps video flows congest them. For an SBD testbed the bottleneck should be sized relative to the aggregate video demand (utilisation), not to absolute ISP speeds.

### Cited Findings
- Global medians in 2025: fixed ~98-107 Mbps download, mobile ~91-93 Mbps — [Statista/Speedtest](https://statista.com/statistics/896779/average-mobile-fixed-broadband-download-upload-speeds); [ISPreview](https://www.ispreview.co.uk/index.php/2025/12/2025-vs-2024-uk-broadband-and-mobile-speeds-vs-the-world.html).
- In homes with ISP tiers >800 Mbps, home Wi-Fi was the bottleneck in nearly 100% of measurements — [arXiv 2311.05499](https://arxiv.org/pdf/2311.05499).
- DSL delivered only 63-72% of advertised speed (FCC MBA 13th report) — [FCC](https://www.fcc.gov/reports-research/reports/measuring-broadband-america/measuring-fixed-broadband-twelfth-report).
- RMCAT bottleneck capacities:
  - reference capacity 1 Mbps (default);
  - 2 Mbps (multi-flow, vs. long TCP, vs. short TCP);
  - 3.5 Mbps (3 competing media flows);
  - 4 Mbps (5 flows, RTT fairness).
  
  Time-varying capacity ratios are 0.5-2.5× the reference, for example 1.0→2.5→0.6→1.0 at 0/40/60/80 s. Video is VBR 150 kbps-1.5 Mbps (real services up to 4 Mbps) — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html).

### Inferences
- Bottleneck capacity is best set as a utilisation target u = Σ(video demand)/C. Recommended levels:
  - **u ≈ 0.5** (uncongested negative control);
  - **u ≈ 0.9**;
  - **u ≈ 1.1-1.3** (moderate overload);
  - optionally a **time-varying** level following the RFC 8867 §5.1 ratio pattern.
- Absolute levels, if needed:
  - **5-10 Mbps**: home DSL/LTE cell-edge share;
  - **20-50 Mbps**: typical home share;
  - **100 Mbps**: median fixed;
  - **≥1 Gbps**: aggregation/peering, where many flows share the link.

### Gaps
- No source was found for typical *aggregation/peering* link utilisation or capacity per subscriber. The CMAND/interconnect-utilisation literature ([arXiv 1603.03656](https://arxiv.org/pdf/1603.03656)) was only surfaced, not read.

## 3. Delay jitter (PDV) magnitudes and reorder-free netem emulation

### Takeaway
The IETF-recommended jitter model is a truncated Gaussian with std 5 ms clipped at ±3σ (±15 ms), under a no-reordering constraint. RFC 8867's default maximum end-to-end jitter is 30 ms. Wi-Fi contention and cellular RAN are the main real-world jitter sources. Plain netem `delay X Y` reorders packets whenever the jitter exceeds the inter-packet gap, so it must be configured accordingly.

### Cited Findings
- RFC 8868 models jitter (PDV) with two models. NR-BPDV ("no-reordering bounded PDV") is mandatory for evaluations:
  - It draws a zero-mean truncated Gaussian sample with **std = 5 ms, N_STD = 3**, giving a maximum deviation of **±15 ms**.
  - If a packet would leave earlier than the previous packet plus its serialization time at the bottleneck rate, it is pushed back to that time.
  - Competing TCP flows must also use NR-BPDV.
  
  — [RFC 8868 §4.5](https://www.rfc-editor.org/rfc/rfc8868.html)
- RFC 8867 default: maximum end-to-end jitter 30 ms — [RFC 8867 §4.2](https://www.rfc-editor.org/rfc/rfc8867.html).
- In an emulated home WLAN, airtime contention between stations is the main source of latency and jitter for real-time video. CableLabs therefore uses P99 latency/jitter rather than medians — [CableLabs report](https://account.cablelabs.com/server/alfresco/0d46533c-f4b0-4710-bad7-50eb1171b7d4).
- On cellular, the RAN first hop accounts for ~28 ms of a ~56 ms RTT. 5G throughput varies much more than 4G — [arXiv 1909.07532](https://arxiv.org/pdf/1909.07532).
- In real WebRTC sessions, average latency can look fine while short delay spikes still severely impair QoE — [arXiv 2112.02163](https://arxiv.org/pdf/2112.02163).
- Latency variation in M-Lab NDT data (265.8 M tests, 2010-2015) is heavy-tailed, occurs both within and across connections, has not improved over time, and is correlated with load-induced queueing — [Høiland-Jørgensen et al.](https://measurementLab.net/publications/2016-hoiland-jorgensen.pdf); [IETF 99 MAPRG slides](https://datatracker.ietf.org/meeting/99/materials/slides-99-maprg-measuring-latency-variation-in-the-internet-00.pdf).
- netem behaviour (from the man page):
  - Jitter reorders packets when it is large relative to the inter-packet time, because netem's internal tfifo sorts packets by send time.
  - The documented fix is a child pfifo under netem.
  - A kernel patch (Dumazet) removes jitter reordering when netem `rate` is set; the thread suggests a very high rate if no shaping is wanted. Its mainline status is unverified.
  - netem rate throttling suffers from clock granularity, causing artificial bursts.
  
  — [tc-netem(8)](https://man7.org/linux/man-pages/man8/tc-netem.8.html); [lore.kernel.org thread](https://lore.kernel.org/all/766825FB-5295-4C5C-ABA0-CC520EFE2EA6@inf-net.nl/T/)

### Inferences
- Recommended jitter levels (NR-BPDV / truncated normal, applied on access links, not on the shared bottleneck):
  - **0 ms**: wired;
  - **σ = 2 ms (±6 ms)**: good wired/DOCSIS;
  - **σ = 5 ms (±15 ms)**: RFC 8868 default, Wi-Fi-like;
  - **σ = 10 ms (±30 ms)**: matches the RFC 8867 30 ms max, cellular/contended Wi-Fi.
- Emulation:
  - In netem, use a child FIFO or the `rate` option so that reordering is suppressed, and verify zero reordering in the pcaps.
  - In ns-3, implement NR-BPDV exactly as RFC 8868 specifies.
- Jitter placed on *per-flow access links* (not on the shared bottleneck) is the confounder that SBD must reject. It should be crossed with the "shared vs non-shared" ground truth.

### Gaps
- No recent large-scale study giving per-technology jitter distributions (Wi-Fi vs LTE vs wired, in ms) was retrieved.
- The Rohde & Schwarz 5G jitter results were only surfaced ([R&S blog](https://www.rohde-schwarz.com/us/_255963.html)).

## 4. Bottleneck buffer sizes

### Takeaway
Research practice expresses buffers either as BDP multiples or as a maximum queueing time. RFC 8868 gives three canonical drop-tail regimes:
- ~70 ms: QoS-aware;
- 300-500 ms: nominal;
- 1000-2000 ms: bufferbloated.

Appenzeller's BDP/√n rule applies to cores carrying many flows, not to access links with few flows.

### Cited Findings
- RFC 8868 drop-tail queue length: ~70 ms (QoS-aware), 300-500 ms (nominal), 1000-2000 ms (bufferbloated); bytes = seconds × bps / 8 — [RFC 8868 §4.3](https://www.rfc-editor.org/rfc/rfc8868.html).
- RFC 8867 default bottleneck queue is 300 ms. Test 5.6 (media vs long TCP) varies it between 300 ms and 1000 ms — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html).
- Classic rule B = RTT×C; with N desynchronised flows B = RTT×C/√N, which cuts backbone buffers by >90% — [Appenzeller, Keslassy, McKeown SIGCOMM 2004](https://www.cs.princeton.edu/courses/archive/fall12/cos561/papers/buffer-sizing-sigcomm04.pdf); revisited in [Sizing Router Buffers (Redux), CCR 2019](https://ccronline.sigcomm.org/2019/ccr-october-2019/sizing-router-buffers-redux/).
- Netflix production experiment (RIPE 78, 2019):
  - Setup: small buffer 25 MB/~2 ms vs large buffer 500 MB/~40 ms on congested links.
  - Delay: ~150 ms difference in median max-RTT and ~100 ms in median min-RTT.
  - Small buffer: ~1.5% more retransmissions and ~3% lower average video bitrate.
  - Not a randomized A/B test.
  
  — [Netflix RIPE 78 slides](https://ripe78.ripe.net/presentations/140-RIPE-78-Buffer-Sizing-and-AQM-Observations-at-Netflix.pdf); [Spang et al., BS 2019](https://dblp.uni-trier.de/rec/conf/bs/SpangWHRLM19.html).
- Access-link bufferbloat: a Comcast cable modem without upstream AQM averaged ~250 ms latency under load, vs 15-30 ms with DOCSIS-PIE (an 8-16× difference) — [Livingood et al., arXiv 2107.13968](https://arxiv.org/pdf/2107.13968).
- Ookla "working latency" is the RTT increase under load. A >30 ms increase is likely to cause problems — [APNIC blog](https://blog.apnic.net/2022/06/28/what-is-working-latency/).

### Inferences
- Recommended drop-tail buffer levels (time-based, so they scale with capacity):
  - **0.5 BDP (or ~25-50 ms)**: shallow, Netflix small-buffer-like;
  - **1 BDP (≈ base RTT)**;
  - **~300 ms**: RFC 8867 default / nominal cable/DSL;
  - **~1000 ms**: bufferbloat, RFC 8868 upper regime; Comcast's non-AQM ~250 ms average under load shows that hundreds of ms are real.
- If BDP multiples are preferred: 0.5, 1, 2 BDP plus a bloated time-based level. Note that at 10 ms RTT, 1 BDP is very shallow (10 ms), so a time floor is advisable.
- SBD relevance: deeper buffers give larger, clearer common OWD signals. Shallow buffers move the signal from delay to loss, which stresses delay-based SBD such as RFC 8382.

### Gaps
- The CAIA TEACUP technical reports with their exact buffer/AQM configurations were not retrieved; only the project page was found ([TEACUP](https://sourceforge.net/projects/teacup/)).
- The Pantheon calibrated per-path DropTail sizes are on the Pantheon website, not in the paper ([Pantheon FAQ](https://pantheon.stanford.edu/faq); [ATC'18](https://www.usenix.org/conference/atc18/presentation/yan-francis)).

## 5. AQM deployment and defaults

### Takeaway
- Realistic placements:
  - pfifo/drop-tail: legacy CPE, DSL, many cellular/aggregation buffers.
  - DOCSIS-PIE: mandatory in DOCSIS 3.1 cable-modem upstream, deployed by Comcast.
  - FQ-CoDel: Linux/systemd default qdisc, OpenWrt.
  - CAKE: OpenWrt SQM's preferred qdisc; reportedly Starlink and Comcast RDK-B.
- RED is mostly historical.
- Use the RFC defaults below.

### Cited Findings
- CoDel defaults: target 5 ms, interval 100 ms — [RFC 8289](https://www.rfc-editor.org/rfc/rfc8289.html). Lab studies use these values with a CoDel limit of 1000 packets, FQ-CoDel limit 10240 packets and pfifo 100 packets — [arXiv 2511.19213](https://arxiv.org/html/2511.19213v2).
- FQ-CoDel is specified in [RFC 8290](https://www.rfc-editor.org/rfc/rfc8290.html). systemd sets `net.core.default_qdisc = fq_codel` (from ~v237), but distros differ — Debian did not follow — [Debian bug](https://lists.debian.org/debian-kernel/2021/01/msg00070.html); [Launchpad](https://bugs.launchpad.net/ubuntu/+source/linux/+bug/1436945).
- OpenWrt SQM: "Cake is the preferred queue discipline"; fq_codel is a faster but less comprehensive option. Multi-core cake-mq arrived in OpenWrt 25.12 — [OpenWrt SQM details](https://openwrt.org/docs/guide-user/network/traffic-shaping/sqm-details).
- DOCSIS-PIE (RFC 8034):
  - DOCSIS 3.1 mandates a PIE variant on cable-modem upstream.
  - Default target latency 10 ms, MAX_BURST 142 ms, update interval 16 ms.
  - The CMTS must implement *some* downstream AQM (no algorithm specified); this is mandatory in D3.1 and recommended in D3.0.
  
  — [RFC 8034](https://www.rfc-editor.org/rfc/rfc8034.html)
- PIE base algorithm — [RFC 8033](https://www.rfc-editor.org/rfc/rfc8033.html). Its default target delay of 15 ms is from my knowledge of the RFC, not re-verified in this session.
- Comcast deployed cable-modem buffer control in 2019 and completed DOCSIS-PIE deployment early in COVID-19. Latency under load was 15-30 ms with AQM vs ~250 ms without — [arXiv 2107.13968](https://arxiv.org/pdf/2107.13968); [Comcast SCTE 2024](https://www.nctatechnicalpapers.com/Paper/2024/WLINE06_Livingood_6365_paper/download). Comcast later ran Low-Latency DOCSIS (dual-queue) trials with >50% latency reduction — [SamKnows](https://samknows.com/blog/low-latency-future).
- Starlink and Comcast RDK-B are listed as CAKE/FQ-style SQM deployments in a Netdev 0x17 talk (Taht). This is a practitioner talk, not a measurement — [Netdev slides](https://netdevconf.org/0x17/docs/netdev-0x17-paper19-talk-slides/Low%20Latency%20Life%20Lessons%20Learned.pdf).
- RMCAT lists drop-tail (default), FQ-CoDel and PIE as the bottleneck queue options — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html).

### Inferences
- Recommended AQM levels:
  1. **pfifo/drop-tail**, sized as in §4 (realistic legacy, and the strongest SBD signal);
  2. **CoDel or PIE single-queue** (CoDel 5 ms/100 ms; PIE 15 ms, or DOCSIS-PIE 10 ms);
  3. **FQ-CoDel** (RFC 8290 defaults; Linux/OpenWrt CPE);
  4. optionally **CAKE** (default rtt 100 ms).
- FQ (flow isolation) is a key SBD stress case. Flows sharing an FQ bottleneck experience per-flow queues, so common delay signatures weaken. This makes FQ-CoDel/CAKE a necessary "hard" level rather than an optional one.

### Gaps
- No quantitative deployment-share data (e.g., the percentage of CPE/ISPs using each AQM) was found. [arXiv 2511.19213](https://arxiv.org/html/2511.19213v2) only says deployment is "steadily increasing", based on vendor conversations.
- No verified Starlink queue configuration was found.

## 6. Cross / background traffic models and load levels

### Takeaway
The standard RMCAT models are:
- 1 long-lived TCP (CUBIC encouraged);
- short-TCP bursts: 30 connections × 30-50 KB, exponential OFF with mean 10 s;
- CBR UDP at MTU size.

PPBP (Poisson Pareto Burst Process) is the standard self-similar aggregate model, with an ns-3 implementation available.

### Cited Findings
- RFC 8868 traffic models:
  - Long-lived TCP: unlimited data.
  - Short-lived TCP: bursts of 30 simultaneous connections, each fetching 30-50 KB (uniform), OFF periods exponential with mean 10 s; some flows start ON and some OFF; derived from HTTP Archive Oct 2015.
  - CUBIC (RFC 8312) is encouraged.
  - Background UDP: CBR, 1500 B packets, fixed or stepped.
  
  — [RFC 8868 §5](https://www.rfc-editor.org/rfc/rfc8868.html)
- RFC 8867 test cases:
  - §5.6: 1 long TCP vs 1 video at 2 Mbps.
  - §5.7: 10 short TCP flows (2 ON, 8 OFF) vs 2 video at 2 Mbps.
  - §5.1/5.2: UDP background of (4 − Y×r) Mbps to vary capacity.
  
  — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html)
- PPBP: bursts arrive as Poisson, burst sizes are Pareto, each burst is sent at a fixed rate. It is fitted by mean, variance and Hurst H, with H = (3 − γ)/2, so the Pareto shape 1 < γ < 2 gives H ∈ (0.5, 1) — [Zukerman, Neame, Addie](https://research.usq.edu.au/download/59441fa6ff29994e6779ba4126ca73a9b47ec844acc8d7c77c70b80d07ee0257/165053/Zukerman_Neame_Addie.pdf). An ns-3 PPBP generator exists — [Ammar, Begin, Guérin-Lassous, SIMUTOOLS](https://eudl.eu/doi/10.4108/icst.simutools.2011.245548).
- RFC 8382 SBD (Hayes et al.) parameters: T = 350 ms, N = 50, p_l = 0.1, p_f = 0.2, p_pdf = 0.3, p_s = p_d = p_v = 0.2, "values that seem to work well over a wide range of practical Internet conditions" — [draft-hayes-rmcat-sbd-00](https://www.ietf.org/archive/id/draft-hayes-rmcat-sbd-00.txt); [RFC 8382](https://www.rfc-editor.org/rfc/rfc8382.html); [Hayes, Ferlin, Welzl LCN 2014](https://www.simula.no/research/practical-passive-shared-bottleneck-detection-using-shape-summary-statistics).

### Inferences
- Recommended cross-traffic levels:
  1. **none** (video only);
  2. **short-TCP web bursts** per RFC 8868 (light, bursty);
  3. **1-2 long-lived CUBIC flows** (persistent standing queue);
  4. **PPBP aggregate** at 20-50% of capacity with H ≈ 0.7-0.8 (realistic self-similar background, natural in ns-3).
- Optionally add a stepped CBR UDP level to produce capacity variation per RFC 8867 §5.1.
- Express background load as a fraction of capacity so it composes with the utilisation factor u from §2.

### Gaps
- No source was retrieved for "typical" background load fractions on access/aggregation links.
- The Hurst value 0.7-0.8 is a common choice but not sourced here.
- The Hayes LCN 2014 / Ferlin SBD evaluation topologies (capacities, RTTs, cross-traffic) were not retrieved.

## 7. Random (non-congestion) loss on access links

### Takeaway
Wired access links have near-zero random loss: losses of a few tenths of a percent are considered unnoticeable by the FCC. RMCAT tests use 0% by default, with stress levels of 1/5/10/20%. Realistic matrix levels are 0, 0.1, 1 and (stress) 5%, using Gilbert-Elliott for bursty wireless loss.

### Cited Findings
- RFC 8868 end-to-end loss levels are 0%, 1%, 5%, 10% and 20%. Independent random loss is the required minimum model; Gilbert-Elliott is suggested for correlated loss — [RFC 8868 §4.2/4.4](https://www.rfc-editor.org/rfc/rfc8868.html).
- RFC 8867 default path loss ratio is 0% — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html).
- FCC MBA bins consumers' peak-period loss as <0.4%, 0.4-1% and >1%, and states that losses of a few tenths of a percent are unlikely to noticeably affect most applications — [FCC MBA 10th report](https://www.fcc.gov/reports-research/reports/measuring-broadband-america/measuring-fixed-broadband-tenth-report); [2023 MBA report](https://data.fcc.gov/download/measuring-broadband-america/2023/2023-Fixed-Measuring-Broadband-America-Report.pdf).
- Pantheon's calibrated emulators use a stochastic per-packet loss rate as one of five parameters (rate, delay, DropTail size, loss, constant/Poisson delivery) — [Pantheon ATC'18](https://www.usenix.org/conference/atc18/presentation/yan-francis).

### Inferences
- Recommended loss levels:
  - **0%**: wired baseline;
  - **0.1%**: typical wired/DOCSIS, below the FCC 0.4% bin;
  - **1%**: lossy Wi-Fi/cellular, RFC 8868;
  - **5%**: stress, RFC 8868.
- Apply random loss per access link (non-shared), so it acts as a non-shared confounder for loss-based SBD signals.

### Gaps
- The FCC per-technology loss percentages (fiber/cable/DSL) were not extracted from the report PDFs.
- No recent measured Wi-Fi/LTE residual-loss figures were retrieved.
