# Video SBD experiment matrix v3

> **Reference (user, 2026-12-25):** K8 is no longer run. This page and `experiments/k8/k8_suite.py` are kept as the starting point for the new campaign.

The design of the current campaign (K8). Design of 2026-12-21, text updated 2026-12-25.

- **Run list:** [experiment-matrix-runs.csv](../../experiments/k8/experiment-matrix-runs.csv), one row per design, with every client's rate.
- **Sources for every value:** [experiment-matrix-references.md](experiment-matrix-references.md).
- **What is run:** 125 designs × 2 seeds = 250 runs. The 12 ABR designs are skipped because ABR is not implemented.
- **Random loss:** 1 % only, decided on 2026-12-21. 5 % was dropped: in a smoke run BBRv2 cut the video to a share of 0.13 for a target of 0.30.

## Summary

| Block | Runs | Purpose |
|---|---|---|
| Main | 100 | All factors, balanced |
| FQ-CoDel | 10 | Twins of main pfifo runs, only the qdisc changes |
| Random loss | 10 | Twins of main runs plus Bernoulli loss 1 % (an RFC 8868 §4.2 level), 2 per AQM |
| Join | 5 | Viewer join / churn scenarios |
| ABR | 12 | Twins of main runs with basic bitrate adaptation on, 3 per CCA |
| **Emulation total** | **137 designs × 2 seeds = 274 runs** (250 without ABR) | about 17.5 min wall per run (measured), so about 73 h for 250 runs |
| Simulation | 18 designs × 2 seeds = 36 runs | Scale (100 / 300 / 1000 clients), client rates ≤ 1 Mb/s; ~28–32 h with 3 in parallel, ~70 GB |

Every factor level in the main block appears exactly equally often. ABR is off in every main run and is tested in its own block. Of the 36 factor pairs, 30 are exactly balanced; the other 6 (pairs among CCA, background, video share and calm load) deviate by at most 1.25 runs from the expected 6.25 per cell.

## Seeds and storage (user 2026-12-21)

- **Seeds:** every design runs twice. Seed 1 is the design seed in the CSV, seed 2 is that seed + 10000. Events, background traffic, path-delay shuffle and video frame noise change between seeds; the design (client rates included) does not. Twins (FQ-CoDel, loss, ABR) use their main run's seed in each repetition. The campaign runs all of seed 1 first.
- **Router trace as Parquet:** per-packet router traces are written as Parquet (zstd) instead of CSV. On a K7 run this is 10–11× smaller (140 → 14 MB), and every downstream result was byte-identical to the CSV version: GT-Q, GT-H, gray zones, stimulus loads and run checks.

## Factors and levels

| Factor | Levels | Notes |
|---|---|---|
| Topology | LEAF, SPLIT2, U3, U4, PAR3 | Depth 1–4; PAR3 = no shared bottleneck |
| Clients | 4, 8, 12, 16, 20 | |
| Event family | surge, ramp, tcp, web, persist | Targets rotate over link depths inside a run |
| Path profile | D1-short, D2-default, D3-mixed, D4-default-jitter, D5-long-jitter | IETF RMCAT delay / jitter levels (section "Path profiles") |
| AQM | pfifo (50 / 100 ms), CoDel, PIE, RED, mix | mix defined below |
| CCA | BBRv2, BBRv3, Copa, CUBIC | Same CCA for every video flow in a run |
| Background mode | cbr, bursty, mix, onoff | Existing BG modes |
| Video share s | 0.30, 0.40, 0.50, 0.55 | Share of a link's calm traffic that is our video (Sandvine 2024: mobile 31 %, all 38 %, on-demand streaming 54 %) |
| Calm load U | 0.60, 0.70, 0.80, 0.85 | IETF TCP evaluation suite: moderate 60 %, high 85 %; 0.70 and 0.80 between |
| Client rate | continuous, uniform 2–15 Mb/s | Not a design factor: drawn per client, stratified so every run spans the range |

Fixed: fps 30, GOP 1000 ms, I/P 4, keyframes in sync, sender queue 500 ms, run length 600 s, ECN off.

**Why these s and U levels.** Video share follows measured traffic: Sandvine's 2024 report gives video 31 % of mobile, 38 % of all and 54 % (on-demand streaming) of downstream traffic, so s spans 0.30–0.55. Calm load follows the IETF TCP evaluation suite's moderate (60 %) and high (85 %) loads, with two steps between; its overload (110 %) level is covered by the events (u 1.05–1.3). Capacity is sized as C = D / (s·U), where D is the video demand under a link. With 20 clients at 2–15 Mb/s, D averages about 175 Mb/s, so s·U must stay at or above about 0.18: the worst main-block link is 981 Mb/s and the worst summed capacity 2435 Mb/s (below), just under the caps. Sources in [experiment-matrix-references.md](experiment-matrix-references.md).

**Client rate (stratified uniform).** In a run with n clients, client k draws from the k-th of n equal slices of [2, 15] Mb/s, then the slices are shuffled across clients. Every run therefore covers the whole range, and pooled over runs the rates are uniform. Main runs have no ABR, so the rate is fixed. In the ABR block the drawn rate is the ladder top, and the client steps over {1, 0.75, 0.5, 0.25} × top.

**pfifo buffer.** Nested inside pfifo: 10 runs at 50 ms and 10 at 100 ms. Per CCA: {('100 ms', 'BBRv2'): 2, ('100 ms', 'BBRv3'): 3, ('100 ms', 'CUBIC'): 3, ('100 ms', 'Copa'): 2, ('50 ms', 'BBRv2'): 3, ('50 ms', 'BBRv3'): 2, ('50 ms', 'CUBIC'): 2, ('50 ms', 'Copa'): 3}.

**mix AQM.** Different qdisc per hop:
- the root (aggregation) link gets PIE (DOCSIS-like);
- lower links alternate pfifo / CoDel by leaf index.

Consequences per topology:
- **LEAF:** only one shaped link, so its 4 mix runs are effectively PIE. Flag this in the analysis.
- **PAR3:** no root link, so the leaves alternate pfifo / CoDel / PIE.

This generalises the existing `mixab` (pfifo + fq_codel per leaf). fq_codel is kept out of mix on purpose, so the FQ effect stays in its own block.

## Path profiles (IETF RMCAT levels)

Delay and jitter levels follow the IETF test documents for real-time media congestion control: RFC 8867 (test cases) and RFC 8868 (wireless / jitter model). The same IETF working group published RFC 8382, shared bottleneck detection. Only their path delay and jitter levels are used; link capacities follow this design's own sizing rule.

| Profile | One-way propagation delay per client | Jitter | Source |
|---|---|---|---|
| D1-short | 10–25 ms, spread evenly over the clients | none | RFC 8867 §5.5 low delays |
| D2-default | 50 ms, every client | none | RFC 8867 default one-way delay |
| D3-mixed | {10, 25, 50, 100, 150} ms cycled over the clients | none | RFC 8867 §5.5 RTT-fairness set |
| D4-default-jitter | 50 ms, every client | σ 5 ms, truncated at ±15 ms | RFC 8868 §4.5 NR-BPDV default |
| D5-long-jitter | 100–150 ms, spread evenly | σ 10 ms, truncated at ±30 ms | RFC 8867 100 ms test case; 30 ms maximum jitter (§4.2) |

Details:
- **One-way delay** is the publisher feed (5 ms) plus the client access link. RFC 8868's 300 ms one-way level is left out: it is far beyond a live viewer's path to a CDN edge.
- **Jitter** is applied on the client access links, forward direction only. It is a normal distribution truncated at ±3σ, with packet order kept, which is RFC 8868's mandatory no-reordering model (NR-BPDV). quiclab ships the truncated table (`quiclab/orchestrator/netem_dist/truncnormal.dist`).
- **Clean comparisons:** D2 against D4 isolates jitter at equal delay; D2 against D3 isolates delay spread between clients.
- **Realism reference:** real medians, such as about 8 ms idle RTT on fixed broadband and about 56 ms on 4G/5G, are given only for context. The profiles are test levels, not a measured distribution.

## Capacity floor (per-flow share rule)

Links are sized C = max(D / (s·U), r_max / L), where r_max is the fastest flow crossing the link and L = 0.15 (0.25 at s ≥ 0.5). Without the floor, 35 of the 100 main runs broke the rule: with rates spread over 2–15 Mb/s, one fast client in a small leaf takes most of that leaf's demand.

Effect on the main block:
- The floor lifts 83 links in 37 runs. The root link is never lifted, so planned s and U hold exactly on every root.
- On a lifted link the actual calm load is lower than planned, by a factor of 0.441–1.0 (median 0.746); the video share s is unchanged, because the background is sized from video demand (BG = D(1 − s)/s). Analysis must use the measured per-link load for those links. Surges are sized from the actual load, so they still reach the planned u.
- The largest lifted link is about 100 Mb/s (a 15 Mb/s flow at L = 0.15), far below the caps.

## Topologies

| Code | Structure | Leaf shares | Shaped links |
|---|---|---|---|
| LEAF | one bottleneck | 1.0 | root |
| SPLIT2 | root → 2 leaves | 0.5 / 0.5 | root, A, B |
| U3 | root → {Y, X}; X → {A, B} | Y 0.4, A 0.4, B 0.2 | root, X, Y, A, B |
| U4 | root → {L1, X}; X → {L2, Y}; Y → {L3, L4} | 0.4 / 0.3 / 0.2 / 0.1 | root, X, Y, L1–L4 |
| PAR3 | unshaped root → 3 parallel leaves | 0.5 / 0.3 / 0.2 | A, B, C |

Clients are assigned to leaves by largest remainder, with at least 1 per leaf.

## Main block: 100 runs

Construction:
- **5-level factors:** an L25 orthogonal array over GF(5) gives topology, clients, event, path and AQM (the array's sixth column is unused).
- **4-level factors:** each L25 row is run 4 times, once per CCA (same seed). For each copy, background, s and U are cyclic shifts (CCA index + g_k(row)) mod 4, where each g_k takes the values 7/6/6/6 over the 25 rows.

This keeps every 4-level factor exactly balanced against every 5-level factor.

Columns:
- `row` is the L25 row. Its 4 runs share topology, client count, event, path and AQM, but **not** background, s, U or the client rates. They are therefore not matched pairs: compare CCAs only as averages over their 25 runs (checked 2026-12-25).
- `max link` is the largest shaped-link capacity in Mb/s; `sum cap` is the sum over shaped links.

Run order should be shuffled when the campaign is launched.

| id | row | seed | topology | n | leaves | event | path | AQM | CCA | bg | s | U | max link | sum cap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| M001 | 9 | 1009 | PAR3 | 12 | 6/4/2 | web | D1-short | codel | BBRv2 | bursty | 0.5 | 0.8 | 153 | 262 |
| M002 | 21 | 1021 | U4 | 8 | 3/2/2/1 | web | D3-mixed | pie | CUBIC | onoff | 0.5 | 0.6 | 237 | 719 |
| M003 | 16 | 1016 | SPLIT2 | 8 | 4/4 | surge | D2-default | mix | BBRv2 | onoff | 0.4 | 0.6 | 289 | 577 |
| M004 | 14 | 1014 | U3 | 12 | 5/5/2 | tcp | D2-default | pfifo50 | BBRv2 | bursty | 0.3 | 0.8 | 442 | 1149 |
| M005 | 8 | 1008 | PAR3 | 4 | 2/1/1 | surge | D5-long-jitter | red | CUBIC | mix | 0.3 | 0.85 | 95 | 226 |
| M006 | 18 | 1018 | SPLIT2 | 4 | 2/2 | tcp | D1-short | pie | CUBIC | cbr | 0.5 | 0.6 | 107 | 215 |
| M007 | 23 | 1023 | U4 | 4 | 1/1/1/1 | ramp | D2-default | codel | Copa | cbr | 0.3 | 0.7 | 169 | 582 |
| M008 | 15 | 1015 | U3 | 16 | 7/6/3 | ramp | D5-long-jitter | pie | Copa | onoff | 0.5 | 0.8 | 350 | 900 |
| M009 | 11 | 1011 | U3 | 8 | 3/3/2 | persist | D1-short | red | CUBIC | mix | 0.3 | 0.8 | 302 | 815 |
| M010 | 20 | 1020 | SPLIT2 | 16 | 8/8 | persist | D4-default-jitter | codel | CUBIC | mix | 0.3 | 0.7 | 667 | 1335 |
| M011 | 19 | 1019 | SPLIT2 | 12 | 6/6 | ramp | D3-mixed | red | CUBIC | onoff | 0.55 | 0.8 | 236 | 472 |
| M012 | 20 | 1020 | SPLIT2 | 16 | 8/8 | persist | D4-default-jitter | codel | Copa | bursty | 0.55 | 0.6 | 425 | 850 |
| M013 | 18 | 1018 | SPLIT2 | 4 | 2/2 | tcp | D1-short | pie | Copa | onoff | 0.4 | 0.85 | 112 | 285 |
| M014 | 1 | 1001 | LEAF | 8 | 8 | tcp | D5-long-jitter | codel | BBRv3 | onoff | 0.55 | 0.7 | 181 | 181 |
| M015 | 23 | 1023 | U4 | 4 | 1/1/1/1 | ramp | D2-default | codel | BBRv2 | mix | 0.5 | 0.85 | 73 | 298 |
| M016 | 2 | 1002 | LEAF | 20 | 20 | ramp | D1-short | mix | Copa | mix | 0.4 | 0.7 | 626 | 626 |
| M017 | 18 | 1018 | SPLIT2 | 4 | 2/2 | tcp | D1-short | pie | BBRv3 | mix | 0.3 | 0.8 | 159 | 336 |
| M018 | 17 | 1017 | SPLIT2 | 20 | 10/10 | web | D5-long-jitter | pfifo100 | BBRv2 | cbr | 0.3 | 0.6 | 977 | 1954 |
| M019 | 7 | 1007 | PAR3 | 20 | 10/6/4 | persist | D2-default | pie | BBRv2 | bursty | 0.5 | 0.85 | 228 | 413 |
| M020 | 25 | 1025 | U4 | 16 | 6/5/3/2 | surge | D1-short | pfifo100 | BBRv3 | onoff | 0.3 | 0.8 | 585 | 1679 |
| M021 | 14 | 1014 | U3 | 12 | 5/5/2 | tcp | D2-default | pfifo100 | CUBIC | cbr | 0.55 | 0.7 | 272 | 707 |
| M022 | 12 | 1012 | U3 | 20 | 8/8/4 | surge | D3-mixed | codel | BBRv2 | cbr | 0.3 | 0.85 | 683 | 1713 |
| M023 | 17 | 1017 | SPLIT2 | 20 | 10/10 | web | D5-long-jitter | pfifo50 | BBRv3 | bursty | 0.4 | 0.7 | 622 | 1244 |
| M024 | 2 | 1002 | LEAF | 20 | 20 | ramp | D1-short | mix | BBRv3 | bursty | 0.3 | 0.6 | 981 | 981 |
| M025 | 6 | 1006 | PAR3 | 8 | 4/2/2 | ramp | D4-default-jitter | pfifo100 | BBRv2 | mix | 0.55 | 0.8 | 62 | 167 |
| M026 | 17 | 1017 | SPLIT2 | 20 | 10/10 | web | D5-long-jitter | pfifo100 | Copa | mix | 0.5 | 0.8 | 441 | 883 |
| M027 | 15 | 1015 | U3 | 16 | 7/6/3 | ramp | D5-long-jitter | pie | CUBIC | cbr | 0.55 | 0.85 | 300 | 771 |
| M028 | 21 | 1021 | U4 | 8 | 3/2/2/1 | web | D3-mixed | pie | BBRv3 | bursty | 0.3 | 0.8 | 285 | 892 |
| M029 | 7 | 1007 | PAR3 | 20 | 10/6/4 | persist | D2-default | pie | BBRv3 | mix | 0.55 | 0.6 | 215 | 535 |
| M030 | 12 | 1012 | U3 | 20 | 8/8/4 | surge | D3-mixed | codel | BBRv3 | bursty | 0.4 | 0.6 | 727 | 1824 |
| M031 | 25 | 1025 | U4 | 16 | 6/5/3/2 | surge | D1-short | pfifo50 | BBRv2 | mix | 0.55 | 0.7 | 364 | 1034 |
| M032 | 3 | 1003 | LEAF | 4 | 4 | persist | D3-mixed | pfifo100 | CUBIC | onoff | 0.3 | 0.6 | 183 | 183 |
| M033 | 2 | 1002 | LEAF | 20 | 20 | ramp | D1-short | mix | CUBIC | onoff | 0.5 | 0.8 | 438 | 438 |
| M034 | 15 | 1015 | U3 | 16 | 7/6/3 | ramp | D5-long-jitter | pie | BBRv3 | mix | 0.4 | 0.7 | 502 | 1262 |
| M035 | 6 | 1006 | PAR3 | 8 | 4/2/2 | ramp | D4-default-jitter | pfifo50 | CUBIC | bursty | 0.5 | 0.7 | 126 | 209 |
| M036 | 24 | 1024 | U4 | 12 | 5/4/2/1 | persist | D5-long-jitter | mix | BBRv2 | onoff | 0.3 | 0.7 | 502 | 1418 |
| M037 | 4 | 1004 | LEAF | 12 | 12 | surge | D4-default-jitter | pie | CUBIC | mix | 0.4 | 0.6 | 442 | 442 |
| M038 | 8 | 1008 | PAR3 | 4 | 2/1/1 | surge | D5-long-jitter | red | Copa | bursty | 0.55 | 0.8 | 55 | 135 |
| M039 | 16 | 1016 | SPLIT2 | 8 | 4/4 | surge | D2-default | mix | Copa | bursty | 0.55 | 0.8 | 160 | 320 |
| M040 | 4 | 1004 | LEAF | 12 | 12 | surge | D4-default-jitter | pie | Copa | bursty | 0.3 | 0.85 | 412 | 412 |
| M041 | 13 | 1013 | U3 | 4 | 2/1/1 | web | D4-default-jitter | mix | CUBIC | bursty | 0.5 | 0.85 | 79 | 254 |
| M042 | 5 | 1005 | LEAF | 16 | 16 | web | D2-default | red | BBRv2 | cbr | 0.5 | 0.8 | 353 | 353 |
| M043 | 1 | 1001 | LEAF | 8 | 8 | tcp | D5-long-jitter | codel | Copa | cbr | 0.3 | 0.8 | 292 | 292 |
| M044 | 23 | 1023 | U4 | 4 | 1/1/1/1 | ramp | D2-default | codel | BBRv3 | onoff | 0.55 | 0.6 | 107 | 382 |
| M045 | 3 | 1003 | LEAF | 4 | 4 | persist | D3-mixed | pfifo50 | BBRv2 | cbr | 0.4 | 0.7 | 128 | 128 |
| M046 | 7 | 1007 | PAR3 | 20 | 10/6/4 | persist | D2-default | pie | CUBIC | cbr | 0.4 | 0.8 | 278 | 547 |
| M047 | 22 | 1022 | U4 | 20 | 8/6/4/2 | tcp | D4-default-jitter | red | BBRv3 | onoff | 0.5 | 0.85 | 415 | 1211 |
| M048 | 12 | 1012 | U3 | 20 | 8/8/4 | surge | D3-mixed | codel | Copa | mix | 0.5 | 0.7 | 498 | 1300 |
| M049 | 22 | 1022 | U4 | 20 | 8/6/4/2 | tcp | D4-default-jitter | red | CUBIC | bursty | 0.3 | 0.7 | 829 | 2435 |
| M050 | 25 | 1025 | U4 | 16 | 6/5/3/2 | surge | D1-short | pfifo100 | CUBIC | bursty | 0.5 | 0.6 | 463 | 1404 |
| M051 | 19 | 1019 | SPLIT2 | 12 | 6/6 | ramp | D3-mixed | red | Copa | mix | 0.5 | 0.7 | 302 | 605 |
| M052 | 20 | 1020 | SPLIT2 | 16 | 8/8 | persist | D4-default-jitter | codel | BBRv3 | cbr | 0.5 | 0.85 | 329 | 659 |
| M053 | 22 | 1022 | U4 | 20 | 8/6/4/2 | tcp | D4-default-jitter | red | Copa | cbr | 0.55 | 0.6 | 528 | 1496 |
| M054 | 9 | 1009 | PAR3 | 12 | 6/4/2 | web | D1-short | codel | Copa | onoff | 0.3 | 0.6 | 263 | 583 |
| M055 | 10 | 1010 | PAR3 | 16 | 8/5/3 | tcp | D3-mixed | mix | Copa | onoff | 0.5 | 0.8 | 198 | 359 |
| M056 | 13 | 1013 | U3 | 4 | 2/1/1 | web | D4-default-jitter | mix | Copa | cbr | 0.4 | 0.8 | 106 | 405 |
| M057 | 18 | 1018 | SPLIT2 | 4 | 2/2 | tcp | D1-short | pie | BBRv2 | bursty | 0.55 | 0.7 | 90 | 186 |
| M058 | 5 | 1005 | LEAF | 16 | 16 | web | D2-default | red | BBRv3 | bursty | 0.55 | 0.85 | 304 | 304 |
| M059 | 7 | 1007 | PAR3 | 20 | 10/6/4 | persist | D2-default | pie | Copa | onoff | 0.3 | 0.7 | 381 | 830 |
| M060 | 11 | 1011 | U3 | 8 | 3/3/2 | persist | D1-short | red | BBRv3 | cbr | 0.5 | 0.6 | 234 | 621 |
| M061 | 11 | 1011 | U3 | 8 | 3/3/2 | persist | D1-short | red | Copa | bursty | 0.55 | 0.7 | 180 | 475 |
| M062 | 24 | 1024 | U4 | 12 | 5/4/2/1 | persist | D5-long-jitter | mix | Copa | bursty | 0.5 | 0.85 | 246 | 710 |
| M063 | 1 | 1001 | LEAF | 8 | 8 | tcp | D5-long-jitter | codel | CUBIC | bursty | 0.4 | 0.85 | 218 | 218 |
| M064 | 4 | 1004 | LEAF | 12 | 12 | surge | D4-default-jitter | pie | BBRv2 | onoff | 0.5 | 0.7 | 303 | 303 |
| M065 | 13 | 1013 | U3 | 4 | 2/1/1 | web | D4-default-jitter | mix | BBRv2 | mix | 0.55 | 0.6 | 116 | 286 |
| M066 | 14 | 1014 | U3 | 12 | 5/5/2 | tcp | D2-default | pfifo50 | Copa | onoff | 0.5 | 0.6 | 357 | 904 |
| M067 | 17 | 1017 | SPLIT2 | 20 | 10/10 | web | D5-long-jitter | pfifo50 | CUBIC | onoff | 0.55 | 0.85 | 374 | 748 |
| M068 | 24 | 1024 | U4 | 12 | 5/4/2/1 | persist | D5-long-jitter | mix | CUBIC | mix | 0.55 | 0.6 | 323 | 965 |
| M069 | 16 | 1016 | SPLIT2 | 8 | 4/4 | surge | D2-default | mix | BBRv3 | cbr | 0.5 | 0.7 | 199 | 398 |
| M070 | 14 | 1014 | U3 | 12 | 5/5/2 | tcp | D2-default | pfifo100 | BBRv3 | mix | 0.4 | 0.85 | 307 | 815 |
| M071 | 13 | 1013 | U3 | 4 | 2/1/1 | web | D4-default-jitter | mix | BBRv3 | onoff | 0.3 | 0.7 | 167 | 463 |
| M072 | 25 | 1025 | U4 | 16 | 6/5/3/2 | surge | D1-short | pfifo50 | Copa | cbr | 0.4 | 0.85 | 411 | 1224 |
| M073 | 6 | 1006 | PAR3 | 8 | 4/2/2 | ramp | D4-default-jitter | pfifo100 | Copa | cbr | 0.4 | 0.6 | 132 | 313 |
| M074 | 10 | 1010 | PAR3 | 16 | 8/5/3 | tcp | D3-mixed | mix | BBRv2 | bursty | 0.3 | 0.6 | 455 | 777 |
| M075 | 9 | 1009 | PAR3 | 12 | 6/4/2 | web | D1-short | codel | CUBIC | cbr | 0.4 | 0.7 | 173 | 379 |
| M076 | 12 | 1012 | U3 | 20 | 8/8/4 | surge | D3-mixed | codel | CUBIC | onoff | 0.55 | 0.8 | 398 | 1009 |
| M077 | 9 | 1009 | PAR3 | 12 | 6/4/2 | web | D1-short | codel | BBRv3 | mix | 0.55 | 0.85 | 104 | 223 |
| M078 | 15 | 1015 | U3 | 16 | 7/6/3 | ramp | D5-long-jitter | pie | BBRv2 | bursty | 0.3 | 0.6 | 772 | 1997 |
| M079 | 16 | 1016 | SPLIT2 | 8 | 4/4 | surge | D2-default | mix | CUBIC | mix | 0.3 | 0.85 | 273 | 546 |
| M080 | 3 | 1003 | LEAF | 4 | 4 | persist | D3-mixed | pfifo50 | Copa | mix | 0.55 | 0.85 | 74 | 74 |
| M081 | 4 | 1004 | LEAF | 12 | 12 | surge | D4-default-jitter | pie | BBRv3 | cbr | 0.55 | 0.8 | 240 | 240 |
| M082 | 5 | 1005 | LEAF | 16 | 16 | web | D2-default | red | Copa | mix | 0.3 | 0.6 | 786 | 786 |
| M083 | 10 | 1010 | PAR3 | 16 | 8/5/3 | tcp | D3-mixed | mix | BBRv3 | mix | 0.4 | 0.7 | 261 | 495 |
| M084 | 20 | 1020 | SPLIT2 | 16 | 8/8 | persist | D4-default-jitter | codel | BBRv2 | onoff | 0.4 | 0.8 | 439 | 879 |
| M085 | 5 | 1005 | LEAF | 16 | 16 | web | D2-default | red | CUBIC | onoff | 0.4 | 0.7 | 494 | 494 |
| M086 | 21 | 1021 | U4 | 8 | 3/2/2/1 | web | D3-mixed | pie | BBRv2 | cbr | 0.55 | 0.7 | 182 | 611 |
| M087 | 11 | 1011 | U3 | 8 | 3/3/2 | persist | D1-short | red | BBRv2 | onoff | 0.4 | 0.85 | 210 | 567 |
| M088 | 8 | 1008 | PAR3 | 4 | 2/1/1 | surge | D5-long-jitter | red | BBRv2 | onoff | 0.4 | 0.6 | 91 | 211 |
| M089 | 21 | 1021 | U4 | 8 | 3/2/2/1 | web | D3-mixed | pie | Copa | mix | 0.4 | 0.85 | 207 | 667 |
| M090 | 3 | 1003 | LEAF | 4 | 4 | persist | D3-mixed | pfifo100 | BBRv3 | bursty | 0.5 | 0.8 | 92 | 92 |
| M091 | 6 | 1006 | PAR3 | 8 | 4/2/2 | ramp | D4-default-jitter | pfifo50 | BBRv3 | onoff | 0.3 | 0.85 | 175 | 290 |
| M092 | 23 | 1023 | U4 | 4 | 1/1/1/1 | ramp | D2-default | codel | CUBIC | bursty | 0.4 | 0.8 | 117 | 562 |
| M093 | 22 | 1022 | U4 | 20 | 8/6/4/2 | tcp | D4-default-jitter | red | BBRv2 | mix | 0.4 | 0.8 | 545 | 1577 |
| M094 | 10 | 1010 | PAR3 | 16 | 8/5/3 | tcp | D3-mixed | mix | CUBIC | cbr | 0.55 | 0.85 | 149 | 299 |
| M095 | 2 | 1002 | LEAF | 20 | 20 | ramp | D1-short | mix | BBRv2 | cbr | 0.55 | 0.85 | 372 | 372 |
| M096 | 19 | 1019 | SPLIT2 | 12 | 6/6 | ramp | D3-mixed | red | BBRv2 | cbr | 0.3 | 0.85 | 413 | 826 |
| M097 | 1 | 1001 | LEAF | 8 | 8 | tcp | D5-long-jitter | codel | BBRv2 | mix | 0.5 | 0.6 | 230 | 230 |
| M098 | 8 | 1008 | PAR3 | 4 | 2/1/1 | surge | D5-long-jitter | red | BBRv3 | cbr | 0.5 | 0.7 | 70 | 115 |
| M099 | 24 | 1024 | U4 | 12 | 5/4/2/1 | persist | D5-long-jitter | mix | BBRv3 | cbr | 0.4 | 0.8 | 324 | 888 |
| M100 | 19 | 1019 | SPLIT2 | 12 | 6/6 | ramp | D3-mixed | red | BBRv3 | bursty | 0.4 | 0.6 | 434 | 868 |

## Balance checks (main block)

Level counts:

| factor | counts |
|---|---|
| topology | LEAF: 20, PAR3: 20, SPLIT2: 20, U3: 20, U4: 20 |
| clients | 12: 20, 16: 20, 20: 20, 4: 20, 8: 20 |
| event | persist: 20, ramp: 20, surge: 20, tcp: 20, web: 20 |
| path profile | D1-short: 20, D2-default: 20, D3-mixed: 20, D4-default-jitter: 20, D5-long-jitter: 20 |
| AQM | codel: 20, mix: 20, pfifo: 20, pie: 20, red: 20 |
| CCA | BBRv2: 25, BBRv3: 25, CUBIC: 25, Copa: 25 |
| background | bursty: 25, cbr: 25, mix: 25, onoff: 25 |
| video share s | 0.3: 25, 0.4: 25, 0.5: 25, 0.55: 25 |
| calm load U | 0.6: 25, 0.7: 25, 0.8: 25, 0.85: 25 |

Pairs:
- **Exact:** 30 of 36 factor pairs. Every 5×5 pair has 4 runs per cell; every 5×4 pair has 5 runs per cell.
- **Not exact:** the remaining pairs, all among the 4-level factors:

| pair | runs per cell (min–max) | expected | max deviation |
|---|---|---|---|
| CCA × background | 6–7 | 6.25 | 0.75 |
| CCA × video share s | 6–7 | 6.25 | 0.75 |
| CCA × calm load U | 6–7 | 6.25 | 0.75 |
| background × video share s | 5–7 | 6.25 | 1.25 |
| background × calm load U | 5–7 | 6.25 | 1.25 |
| video share s × calm load U | 6–7 | 6.25 | 0.75 |

Paper wording this supports: "every level of every factor appears equally often; every pair of levels appears equally often except among the four 4-level factors, where cells deviate from the expected count by at most 1.25 runs (20 %)".

## FQ-CoDel block: 10 runs

Twins of 10 main pfifo runs: same seed, topology, clients, rates, event, path, CCA, background, s and U. Only the qdisc changes (fq_codel, kernel defaults, ECN off).
- Balance: topology, clients and event 2 each; CCA 3/2/2/3 (10 runs cannot split 4 ways exactly).
- Analysis: 10 matched differences against the pfifo twin.

| id | twin of | seed | topology | n | event | path | qdisc | CCA | bg | s | U |
|---|---|---|---|---|---|---|---|---|---|---|---|
| F01 | M023 | 1017 | SPLIT2 | 20 | web | D5-long-jitter | fq_codel (was pfifo50) | BBRv3 | bursty | 0.4 | 0.7 |
| F02 | M090 | 1003 | LEAF | 4 | persist | D3-mixed | fq_codel (was pfifo100) | BBRv3 | bursty | 0.5 | 0.8 |
| F03 | M020 | 1025 | U4 | 16 | surge | D1-short | fq_codel (was pfifo100) | BBRv3 | onoff | 0.3 | 0.8 |
| F04 | M032 | 1003 | LEAF | 4 | persist | D3-mixed | fq_codel (was pfifo100) | CUBIC | onoff | 0.3 | 0.6 |
| F05 | M025 | 1006 | PAR3 | 8 | ramp | D4-default-jitter | fq_codel (was pfifo100) | BBRv2 | mix | 0.55 | 0.8 |
| F06 | M004 | 1014 | U3 | 12 | tcp | D2-default | fq_codel (was pfifo50) | BBRv2 | bursty | 0.3 | 0.8 |
| F07 | M021 | 1014 | U3 | 12 | tcp | D2-default | fq_codel (was pfifo100) | CUBIC | cbr | 0.55 | 0.7 |
| F08 | M073 | 1006 | PAR3 | 8 | ramp | D4-default-jitter | fq_codel (was pfifo100) | Copa | cbr | 0.4 | 0.6 |
| F09 | M072 | 1025 | U4 | 16 | surge | D1-short | fq_codel (was pfifo50) | Copa | cbr | 0.4 | 0.85 |
| F10 | M026 | 1017 | SPLIT2 | 20 | web | D5-long-jitter | fq_codel (was pfifo100) | Copa | mix | 0.5 | 0.8 |

## Random loss block: 10 runs

Twins of main runs not used by the FQ block. Bernoulli loss on every client access link (both directions), at 1 %, one of the loss rates RFC 8868 §4.2 lists (0, 1, 5, 10, 20 %).
- **Balance:** each of the 5 AQMs gets one run at each loss level. Topology 1–3 per level, CCA 3/2/3/2.
- **Analysis:** matched against the loss-free twin. Measures: false alarms and false merges caused by loss that is not congestion.

| id | twin of | seed | topology | n | event | path | AQM | CCA | loss |
|---|---|---|---|---|---|---|---|---|---|
| L01 | M043 | 1001 | LEAF | 8 | tcp | D5-long-jitter | codel | Copa | 1.0 % |
| L02 | M007 | 1023 | U4 | 4 | ramp | D2-default | codel | Copa | 1.0 % |
| L03 | M071 | 1013 | U3 | 4 | web | D4-default-jitter | mix | BBRv3 | 1.0 % |
| L04 | M074 | 1010 | PAR3 | 16 | tcp | D3-mixed | mix | BBRv2 | 1.0 % |
| L05 | M031 | 1025 | U4 | 16 | surge | D1-short | pfifo50 | BBRv2 | 1.0 % |
| L06 | M067 | 1017 | SPLIT2 | 20 | web | D5-long-jitter | pfifo50 | CUBIC | 1.0 % |
| L07 | M037 | 1004 | LEAF | 12 | surge | D4-default-jitter | pie | CUBIC | 1.0 % |
| L08 | M089 | 1021 | U4 | 8 | web | D3-mixed | pie | Copa | 1.0 % |
| L09 | M060 | 1011 | U3 | 8 | persist | D1-short | red | BBRv3 | 1.0 % |
| L10 | M096 | 1019 | SPLIT2 | 12 | ramp | D3-mixed | red | BBRv2 | 1.0 % |

## ABR block: 12 runs

Twins of 12 main runs (none of them a FQ-CoDel or loss twin) with basic bitrate adaptation on; everything else, seed included, is the same. Each twin pair isolates the ABR effect.
- **Balance:** CCA and background 3 each. Every level of topology, clients, event and AQM has 2 runs, except one level of each with 4 (U4, 12 clients, persist, mix): 12 runs cannot split 5 levels evenly.
- **ABR rule:** the client's drawn rate is the ladder top; the sender steps over {1, 0.75, 0.5, 0.25} × top at GOP boundaries, with the 500 ms sender queue. Not in the code yet.
- **Counts:** {'cc': {'BBRv2': 3, 'BBRv3': 3, 'CUBIC': 3, 'Copa': 3}, 'topo': {'SPLIT2': 2, 'LEAF': 2, 'U3': 2, 'PAR3': 2, 'U4': 4}, 'n': {'8': 2, '4': 2, '20': 2, '12': 4, '16': 2}, 'event': {'surge': 2, 'persist': 4, 'web': 2, 'tcp': 2, 'ramp': 2}, 'aqm': {'mix': 4, 'pfifo': 2, 'codel': 2, 'pie': 2, 'red': 2}, 'bg': {'onoff': 3, 'cbr': 3, 'mix': 3, 'bursty': 3}}

| id | twin of | seed | topology | n | event | path | AQM | CCA | bg | s | U |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A01 | M003 | 1016 | SPLIT2 | 8 | surge | D2-default | mix | BBRv2 | onoff | 0.4 | 0.6 |
| A02 | M045 | 1003 | LEAF | 4 | persist | D3-mixed | pfifo50 | BBRv2 | cbr | 0.4 | 0.7 |
| A03 | M065 | 1013 | U3 | 4 | web | D4-default-jitter | mix | BBRv2 | mix | 0.55 | 0.6 |
| A04 | M014 | 1001 | LEAF | 8 | tcp | D5-long-jitter | codel | BBRv3 | onoff | 0.55 | 0.7 |
| A05 | M029 | 1007 | PAR3 | 20 | persist | D2-default | pie | BBRv3 | mix | 0.55 | 0.6 |
| A06 | M099 | 1024 | U4 | 12 | persist | D5-long-jitter | mix | BBRv3 | cbr | 0.4 | 0.8 |
| A07 | M049 | 1022 | U4 | 20 | tcp | D4-default-jitter | red | CUBIC | bursty | 0.3 | 0.7 |
| A08 | M050 | 1025 | U4 | 16 | surge | D1-short | pfifo100 | CUBIC | bursty | 0.5 | 0.6 |
| A09 | M075 | 1009 | PAR3 | 12 | web | D1-short | codel | CUBIC | cbr | 0.4 | 0.7 |
| A10 | M008 | 1015 | U3 | 16 | ramp | D5-long-jitter | pie | Copa | onoff | 0.5 | 0.8 |
| A11 | M051 | 1019 | SPLIT2 | 12 | ramp | D3-mixed | red | Copa | mix | 0.5 | 0.7 |
| A12 | M062 | 1024 | U4 | 12 | persist | D5-long-jitter | mix | Copa | bursty | 0.5 | 0.85 |

## Join block: 5 runs

Join and churn events were weak spots: earlier onset recall was close to 0 and grouping exact was 0–0.25. They are tested in their own small block, not mixed into the main ANOVA. Each run uses a different topology, CCA and AQM:

| id | scenario | topology | n | leaves | CCA | AQM | path | bg | s | U | max link | sum cap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| J01 | sjoin: viewers join one bottleneck (ASV ramp 15 s up / 15 s hold / 10 s down) | LEAF | 12 | 12 | BBRv3 | pfifo50 | D2-default | cbr | 0.3 | 0.7 | 506 | 506 |
| J02 | hjoin: viewers join, events on X, Y and root | U3 | 16 | 7/6/3 | BBRv2 | codel | D3-mixed | onoff | 0.5 | 0.8 | 353 | 914 |
| J03 | hjoin down to the deepest leaf L4, then Y and root | U4 | 20 | 8/6/4/2 | Copa | pie | D4-default-jitter | mix | 0.5 | 0.6 | 584 | 1645 |
| J04 | hchurn: per leaf one client stays, one joins at 80 s, one leaves at 300 s, one leaves at 200 s; a fifth client, if the leaf has one, joins at 400 s (nobody comes back since 2026-12-25) | SPLIT2 | 8 | 4/4 | CUBIC | red | D1-short | bursty | 0.55 | 0.85 | 145 | 291 |
| J05 | hchurn on parallel leaves (negative: no shared bottleneck); 20 clients so every leaf holds the 4 churn roles | PAR3 | 20 | 10/6/4 | BBRv3 | mix | D5-long-jitter | cbr | 0.4 | 0.8 | 286 | 547 |

Sizing:
- **sjoin / hjoin:** joining viewers are one aggregate synchronized-video UDP source (ASV), as in the existing scenarios. It ramps to (u − U)·C on the target link, with u ∈ {1.05, 1.15} alternating over events (v4 H-JOIN rule). Links are sized on the real clients only.
- **hchurn:** real clients join and leave. Links are sized on every client that appears during the run.

Client rates are drawn as in the main block (seed 9001), and the capacity floor is applied. No link needed lifting, and the largest flow share is 0.25.

J03 runs at s 0.5 / U 0.6: its U4 tree with 20 clients would need 2742 Mb/s of summed capacity at s 0.3, above the 2500 Mb/s cap. The join block is outside the balanced design, so its s / U are chosen per run; together they still cover every s level (J01 0.3, J05 0.4, J02 / J03 0.5, J04 0.55).



## Simulation: 18 runs

ns-3.48 + picoquic. Only `bbr` (BBRv3-like) and `cubic` are available: no BBRv2, no Copa. Surge events only. Client rates uniform 0.2–1.0 Mb/s (stratified as in emulation); today's sim uses fixed 500 / 1000 kb/s alternating, so the rate draw needs code.

| id | purpose | n | layout | AQM | CCA |
|---|---|---|---|---|---|
| S01 | bridge: same layout as a small emulation run | 16 | LEAF (one bottleneck) | pfifo | bbr |
| S02 | bridge | 12 | 2-level equal | CoDel | cubic |
| S03 | bridge | 20 | 3-level unbalanced (T3L-like) | pfifo | bbr |
| S04 | scale | 100 | 2-level equal (L10) | pfifo | bbr |
| S05 | scale | 100 | 2-level uneven | pfifo | cubic |
| S06 | scale | 100 | 3-level unbalanced (T3L) | pfifo | bbr |
| S07 | scale | 300 | 2-level equal (L50) | pfifo | cubic |
| S08 | scale | 300 | 2-level uneven | pfifo | bbr |
| S09 | scale | 300 | 3-level unbalanced (T3L scaled) | pfifo | cubic |
| S10 | scale | 1000 | 2-level equal (L50) | pfifo | bbr |
| S11 | scale | 1000 | 2-level uneven | pfifo | cubic |
| S12 | scale | 1000 | 3-level unbalanced (T3L scaled) | pfifo | bbr |
| S13 | AQM | 100 | L10 | CoDel | cubic |
| S14 | AQM | 100 | uneven | CoDel | bbr |
| S15 | AQM | 100 | T3L | CoDel | cubic |
| S16 | AQM | 300 | L50 | CoDel | bbr |
| S17 | AQM | 300 | uneven | CoDel | cubic |
| S18 | AQM | 300 | T3L scaled | CoDel | bbr |

CCA bbr 9 / cubic 9; pfifo 11 / CoDel 7. T3L exists only as 10 leaves × 10 clients, so S03, S09, S12 and S18 need the layout generalised. The bridge runs S01–S03 must agree in direction with emulation before S04–S18 start. As in v2, read only grouping from the simulation, not detection delay or false-alarm rates.

## Capacity and host limits

| quantity over the 100 main runs | p50 | p90 | max |
|---|---|---|---|
| largest shaped link, Mb/s | 278 | 585 | 981 |
| sum of shaped-link capacities, Mb/s | 562 | 1335 | 2435 |

- **Caps in the code:** 1000 Mb/s per shaped link, 2500 Mb/s summed (`experiments/k8/k8_suite.py`). Unshaped links run at 10 Gb/s.
- **HTB burst** grows with the link rate (0.25 ms of traffic), so high rates are not under-shaped.
- **Flow share:** no flow takes more than 15 % of a bottleneck it crosses (25 % at s ≥ 0.5). The capacity floor guarantees it.
- **Disk:** the runner warns below 50 GB and does not start a run below 20 GB.
- **PIE and CoDel limit:** 150 ms of the link rate, at least 1000 packets (since 2026-12-25; before, the kernel's fixed 1000 packets filled up on fast links).

## Not implemented

| Item | Needed by |
|---|---|
| ABR with ladder steps (top = drawn rate) | 12 ABR designs |
| Simulation: client rates ≤ 1 Mb/s, T3L layout at 20 / 300 / 1000 clients | S03, S09, S12, S18 |

## Analysis plan

- **Main block:** run-level ANOVA on main effects, with L25 row as a block. CCA is compared on the averages of 25 runs each; background, s and U differ within a row and must be in the model.
- **Contrasts:** clients is 5 levels, so report linear and quadratic contrasts. Topology depth: LEAF → SPLIT2 → U3 → U4, with PAR3 as the negative control.
- **Interactions:** CCA × every 5-level factor is clean. Others are screening only.
- **Detectable effect at 5 % / 80 %:** about 0.9σ for 5-level factors (20 per level), 0.8σ for 4-level (25 per level). The large earlier effects (fq_codel, PIE onset, event family, jitter) are bigger than this.
- **Grouping tables:** standing format (multi-leaf vs single-leaf split, trivial baselines, FlowBot and strict exact columns).
- **Side blocks:** FQ-CoDel, loss and join are reported as their own tables, never pooled with the main block.

## Risks

- **500 ms sender queue with a 1 s GOP:** an overflow drops the rest of the GOP. Log drop times per flow.
- **Copa and CUBIC with ABR:** Copa's rate oscillation and CUBIC's loss sawtooth may make ABR switch often; log switches.
- **mix on LEAF is effectively PIE** (4 runs); analyse mix both with and without LEAF.
- **Lifted leaf links:** in small leaves the actual calm load U is below plan; report measured values.
- **Single-client leaves:** in U3 / U4 / PAR3 at n = 4, and at some n = 8 cells, leaf-level grouping is undefined. Only internal-link groups and false merges are measured there.
