# Replay studies on existing runs: spec (for the coding agent)

Status: 2026-11-16, revision 4 (R1 done and closed; batch rule revised; R2, R6 and R8 extended). Companion to `claude/scenario-suite-v4-spec.md`. Everything here is computed on runs that already exist (v3 campaign `.runs/2026-11-14_1818_v3`; later also v4 runs). **No new emulation.**

## 0. Common rules

- The frozen detector (Shadow v2-owd) and the frozen grouping (SETS, tag `grouping-sets-v1.1`) are not changed. Every study is a measurement on a separate flag or branch. A freeze change is the user's decision.
- Do not tune. Every constant tagged (T) / (M) / (P) / (FLAG). Where a new hand-picked constant would be needed, flag it instead of choosing.
- Reps side by side, never pooled silently. Unexplained disagreement between reps is marked "not reliable".
- Single-queue cells first; nested cells and fq_codel / cake ("same link" truth) in separate tables.
- Batch work during a campaign: allowed only at `nice 19` on at most 4 cores, and only after the overlap health check of R1's batch (K1 runs that overlapped it compared with their neighbours) came out clean. If it did not, batch work waits for a gap. Writing code and unit tests is always fine.
- Baselines run with their published defaults, each constant listed with its source.
- Pre-set acceptance condition for any grouping variant: pair precision ≥ 0.93 in **both** reps at k = 2 and k = 3 on the single-queue cells. Report pass / fail; never adjust to pass.
- One report folder per study under `reports/`, with a README that leads with the answer.

## 1. Order

| # | Study | Status |
|---|---|---|
| R1 | Low-threshold onsets for grouping | **done, idea dropped** |
| R2 | Detector baselines and ablation | **next** |
| R8 | Small additions for slides and paper | after R2 (cheap, needed soon) |
| R3 | Event formation (split events, members already in alarm) | waiting |
| R4 | Delay curves, narrow role | waiting |
| R6 | End-to-end SBD baselines (FlowBot repo), incl. accuracy by episode index | adapter code first, scoring after |
| R5 | Grouping-stage ablation | waiting |
| R7 | Justifying the detector's constants | **deferred: noted, not to be done now** |

## R1. Low-threshold onsets for grouping (done 2026-11-16)

Report: `reports/sets-low-threshold-2026-11-16/`. Result:
- Only the mildest level (on = 0.1875) meets the pair-precision condition, and it does not shorten the time to a group (67 / 49 s against 68 / 50 s frozen). Lower levels fail (pair precision 0.82-0.93 at 0.125, about 0.71 at 0.0625).
- 86-88 % of the extra events are aligned with the GOP boundary: they come from the synchronised keyframe queue, and the sets they form are upstream sets or false.
- "Weak confirms strong" removes the false calm groups but does not restore pair precision.
- No weak event was found that produced a correct group earlier than the strong events did.

Decision: dropped. Kept for the paper: (1) time to the first correct leaf group, measured from the leaf's first stimulus, is 68 / 50 s (p50) and 224 / 139 s (p90) for frozen SETS at k = 2; the earlier "84-102 s" was run-clock time; (2) the synchronised keyframe queue cannot be used for grouping; (3) the alarm level sits just above where keyframe-driven onsets begin, which is evidence for the sensitivity part of R7.

## R2. Detector baselines and ablation

Same runs, truths and scoring scripts as `reports/v3-detector` (GT3 P / R / alarm-on / false alarms per minute / delay p50, p90; GT-Q precision; alarm on at harm onset).

Baselines:
- D1 BBR's own reaction: first instant after the truth onset at which BBR lowers its pacing rate or bandwidth estimate, from `-cc.csv`. State the exact rule (FLAG). Delay next to ours per AQM and stimulus type. If the log cannot support it, say what is missing.
- D2 GCC delay-based overuse detector (trendline filter + adaptive threshold), fed with our per-packet one-way delay grouped per frame. Algorithm and every default from the IETF draft / libwebrtc source, cited with file and version. If earlier notes define GCC baseline variants (the "200 and 350 ms" item), add them as extra rows and state what the parameter is.
- D3 Simple thresholds on F1: queue delay above X for Y, X ∈ {5, 10, 20 ms}, Y ∈ {100, 200, 500 ms} (P). Full grid reported, plus the best cell for the baseline (generous on purpose; say so).
- D4 RFC 8382 per-flow congestion test (skew / loss based), RFC defaults.
- D5 Shadow v1 as it exists in `shadow/`, if runnable offline on these logs.

Ablation of the frozen detector (one change each):
- single-signal detectors: F1 only, F2 only, F3 only, L only;
- leave-one-out: without F2, without F3, without loss;
- without the loss gate (also on the random-loss runs C15); without the hold rule; without the BBR masks.

**Per-signal contribution (user request 2026-11-16, report as its own table):** for every AQM and for each congestion controller (BBR runs; Copa runs M13, later the v4 Copa block):
- share of G at alarm start that came from each of F1, F2, F3 and gated loss;
- which signal is the first to exceed z = 1 after the truth onset, and by how many ticks it leads the others;
- the same split by stimulus type (surge, ramp, tcp, capdrop).
This tests the expectation "BBR: delay signals first; Copa: sender backlog first"; the Copa observation on pfifo (no back-off) already speaks against the second half.

Report one table per AQM group and one for the microbenchmarks. Headline, first line of the README: is the frozen detector earlier than D1 and D2, and at what precision?

Paper note (user, 2026-11-16): the expected criticism is that the detector is a mix of existing congestion-control signals. The planned answer: known signals are reused on purpose; the task is a passive decision, not rate control; the sender backlog over one GOP is a media-level signal congestion controllers do not use; the decision is a self-normalised sequential test. D1 and D2 are the evidence for it.

## R3. Event formation

Variants (SETS O1 + old matching; k = 1, 2, 3):
- BASE: frozen.
- B: an onset arriving after the delta gap joins the previous event if members of that event are still in alarm. B-any (at least one member), B-majority (more than half). No other values.
- A: clients in alarm at any point inside the event's span, without a new onset in it, are added to the observed set.
- B+A: both B versions with A.

Report: missed members by cause; common-scorer tables; events and seconds to the first correct group (seconds from the leaf's first stimulus); late joiner; number of distinct sets at the end. Risk checks: B on independent-leaf runs (two leaves merged into one event); A on runs with private congestion (private alarm added to a shared set). One worked timeline per cause.

Note: the freeze report already rejected "O2, in alarm during the event" for 9 % false inclusion at leaf level. Variant A is close to O2; say how it differs and whether the same failure appears.

## R4. Delay curves, narrow role

Question: inside one event, can curves tell whether the observed set is one queue or the union of two?

Procedure (fixed): curve = F1 aligned by half the minimum RTT, smoothed with a 1 s window (one GOP) (P), unsmoothed as a second row; existing within-event split, each client against the set's common curve, no pairwise comparison, no acceptance rule; evaluated at 1, 2, 3, 5, 10 s after the first onset using only samples up to then.

Report:
- A. Sets that are one true leaf: share split (false split), by set size, AQM, bitrate mix, RTT spread.
- B. Sets that are the union of two leaves: share separated exactly; pair precision / recall of the parts.
- C. Events with an upstream link congested: share split (should not be).
- D. Combined rule by replay: frozen SETS plus "a set seen once that the curve splits is stored as its two parts"; a set already seen twice as a whole is never split. Common scorer at k = 1, 2, 3.

Extra pre-set conditions: A false split ≤ 0.05; B exact separation ≥ 0.90 (both reps).

## R5. Grouping-stage ablation

Same detector, same events, only the grouping rule changes. Evaluated at the same closes as SETS.

Rows: SETS k = 2, 3; ECG v1.2; h3; P1 RFC 8382 sort-and-split grouping on per-flow summary statistics over detector-flagged episodes (RFC defaults); P2 Chinese Whispers (dcSBD's clustering step) on d = 1 − Jaccard of event memberships; P3 UNN (FlowBot's clustering step), n_neighbors = min(9, 0.1·n) (T); P4 agglomerative clustering, average linkage, same distance.

Note: FlowBot = random-forest filter → Siamese encoder → UNN. Chinese Whispers belongs to dcSBD. The trained encoder is not part of this ablation.

Thresholds of P2-P4: fixed grid 0.1 … 0.9 (P); full curve plus the best value for the baseline (generous on purpose). P1: RFC defaults only.

Report: common-scorer tables; events and seconds to the first correct group; compute time per close and how it grows with the number of clients (measured only; state complexity for the rest). One paragraph: with the same events, do prior grouping rules reach a correct group in fewer events than SETS?

## R6. End-to-end SBD baselines (FlowBot repo)

Adapter rules as agreed on 2026-11-16:
- Record repo remote, commit, and the stub for the missing `models.Pipeline`.
- Fill rule for empty 5 ms bins: theirs if determinable from their generator; otherwise hold last value for owd / rtt / cwnd and zero for loss columns (P). One rule for all methods. Flows with no sample in a window are ungrouped for that window.
- Both released embedding models as separate rows (4-feature and 3-feature); no selection between them on our results. DCW, rmcatSBD, dcSBD at repo / RFC defaults.
- Every 1.5 s window end is a close. Three views: all windows; congested windows (GT-Q congested for at least half the window, P); **common instants** (at those window ends also score SETS k = 1, 2, 3, ECG, h3). The common-instants table is the main comparison.
- Two regimes kept apart: sustained overload and short recurring events.
- Retraining: plan in `reports/flowbot-retrain/PLAN.md`, decisions pending with the reviewer. Fixed already: training on v3 runs of T-SPLIT4 and T-ACCESS; never on v4 or held-out runs; scored only on v4 and, at the end, held-out.

### Accuracy by congestion-episode index (definite; user decision 2026-11-16)

This is how the paper compares convergence speed. For every method (SETS at k = 1, 2, 3; ECG; h3; FlowBot rows; rmcatSBD; dcSBD; DCW), accuracy against the index N of the congestion episode a leaf has seen, N = 1..5, in two views:
- (a) at the **end** of episode N: the method's answer at the last close / window inside the episode;
- (b) at the **start** of episode N: the answer available at 0, 0.2, 0.5, 1.5 and 3 s after the episode's truth onset. A method with no answer yet counts as "no group" (recall 0), not as excluded.

Metrics: leaf F1 and pair precision / recall, reps side by side. Also the wall-clock time of episode N from the leaf's first episode (p50, p90), so the episode axis can be read in seconds. Low-latency columns: time in ms from the episode's onset to the first correct group, and whether it falls inside the 600 ms playout budget.

Framing to be tested, not assumed: both kinds of method need congestion to group at all; FlowBot is memoryless and decides inside each episode from that episode's samples, so its accuracy should be flat in N and it has no answer at the start of an episode; SETS accumulates, offering a candidate after the first episode and a confirmed group after two or three, and then knows the group at the start of later episodes. Report whatever the numbers show, including the first episode where SETS is expected to be behind.

## R7. Justifying the detector's constants (deferred)

User requirement (2026-11-16): the hand-set constants (alarm level 0.25 · 2 · G_ref = 33.85, cap 2 · G_ref ≈ 135, off level at half) cannot be justified as they stand. The justification must not be testbed-specific and must rest on a mathematical or network-scientific basis, **without changing the detector or any result**. Noted; not to be done now.

Agreed approach, three layers:
- Layer 1: present the rule, not the value. The alarm level is the smallest level that calm traffic exceeds less often than a chosen false-alarm rate. In a real system it is obtained without a testbed: (A) once, in shadow mode on production traffic; (B) online, each flow from its own calm periods; (C) with client feedback (alarms not followed by harm).
- Layer 2: check whether theory predicts the calibrated value once the dependence of the samples is accounted for.
- Layer 3: show that the results are insensitive to the exact values; the cap affects only when an alarm ends, never when it starts.

Measurement, frozen detector, existing v3 runs, calm time (GT3 clear) unless stated:
1. Dependence factor. Per flow, the per-tick CUSUM increment S as the frozen code computes it (clip, loss gate, hold included): mean, variance, long-run variance (autocovariances up to lag 60 ticks; report sensitivity to the lag limit). Predicted alarm level from the standard diffusion approximation of CUSUM for targets of 1, 0.1 and 0.02 false alarms per flow-minute; state the formula and its source. Compare with 33.85 per operating point, AQM and rep. Do not adjust anything to make them agree; report the ratio.
2. Achieved false-alarm rate of the frozen detector per block and operating point, next to the 0.1 per minute the original calibration targeted.
3. Sensitivity by replay, one constant changed at a time: alarm level × {0.7, 0.85, 1, 1.15, 1.3}; cap = {1, 2, 4, 8} × alarm level (frozen is 4); off level = {0.25, 0.5, 0.75} × alarm level (frozen is 0.5). For each: GT3 P / R / delay p50, p90, false alarms per minute, alarm on at harm onset, alarm duration after the truth ends, number of alarm episodes. Confirm or refute: the cap never changes the start time of an alarm that begins from calm.
4. One paragraph: which constants can be presented as derived (and from what) and which only as insensitive.
5. Online alarm level (tests route B). Per flow, the level its own past calm G maxima per minute exceed at the target rate, no look-ahead; the frozen level until enough calm time exists (report how much is needed). The same with one pooled "fleet" level. Re-score the v3 detector tables next to the frozen detector; distance of the estimated levels from 33.85 per operating point and AQM; whether any headline number changes. Contamination check: the same estimate from all ticks instead of calm ticks only, on calm runs and on stimulus runs.

Fallback, only if layer 2 fails and a reviewer insists: a new detector version whose statistic is a proper likelihood ratio (joint normalisation of the features, whitening in time, alarm level from Lorden's bound, a symmetric clear test instead of cap and off level). It would change results, so it is scored next to the frozen detector, never in place of it.

## R8. Small additions

- Two figures: one congestion event with one-way delay, detector score and the three truths; one example of SETS building a group over successive events.
- Lead time before harm restricted to alarms opened inside the episode's own collar (currently only the all-alarms figure exists); the same table at playout budgets of 200, 300, 400, 600 and 1000 ms.
- p90 of the time to the first correct group for every method, measured from the leaf's first stimulus.
- Check of the expected nesting GT-H ⊂ GT-L ⊂ GT-Q: shares that hold and that do not.
- Sensitivity replays: delta ∈ {100, 150, 200, 300 ms}; SETS `extra` ∈ {0, 1, 2}; quantile ∈ {0.95, 0.99}.
- A current methodology document for the frozen v2-owd detector, written from the frozen code (the 2026-11-08 document is out of date: G_ref, floors and v2-fixed values differ).