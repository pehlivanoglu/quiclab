# Ground Truth and Scoring Spec, final (for the coding agent)

Status: v1.2, 2026-11-12. Supersedes the ground-truth parts of `claude/ground-truth-spec.md` and `claude/ground-truth-views-and-aqm-labels.md`, and the current GT1/GT2/GT3 "option B" settings. v1.2: three named ground truths (GT-Q, GT-L, GT-H) with fixed roles, plus paper notes (section 8).

## 0. Decisions in one page

### 0.1 Three ground truths, three levels

| Name | Question | Source | Level | What it is in today's code |
|---|---|---|---|---|
| **GT-Q** (Queue) | Is the flow's queue failing to drain? | Per-packet queue logs at the bottleneck | Cause | New. Replaces GT1 (section 3). |
| **GT-L** (Latency) | Do the flow's packets see sustained delay or loss? | Client packet timing (OWD) and loss | Effect | Today's GT3, **unchanged**, renamed (section 4). |
| **GT-H** (Harm) | Do frames miss the player's latency budget? | Client frame logs | Harm | The GT-Q episodes that are harmful (section 3.7). Replaces the old harm label. |

Expected relation, to be verified and reported, not assumed: harmful episodes (GT-H) ⊂ roughly GT-L ⊂ all GT-Q episodes.

GT2 (demand > capacity) is removed. Only the scripted stimulus timestamps `t_stim` are kept.

### 0.2 Roles are fixed in advance

| Metric | Scored against | Reason |
|---|---|---|
| Precision | GT-Q | An alarm raised while any real congestion exists is not a false alarm. |
| Recall (headline) | GT-H | A miss matters where congestion causes harm. |
| Recall (second row) | GT-Q | Shows how much of all queue congestion is seen, harmless included. |
| Detection delay | GT-Q onset | That is the physical start of the episode. |
| Lead time | GT-H harm instant | How long before harm the alarm came. |
| Everything, as a side column | GT-L | Reference at the "effect" level, scored with its own existing rules. |

In addition, a **full table with every metric at all three levels** goes in the appendix output (section 6.5), so that nothing is hidden by the role assignment. These roles must not be changed after results are seen.

### 0.3 Other decisions

1. **No hand-picked time constants in GT-Q.** Windows, merge gaps and tolerance collars come from W; the queue-empty test comes from τ. (GT-L keeps its own existing constants untouched.)
2. **Harm budget:** primary = the currently configured player latency budget (600 ms; if the configured value differs, flag it). Sensitivity rows at 300 ms and 1000 ms.
3. **Headline outputs:** precision–recall curve, false alarms per flow-hour vs detection delay curve, censored delay CDF, lead time before harm.
4. **Two review stops:** after the audit (section 2) and after the re-labeling report (section 7, item 3). GT-Q parameters are frozen at the second stop.

Typical values, for orientation only (always computed, never hard-coded):

| Quantity | Formula | Example |
|---|---|---|
| τ | 8 · MTU / C | 1.2 ms at 10 Mbit/s, 1500 B |
| W | max(RTT_max, frame interval) | 50 ms at 30 fps with 50 ms RTT; 66.7 ms at 15 fps with 50 ms RTT; 200 ms on a 200 ms RTT path |
| collars, merge gap | W (plus measured feedback delay for the post-collar) | same scale |

Rules for this work:
- Do not change the detector. Do not tune anything against the new labels.
- The GT-Q labeler must never read the detector's inputs or outputs (no sender-side OWD, RTT, ACK timing, or score). GT-Q comes from queue logs and scenario config; GT-H adds client frame logs. This rule does not apply to GT-L, which keeps reading what it reads today.
- Do not touch GT-L beyond the rename.
- Everything is an offline, pure function of logs + scenario config, so parameters can be swept without re-running the testbed.
- Keep the paper notes file of section 8 up to date as you work.

## 1. What changes relative to today

| Item | Before | After |
|---|---|---|
| GT1 | sojourn above target for 150 ms, per queue | Replaced by **GT-Q** (section 3). The old GT1 is kept only as a legacy comparison in the re-labeling report. |
| GT2 | demand > capacity, P_off 300 ms | Removed. Closed-loop cross traffic (BBR/TCP) builds a standing queue while arrival rate ≈ departure rate, so GT2 misses it. Keep `t_stim` from the scenario scripts. |
| GT3 | per-client OWD + loss, 500/500 ms, CONGESTED / AMBIGUOUS / CLEAR / NO_DATA labels | **Unchanged. Renamed GT-L** (section 4). |
| Harm label | frame deadline miss, single budget, not a ground truth | Becomes **GT-H**: GT-Q episodes with a deadline miss, precise harm instant, three budgets (section 3.7). |
| GT1/GT2 constants 150 / 300 ms | hand-picked | Gone. Derived from W and τ. |

Use the names GT-Q, GT-L, GT-H everywhere: code identifiers, file names, tables, plots, logs, docs.

## 2. Step 0: audit before writing code (report back, then continue)

Answer these from the existing testbed and the existing 200-run campaign data:

1. Do we have, for every bottleneck qdisc, a per-packet record with: flow identity (5-tuple or flow id), enqueue time, dequeue time or drop event, and size? If yes, where and in what format?
2. If not, what is the cheapest way to get it? Options, in order of preference:
   - kernel tracepoints `qdisc:qdisc_enqueue` and `qdisc:qdisc_dequeue` plus drop events (`skb:kfree_skb` or the qdisc drop path), matched by skb address. Known traps: skb addresses get reused, and packets taking the qdisc bypass path do not fire `qdisc_dequeue`. Verify both on our kernel.
   - packet capture on both sides of the bottleneck interface, matching packets by flow + an identifier that survives (QUIC packets are opaque, so match on 5-tuple + length + order, and validate the matching).
3. Sojourn must be the time spent in the **AQM qdisc where the queue builds**. If netem delay or a shaper sits on the same interface, make sure fixed emulated delay is not counted as sojourn. State exactly how the qdiscs are chained and which point you measure.
4. Can the existing 200-run campaign be re-labeled offline, or does it need re-running with new logging?
5. For fq_codel: can we tell which sub-queue a flow hashes to, or at least detect when two monitored flows collide in one sub-queue?
6. Are there sender-side logs (mvfst/qlog) that give the receive time of each ACK and which packets it acknowledges? Needed for `t_obs` in section 6.3.
7. Do the client logs contain, per frame, the generation time and the complete-arrival time? Needed to compute GT-H offline for three budgets (section 3.7). What budget is configured today?

Stop after the audit and report. If answer 1 is "no" and answer 4 is "needs re-running", say so before doing anything else.

## 3. GT-Q: constraining-queue episodes, per flow (and GT-H on top of it)

### 3.1 Inputs

For each resource `r` (a bottleneck qdisc on a monitored flow's forward path) and each monitored video flow `f`:
- packet records at `r`: `flow`, `t_enq`, `t_deq` (or `t_drop`), `size`
- sojourn of a dequeued packet: `s = t_deq − t_enq`
- link capacity `C_r(t)` in bit/s (constant, or from the capacity trace)
- from scenario config: base RTTs of the flows through `r`, frame rate of `f`

A packet still queued when the log ends is treated as dequeued at the end of the log.

### 3.2 The two parameters (derived, not tuned)

- `τ_r(t) = 8 · MTU_bytes / C_r(t)`: serialization time of one MTU at the current capacity. A sojourn above this means at least one packet was ahead in the queue.
- `W_{r,f} = max(RTT_max(r), Δf_f)`, where `RTT_max(r)` is the largest base RTT among flows traversing `r` in that scenario and `Δf_f` is the frame interval of `f` (66.7 / 33.3 / 16.7 ms at 15 / 30 / 60 fps). A queue that drains within one RTT or before the next frame is a burst, not congestion.

Write the W and τ actually used into every run's label file and into every results table (W varies by scenario).

### 3.3 Which packets count

- **Single shared queue (pfifo, RED, PIE, CoDel):** the sojourn sequence uses **all packets** dequeued at `r`, from any flow. Every flow in a shared queue sees the same queue.
- **fq_codel:** the sojourn sequence uses only the packets in **f's own sub-queue** (normally just f's packets; if a hash collision is detected, include the colliding flow's packets and flag the run).

Drops are always per flow: only drops of f's own packets at `r` count for `f`.

### 3.4 Building GT-Q episodes for (r, f)

1. **Busy runs.** Walk the sojourn sequence in dequeue order. A packet is *busy* if `s > τ_r` (τ evaluated at its dequeue time). A busy run is a maximal run of consecutive busy packets. Its interval is `[t_enq of the first busy packet, t_deq of the first non-busy packet after the run]`.
2. **Standing-queue intervals.** Keep busy runs whose interval lasts at least `W`. (Equivalent to "the minimum sojourn over a window W stayed above τ", which is CoDel's estimator.)
3. **Drop intervals.** Each drop of one of f's packets at `r` at time `t_d` contributes the interval `[t_d, t_d + W]`.
4. **Union and merge.** Take the union of 2 and 3, then merge intervals separated by a gap shorter than `W`.
5. **Presence.** In a shared queue, keep an episode for `f` only if `f` had at least one packet enqueued at `r` during it.

Each resulting interval is a GT-Q episode `E = (r, f, t0, t1)`:
- **onset `t0`**: start of the interval. For a standing-queue interval this is the enqueue time of the first busy packet, i.e. the start of the busy period, not the moment the W test was first satisfied.
- **offset `t1`**: end of the interval (the queue drained, or W after the last drop).

Store per episode: max and median sojourn of f's packets, number of f's drops, duration, `r`, and the nearest preceding `t_stim` if one exists within a few W.

### 3.5 Gray zone (don't-care)

Two kinds of intervals are labeled `gray` instead of positive. They are neither counted in recall nor allowed to produce false positives.

- Busy runs with duration in `[W/2, W)` and no drop.
- Episodes that exist with threshold `τ` but do not overlap any episode computed with threshold `2τ`.

Report the fraction of time and the number of intervals that are gray, per AQM.

### 3.6 Flow-level view

The GT-Q episode set of flow `f` is the union over all forward-path resources `r`, with `r` kept as an attribute. If two resources constrain `f` at overlapping times, keep both records and mark them `multi`.

Reverse-path (ACK-path) queues: compute the same episodes, but tag them `reverse`. They are **not** positives for `f` (the detector uses OWD precisely to ignore them).

### 3.7 GT-H: harmful episodes

For a latency budget `B`, a frame of `f` generated at `t_gen` is a *deadline miss* if it has not completely arrived at the client by `t_gen + B`. The harm instant of that frame is `t_gen + B` (the moment the player runs out, not the later arrival time).

For each GT-Q episode and each budget:
- `harmful_B = true` if at least one frame of `f` generated in `[t0 − c_pre, t1 + c_post]` is a deadline miss (collars from section 6.2).
- `t_harm_B` = the earliest harm instant among those frames.

**GT-H(B) is the set of GT-Q episodes with `harmful_B = true`.** A GT-H episode keeps the onset `t0` and offset `t1` of its GT-Q episode; it only adds `t_harm_B`. GT-H is therefore not a separate labeler.

Budgets: **primary `B` = the currently configured player budget (600 ms)**; sensitivity `B ∈ {300 ms, 1000 ms}`. All three are computed offline from the same frame logs. "GT-H" without a budget means the primary one.

Also report deadline misses that fall outside every GT-Q episode-with-collars (count and rate per AQM). If these are common, GT-Q is missing something and that must be flagged.

## 4. GT-L (the former GT3, unchanged)

- GT-L **is** today's GT3. Do not modify its algorithm, inputs (source A / source B selection), signals, thresholds, hysteresis, persistence, P_min / P_off / P_amb values, label set (CONGESTED / AMBIGUOUS / NO_DATA / CLEAR), severity bins, or its existing scoring rules.
- The only change is the name: everything that says GT3 now says GT-L. Renaming the script and output files (`scripts/gt3.py`, `truth/gt3.csv`, `truth/gt3-labels.csv`) to a matching name is fine as long as every consumer is updated in the same commit.
- **Regression check:** after the rename, re-generate GT-L on the 200-run campaign and confirm the episode and label files are identical to the pre-rename GT3 outputs apart from names. Report the result.
- GT-L's `path_queue_episodes` cross-check currently lists overlapping GT1/GT2 episodes. Point it at GT-Q episodes instead; this touches only that cross-check column, not GT-L's labels. If that is not possible without changing GT-L outputs, leave it and flag it.
- The detector is scored against GT-L with GT-L's own existing rules, exactly as today.

## 5. Sanity checks the GT-Q labeler must pass

Write these as automated tests on short dedicated runs. If any fails, fix the instrumentation or labeler before going further.

| Scenario | Expected |
|---|---|
| Idle link, no traffic through `r` besides video well below capacity, at 15, 30 and 60 fps | zero episodes (frame bursts drain within W) |
| pfifo, one saturating bulk flow sharing the queue with video | one long GT-Q episode for the video flow covering the bulk flow's lifetime |
| CoDel, same traffic | also one long GT-Q episode, even though sojourn sits near 5 ms; expected to be mostly outside GT-H |
| PIE and RED, same traffic | GT-Q episodes present; drops of the video flow's packets appear in episode stats |
| fq_codel, saturating bulk flow + video well below its fair share | **no** GT-Q episode for the video flow; the bulk flow's own sub-queue is busy |
| fq_codel, enough competing flows (or low enough capacity) that video exceeds its fair share | GT-Q episode for the video flow |
| Scripted capacity drop below the video bitrate | GT-Q episode whose `t0` is within about W of `t_stim`; in GT-H at the primary budget if the drop lasts long enough |
| Congestion only on the reverse path | no forward episode; a `reverse`-tagged episode exists |

## 6. Scoring protocol

### 6.1 Alarms

The detector outputs a continuous score in [0, 1]. For a threshold `θ`, an alarm interval is a maximal interval with score ≥ θ. Merge alarm intervals separated by less than `W`. The alarm time `t_alarm` is the start of the interval. Sweep `θ` over a fixed grid chosen before looking at results.

### 6.2 Matching against GT-Q (per flow, per θ)

Collars: `c_pre = W`, `c_post = d_obs + W`, where `d_obs` is the feedback delay from the queue to the sender (section 6.3).

- **TP episode:** a non-gray episode for which at least one alarm interval overlaps `[t0 − c_pre, t1 + c_post]`.
- **FN episode:** a non-gray episode with no such alarm.
- **FP alarm:** an alarm interval that overlaps no episode-with-collars and no gray interval. An alarm that overlaps only a `reverse` episode is an FP; tag it `fp_reverse`.
- An alarm overlapping only gray intervals is ignored (neither TP nor FP).
- One episode counts once, however many alarms hit it. Record alarms-per-episode.
- One alarm spanning several episodes makes each of them TP; latency is computed only for the first. Record the merge count.
- If an alarm was already active before `t0 − c_pre` and is still active at `t0`, the episode counts for recall but is excluded from latency.
- No point-adjust style scoring anywhere (never credit every sample of an episode because one sample was detected).

Matching against GT-H uses the same rules restricted to GT-H episodes. Matching against GT-L uses GT-L's own existing rules.

### 6.3 Reference instants and latency

- `t_obs(E)`: earliest time the sender could have observed the episode. Preferred: receive time at the sender of the first ACK that acknowledges a packet of `f` whose sojourn at `r` exceeded `τ` within `E`. Fallback if ACK-to-packet mapping is not available: `t_deq` of that first affected packet + base one-way delay from `r` to the client + base delay client to relay (from scenario config). Say in the output which one was used.
- `d_obs = t_obs − t_deq(first affected packet)`.
- Latencies per TP episode:
  - `L_obs = t_alarm − t_obs` (headline)
  - `L_0 = t_alarm − t0`
  - `L_stim = t_alarm − t_stim` (only where a scripted stimulus exists)
  - `lead_B = t_harm_B − t_alarm` (only for GT-H(B) episodes; positive means the alarm came before harm)
- Missed episodes are **censored** at `t1 + c_post`, not dropped: the latency CDF is a Kaplan–Meier estimate, so its plateau equals recall.

### 6.4 Headline metrics (roles of section 0.2)

For each θ:
- **Precision (GT-Q)** = alarms matched to any non-gray GT-Q episode / (those + FP alarms).
- **Recall (GT-H, headline)** = TP GT-H episodes / all GT-H episodes, primary budget.
- **Recall (GT-Q, second row)** = TP / all non-gray GT-Q episodes.
- **False alarms per flow-hour** = FP alarms (w.r.t. GT-Q) / total monitored flow time, plus fraction of non-episode time spent in alarm.
- **Detection delay:** median and p95 of `L_obs` from the GT-Q onset, and the censored CDF. Report it for all GT-Q episodes and for the GT-H subset.
- **Lead time (GT-H):** distribution of `lead_B` at the primary budget, with the fraction of GT-H episodes where the alarm came first.
- **GT-L side column:** precision, recall and onset delay against GT-L at the same θ, next to every table.

Curves over the θ sweep:
1. precision (GT-Q) vs recall (GT-H and GT-Q), with area under the curve
2. false alarms per flow-hour vs median and p95 `L_obs`

Sensitivity rows (same θ grid, no re-runs): GT-H recall and lead time at B = 300 ms and 1000 ms; W ∈ {0.5W, W, 2W}; τ ∈ {τ, 2τ}; gray zone counted as positive.

Stratify every table by AQM (pfifo, RED, PIE, CoDel, fq_codel) × queue depth (1 / 1.5 / 2 BDP). For capacity-trace scenarios, where congestion is nearly continuous and episodes fragment, additionally report time-wise precision/recall on fixed 100 ms segments.

Confidence intervals: bootstrap by resampling **runs**, not episodes (≥ 2000 resamples, 95 % percentile interval).

### 6.5 Full three-level table (appendix output)

At the pre-declared operating θ (and as curves over the sweep), produce one table with every metric at every level, per AQM and overall:

| Metric | vs GT-Q | vs GT-L | vs GT-H (300 / 600 / 1000 ms) |
|---|---|---|---|
| Precision | section 6.2 | GT-L's own rules | strict: an alarm that hits only a non-harmful GT-Q episode counts as FP in this column |
| Recall | all non-gray GT-Q episodes | GT-L's own rules | GT-H episodes |
| Detection delay (median, p95) | from GT-Q onset | from GT-L onset | from GT-Q onset, GT-H subset |
| Lead time | n/a | n/a | `lead_B` |
| False alarms per flow-hour | w.r.t. GT-Q | w.r.t. GT-L | strict, as in the precision cell |

Also report how the three sets nest, per AQM: fraction of GT-H episodes that overlap a GT-L episode, fraction of GT-L episodes that overlap a GT-Q episode, and the exceptions listed (GT-H without GT-L; GT-L without GT-Q).

## 7. Deliverables, in order

1. **Audit report** (section 2). Stop and report.
2. **GT3 → GT-L rename** with the regression check of section 4; **GT-Q labeler** (sections 3.1–3.6) with the tests of section 5 passing; **GT-H** (section 3.7).
3. **Re-labeling report on the existing 200-run campaign**, before any scoring:
   - GT-Q episodes per run, duration distribution, gray fraction, GT-H fraction at each of the three budgets, per AQM and queue depth
   - the W and τ used per scenario
   - comparison with the old GT1: agreement on 100 ms segments (Cohen's κ) and a list of the typical disagreements with one plotted example each
   - agreement between GT-Q and GT-L (Cohen's κ on 100 ms segments, onset-time offset distribution) and the nesting report of section 6.5
   - sensitivity: W ∈ {0.5W, W, 2W} and τ ∈ {τ, 2τ}; how episode counts and GT-H fraction move
   - specifically for fq_codel with competing UDP/TCP, shallow queues and long events (where the detector looked weak under the old GT): how many of the old positives are no longer positives for the video flow
   - deadline misses outside every GT-Q episode (section 3.7)
   Stop and report. GT-Q parameters, the θ grid and the operating θ rule are frozen after this review; record the commit hash.
4. **Scorer** implementing section 6, run on the frozen detector: headline tables (6.4) and the full three-level table (6.5).
5. Remove GT2 from all tables and plots; keep `t_stim`.
6. **Paper notes file** (section 8), current as of the last commit.

## 8. Paper notes (keep a file in the repo; we will use it when writing the paper)

Create a notes file next to the other docs in the repo (tell us the path) and keep it updated. Seed it with the following, then append as you go.

### 8.1 Seed note: fixed roles for the three ground truths

With three ground truths a reviewer can say "you picked the favourable one for each metric". The defence is that the roles were fixed in advance, each with a stated reason:

- Precision → GT-Q. An alarm raised while any real congestion exists is not wrong.
- Recall (headline) → GT-H. Where a miss matters is congestion that causes harm.
- Detection delay → GT-Q onset. That is the physical start.
- Lead time → GT-H. How long before harm.
- GT-L → side column for every metric.

In addition, a full table showing every metric at all three levels goes in the appendix, so it is visible that nothing was cherry-picked.

### 8.2 What to append while working

- The commit hash and date at which GT-Q parameters, the θ grid and the operating θ rule were frozen, and confirmation that this happened before the scorer was run on the detector.
- The exact W and τ per scenario, and the gray-zone share per AQM.
- Which `t_obs` method was used (ACK mapping or the fallback), and how sojourn was measured (tracepoints or two-point capture, and the qdisc chain).
- Emulation fidelity evidence (inter-dequeue time distribution vs ideal).
- The nesting result: how well GT-H ⊂ GT-L ⊂ GT-Q holds, with the exception counts.
- Any deviation from this spec, any sanity check that needed a change, any place a judgment call was made.
- Facts to disclose about GT-L: it uses the same client packet timing the detector consumes, its constants were chosen earlier and are unchanged, and it is reported as a reference column only.
- Facts to disclose about GT-Q: the W and τ derivation is our own design; record which sources it leans on only when we give them to you (do not add citations yourself).

## 9. Things to flag rather than decide yourself

- Any case where the sanity table in section 5 cannot be satisfied.
- Evidence that the emulated link does not dequeue at the configured rate (compare inter-dequeue times while the queue is non-empty against the ideal serialization time; report the distribution).
- Shared-queue scenarios where nearly 100 % of the run is one GT-Q episode (expected with a permanent bulk flow; report how common it is, because it affects how informative precision is).
- fq_codel hash collisions between monitored flows.
- A configured harm budget other than 600 ms.
- Any difference in GT-L outputs after the rename.
- GT-H episodes with no overlapping GT-L episode, and GT-L episodes with no overlapping GT-Q episode, if either is more than a handful.
- Anything that would require a new hand-picked constant in GT-Q. The only GT-Q / GT-H parameters allowed are W, τ, the gray-zone bounds in 3.5, the θ grid, and the three harm budgets.
