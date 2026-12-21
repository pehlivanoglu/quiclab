# Experimental-design methodology for a balanced <=200-run SBD emulation matrix, and how prior SBD/grouping papers designed their scenarios

Note on sources: items marked [fetched] were read in full text this session (PDF text extracted with pdftotext or the page fetched). Items marked [textbook, not re-fetched] are standard results from Jain 1991 / Montgomery and are cited to the book or the author's course page; the report writer should treat them as well known but not verified line by line here. Items from the user's own baseline audits (quiclab/baselines/*) quote Hayes et al. 2020 and Song et al. (FlowBot) 2023 section numbers; the PDFs are in quiclab/papers/.

## Q1. Which design methods give level balance and pairwise balance for many factors under a fixed run budget (<=200), with replication, blocking, nested factors and separate blocks?

### Takeaway
Use a strength-2 (mixed-level) orthogonal array, or a nearly orthogonal / D-optimal array where the level mix has no OA of the right size, as the backbone: it guarantees every level of every factor appears equally often and every pair of levels of any two factors appears equally often. Replicate the backbone with independent seeds rather than adding more design points, treat CC-dependent factors (ABR only with some CCs) as nested "sliding levels" inside a stratum, and run FQ-CoDel and simulation as separate blocks with their own small designs. Covering arrays (pairs seen at least once) and Latin hypercubes (1-D balance only) are weaker for the "no level dominates" goal.

### Cited Findings
- Strength-2 orthogonal array definition: for any two columns, all level combinations appear equally often; run count is a multiple of v^2 (index lambda = N/v^t). A covering array only requires each pair to appear at least once, so it can be much smaller but pairs are unevenly represented — [JMP covering array overview](https://jmp.com/support/help/14/overview-of-covering-arrays.shtml); [Sherwood, covering arrays talk](https://www.site.uottawa.ca/~lucia/CA06/TalkSherwood.pdf) (via search summary).
- Mixed-level strength-2 covering arrays can be built by expanding columns of a uniform OA; sizes of near-optimal mixed CAs are bounded roughly by v1*v2 + ... (largest two level counts dominate) — [Sherwood slides](https://www.site.uottawa.ca/~lucia/CA06/TalkSherwood.pdf); [Groemping 2025 report on mixed-level CAs](https://www1.bht-berlin.de/FB_II/reports/Report-2025-001.pdf) (search summary).
- Not every (levels, factors, N) combination has a mixed OA; Xu (2000) gives an algorithm for mixed-level OAs and "nearly orthogonal arrays" used when run size economy or flexibility demands it — [search summary of Xu 2000 / Rains-Sloane-Stufken](https://escholarship.org/content/qt1tg0s6nq/qt1tg0s6nq.pdf).
- Taguchi L-arrays (all strength-2 OAs): L9 = 4 three-level factors in 9 runs; L18 = 1 two-level + 7 three-level in 18 runs; L27 = 13 three-level in 27 runs; L36 = 11 two-level + 12 three-level in 36 runs. They give much main-effect information in few runs but limited interaction information; "a two-level design will often suffice when the factors are continuous and monotonic" — [NIST/SEMATECH e-Handbook 5.3.3.10, Three-level, mixed-level and fractional factorial designs](https://www.itl.nist.gov/div898/handbook/pri/section3/pri33a.htm) [fetched].
- A 4-level factor can be carried by two 2-level columns (A, B) of a 2^4 (16 runs), and three-level factors can be split off a 2^4 or 2^5 — same NIST page [fetched].
- Two-level fractional factorials: 2^(8-3) is resolution IV in 32 runs (main effects aliased only with 3-factor interactions); 2^(8-2) is resolution V in 64 runs; resolution III is the usual screening choice, resolution IV costs more runs — [NIST e-Handbook 5.3.3.4.7 / 5.7](https://itl.nist.gov/div898/handbook/pri/section3/pri3347.htm) (search summary; check table before quoting).
- Montgomery: "two-level factorial and fractional factorial designs should be the cornerstone of industrial experimentation" — quoted on [NIST pri33a](https://www.itl.nist.gov/div898/handbook/pri/section3/pri33a.htm) [fetched].
- Jain's systems-performance methodology: 2^k design for screening, then 2^(k-p) fractional designs; 2^k r designs replicate each point r times so experimental error can be separated from effects; allocation of variation (SST = sum of SSeffects + SSE) and confidence intervals for effects from the r replications; full factorial with many levels is "too expensive", so reduce levels first, then factors — [Jain, The Art of Computer Systems Performance Analysis, Wiley 1991, Ch. 16-22](https://www.cse.wustl.edu/~jain/books/perfbook.htm) [textbook, not re-fetched].
- Network-performance precedent for replication counts: Rubenstein et al. ran 1000 random experiments per configuration (4 configurations) in ns-2 [fetched, below]; Hayes et al. 2020 ran 50 runs per setting; FlowBot aggregates 4 runs per setting; the TCP evaluation suite uses 3 seed offsets (1, 11, 21) and "average over at least three runs" — see Q3 sources.
- Blocking/separate suites precedent: the Common TCP Evaluation Suite explicitly left AQM out of the main suite ("Drop-Tail only ... suggests a separate AQM suite") — [draft-irtf-iccrg-tcpeval-01](https://datatracker.ietf.org/doc/html/draft-irtf-iccrg-tcpeval-01) [fetched]. RFC 8867 likewise fixes tail-drop 300 ms as default and only "encourages" FQ-CoDel/PIE runs — [RFC 8867 Sec. 4.2](https://www.rfc-editor.org/rfc/rfc8867.html) [fetched].

### Inferences
- Recommended construction for <=200 emulation runs (own synthesis):
  1. Reduce each factor to 2-4 levels (Jain's rule: levels first, then factors). Continuous monotone factors (RTT, load u, buffer) at 3 levels (low/mid/high) to see curvature; categorical factors (CC, topology class, cross-traffic type) at their natural count.
  2. Pick a strength-2 mixed OA whose N divides the budget: e.g. L36 (2^11 3^12) or a 72-run OA (e.g. 2^a 3^b 4^c mixed arrays exist at N = 36, 48, 72, 96, 144). With N = 36-72 distinct design points and r = 2-3 seeds per point -> 108-200 runs. Every level then gets N/v runs (36/3 = 12 points x 3 seeds = 36 runs per level) and every pair of levels N/(v1 v2) points (36/9 = 4 points x 3 seeds).
  3. If no OA fits the exact level mix, generate a D-optimal or "nearly orthogonal" design for main effects + chosen two-factor interactions in JMP/R (`DoE.base::oa.design`, `AlgDesign::optFederov`, `skpr`), then check balance: max/min run count per level <= 1.1 and per level pair <= 1.5.
  4. Covering arrays only if pairs must merely appear (software-testing logic); they do not give equal weight, so they conflict with "no level dominates".
  5. Latin hypercube / maximin LHS (Morris & Mitchell 1995) balances each continuous factor 1-D only and does not handle categorical factors; sliced LHS (Qian 2012) handles categorical x continuous. Useful for the simulation block (continuous scale factors), not for the categorical-heavy emulation matrix. (Not fetched this session; standard references.)
- Nested factors (e.g. ABR mode only meaningful with some CCs, video-vs-bulk flows): use a "sliding-level" / stratified design: put the parent factor (CC) in the OA, and in rows where the child factor is inapplicable fill it with a placeholder level and exclude it from that factor's analysis; or split into two OA strata (CC-with-ABR, CC-without-ABR) each balanced, and analyse the child factor only within its stratum. Report main effects of the parent with the child marginalised.
- Seeds: assign seeds as a replicate (block) factor, not as a design factor; use common random numbers (same seed set across design points) so differences between points are not seed noise. Randomise run order (or at least interleave design points) so testbed drift does not alias with a factor.
- Separate blocks: FQ-CoDel block (small, e.g. an L9/L12 sub-OA over 3-4 key factors x 2 seeds ~ 20-30 runs) and simulation block (own design) are analysed separately and never pooled into the main ANOVA; this mirrors tcpeval/RFC 8867 practice.

### Gaps
- No primary source found that gives a networking-specific numeric rule for "acceptable imbalance" (e.g. max/min level ratio); the 1.1/1.5 thresholds above are my proposal.
- Exact feasible mixed-OA sizes for a specific level mix must be checked with a catalogue (Kuhfeld's SAS OA list, Eendebak's OA library) — not fetched.
- Jain and Montgomery chapter specifics (formulae, examples) were not re-fetched; cited from standard knowledge.

## Q2. How to analyse such designs, and how many runs per level are needed for meaningful effects?

### Takeaway
Analyse with a linear model / ANOVA (or a GLM/logistic model for proportions like recall/precision per run) with main effects plus screened two-factor interactions, seeds as a random block, and report effect sizes with confidence intervals and allocation of variation (Jain). With ~200 runs and 3-level factors you get ~65 runs per level, enough to detect main-effect differences of ~0.5 sigma; two-factor interaction cells (~20 runs) only detect ~1 sigma effects, so interactions should be screened, not claimed.

### Cited Findings
- Allocation of variation and effect confidence intervals from replicated 2^k r designs; effects whose CI includes zero are not significant; visual tests (residual vs predicted, normal quantile plots) check model assumptions — [Jain 1991, Ch. 18 "2^k r Factorial Designs with Replications"](https://www.cse.wustl.edu/~jain/books/perfbook.htm) [textbook, not re-fetched].
- OA/Taguchi designs give main effects cleanly but limited interaction information — [NIST pri33a](https://www.itl.nist.gov/div898/handbook/pri/section3/pri33a.htm) [fetched].
- Resolution IV designs keep main effects clear of 2-factor interactions (aliased only with 3-factor), while resolution III aliases main effects with 2-factor interactions — [NIST pri3347](https://itl.nist.gov/div898/handbook/pri/section3/pri3347.htm) (search summary).
- SBD papers report per-scenario accuracy distributions rather than ANOVA: MPTCP-SBD reports "SBD decision accuracy = % correct decisions over all decisions in a single experiment", averaged over runs, boxplots with 1.5 IQR whiskers — [Ferlin et al., INFOCOM 2016](https://cms.simula.no/sites/default/files/publications/files/infocom2016-web_0.pdf) [fetched]; Rubenstein et al. report % of 1000 experiments correct vs time — [UMass TR 99-66](https://web.cs.umass.edu/publication/docs/1999/UM-CS-1999-066.pdf) [fetched]; FlowMate uses an "accuracy index" averaged over simulation time — [Younis & Fahmy, FlowMate](https://www.cs.purdue.edu/homes/fahmy/papers/flowmate.pdf) [fetched].

### Inferences
- Power arithmetic (own calculation, alpha = 0.05 two-sided, power 0.8, z-sum ~ 2.8): minimum detectable difference between two levels with n runs each = 2.8 * sigma * sqrt(2/n).
  - N = 200, 2-level factor (100/level): 0.40 sigma.
  - 3-level (~67/level): 0.48 sigma.
  - 4-level (50/level): 0.56 sigma.
  - 5-level (40/level): 0.63 sigma.
  - 3x3 interaction cell (~22 runs/cell): a single cell-vs-cell contrast ~0.84 sigma; an interaction contrast (difference of differences) ~1.2 sigma.
  - With Bonferroni over ~10 factors, multiply by ~1.25.
  - So: <=4 levels per factor; interactions = screening only (report as "no evidence of strong interaction" unless large).
- Unit of analysis: the run (config-mean), consistent with the user's standing "mean over configurations" rule; per-event/per-flow measures inside a run are pseudo-replicates and must be aggregated first or modelled with a run random effect (mixed model: measure ~ factors + (1|seed) + (1|run)).
- For proportions (recall, precision, exact-group rate) fit a binomial GLM with counts per run, or a beta/logit on run-level rates; report marginal means per level (emmeans) so every level is shown on equal weight.
- Interaction screening: half-normal plot of effects, or a LASSO / stepwise over main + 2FI with the OA's orthogonality guaranteeing main effects are not biased by omitted 2FIs only if resolution >= IV; for strength-2 OAs (resolution III-like) state explicitly that main effects may be partially aliased with 2FIs.
- Seeds: 3 seeds per design point gives 2 df per point for pure error; check that seed-to-seed SD is small compared to factor effects (Jain's "% variation explained by error").

### Gaps
- No SBD paper found that uses ANOVA/DoE-style effect estimation; the prior literature uses one-factor-at-a-time sweeps (see Q3). This is a methodological gap the user's design can claim to fill, but I found no source to cite for that statement beyond the papers reviewed here.

## Q3. Emulation vs simulation split; and prior SBD/grouping evaluation designs (topologies, flow counts, capacities, RTTs, cross traffic, AQM, runs)

### Takeaway
Prior SBD work is almost entirely one-factor-at-a-time over a few fixed topologies: Y / inverted-Y (Rubenstein, FlowMate), dumbbell / shared-vs-non-shared (MPTCP-SBD, RFC 8867-style), a 4-source 7-link multi-bottleneck mesh (Hayes 2020), and an extended 5-layer dumbbell with 1-16 bottlenecks and 50-500 flows in ns-3 (FlowBot). Scale (hundreds to thousands of flows) has always been done in simulation; real stacks (Linux kernel, MPTCP) were tested in emulation (CORE, Emulab) with few flows (2-48) and then a small Internet/PlanetLab check. Replications range from 4 (FlowBot) to 50 (Hayes 2020) to 1000 (Rubenstein, ns-2).

### Cited Findings
Rubenstein, Kurose, Towsley (SIGMETRICS 2000 / ToN 2002) — [UMass TR UM-CS-1999-066](https://web.cs.umass.edu/publication/docs/1999/UM-CS-1999-066.pdf) [fetched]:
- Two virtual topologies: inverted-Y (co-located senders) and Y (co-located receivers); 2 probe flows.
- ns-2. Congested links 1.5 Mb/s, uncongested 1000 Mb/s; either links 1-3 or links 4-8 are the congested set (shared vs independent POC).
- Background: 10-20 flows per probe path, each TCP with probability 0.75 else on-off CBR at U(10, 20) kb/s with mean on/off times U(0.2, 3.0) s.
- 4 configurations (Y / inverted-Y x shared / independent), 1000 experiments each. Probes: 20-byte packets at 25 pkt/s.
- Result: delay-corr reaches correct decision within ~1 s; loss-corr needs 10-50 s. Then Internet trace experiments over simple topologies.

FlowMate (Younis & Fahmy) — [FlowMate PDF](https://www.cs.purdue.edu/homes/fahmy/papers/flowmate.pdf) [fetched]:
- ns-2 with two topologies (one fairly symmetric, one asymmetric). Topology 1: a sender with receivers on 3 branches; two branch bottlenecks at 1.5 and 3 Mb/s; third branch 10 Mb/s congested by cross CBR flows; other links 10 Mb/s; multiplexed Pareto background. 
- Foreground: 24, 36, 48 TCP flows to 12 receivers; staggered-start variants (flows 10-50 ms apart; 40 ms mean; sets at 0/18/30/48 s).
- Factors: network load, traffic burstiness (Pareto, Star Wars trace), buffer size 50-500 packets, DropTail vs RED. Simulation time 60 s.
- Linux 2.4.17 kernel implementation on Emulab (synthetic and tcplib traffic), then PlanetLab Internet validation.

MPTCP-SBD (Ferlin, Alay, Dreibholz, Hayes, Welzl, INFOCOM 2016) — [PDF](https://cms.simula.no/sites/default/files/publications/files/infocom2016-web_0.pdf) [fetched]:
- CORE emulator, Linux MPTCP v0.89.5. Bottleneck 20 Mb/s, 20 ms RTT, drop-tail 1 BDP (~35 packets). Cached TCP metrics cleared between runs; 120 s analysed per run.
- Background via D-ITG: greedy and rate-limited TCP (exponential mean 150 pps) + UDP (exp. 50-150 pps, Pareto ON / exp. OFF, 1-5 s), mean 1000 B packets, RTT 20-80 ms.
- 5 scenarios: non-shared bottleneck, shared bottleneck, shifting bottleneck, AQM (RED), different base RTTs (one subflow fixed 20 ms). 2 and 5 subflows.
- Results: NSB accuracy 75 % (2 subflows) / 70 % (5); SB accuracy 97 %; shifting bottleneck ~90 % SB, >60 % NSB. Followed by real-network experiments.

Hayes, Ferlin, Welzl LCN 2014 / RFC 8382:
- LCN 2014 parameters: T = 350 ms, N = 50, p_l = 0.1, p_f = 0.2, p_pdv = 0.3, p_s = p_d = p_v = 0.2; evaluation included real Internet and 3G tests — [draft-hayes-rmcat-sbd](https://www.ietf.org/archive/id/draft-hayes-rmcat-sbd-02.txt) [fetched]; [IETF 93 slides](https://www.ietf.org/proceedings/93/slides/slides-93-rmcat-5.pdf) (search summary).
- The SBD draft/RFC itself contains no evaluation scenarios; it defers to the LCN paper — [draft-hayes-rmcat-sbd-02](https://www.ietf.org/archive/id/draft-hayes-rmcat-sbd-02.txt) [fetched]; [RFC 8382](https://www.rfc-editor.org/rfc/rfc8382).

Hayes et al. 2020, "Online Identification of Groups of Flows Sharing a Network Bottleneck", IEEE/ACM ToN — from the user's audit of Sec. VI and Figs. 1-4 ([quiclab/baselines/hayes-2020/README.md](file:///home/ubuntu/Research/Repos/multirelay/quiclab/baselines/hayes-2020/README.md), [paper-audit-2026-12-17.md](file:///home/ubuntu/Research/Repos/multirelay/quiclab/baselines/paper-audit-2026-12-17.md)):
- TEACUP testbed: 2 sources, access links A, B 10 Mb/s, common C 25 Mb/s, 50 ms one-way; 2 greedy NewReno flows per source; background 4 Poisson + 1 Pareto-ON/exp-OFF UDP per access link (~80 % fill); queues 0.5 / 1 / 2 BDP pfifo; reverse-path load 90 % at C.
- Simulation: 4 test sources over 7 links A-G (each path crosses 4 links); links 110 Mb/s, bottlenecks U(30, 50) Mb/s; G 220/75 Mb/s; delays N(6, 2) ms; buffers U(133, 266) pkts; Tmix NewReno background >90 % of bottleneck bytes; scheduled bottlenecks A..G 80 s each then pairs; sweeps of lag 0-1000 ms, 4-24 test flows, 2-10 parallel instances; 50 runs per setting; truth = queue does not empty within 350 ms.

FlowBot (Song et al. 2023) — from the user's audit ([quiclab/baselines/flowbot-2023/README.md](file:///home/ubuntu/Research/Repos/multirelay/quiclab/baselines/flowbot-2023/README.md)):
- ns-3 only (no emulation), plus real-world GCP/CloudLab/GENI.
- Extended 5-layer dumbbell; non-bottleneck links 2000 Mb/s; one-hop delay N(0.5, 0.1) ms, core LogNormal(2.5, 1) ms; PIE or CoDel 100-500 pkts.
- PPBP cross traffic (H ~ U(0.5, 0.9)).
- Test sets:
  - path lag: 4 bottlenecks ~120 users, L = 40-200 ms.
  - cross load: ratio 0.3-1.5.
  - link load: capacity 60-180 Mb/s.
  - scalability: left 1-4 bottlenecks x 50-250 flows; right 4-16 x 100-500 flows; 20 settings x 4 runs = 80 runs.
- User bitrates 2.5/5/8 Mb/s or YouTube distribution (mean 2.6 Mb/s). 4 seeds per setting.

RMCAT test cases, RFC 8867 — [RFC 8867](https://www.rfc-editor.org/rfc/rfc8867.html) [fetched]:
- Defaults: 1 Mb/s bottleneck, 50 ms one-way, 30 ms max jitter, tail-drop 300 ms (FQ-CoDel/PIE encouraged), 0 % loss; video 150 kb/s-1.5 Mb/s.
- Cases:
  - 5.1 variable capacity 1.0 / 2.5 / 0.6 / 1.0 x, 100 s.
  - 5.2 two flows 4 / 2 / 3.5 / 1 / 2 Mb/s, 125 s.
  - 5.4 three flows at 3.5 Mb/s staggered 0/20/40 s.
  - 5.5 five flows at 4 Mb/s, one-way 10/25/50/100/150 ms, 300 s.
  - 5.6 vs long TCP at 2 Mb/s, queue 300 and 1000 ms.
  - 5.7 vs 10 short TCP (2 ON, 8 OFF), 300 s.
  - 6.3 multiple bottlenecks: 2 / 8 / 1.5 Mb/s chain, one-way 100 / 40 / 40 ms, 3 flows, 300 s.
- RFC 8868 supplies the short-TCP model and AQM/delay models (not fetched).

Common TCP Evaluation Suite (Andrew et al. PFLDnet 2008; draft-irtf-iccrg-tcpeval-01, 2014) — [draft](https://datatracker.ietf.org/doc/html/draft-irtf-iccrg-tcpeval-01) [fetched]; [PFLDnet paper](https://www.icir.org/floyd/papers/pfldnet2008.pdf):
- Dumbbell with 3+3 nodes (9 pairs), min RTTs 4-200 ms.
- Loads 60 / 85 / 110 % via Tmix start-time scaling.
- Scenarios:
  - access link 100 Mb/s, 100 ms buffer.
  - data center 1 Gb/s, 10 ms buffer.
  - trans-oceanic 1 Gb/s, 65 ms.
  - satellite 40/4 Mb/s, 300 ms.
  - WLAN.
  - dial-up.
- Buffers 10-200 % BDP. Parking lot: 3 x 100 Mb/s bottlenecks, 60 ms RTT, 4 flows, combined loads 60/80/100 %.
- Ramp-up tests use 3 seeds, 600 s. AQM excluded (separate suite).

### Inferences
- Emulation (real stack: picoquic/mvfst, Linux qdiscs, real ABR player) should cover the factor space where implementation behaviour matters: CC variants, AQM (pfifo vs FQ-CoDel block), real timers/pacing, ABR. Keep flow counts in the range prior emulation used (2-48 measured flows, tens of background flows), and topologies of 1-4 bottlenecks: dumbbell (single shared), Y/inverted-Y or "two access + one common" (Hayes TEACUP), parking-lot/chain (RFC 8867 6.3, tcpeval 6.3).
- Simulation should cover scale and the topology grid the emulator cannot: 100-1000 flows, 4-16 bottlenecks (FlowBot scalability grid), many parallel instances (Hayes 2-10), long lag sweeps (0-1000 ms). Here a Latin hypercube / maximin LHS over continuous factors (flows, bottlenecks, load, lag, buffer) is appropriate, with categorical factors handled by slicing.
- Replication: prior emulation work used few runs (MPTCP-SBD does not state a count clearly; FlowMate repeats experiments). Simulation work used 4-1000. For a 200-run emulation budget, 2-3 seeds per OA point is in line with tcpeval's "at least three runs".
- Load levels: tcpeval's 60 / 85 / 110 % and FlowBot's load ~1.18 suggest a 3-level utilisation factor bracketing u ~ 0.6-1.2, consistent with the user's u <= 1.3 scope rule.
- The shared/non-shared contrast (Rubenstein's 2x2: topology x shared/independent) is the minimal design unit every SBD paper includes; the matrix should contain an explicit "truth class" factor (shared / not shared / shifting) balanced like any other factor.

### Gaps
- DCW (Katabi et al. entropy-based clustering) and Yousaf et al. evaluations not retrieved; Rubenstein notes Katabi's method is robust only when the end-host's share is >= 20 % of bottleneck bandwidth (light background) — [UMass TR](https://web.cs.umass.edu/publication/docs/1999/UM-CS-1999-066.pdf) [fetched]; full setups not found.
- RFC 8868 (RMCAT evaluation framework: AQMs, short-TCP model) not fetched.
- The MPTCP-SBD run count could not be recovered from the extracted text.
- No source found that prescribes a quantitative emulation/simulation split (how many runs each); the split above follows the observed practice.
