# BBRv2/BBRv3 for QUIC live video, 0.5 s sender-queue cap, basic ABR (research notes 2026-12-18)

Context checked locally (not web): testbed sender `quiclab/qvideo/src/Server.cpp` defaults `--cc bbr`, `--ladder_kbps 500,1000,2500,5000,8000,12000`, `--fps 30`, `--gop_ms 1000` (one QUIC stream per GOP), `--send_buffer_ms 1000` (GOP-aware head drop, `SendQueue.h`), `--adapt_x` (continuous rate = min(nominal, x * CC estimate), floor 0.3). The client plays one fixed rendition (`Client.cpp --rate_kbps`, `--buffer_ms 600`).

## Q1. Behavioural differences BBRv1 / v2 / v3 and what matters for delay-based SBD

### Takeaway
BBRv2 = BBRv1 + loss/ECN as signals (inflight_hi/lo, Beta 0.7, 2 % loss threshold) and a slower, wall-clock-randomised ProbeBW cycle (DOWN/CRUISE/REFILL/UP); BBRv3 = BBRv2 + two convergence bug fixes + startup tuning. For OWD-based SBD the key changes are: (a) bandwidth probing happens only every ~2-3 s (not every 8 RTT), so self-induced OWD bumps are rarer but last ~3 RTT; (b) v2/v3 back off on loss >2 % (and on CE), so under AQM/shallow buffers the sender reacts to the loss signal instead of only queueing; (c) v3 still adds ~1 RTTmin of standing queue, so OWD baselines stay elevated.

### Cited Findings
- Google's version summary: BBRv1 "bandwidth, RTT as primary signals; loss used over short time scales"; BBRv2 = "BBRv1 + using ECN, loss as signals (with bugs)"; BBRv3 = "BBRv2 + bug fixes and performance tuning"; v1 and v2 marked obsolete/deprecated. Google states most BBRv2 test results do not apply to v3 because the fixes change convergence. — [Cardwell et al., IETF 117 slides, Jul 2023](https://datatracker.ietf.org/meeting/117/materials/slides-117-ccwg-bbrv3-algorithm-bug-fixes-and-public-internet-deployment-00)
- v3 bug fix 1: in v2, after loss/ECN set inflight_hi, bandwidth probing stopped early (circular dependence max_bw <-> inflight_hi), so flows did not reach fair share; v3 keeps probing until loss/ECN rate exceeds threshold or bw saturates (3 rounds without +25 %). — [IETF 117 slides](https://datatracker.ietf.org/meeting/117/materials/slides-117-ccwg-bbrv3-algorithm-bug-fixes-and-public-internet-deployment-00)
- v3 bug fix 2 (buffers >1.5 BDP, no loss/ECN): ProbeBW_UP cwnd gain 2.0 -> 2.25; ProbeBW_DOWN pacing gain 0.75 -> 0.9. Tuning: STARTUP cwnd gain 2.89 -> 2.0, STARTUP pacing gain 2.89 -> 2.77, inflight_hi at startup exit = max(BDP, delivered last round), startup loss exit after 6 (not 8) loss events per round; "lower queuing delays and packet loss rates during and shortly after STARTUP". — [IETF 117 slides](https://datatracker.ietf.org/meeting/117/materials/slides-117-ccwg-bbrv3-algorithm-bug-fixes-and-public-internet-deployment-00)
- Google deployment (2023): BBRv3 is TCP CC for all google.com public and internal WAN traffic; A/B vs v1 for YouTube TCP and QUIC (google.com, YouTube). Vs v1 on public traffic: 12 % fewer retransmits, 0.2 % latency gain, throughput within 1 % on YouTube. — [IETF 117 slides](https://datatracker.ietf.org/meeting/117/materials/slides-117-ccwg-bbrv3-algorithm-bug-fixes-and-public-internet-deployment-00)
- IETF spec (draft-ietf-ccwg-bbr-07, Nov 2026, Experimental) specifies BBRv3: Beta 0.7 (multiplicative decrease per round with loss), LossThresh 2 %, Headroom 0.15, StartupPacingGain 2.77, DefaultCwndGain 2, ProbeRTT duration 200 ms with cwnd gain 0.5, MinRTTFilterLen 10 s; long/short-term model renamed inflight_longterm / inflight_shortterm / bw_shortterm (= old inflight_hi / inflight_lo / bw_lo); short-term update `bw_shortterm = max(bw_latest, Beta * bw_shortterm)`. Queue objective: in-flight minus BDP <= 1.5 BDP and loss <= 2 %. — [draft-ietf-ccwg-bbr-07](https://www.ietf.org/archive/id/draft-ietf-ccwg-bbr-07.html)
- ProbeBW wait is randomised: `bw_probe_wait = 2 + U(0,1)` s wall clock, plus a Reno-coexistence bound of min(TargetInflight, 63) rounds. — [draft-ietf-ccwg-bbr-07](https://www.ietf.org/archive/id/draft-ietf-ccwg-bbr-07.txt)
- ECN: the draft specifies no particular ECN response; if the connection uses ECT(0)/ECT(1), CE marks MUST be treated as congestion; ECN response is left as future work. — [draft-ietf-ccwg-bbr-07 §3.7-3.8](https://www.ietf.org/archive/id/draft-ietf-ccwg-bbr-07.txt)
- ProbeRTT trigger: draft-07 text uses min_rtt staleness of MinRTTFilterLen = 10 s; Bless et al. describe Linux BBRv3 entering ProbeRTT when min_rtt not updated for >5 s, which self-synchronises flows at a shared bottleneck. — [draft-07](https://www.ietf.org/archive/id/draft-ietf-ccwg-bbr-07.txt); [Bless, Lihotzki, Zitterbart, IFIP Networking 2025](https://dl.ifip.org/db/conf/networking/networking2025/1571125683.pdf) (discrepancy noted; picoquic uses 5 s, mvfst Bbr2 10 s, see Q2)
- Bless et al. (Linux BBRv3, kernel 6.4 commit 7542cc7, 100 Mbit/s-10 Gbit/s): "regularly adds 0.95 RTTmin queuing delay in a single flow scenario and more than 1 RTTmin over 50 % of the time with multiple BBR flows"; causes are the 3-round UP phase (pacing 1.25, cwnd 2.25) and bandwidth over-estimation that builds queue even in CRUISE; in CRUISE v3 reacts to loss events below 2 %, cutting bw/inflight_shortterm to 0.7x; fairness problems remain (vs CUBIC in shallow buffers, vs short-RTT flows, latecomers); shallow buffers (1 BDP) gave loss up to 0.6 %. — [Bless et al. 2025](https://dl.ifip.org/db/conf/networking/networking2025/1571125683.pdf)
- Zeynali et al. (PAM 2024): v3 converges faster than v1/v2 for synchronous flows, but with a 15 s stagger in a 16xBDP buffer it can take >4 min to converge; long-RTT bias as in v2; in 1xBDP shallow buffer v3 leaves little room for CUBIC, slightly worse than v1. — [Promises and Potential of BBRv3 project page](https://inet-bbrv3eval.mpi-inf.mpg.de/); [PAM 2024 paper](https://balakrishnanc.github.io/papers/zeynali-pam2024.pdf)
- AQM: BBRv2 (alpha) keeps queuing delay fairly stable with large buffers; tail-drop gives BBRv2-vs-CUBIC unfairness that FQ-CoDel/CAKE reduce; FQ-CoDel also reduces BBRv1's high retransmissions. — [BBRv2 evaluation, Computer Communications (Kfoury et al.)](https://research.cec.sc.edu/files/cyberinfra/files/bbrv2_final_comcom.pdf). BBRv3 on Wi-Fi with AQM: FQ-CoDel improves fairness/convergence. — [Understanding BBRv3 in AQM-enabled Wi-Fi, arXiv 2509.06245](https://arxiv.org/abs/2509.06245); FIFO destabilises pacing and raises delay, AQM drop decisions misaligned with BBRv3 pacing cycles. — [arXiv 2512.18259](https://arxiv.org/html/2512.18259v1) (search-snippet level; papers not fully read)
- Real-time media glitches with BBRv3 (Huitema et al.): post-startup queue roughly doubles RTT for several rounds; app-limited video makes the bandwidth estimate drift downward (negative feedback); BBR lingers in ProbeBW_UP until the next I-frame when app-limited, increasing queue during congestion; slow detection of Wi-Fi bandwidth drops. Proposed: exit startup when RTT >=1.25 min_rtt for 7 samples, exit UP on delay increase, skip CRUISE. — [draft-huitema-ccwg-bbr-realtime-00](https://www.ietf.org/archive/id/draft-huitema-ccwg-bbr-realtime-00.html)

### Inferences
- OWD signal: v1 cycles 1.25/0.75 pacing every 8 RTT, giving a regular per-flow OWD ripple; v2/v3 put UP only every ~2-3 s (+ up to 63-round Reno bound) and DOWN at 0.9, so per-flow self-induced OWD bumps are rarer, larger in duration (3 rounds), and per flow independent (random wait). Shared-bottleneck OWD correlation across flows should then come more from cross traffic and from synchronised ProbeRTT dips than from each flow's probing. ProbeRTT self-sync (5 s in Linux/picoquic, 10 s in mvfst Bbr2/draft text) produces a common OWD dip at the shared queue — a strong co-occurrence cue that is CC-induced, not congestion; the grouping step should not treat it as a congestion onset.
- Loss signal: v1 ignores loss except in short-term recovery and can sustain high loss in shallow buffers / under CoDel; v2/v3 cut to 0.7x when per-round loss >2 % (and in CRUISE on any loss), so loss episodes become shorter and are followed by a rate drop. Under CoDel/FQ-CoDel/PIE, a v2/v3 flow will show loss-then-rate-drop rather than standing loss; loss-based SBD features will be sparser than with v1.
- ECN: only relevant if the testbed marks ECT and the AQM marks CE; mvfst Bbr2 at the pinned revision has no ECN handling (see Q2), so ECN-on cells would not change mvfst behaviour.
- App-limited video (the normal case at 0.5-12 Mbps on larger links) weakens all of the above: BBR rarely fills the pipe, and Huitema's "lingering in UP until the next I-frame" means keyframe bursts drive the probing. The testbed note that BBR's estimate follows the video rate (`simulation/NOTES.md` item 7) applies equally to v2/v3.

### Gaps
- No peer-reviewed study found that measures OWD or loss-based SBD accuracy under BBRv2/v3 senders specifically.
- BBRv3 vs PIE: no direct source found.
- Full text of Zeynali et al. and the AQM Wi-Fi papers not read (project page / snippets only); numbers from Bless et al. were read from the PDF.

## Q2. Implementation availability and maturity

### Takeaway
mvfst: the pinned testbed revision (4b691f3, 2026-10-28) has `bbr`, `bbr2`, `bbr2modular`, no `bbr3`; upstream added `bbr3` on 2026-11-20. mvfst `bbr2` is already a v2/v3 hybrid (v3 ProbeBW gains, v2 startup gains). picoquic: `bbr` = BBRv3 (with Huitema real-time tweaks), `bbr1` = BBRv1. Linux: BBRv3 only out-of-tree (google/bbr v3 branch). ns-3.48: only TcpBbr (BBRv1); v2/v3 ns-3 ports are third-party and old.

### Cited Findings
- mvfst upstream `quic/congestion_control/` now has `Bbr.cpp`, `Bbr2.cpp`, `Bbr3.cpp`, `Bbr3RateSampler`, `C4`, `Copa`, `Cuback`, `EcnL4sTracker`; enum `CongestionControlType {Cubic, NewReno, Copa, BBR, BBR2, StaticCwnd, Custom, None, C4, BBR3, Cuback}`, strings "bbr", "bbr2", "bbr3". — [mvfst congestion_control](https://github.com/facebook/mvfst/tree/main/quic/congestion_control); [mvfst QuicConstants.h](https://raw.githubusercontent.com/facebook/mvfst/main/quic/QuicConstants.h)
- Upstream commit "Add the bbr3 congestion controller" dated 2026-11-20 (only commit on Bbr3.h). — [GitHub API commit history for Bbr3.h](https://github.com/facebook/mvfst/commits/main/quic/congestion_control/Bbr3.h)
- Local, pinned mvfst (`quiclab/qvideo/build/_deps/mvfst-src`, commit 4b691f3, 2026-10-28): files Bbr.cpp, Bbr2.cpp, modular/Bbr2*; strings "bbr", "bbr2", "bbr2modular"; no Bbr3. Bbr2.cpp constants: StartupPacingGain 2.885 and StartupCwndGain 2.885 (v2 values), ProbeBW DOWN pacing 0.9, UP pacing 1.25, UP cwnd gain 2.25 (v3 values), Beta 0.7, LossThreshold 0.02, Headroom 0.15, ProbeRTTInterval 10 s, ProbeRtt 200 ms, PacingMarginPercent 0; no ECN/CE handling found in Bbr2.cpp. (local source, no URL)
- Google QUIC (quiche) BBRv3 lives in `bbr2_sender.cc` (listed by the draft as the QUIC BBRv3 implementation, "production", last updated 2021-10-21), i.e. "bbr2" name with v3 behaviour; Linux TCP BBRv3 at github.com/google/bbr v3 branch, "production", last updated 2023-11-22. — [draft-ietf-ccwg-bbr-07 Implementation Status](https://www.ietf.org/archive/id/draft-ietf-ccwg-bbr-07.txt)
- Linux mainline: as of March 2025 net-next/mainline still have BBR 1.x; v3 via google/bbr v3 branch or forward-ports (pf-kernel, CachyOS). Huitema (IETF 123, Jul 2025): BBRv3 "not in mainline Linux; it's in github under Google's v3 branch". — [bbr-dev "BBR v3 latest status"](https://groups.google.com/g/bbr-dev/c/kQzIeKgLzQ4); [bbr-dev "BBRv3 with newer kernels"](https://groups.google.com/g/bbr-dev/c/4vwZGw0nxdQ); [IETF 123 CCWG chat log](https://datatracker.ietf.org/meeting/123/materials/chatlog-123-ccwg-202507211430-00). Local host kernel 7.0.0-44: `tcp_available_congestion_control = reno cubic`, tcp_bbr module present (v1 presumed; not verified).
- picoquic (local copy `quiclab/simulation/quic/third_party/picoquic`, commit 77fa502, 2026-11-08, with local modifications in frames.c/quicctx.c/picoquic.h): `bbr.c` header "Implementation of the BBR3 algorithm, tuned for Picoquic", ID "bbr"; `bbr1.c` ID "bbr1". bbr.c constants: StartupPacingGain 2.77, StartupCwndGain 2.0, DOWN 0.9, UP 1.25 / cwnd 2.25, Beta 0.7, LossThresh 0.02, Headroom 0.15, ProbeRTTInterval 5 s, MinRTTFilterLen 10 s, ExcessiveEcnCE 0.2, RTT jitter buffer, Hystart instead of Startup when RTT >250 ms, `BBRExperiment on` (real-time experiment flags). (local source, no URL)
- ns-3: no upstream BBRv2/v3; ns-3.48 `src/internet/model` has only tcp-bbr (BBRv1 port; local check). Third-party BBRv2 for ns-3.27 (Lanigan, TCD 2020) not compatible with ns-3.41; an MDPI 2024 paper reports adapted BBRv2/v3 ns-3 ports. — [ns-3-users "BBRv2 for ns3"](https://groups.google.com/g/ns-3-users/c/sbfC0u1rre8); [TCD dissertation 2020](https://publications.scss.tcd.ie/theses/diss/2020/TCD-SCSS-DISSERTATION-2020-046.pdf); [MDPI Appl. Sci. 14(12) 5053](https://mdpi.com/2076-3417/14/12/5053)
- Other QUIC stacks: tquic (Rust) ships `bbr3.rs`. — [tquic docs.rs](https://docs.rs/crate/tquic/latest/source/src/congestion_control/bbr3.rs)

### Inferences
- For the emulation matrix with the current mvfst pin: "BBRv2" = mvfst `bbr2` (or `bbr2modular`), but it is not a clean v2 (it carries v3's DOWN 0.9 / UP cwnd 2.25 fixes, keeps v2 startup gains, ProbeRTT 10 s). A clean "BBRv3" cell needs an mvfst bump to >= the 2026-11-20 commit (rebuild of qvideo, retest), or label the cells honestly as "mvfst bbr2 (v2/v3 hybrid)" vs "mvfst bbr3". Running the two from different mvfst revisions confounds CC with other stack changes; bump once and run v1, v2, v3 from the same revision.
- For the picoquic ns-3 track: picoquic `bbr` is v3 (with real-time tweaks) and `bbr1` is v1; there is no picoquic BBRv2. So "v2 vs v3 evenly" is only possible in mvfst; in sim, v3 only (plus v1).
- Kernel-TCP cross traffic as v3 needs a custom kernel; not available on this host.

### Gaps
- msquic and Cloudflare quiche BBR versions not checked in this session.
- Diff of upstream mvfst Bbr3.cpp vs Bbr2.cpp (startup gains, ProbeRTT interval, ECN) not read; must check before calling it "v3 per draft".
- Whether picoquic's local modifications touch bbr.c not checked.

## Q3. Live / low-latency sender queue and latency budgets; is 0.5 s defensible; drop strategies

### Takeaway
A 0.5 s media-time cap at the sender sits in the "ultra-low latency" (<=1 s E2E) class and is in line with MoQ's per-subscription delivery timeouts and Warp's drop-stale-data design; it is far tighter than LL-HLS/LL-DASH (2-6 s) and looser than WebRTC's interactive targets. It is defensible as "ultra-low-latency live", provided frame/GOP drop is newest-first and the GOP length is compatible with the cap.

### Cited Findings
- Latency classes (Bentaleb et al., IEEE COMST): high >=45 s; typical 10-45 s (most HAS); low 1-10 s (LL-DASH/LL-HLS, sports); ultra-low <=1 s (betting, auctions, live commentary; "on the same scale as commonly observed network latency variations, often due to bufferbloat"); near-real-time tens to 100 ms (conferencing, cloud gaming). LL-HLS achieves 2-6 s vs 12-30 s for regular HLS; LL-DASH with 2 s segments and 100 ms CMAF chunks reaches ~2 s. — [Bentaleb et al., "Toward One-Second Latency", arXiv 2310.03256](https://arxiv.org/pdf/2310.03256)
- MoQ transport (draft-20): per-subscription SUBGROUP_DELIVERY_TIMEOUT and OBJECT_DELIVERY_TIMEOUT in ms (0 = none); when exceeded the endpoint resets the subgroup stream with code DELIVERY_TIMEOUT and must not reopen it; datagrams are dropped; a slow subscriber can be ended with TOO_FAR_BEHIND. Group Order per subscription: Ascending or Descending (newest-first). Draft milestone: IESG request Dec 2026, latest rev -23. — [draft-ietf-moq-transport-20](https://www.ietf.org/archive/id/draft-ietf-moq-transport-20.txt); [datatracker](https://datatracker.ietf.org/doc/draft-ietf-moq-transport/)
- Warp (Twitch): without intervention new frames queue behind old ones and latency grows; newer content gets higher delivery order so older data can be starved/dropped under congestion; cancel a stream to drop a segment tail; small fragments (ideally one per frame) to limit loss; priorities can be reversed for content that must not be skipped (ads). — [draft-lcurley-warp-00](https://www.ietf.org/archive/id/draft-lcurley-warp-00.html); [draft-lcurley-warp-03](https://datatracker.ietf.org/doc/html/draft-lcurley-warp-03); [WARP Streaming Format draft-law-moq-warpstreamingformat-00](https://www.ietf.org/archive/id/draft-law-moq-warpstreamingformat-00.html)
- WebRTC sender pacer: `kMaxExpectedQueueLength = 2000 ms`; if the pacer queue would exceed it, the pacer sends at the minimum rate needed to hold that limit, ignoring the bandwidth estimate (`drain_large_queues` default true). — [libwebrtc pacing_controller.h](https://webrtc.googlesource.com/src/+/main/modules/pacing/pacing_controller.h)
- BBRv3 real-time: priority inversion when the queue drains after startup (low-priority data delivered ahead of high-priority), resetting lagging streams worsens downward bandwidth drift. — [draft-huitema-ccwg-bbr-realtime-00](https://www.ietf.org/archive/id/draft-huitema-ccwg-bbr-realtime-00.html)

### Inferences
- 0.5 s is defensible: it is a sender-side staleness bound inside a <=1 s ultra-low-latency budget, it matches what a MoQ publisher would configure via DELIVERY_TIMEOUT, and it is 4x tighter than WebRTC's 2 s pacer ceiling. Cite it as "ultra-low-latency live (MoQ-style), not LL-HLS/LL-DASH".
- Interaction with the current GOP setting (`--gop_ms 1000`, GOP-aware head drop): with a 0.5 s cap, any drop discards the rest of a 1 s GOP and the client waits for the next keyframe, so a single queue overflow costs up to ~1 s of video and creates on/off sending (app-limited gaps) that BBR sees as rate drops. Options: (a) GOP 0.5 s or shorter for capped cells; (b) keep 1 s GOP but record drop events as a separate stimulus; (c) frame-level tail drop of non-reference frames. Choose one and keep it equal across CC cells.
- Drop also changes the SBD signal: dropped media means the flow goes app-limited exactly when the bottleneck is congested, which shortens OWD episodes and may desynchronise flows sharing a bottleneck. Log drop times per flow so truth/detector analysis can mask or explain them.

### Gaps
- No standard number for a "sender queue cap" in MoQ; DELIVERY_TIMEOUT is application-chosen. No deployed MoQ value found.
- WebRTC end-to-end latency targets and jitter-buffer sizes not collected in this session.

## Q4. Basic ABR for low-latency live; simplest defensible scheme

### Takeaway
LL-DASH players use throughput rule + BOLA (dash.js "Dynamic") with LoL+/L2A-LL as low-latency options; with sub-second budgets, buffer-based rules struggle because the buffer is tiny. For a sender-side QUIC testbed, the simplest defensible "basic ABR" is a throughput rule on the CC bandwidth estimate with a safety factor, switching only at GOP (keyframe) boundaries, plus a sender-queue occupancy down-switch — i.e. ladder-quantised version of the existing `--adapt_x`.

### Cited Findings
- dash.js ABR: main rules ThroughputRule and BolaRule enabled by default, switched by buffer level; optional InsufficientBufferRule, SwitchHistoryRule, DroppedFramesRule, AbandonRequestsRule, L2A, LoL+. — [dash.js ABR settings](https://dashif.org/dash.js/pages/usage/abr/settings.html)
- dash.js default "Dynamic" = hybrid of BOLA and throughput-based ABR; Twitch MMSys 2020 challenge entries LoL, L2A, Stallion. LL constraints: buffer must not exceed target latency, so at ~1 s target players have "a few hundred milliseconds to react"; buffer-based ABR like BOLA "may struggle" when playback-rate catch-up keeps the buffer small; chunked-transfer throughput measurement is biased by idle times (LoL+ fixes by chunk boundary detection; LL-HLS unaffected since each part is a separate request). — [Bentaleb et al. arXiv 2310.03256](https://arxiv.org/pdf/2310.03256)
- LoL+ is for CMAF low-latency content in dash.js; L2A-LL won the Twitch challenge (vendor: <2 s latency); later studies found LoL+ gives better QoE than L2A-LL. — [dash.js LoL+](https://dashif.org/dash.js/pages/advanced/abr/lol_plus.html); [dash.js L2A](https://dashif.org/dash.js/pages/usage/abr/l2a.html); [Unified Streaming blog](https://www.unified-streaming.com/blog/learn2adapt-low-latency-adaptive-streaming); [NUStreaming/LoL](https://github.com/NUStreaming/LoL)
- Starlink MMSys'24 study compares dash.js Dynamic, L2A-LL, LoL+ at latency targets 3, 5.5, 8, 15 s. — [MMSys 2024 paper](https://pan.uvic.ca/~clarkzjw/static/mmsys24.pdf) (not read in full)
- Real-time alternative: WebRTC sender-side rate control with the pacer (above); BBRv3 real-time draft proposes app rate coupled to BBR estimate. — [libwebrtc pacing_controller.h](https://webrtc.googlesource.com/src/+/main/modules/pacing/pacing_controller.h); [draft-huitema-ccwg-bbr-realtime-00](https://www.ietf.org/archive/id/draft-huitema-ccwg-bbr-realtime-00.html)

### Inferences
- Recommended "basic ABR" for the matrix (sender-side, MoQ-like, deterministic, easy to describe):
  1. estimate = CC bandwidth estimate (BBR max_bw / bw_shortterm as exposed by mvfst), EWMA over ~1 GOP;
  2. at each GOP boundary choose the highest ladder rung <= s x estimate, s about 0.8-0.9 (dash.js-like safety factor; exact default not verified here);
  3. immediate down-switch at the next GOP when sender-queue occupancy > 50 % of the 0.5 s cap (buffer-based term, BOLA analog on the sender side);
  4. up-switch at most one rung per GOP and only after e.g. 2 consecutive GOPs above the threshold (hysteresis, limits oscillation).
  This is ladder-quantised `--adapt_x` + queue term; it keeps the stimulus (rate change at keyframes) interpretable for SBD.
- Caution for SBD: with BBR the estimate follows the app rate when app-limited (testbed note), so a pure throughput rule tends to lock low or drift down (Huitema's "downward drift"); the queue-occupancy term and an occasional up-probe (one rung up after N stable GOPs) counter that.
- Switching interval = GOP length (1 s now; 0.5 s if GOP shortened for the cap). Client-side ABR is not needed because the client plays what arrives.

### Gaps
- dash.js default bandwidth safety factor and throughput EWMA half-lives not verified (settings page lacks them).
- No source found that specifies a standard MoQ server-side ABR algorithm.

## Q5. Typical ladders and frame rates

### Takeaway
Apple's HLS spec pairs 1080p with 7.8 Mbit/s (H.264) and allows 23.976-60 fps; the testbed ladder 0.5-12 Mbit/s at 30 fps is within common practice.

### Cited Findings
- Apple HLS authoring spec: 1920x1080 at 7800 kbps (H.264 SDR), frame rate = source; allowed frame rates 23.976, 24, 25, 29.97, 30, 50, 59.94, 60; must not exceed 60 fps; bitrates are guidelines. — [Apple HLS authoring specification](https://developer.apple.com/documentation/http-live-streaming/hls-authoring-specification-for-apple-devices); [WWDC 2017 session 515](https://developer.apple.com/videos/play/wwdc2017/515)
- 100 ms CMAF chunks = 3 frames at 30 fps (LL-DASH example). — [Bentaleb et al.](https://arxiv.org/pdf/2310.03256)

### Inferences
- Keep 500/1000/2500/5000/8000/12000 kbps, 30 fps for comparability with earlier runs; for ABR cells the full ladder is the switch set. Keyframe interval in Apple guidance is ~2 s segments; for a 0.5 s cap use 0.5 s GOP (15 frames at 30 fps) if option (a) in Q3 is taken.

### Gaps
- Full Apple ladder rows (lowest rungs, keyframe interval wording) not retrieved (page fetch 404 on .md variant).
