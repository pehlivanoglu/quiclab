# Paper notes: ground truths (GT-Q, GT-L, GT-H)

Kept up to date while the GT-Q / GT-H work goes on (spec "Ground Truth and Scoring
Spec, final" v1.2, section 8). Code names: GT-L is still called GT3 in the code
(rename postponed by the user, 2026-11-14); GT1 / GT2 remain as they are.

## 8.1 Fixed roles for the three ground truths (seed note)

With three ground truths a reviewer can say "you picked the favourable one for each
metric". The defence is that the roles were fixed in advance, each with a stated
reason:

- Precision -> GT-Q. An alarm raised while any real congestion exists is not wrong.
- Recall (headline) -> GT-H. Where a miss matters is congestion that causes harm.
- Detection delay -> GT-Q onset. That is the physical start.
- Lead time -> GT-H. How long before harm.
- GT-L -> side column for every metric.

In addition, a full table showing every metric at all three levels goes in the
appendix, so it is visible that nothing was cherry-picked.

## 8.2 Log

### 2026-11-14: implementation (no real run yet)

**Freeze:** GT-Q parameters, the theta grid and the operating-theta rule are NOT
frozen yet: no run with the tracer exists. Record the commit hash here when they are,
and confirm it happened before the scorer was run on the detector.

**How sojourn is measured.** Kernel tracepoints via bpftrace, one tracer per router:
enqueue = `net:net_dev_queue` (just before the root qdisc's enqueue, every packet),
dequeue = `qdisc:qdisc_dequeue` (root qdisc), drop = `skb:kfree_skb` of a packet that
was enqueued and not dequeued. Qdisc chain on a traced egress:
`htb 5: (class 5:1, rate C, burst 15k) -> [netem 10: delay only] -> AQM leaf 20:`.
Without netem the root's enqueue-to-dequeue time is the time in the AQM leaf (HTB
keeps no queue of its own above a single class). With a delay-only netem the
sojourn is t_deq - t_enq - d(t_enq), d = the netem delay in force at enqueue (netem
fixes each packet's release time at its enqueue; a later `tc change` does not move
it); the remainder is time queued in the AQM or held by HTB. Egresses whose netem
has loss or jitter are not traced (netem loss would look like queue drops; jittered
release times are not known per packet). Egresses towards the publisher carry no
subscriber's forward traffic and are not traced. Clock: CLOCK_MONOTONIC ns, the clock of
router-metrics, events.csv and qvideo-server's mono_us.

**t_obs method.** Primary (b): router packet -> QUIC packet number by flow + order +
size (router skb->len = QUIC encoded size + 42 B, 0 <= t_enq - t_send <= 2 s, up to
256 sender packets skipped for loss before the router), then the first ACK whose
newly acked ranges contain that number. Used per flow when >= 95 % of the flow's
router packets match (threshold chosen by the agent, not tuned on data); otherwise
the config fallback (a) = t_deq + base OWD router -> client + base delay client ->
sender (scenario t=0 delays). Both are recorded where both exist (`t_obs_b_minus_a_ms`).
Drop-only episodes always use (a) from the first drop (a dropped packet is never acked).

**Deviations from the spec / judgment calls (agent, 2026-11-14):**

1. Busy-run end (3.4 step 1): the spec says "t_deq of the first non-busy packet after
   the run". Read literally, on a lightly loaded link the next packet arrives a whole
   frame interval later and the "run" spans the idle gap (a 15 fps, 2.5 Mb/s video on
   10 Mb/s would show 66 ms runs). Implemented: min(t_deq of the next packet, t_deq of
   the last busy packet + tau), i.e. when the queue drained. Found by the idle-link
   sanity test.
2. Enqueue tracepoint: `net:net_dev_queue` instead of `qdisc:qdisc_enqueue` (the latter
   fires only on NET_XMIT_SUCCESS and misses packets fq_codel accepts while dropping
   from the same flow).
3. t_stim: the latest scripted stimulus in [t0 - 3 W, t0 + W] ("within a few W").
   Stimuli = scenario link / aqm / flow / ppbp event times and burst starts.
4. tau(t) and capacity: C from events.csv applied link events (det_eval.capacity_series),
   MTU 1500 B. The health check's inter-dequeue ideal uses scheduled event times
   (same values, ms apart).
5. fq_codel sub-queue: pinned flow id from skb->priority (20:<minor>, minor - 1), else
   reciprocal_scale(skb->hash, 1024), as fq_codel_classify. f's sub-queue = the mode of
   its packets' index; other flows' packets in that index are included and listed as a
   collision in gtq-params.csv. cake: its set-associative hash is not reproduced; f's
   own packets only (flagged by the AQM name). dualpi2: treated as one shared queue.
6. GT-H horizon: a frame never received counts as a miss only if t_gen + B is before
   the end of the client's log (last received frame, at most duration - 1 s);
   otherwise it is censored. Sender head-dropped frames (drops.csv) miss at t_gen + B
   with t_gen = drop time - age.
7. AQM changes during a run (aqm events): the t=0 AQM decides the sojourn sequence;
   gtq-params.csv flags `aqm_changed`.
8. Scorer: the detectors emit alarm start times, not a score in [0, 1]; there is no
   theta sweep yet, one operating point per detector. Alarm starts closer than W are
   merged. Missed episodes are counted as censored; the Kaplan-Meier CDF is not drawn yet.
9. Gray zone: busy runs in [W/2, W) without an f drop and not inside an episode; and
   tau-episodes with no overlap with a 2 tau episode (drop intervals exist at both
   thresholds, so drop episodes are never gray).
10. Netem delay on a traced egress (access routers, router -> sub-ctrl) is subtracted
   per packet (see "How sojourn is measured"); the onset t0 is then the time the
   packet left netem, i.e. arrival + delay.

**Facts to disclose about GT-L (= GT3 in code):** it uses the same client packet
timing (ACK receive timestamps) the detector consumes; its constants were chosen
earlier (2026-11-07/08) and are unchanged; it is reported as a reference column only.

**Facts to disclose about GT-Q:** the W and tau derivation is our own design (no
sources added; record them only when given).

**Still to append after the first real runs:** W and tau per scenario and the gray
share per AQM; emulation fidelity (inter-dequeue / ideal distribution, from
gtq-health.csv); match rate and b - a per scenario; the nesting result GT-H in GT-L
in GT-Q with exception counts.

### Frame-side GT-H on the existing 192-run campaign (2026-11-08_det-*, I/P 4)

Deadline misses as a share of produced frames (send_us / recv_us; head-dropped frames
count; `late_us` not used). client send_us equals sender send_us for every received
frame (0 mismatches in 992 run x client logs); misses fall monotonically 300 -> 600 ->
1000 ms in every log.

| campaign | AQM | frames | head-dropped | miss 300 | miss 600 | miss 1000 | late_us > 0 |
|---|---|---|---|---|---|---|---|
| access | fq_codel | 109 718 | 780 | 4.66 % | 2.87 % | 1.40 % | 93 |
| access | pfifo | 109 718 | 597 | 4.54 % | 2.81 % | 1.32 % | 132 |
| access | pie | 109 716 | 571 | 4.51 % | 2.83 % | 1.27 % | 109 |
| access | red | 109 716 | 597 | 4.37 % | 2.76 % | 1.20 % | 101 |
| base | fq_codel | 1 458 598 | 25 891 | 8.68 % | 6.45 % | 4.23 % | 582 |
| base | pfifo | 1 458 530 | 49 587 | 15.12 % | 10.78 % | 7.14 % | 1 316 |
| base | pie | 1 458 545 | 43 695 | 14.78 % | 10.28 % | 6.35 % | 1 101 |
| base | red | 1 458 557 | 38 503 | 14.27 % | 9.55 % | 6.16 % | 1 058 |
| split | fq_codel | 274 380 | 2 691 | 6.01 % | 4.18 % | 2.30 % | 108 |
| split | pfifo | 274 384 | 11 026 | 14.13 % | 10.60 % | 6.78 % | 239 |
| split | pie | 274 382 | 11 119 | 15.08 % | 11.32 % | 7.05 % | 211 |
| split | red | 274 382 | 10 510 | 13.41 % | 9.72 % | 6.19 % | 258 |

The player's `late_us` counts far fewer late frames (its schedule is a 600 ms startup
buffer that slides later after every stall), which is why GT-H is computed from
send_us / recv_us as the spec requires.

## 9 Scenario design (suite v3)

Kept with the code of the suite (scripts/v3_suite.py, spec copy reports/v3-suite/spec.md,
hand-over reports/v3-suite/README.md). Status 2026-11-14: implemented, nothing run yet.

**Why.** Before v3 every bottleneck carried only our video (load ~0.65, video share ~1),
every hierarchy level was a scaled copy of the others, congestion came almost only from
capacity drops, and AQM limits were the pfifo packet count with `ecn` on. v3 makes the
share of the synchronized stream in a link (s) and the link's calm load (U) explicit.

**Sizing rule.** For each bottleneck egress e separately, with D_e = sum of the client
rates behind e x 1.03 (wire): C_e = D_e / (s U), BG_e = D_e (1 - s) / s (independent of U).
Default s = 0.30, U = 0.70. Levels: T-BASE s in {0.10, 0.30, 0.65} x U in {0.50, 0.70,
0.85} (s 0.10 / U 0.50 left out: 103 Mb/s), plus the legacy cell (17.5 Mb/s, no
background, pfifo 100 packets). Hierarchies at the default point; T-SPLIT4 also at s 0.65.
Constraints checked by the planner: shaped links <= 100 Mb/s, an instrumented flow <= 15 %
of every bottleneck it crosses (25 % for the s 0.65 and legacy cells), <= 300 Mb/s through
all router egresses; the flow-share rule does not apply to a client's private access link.
Three cells the spec lists break a constraint and are kept (decision 2026-11-14): legacy
(29 %), s 0.65 / U 0.85 (25.1 %), M11 1000/2500/5000/12000 (27 %). Reference keyframe queueing peak ~0.121 s U seconds
(25 ms at the default point; not a criterion).

**Background.** Always on, at every shaped bottleneck, from its own source (attached to
the router that owns the egress) to its own sink (the node right after it), 1000 Mb/s
links, crossing that egress and nothing below it. Default BG-CBR: n = max(4, round(BG_e /
2.5 Mb/s)) UDP flows, each its own socket (distinct source port, so distinct 5-tuple) and
its own Poisson departure process (exponential gaps, own RNG stream) of 1200 B payloads,
equal mean rate: statistically independent of the video's frame and GOP clock (qtraffic
`--process=poisson`, qvideo/src/Departures.h; unit tests check per-flow rates, CV 1 and
KS against the exponential law, cross-flow independence and no 1 Hz / 30 Hz line).
BG-BURSTY: the existing PPBP generator (Hurst 0.8, burst 2 Mb/s, mean burst 0.5 s) at
the same mean. BG-MIX: 50 % rate-limited TCP (half CUBIC, half BBR, application-paced),
30 % on-off TCP (2 s at 2x the mean, 2 s idle, random phase), 20 % BG-CBR; no greedy flow.
Rates are sized as router (tc) rates; UDP payload = rate x 1200 / 1242 (IP + UDP +
Ethernet header as counted by tc), TCP goodput = rate x 1448 / 1514.

**Stimuli.** Congestion by load increase: surge (extra Poisson flows of 2.5 Mb/s on the
target's own background path, total (u - U) C_e, step on / off), ramp (same, linear over
5 s in 0.5 s steps, held 5 s), tcp (2 or 4 greedy iperf3 flows, CUBIC or BBR), join (an
aggregate synchronized-video source: the 5000 kb/s rendition's frame-size pattern, same
seed, phase 0, scaled per GOP, 15 s up / 15 s hold / 10 s down; each frame spread over the
measured emission time of a real 5000 kb/s client in calm: keyframe 5.85 ms, P-frame
1.16 ms, medians over 8 client-runs; the emission time follows the connection's BBR pacing
state, ~5 ms or ~35-50 ms per keyframe, to be re-measured on the v3 smoke runs). Capacity drops only on access links (A-MIXED) and in
microbenchmark M2. Grids u {1.05, 1.15, 1.3} x d {2, 5, 10} s; warm-up 15 s, gaps
U(10, 15) s, tail 10 s. Under fq_codel and cake a surge constrains only flows above their
fair share; that is expected and not corrected.

**Publisher link.** pub -> first router is 1000 Mb/s (5 ms each way) in every v3 topology,
and GT-Q traces the publisher's egress, so a queue of the synchronized keyframes at the
sender's own link would be visible. In the earlier runs (100 Mb/s) keyframes left at each
connection's BBR pacing rate (2-14 Mb/s; 5000 kb/s keyframes 44-51 ms), not at the link rate;
only sub-ctrl paced near 100 Mb/s.

**Delays.** Narrow set by default: one-way access delays 5 / 7.5 / 12.5 / 20 ms cycling
through a leaf's clients (base RTTs 20 / 25 / 35 / 50 ms with the 5 ms feed); wide set
5 / 15 / 30 / 45 ms and x0.5 / x4 only in microbenchmark M4.

**AQMs.** pfifo limit = 50 ms of the egress's capacity (min 20 packets; M1: 100 and
300 ms; M4: the variant's largest base RTT); codel, pie, fq_codel with the kernel's
default limits and no `ecn`; red thresholds from the egress's own capacity (15 / 45 ms,
limit 150 ms, no `ecn`); cake as before (`cake unlimited besteffort`). Every router
egress gets its own setting; source / sink egresses and unshaped links have no AQM.
Checks before the suite: no existing run folder has a non-zero ECN mark (267 runs);
mvfst leaves ECT off (enableEcnOnEgress false), so the video was never markable.

**Host.** TSO / GSO / GRO and UDP GSO off on every veth, recorded per run in
offloads.csv. CPU governor set to performance (by hand). One run at a time.

**Deviations from the spec (all in reports/v3-suite/README.md).** Background flows are
one qtraffic process per egress with one socket per flow; a ramp is a staircase of
overlapping steps; BG-MIX TCP is qtraffic's own TCP mode (application-paced writes), not
iperf3; the inter-dequeue check uses the stored p99 (one-sided); the phase-lock check
needs a number for "a peak above its neighbours" (10 x the median within 0.5 Hz, flagged);
the held-out regeneration uses seeds 101-105.

**GT-Q tracer and its health gate (v3 smoke tests, 2026-11-14).**
- The enqueue time has always come from `net_dev_queue`, which fires for every packet just
  before the root qdisc's enqueue. `qdisc_enqueue` is not used: it fires only when the enqueue
  returns NET_XMIT_SUCCESS, so it misses a packet that fq_codel accepts while dropping from the
  fattest flow (NET_XMIT_CN).
- The first smoke used classic tracepoints. Those share one per-CPU recursion guard, so an
  event arriving while any BPF program ran on the CPU was skipped. The cost was ~2 x 10^-5
  unmatched packets per egress, worse with more tracers. The second smoke used raw tracepoints
  (one guard per program): 0 unmatched packets and 0 recursion misses on every egress.
- Probe points unchanged: on router->switch, the empty-queue sojourn floor is 0.4 us in both
  smokes. Calm load, video share and keyframe peaks moved by at most 0.002 / 0.002 / 1.1 ms.
- Gate on bottleneck targets:
  - unmatched packets <= max(3, 5e-5 x dequeues) per kind, <= 2 per 200 ms;
  - backlogged inter-dequeue gaps within max(10 % of the previous packet's serialization
    time, 15 us) for >= 99 %;
  - bytes per backlogged 20 ms window within +-5 % of C x 20 ms for >= 99 %.
- Why the 15 us floor: dequeue timing has a rate-independent jitter of about +-4.5 us (p1 / p99,
  the same on 24.5, 49 and 98 Mb/s links; reports/v3-suite/smoke2/gap-jitter.md).
  - 15 us is about three times that jitter.
  - It is far below one packet time on the fastest link (101-122 us).
  - It is below every window we measure with.
  - Without the floor, the 98.1 Mb/s root fails at 98.96 % because +-10 % is only +-10 us
    there. With it, the root reaches 99.79 %, and its 20 ms windows are all within +-5 %.

**Stimulus intensity u and the video's reaction (campaign gate, 2026-11-14).**
- u is defined as the stimulus intensity with the video at its calm rate. A surge cell u offers
  background + surge = U(1 - s) + (u - U) of C on its target. That is what the gate checks
  (within +-0.05; measured at the target's ingress from the GT-Q trace: -0.009 to +0.014 in the
  gate runs).
- The video is not part of u. Its reaction is an outcome, written per window (v3-stimuli.csv:
  nominal u, measured non-video, video and total load, video relative to its calm rate). Later
  tables show the measured values next to the nominal u; run names keep the nominal u.
- With non-responsive background (constant-rate Poisson UDP) the video's own sending falls under
  overload. In the gate runs (T-BASE, default point) the video fell to 0.43-0.66 of its calm
  rate at u = 1.3, roughly half. The realised total load was therefore 1.18-1.24 instead of 1.3.
  At u = 1.05 the video stayed at 0.81-1.13 of calm.
- Non-responsive background makes overload harsher for the video than responsive background
  would. The video is the only sender that backs off, so it gives up all the capacity the surge
  takes.
- Comparison blocks: C5 (TCP surges: the stimulus itself responds) and M3 (BG-BURSTY, BG-MIX:
  responsive TCP in the background). The post-campaign table `video-reaction.md`
  (scripts/v3_stimuli.py) shows the video's load relative to calm during stimuli, by nominal u
  (C5 by TCP cell), for C2 vs C5 vs M3, per AQM, reps side by side.

**Per-flow-queue AQMs (fq_codel, cake): grouping truth (decision 2026-11-15, REPLACED the same day by the "same link" decision below; kept for the record).** Taken after
the fq_codel grouping results had been seen (Part 4 of reports/v3-score/REPORT.md and
reports/v3-grouping-diag/REPORT.md Q4).
- The method detects a *shared queue*. Under fq_codel and cake each instrumented client is
  pinned to its own sub-queue, so the two parts are scored differently:
  - Detector: scored per client against that client's own sub-queue (GT-Q per flow). This was
    already the case; nothing changes.
  - Grouping: no two instrumented clients behind a per-flow-queue egress share a queue there,
    so the correct output among them is *no group*. These cells are a negative control, not a
    grouping test. Every pair a method declares as sharing is a false grouping.
  - Topology exception: a client behind a per-flow-queue egress still shares an ordinary queue
    upstream when one exists. In v3 every egress of a run has the same AQM except mixab
    (M8: r1 -> r2 'up' pfifo, r2 -> switch-a pfifo, r2 -> switch-b fq_codel). There the true
    sets are 'up' (all 8 clients) and 'a'; the b clients form no group of their own.
- Limitation, in one sentence: with per-flow queueing, flows share the link but not the queue.
  The reading "clients competing for the same link capacity form a group" is not a goal of the
  method. The numbers produced under that per-flow co-constraint truth stay as a side table
  (reports/v3-grouping-diag/REPORT.md Q4) and are not extended.
- Testbed check (reports/step8-2026-11-15/fq-control.md Ea).
  - Configuration: fq_codel runs with the kernel defaults, `flows 1024`, target 5 ms,
    interval 100 ms, limit 10240 packets.
  - Pinning: each instrumented client is pinned by destination address. A clsact egress
    flower filter sets skb->priority = 20:<0x301 + i>, and fq_codel takes the minor number
    minus one as the flow index (768 + i).
  - Unpinned traffic (background, sub-ctrl) keeps fq_codel's hash, reciprocal_scale(skb->hash,
    1024), so it can land on a pinned index.
  - Check on all 20 fq_codel / mixab runs with a valid GT-Q (M8 r1: no GT-Q):
    - no egress has two instrumented clients on one sub-queue index;
    - the only other 5-tuples in a client's sub-queue are the client's own other connections
      (529 tuple-egress cases) and other traffic (34 cases: the known ~1 % background leak
      into pinned classes, FLAG, to be fixed before the next campaign).
  - cake runs (C2 only) have no grouping output; their pinning (a flower classid on the qdisc)
    was checked by configuration only.
- Collisions in a real deployment, fq_codel default 1024 queues, flows hashed independently
  and uniformly:

  | concurrent flows | P(at least two flows share a queue) | P(a given flow shares) | expected colliding pairs |
  |---|---|---|---|
  | 2 | 0.001 (1/1024) | 0.001 | 0.001 |
  | 10 | 0.043 | 0.009 | 0.04 |
  | 30 | 0.35 | 0.028 | 0.42 |
  | 100 | 0.993 | 0.092 | 4.8 |
  | 1000 | 1.000 | 0.62 | 488 |

  The formulas:
  - P(at least two share) = 1 − ∏_{i<n}(1 − i/1024);
  - P(a given flow shares) = 1 − (1 − 1/1024)^(n−1);
  - expected colliding pairs = C(n, 2)/1024.

  So "no shared queue" holds for links with few flows and only approximately for links with
  very many. cake's 8-way set-associative hash avoids most of these collisions until its
  1024 queues fill up; this was not measured.


**Grouping freeze and scoring decisions (2026-11-15).** SETS v1 is frozen (grouping/FREEZE-sets-v1.md);
ECG v1.2 and h3 stay as comparison methods, frozen, with no further development.
- Scope. The goal is each client's *leaf* group. Nested upstream groups (mid / up / root) are out of scope:
  a limitation and future work, reported as a side table only. Upstream events must not damage leaf groups;
  this is measured at the event closes right after an upstream event, against all other closes.
- "Final precision" (the last snapshot of a run) is no longer a metric. Every grouping score is averaged over
  all event closes of the run.
- Per-flow-queue AQMs (fq_codel, cake): grouping is scored against the "same link" truth. The clients that are
  constrained together at the same egress (their own sub-queues, during that egress's stimuli) form the group;
  clients that are never constrained there are correct when left out. Decided after the fq_codel grouping
  results had been seen (Part 4 of reports/v3-score/REPORT.md, reports/v3-grouping-diag/ Q4, Step 8-10 E).
  It replaces the earlier decision of the same day ("same queue": per-flow-queue cells as a negative control,
  every group false). The detector is still scored per client against that client's own sub-queue.
- Scenario parameters for future campaigns: default load U = 0.50; U = 0.70 is the extreme point; U = 0.85 is
  removed. Default stream share s = 0.30; the upper value is s = 0.50. The existing s = 0.65 runs are kept as a
  stress row. All existing v3 event runs are at U = 0.70 and are labelled extreme-load runs from now on.
- Testbed fix before any new campaign: under fq_codel about 1 % of the unpinned background landed in a pinned
  client's sub-queue (fq_codel's own hash over all 1024 sub-queues). Fixed in quiclab/orchestrator/shaping.py:
  a catch-all flow-hash filter on the qdisc puts every unpinned packet on sub-queues 0-767, below the pinned
  ids (768 + i). Verification: scripts/tc_fq_pin_leak_probe.sh (netns) and one short run per topology checked
  with scripts/fq_pin_check.py. Existing v3 fq_codel runs stay flagged. Probe result (2026-11-15): with the
  fix, 0 of 70 class dumps show unpinned traffic in a pinned client class (PASS); without it, 40 of 70 (LEAK).
  Short runs per topology (T-BASE, H-HIER, H-DEPTH, A-MIXED, mixab; .runs/2026-11-15_2238_pinfix):
  all OK, the catch-all on every fq_codel egress, unpinned backlog only on classes <= 20:300. Fix verified.
- Open notes (not done now): (1) a C++ SETS engine, to be implemented later. (2) The FlowBot block tests the
  known weak point of the set method: congestion that lasts 30 s without a break gives one observation, so no
  group at k = 2. Report, per method, when it first groups within the first congestion and what happens after
  2, 3 and 4 repetitions; the curve method (h3) may lead there; decide only after seeing the result.

## 10 Scenario design (suite v4, 2026-11-15)

Spec reports/v4-suite/spec.md; hand-over and every deviation: reports/v4-suite/README.md. Built on suite v3
(sizing C_e = D_e / (s U), BG_e = D_e (1 - s) / s, background generator, AQM settings, gate checks unchanged).

- Operating points: DEF s 0.30 / U 0.50 (default); EXT s 0.30 / U 0.70 (extreme; every v3 event run);
  HS50 s 0.50 / U 0.50; HS70 s 0.50 / U 0.70. U 0.85 removed; s 0.65 not run again (v3 runs = stress row).
- New topologies: T-SPLIT4L and T-UNEVENL (low rendition sets, so the hierarchies fit at DEF); T-PARk
  (k parallel leaves behind an unshaped link, no shared bottleneck; FlowBot-style), T-PAR4x8; T-LEAFn (one
  leaf of n identical clients, n 4 to n_max <= 40; group size) and T-LEAF16W (base RTT 20 to 200 ms);
  T-SPLITn; T-HAYES (every pair of four groups shares one link in turn; Hayes et al., LCN 2014, Fig. 4),
  realised with forced forward paths; T-TEACUP (two access links and a shared link; Hayes et al., ToN 2020,
  Fig. 1); SB / NSB (MPTCP-SBD style pair: one shared link vs two parallel ones with the same plan).
- New background mode BG-ONOFF (exponential on / off UDP sources; Rubenstein et al., and the Hayes ToN testbed).
- New stimuli: persist (a surge held 30 to 120 s), shorttcp (our own overload stimulus: salvos of short CUBIC
  flows, Pareto sizes mean 500 kB, sized to the stimulus load; not taken from any RFC), pause (the sender stops
  sending to one client), cold (overload already on when the clients start; FlowBot's run setup).
- S-SHORT-RFC (decision 2026-11-15): the short-TCP model of RFC 8867 section 5.7 / RFC 8868 section 5.1 on
  T-BASE at DEF: 10 short TCP flows (2 start ON, 8 OFF), files uniform 30-50 kB, idle times exponential with
  mean 10 s, for the whole 300 s run, no other stimulus. Not an overload: it asks whether light, bursty TCP
  arrivals cause detector false alarms or spurious groups; scored like CALM (false alarms per client-minute,
  groups declared), next to CALM at DEF. Implementation detail: the next file of a flow starts one idle period
  after the previous file's start (a 30-50 kB download lasts milliseconds at these rates).
- New scenario types: H-SHIFT (shifting bottleneck), S-PERSIST and FB-* (persistent overload, FlowBot),
  H-CHURN (join / leave / rejoin). A client changing branch was not measured: the "move" variant is not
  possible in the testbed (a host stays behind its switch). H-CONC (share of concurrent events), H-SPARSE, S-MILD (sparse mild events), H-HIERL with other
  background modes, negatives NEG-CALM / NEG-PRIV / NEG-LOSSH, S-SHORT, S-PAUSE, S-DENSE, R-REVASYM, D-CLEAN.
- T-TEACUP: the access links are at calm load 0.80; the shared up link (2.5 times an access link, as in the
  original setup) is at calm load 0.64 with the v3 background rule. This matches the original setup (accepted
  2026-11-15).
- Deviations (full list in the hand-over, section 5): T-HAYES background 80 % (theirs above 90 %, does not fit our limits); ACKs of
  T-HAYES take the shortest reverse path; H-CONC ~820 s per run and C1 22 runs (the spec's ~600 s and 24
  were wrong; accepted 2026-11-15); M7 / M8
  on T-SPLIT4L at DEF; held-out N5 at DEF on the low set twice.

## 11 Sender policy (2026-11-17, user's K5-sender note, Part 0)

- **System model.** The sender keeps at most send_buffer_ms = 1000 ms of video (qvideo/src/SendQueue.h). When the
  oldest queued frame is older than that, it drops from that frame to the next keyframe and continues there. There
  is no bitrate adaptation in the main configuration.
- **Why.** A live sender does not send stale video; an unbounded queue is not live streaming.
- **Consequences.**
  - F3 is measured under this policy.
  - Under sustained overload, part of the video's rate fall is dropped GOPs, which shortens the router queue's
    congestion.
  - Harm shows up as dropped GOPs as well as late frames.
- **Measured on v3 (2026-11-17; reports/sender-policy-2026-11-17, drop-split-2026-11-17, adapt-whatif-2026-11-17):**
  - GT-H counts frames the sender drops as deadline misses (scripts/gtq.py frame_table / deadline_misses); a harmful
    GT-H 600 episode exists in all but 1 of 2 599 windows with a GOP drop (1.2).
  - Every detector alarms before the first GOP drop, ~2 s at p50 (p10 1.0-1.3 s); v2-owd's alarm is on at 100 % of
    the drop events (1.4).
  - The headline detector and grouping results do not depend on the drops: before t_drop v2-owd has GT3 P 1.00,
    R 0.99, p50 212 / 204 ms; grouping pair P 0.996 / 0.974 before t_drop and 1.000 / 0.987 in windows without a
    drop (1.5).
  - CC-driven adaptation (target = x * estimate, open-loop what-if) would cut ~0.25-0.6 s after our alarm and
    before the first GOP drop in 94-99 % of onsets (1.8).
  - F3's contribution and "Copa: backlog first" remain untested under this policy (K5-sender answers them).
- **K5-sender adaptation constants (user decision 2026-11-17, evidence 1.8):** x = 0.85 (P): 92 % of onsets cut,
  98 % before the first drop, <= 0.65 false cuts per client-minute in calm; floor = 0.3 x nominal (P); no recovery
  rule (BBR ignores lower app-limited samples, so the estimate does not spiral down).
- **Main configuration for the paper:** no adaptation, 1 s limit (K1-K3). 3 s and unlimited are sensitivity
  settings, not low-latency configurations. The adaptation (K5-sender) is "simple CC-driven rate adaptation", not
  an ABR. Our detector and grouping never feed it.
- **Copa caveat (R2).** Results are "mvfst Copa, default mode": no competitive mode, no loss reaction except
  persistent congestion, app-limited unsupported (Copa.cpp:438).

## 12 Deviation: NPR STEP 0b selection condition re-specified (2026-11-17)

A pre-set selection condition was re-specified after the results were seen, because the truth rule it used
mislabels short congestion. Condition 3 ("false-inclusion error not above E0's") used the strict-hot "off" label;
reports/npr-step0b-2026-11-17 (0b.4) shows the events that decided it are real short congestion (66 T-BASE events:
GT-Q episode in 100 %, harmful at 600 ms in 42 %, GT1 episode in 98 %, strict cover p50 0.25 < 0.5). New condition 3:
a member's inclusion is false if its alarm start is a false positive under the frozen gtq_score rule; the mean
false-inclusion share of a candidate must not exceed E0's by more than 0.005 in either rep (P). "Truly congested"
in condition 1 becomes strict-hot OR at least half of the leaf's onsets in the event are gtq_score true positives.
The old strict-hot number is reported next to it, unchanged.
Correction (user, 2026-11-17, second look): condition 1's truth was altered by mistake in the re-specification
("OR at least half of the leaf's onsets are gtq_score true positives": with a single onset it marks a whole leaf
congested because one member had a private episode) and is restored to its pre-set definition (majority-vote
error <= 0.02 on leaves that are congested by the strict-hot rule). Condition 3 remains re-specified (gtq_score on
the member's own onset). No further change to these conditions.

## 13 NPR event formation: E1-0.5 adopted over the rule's choice E3 (user, 2026-11-18)

The pre-set selection rule ("fewest constants first") chose E3 (join-while-majority-in-alarm). The second candidate,
E1-0.5 (anchored window of 0.5 s after the first onset), was carried on purpose and is better on every outcome
measure in NPR steps 1-3 (reports/npr-2026-11-17): E3 mixes leaves (65 % of its events last over 5 s, 30 % of
those hold onsets of two or more true leaves; C10 hindep pair precision 0.71 against 0.96), and E1-0.5's member set
is final after 0.5 s against 6-7 s. E1-0.5 is adopted as the primary event formation; its constant W = 0.5 s is to
be justified from a measured quantity (onset spread within a leaf, item D3).

NPR acceptance test corrected (user, 2026-11-18): the note's test compared likelihoods of different statistics
(counts k for one leaf, k1, k2 for two leaves). Both models are now likelihoods of the full member vector of the
event (no binomial coefficients; NA members left out), each hypothesis with its own nuisance parameters (the
alternative fitted on events before t, the null by an EM maximum-likelihood fit on events up to t). This replaces
the pooled m, f from the untested candidate tree used in the first run. V-bb dropped.

NPR D1 / D3 (accepted by the user 2026-11-18; reports/npr-2026-11-17 README):
- D1: the first test's false splits (STEP 2) follow late responders, not chance: the two halves are ordered by the
  members' access delay in 25 of 34 (E1-0.5) and 15 of 20 (E3) splits against 16 and 11 expected by chance; in
  E1-0.5 a third of the evidence events had members whose onset fell into the next event (window cut).
- D3: the event-formation window W is stated as a high quantile of a measured quantity, not a hand-picked value:
  W = 0.5 s is about the 98th percentile of the within-leaf onset spread (max - min of the members' aligned onsets
  in one stimulus; single-queue, both reps: p50 58 ms, p95 270-290 ms, p99 680-720 ms; 98.1-98.3 % <= 0.5 s). The
  spread grows with leaf size, RTT spread and at low intensity, so the same rule gives a larger W there.

NPR corrected test, power diagnosis (2026-11-18; reports/npr-2026-11-17 README "Diagnosis"):
- The alpha guarantee controls false splits (one leaf reported as two), while the costly error for the application
  is a false merge (two leaves reported as one group). The corrected test trades the second for the first: false
  splits 0.007 against 0.06-0.08 for the first test, but pair precision 0.930 / 0.871 against 0.988 / 0.989,
  because leaves are split late (root split 5 / 26 events after the first separating event, p50 / p90, in 2-leaf
  groups).
- The reviewer's hypothesis (a), that the two-leaf alternative fits groups of three or more leaves badly, was tested
  and rejected: the delay is largest in 2-leaf groups, where the alternative is the correct model, and smaller in
  groups of 3 or more. The cause is (b), the in-sample null fit (the null refitted on all events up to t, including
  the scored event): with the null fitted on past events only, the delay falls to 2 / 9.

## 14 Deviation: NPR pair-precision condition lowered from 0.93 to 0.90 (user, 2026-11-18)

The pair-precision condition for an NPR variant is now >= 0.90 in both seeds (was 0.93), with no tolerance band.
- 0.93 was a judgment value with no derivation, and it is finer than the seed-to-seed spread of the measure itself
  (0.04-0.06 between r1 and r2 for one method, e.g. corr 0.940 / 0.884).
- The change was made after the v3 variant table (reports/npr-2026-11-17/tables-v3.md) had been seen. On that table
  it turns A-m0.20-f0.05 (the pre-declared V-A setting; pair precision 0.958 / 0.919 at alpha 0.05) from fail to
  pass; the corr rows (r2 0.866-0.884) still fail. tables-v3.md keeps its original column ("meets all three", 0.93)
  and has one added column "passes at 0.90"; no older table was relabelled.
- The threshold was set after the v3 table had been seen and before any result on the validation set of the
  2026-11-18 note A (never-used runs only: K1 A1-A3, A8, A9; K2; K3; reports/npr-2026-11-17/valset.md). K1
  G1-G3 and A4-A7 (102 of the 263 NPR runs) were development data, so K1 as a whole is not a validation set;
  an earlier wording here ("K1 has not been looked at") was wrong for NPR and is withdrawn. The held-out set
  N1-N5 stays closed.

## 15 Frozen grouping candidates (user, 2026-11-18)

Frozen as copied, read-only files in reports/npr-2026-11-17/frozen-2026-11-18/ (FREEZE.md lists every file with
its sha256; loader candidates.py). Event formation E1-0.5 for all NPR rows; alpha 0.05.
- NPR-B: past-fitted null. Leading candidate; measured error rate, no guarantee.
- NPR-A: bounded null m_max 0.20, f_max 0.05 (pre-declared).
- NPR-A10: bounded null m_max 0.10, f_max 0.05 (post-hoc, labelled; its bound is violated in 17 / 312 leaves).
- SETS-v1.1: frozen SETS (tag grouping-sets-v1.1) on its own 150 ms events, k = 2 (k = 3 side by side).
- SETS@E1-0.5: the same SETS rule on E1-0.5 events (separates the gain of event formation from the gain of NPR).
The frozen copies reproduce the v3 / v2 table rows exactly (pair vectors identical on three runs, all five rows).
No further variants or test changes on the v3 data.

## 16 Deviation: 8 K3 runs run late under a changed run id (user, 2026-11-19)

The 8 K3 I1 runs of the I/P-ratio 1.2 variant (`v4-I1-{calm,hhier}-ip1.2-pfifo`, `v4-I1-sburst-ip1.2-{pfifo,codel}`,
r1 / r2) never ran in K3: the cell name `ip{r:g}` gives "ip1.2" and the runtime refuses "." in a run id. They are run
after K3, on the same binary, in the re-run folder, as `ip1p2`. Nothing else changed: the plans are regenerated by
the unchanged v4 planner and are identical to K3's (scripts/rerun_v4.py checks this); only the run id and the file
names differ. The frozen validation list keeps them in their tables under the new names (mapping in
reports/npr-2026-11-17/a4-rules.md). They ran about a day after the other K3 runs, not interleaved with them.

## 17 NPR diagnosis notes (diag3, accepted 2026-11-19)

- V-B false-split share differs between seeds: 0.134 (r1, 16 / 119 leaves) and 0.034 (r2, 4 / 118). The difference is
  not explained by late responders (late-responder leaves 24 vs 26), wide-RTT leaves or single runs (at most one false
  split per run; no cell has one in both seeds). As a single number it is "not reliable"; it is reported as the range
  0.034-0.134. The split-off part is a single member in 19 of 20 false splits (r1: 15 of 16, one of 3 members; r2: 4 of 4).
- Wide-RTT: not testable on these runs. No single-queue leaf has a planned access-delay spread above 20 ms (largest
  15 ms), so the false splits cannot be related to wide RTT spread either way; this is "not tested", not "no effect".
- Event formation against NPR: frozen SETS on its own events (E0) has leaf F1 0.858 / 0.863 (r1 / r2, k = 2); the same
  SETS on E1-0.5 events 0.872 / 0.886, about +0.02; NPR-B 0.962 / 0.959. Event formation alone moves leaf F1 by about
  0.02; the rest of the gain is NPR's.

## 18 K5 build deviation (2026-11-19, user accepted)

The K5 rebuild (qvideo, 2026-11-19 22:11) also recompiled four mvfst client objects and relinked qvideo-client:
the libc6-dev 2.39-0ubuntu8.12 upgrade (2026-11-13) left newer /usr/include headers. Same mvfst sources and compile
commands, same runtime libc as K3. K5's client therefore differs from the K1-K3 client (linked 2026-11-10) only by
the glibc patch-release headers it was compiled against; the old client binary cannot be rebuilt bit-identically.
Disclose when K5 is compared with K1-K3 reference cells. Details: reports/k5-start/K5-START.md section 8.

## 19 Rules changed after results were seen (one list; user 2026-11-21: both versions stay reported)

Spec v1.2 (docs/ground-truth-and-scoring-spec-v1.2.md, section 0.2) fixes roles before results; these changes were
made later. Each: date, old rule, new rule, reason, effect in numbers. Deviation report:
reports/scoring-audit-2026-11-19/spec-v1.2-deviations.md.

| # | date (decided) | old rule | new rule | reason | effect |
|---|---|---|---|---|---|
| 1 | 2026-11-19 / 20 (user D1) | GT-L matching window [t_on - 1 s, min(t_end, t_on + 10 s)] (gt_score.py) | headline window [t_on - 1 s, min(t_end, t_on + 2 s)] (gt_score_v2.py); 10 s alongside | a start up to 10 s late counted as a detection | v3 blocks per AQM x seed: onset R -0.007 to -0.010 (codel), P and FA unchanged by construction (reports/scoring-audit-2026-11-19/d1-report.md); 546-run 10 s row: to be added with the reporting additions (TODO 44) |
| 2 | 2026-11-21 (user, metric roles) | headline recall = GT-H episodes with an alarm in [t0 - W, t1 + d_obs + W] (spec 6.4; gtq_score recall_gth600) | headline recall = alarm on at the GT-H 600 ms harm onset t_harm | the instant that matters to the player | 546 runs: on at harm 0.992; spec value on the same runs: with TODO 44 |
| 3 | 2026-11-17 | NPR STEP 0b condition 3 on the strict-hot label | gtq_score-based false inclusion | strict-hot mislabels short real congestion | section 12 |
| 4 | 2026-11-18 | event formation by the pre-set rule (E3) | E1-0.5 | E3 mixes leaves | section 13 |
| 5 | 2026-11-18 | NPR pair-precision condition 0.93 | 0.90 | after the v3 table | section 14 |
| 6 | 2026-11-20 (user, disclosed with the factor table) | in scope d <= 10 s (scope decision 2026-11-20 morning) | duration free, u <= 1.3; "always congested together" runs out of the main tests (limitation) | factor table: low scores come from parallel leaves congested together, not from duration | reports/scope-2026-11-20/a4-scope.md, factor-reading.md |
| - | 2026-11-21 (not a rule) | step B shifted-alarm baseline seeded with Python hash() (not repeatable) | crc32 seed, all step B baseline rows regenerated | reproducibility | old vs new numbers: reports/scoring-audit-2026-11-19/stepb-report.md vs stepb-report-hashseed-2026-11-21.md |
