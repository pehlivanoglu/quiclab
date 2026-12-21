"""Hand-entered facts for S1, each with its source (file:line). SPEC = the purpose is written in the source; GUESS = the source
gives the scenario only and the purpose is my reading. Nothing here is computed.

Sources:
  V3  = reports/v3-suite/spec.md            V4 = reports/v4-suite/spec.md
  PN  = docs/paper-notes-ground-truth.md    K5 = scripts/k5_suite.py (docstring)
  AC  = reports/paper-v1-2026-11-26/A-campaign.md
  UN26 = user note 2026-11-26 18:00 (pasted into the analysis chat; not on disk), UN27 = user note 2026-11-27 00:25
"""

# type -> (family, purpose, source, stimulus timing as planned, modelled on)
TYPES = {
    "calm": ("calm", "GUESS: false alarms and calm statistics with no stimulus, per topology and operating point. The spec gives the type "
             "only; the v3 reason is to make the stream share s and the load U explicit per link (SPEC V3:9).", "V3:187; V3:9",
             "no stimulus", ""),
    "sburst": ("sburst (surge on one bottleneck)", "GUESS: detector precision / recall / delay on one shared bottleneck under step load "
               "surges (u 1.05 / 1.15 / 1.3 x d 2 / 5 / 10 s). SPEC: the reference cell every microbenchmark changes one thing "
               "against (V3:252; V4:203).", "V3:169,188; V3:252", "one link; 18 surges (u3 x d3, each twice), shuffled, gaps U(10, 15) s", ""),
    "sramp": ("ramp", "GUESS: as S-BURST with a 5 s linear ramp instead of a step (slow onset).", "V3:170,189",
              "one link; 9 ramps (u3, each three times)", ""),
    "stcp": ("TCP cross traffic", "SPEC reason: congestion by load increase, including TCP flows (V3:11). GUESS: does congestion "
             "made by 2 / 4 greedy TCP flows (CUBIC, BBR) look like a UDP surge to the detector.", "V3:171,190; V3:11",
             "one link; 16 events (cc x n x d 5 / 10 s, each twice)", ""),
    "sjoin": ("join (viewers joining)", "SPEC reason: congestion by viewers joining (V3:11). GUESS: a slow load rise by an aggregate "
              "synchronized-video source (15 s ramp).", "V3:172,191; V3:11", "one link; 4 joins (u 1.05 / 1.15, each twice)", ""),
    "hhier": ("hhier (two-level hierarchy)", "GUESS: grouping of two leaves under a shared up link, with single targets (up, a, b) and "
              "combined cells (a+b at once, b 0.5 s / 2 s later, a+up at once). SPEC: ECG / h3 results for the H-* blocks (V3:284).",
              "V3:192; V3:284; V4:110", "51 events shuffled: 27 single-target + 24 combined (a+b together, 0.5 s apart, 2 s apart, a+up)", ""),
    "hdepth": ("hdepth (three-level tree)", "GUESS: grouping on a three-level tree (root, two mids, four leaves), incl. A+C together.",
               "V3:193; V3:284", "48 events shuffled: single targets A-D, X, Y, root, and A+C together", ""),
    "hindep": ("hindep (independent timing)", "GUESS: grouping when up, a and b congest at independent random times (overlaps allowed).",
               "V3:194; V4:111", "independent per link: exponential gaps mean 15 s (min 5 s), u and d uniform from the grids", ""),
    "huneven": ("huneven (uneven leaf sizes)", "GUESS: grouping with leaves of 2, 5 and 9 clients behind an unshaped up link, "
                "independent timing.", "V3:195; V4:112", "independent per leaf, as H-INDEP", ""),
    "amixed": ("amixed (shared + private congestion)", "GUESS: shared surges on main mixed with private capacity drops on each "
               "client's access link; one client joins at 60 s.", "V3:196", "9 shared surges + 12 private capdrops (u 1.3), shuffled", ""),
    "llong": ("long events", "GUESS: long surges (10 / 30 s) on up, a, b.", "V3:197", "12 events, one target at a time", ""),
    "llong2": ("long events", "GUESS: long surges (10 / 30 s), each twice, on the low-rendition hierarchy.", "V4:113",
               "24 events, one target at a time", ""),
    "rrev": ("reverse path", "GUESS: congestion on the ACK path (revburst) next to forward surges: false alarms from reverse-path "
             "delay.", "V3:174,198", "9 forward surges + 9 revbursts, shuffled", ""),
    "rrevasym": ("reverse path", "GUESS: R-REV with asymmetric forward / reverse delays.", "V4:138", "as R-REV", ""),
    "nloss": ("random loss", "GUESS: random (non-congestive) loss 0.5 / 1 / 2 % on one client's access link at a time: false alarms "
              "from loss.", "V3:175,199", "9 loss windows of 10 s, one client at a time", ""),
    "sstress": ("stress (u 2.0, very short events)", "GUESS: overload beyond the grid (u 2.0) and very short events (0.2 / 0.5 s).",
                "V3:200,264", "16 surges on one link", ""),
    "ssparse": ("sparse events", "GUESS: surges far apart (gaps 45-75 s).", "V3:201,269", "9 surges, gaps U(45, 75) s", ""),
    "gsize2": ("gsize (group size)", "SPEC: miss rate, false inclusion, split onset waves and leaf F1 against group size (V4:11; V4:227).",
               "V4:115,227", "27 single-target surges on up, a, b", ""),
    "ppar": ("parallel leaves", "GUESS: parallel leaves with no shared bottleneck and independent timing (FlowBot-style topology, "
             "PN:340).", "V4:116,195", "independent per leaf, as H-INDEP", "FlowBot-style topology (PN:340)"),
    "fbload": ("fb* (FlowBot)", "SPEC: whether and when the leaves are grouped inside the first persistent episode, and after 2, 3, "
               "4 episodes (V4:228); level per episode 1.0-2.5.", "V4:117,228", "all four leaves at once: 12 persist episodes of 30 s, "
               "30 s calm between", "FlowBot (V4:12)"),
    "fbcross": ("fb* (FlowBot) / share s", "SPEC as FB-LOAD (V4:228), at cross-traffic ratio 0.2-0.8 (s 0.8 / 0.6 / 0.4 / 0.2).",
                "V4:118,228", "all four leaves at once: 8 episodes of 30 s, 30 s calm", "FlowBot (V4:12)"),
    "fblag": ("fb* (FlowBot) / RTT", "SPEC as FB-LOAD (V4:228), two clients per leaf at 10 ms and two at U(50, 210) ms one way.",
              "V4:119,228", "all four leaves at once: 8 episodes of 30 s", "FlowBot (V4:12)"),
    "fbscale": ("fb* (FlowBot) / scale", "SPEC as FB-LOAD (V4:228), with 2 or 6 leaves, or 4 leaves of 8 clients.", "V4:120,228",
                "all leaves at once: 8 episodes of 30 s", "FlowBot (V4:12)"),
    "fbcold": ("fb* (FlowBot) cold start", "SPEC: grouping inside the first episode when the overload is already on at the start "
               "(V4:228; FlowBot's run setup V4:102).", "V4:102,121,228", "all four leaves at once from t = 0, one episode, 45 s run",
               "FlowBot run setup (V4:102)"),
    "hycombo": ("hayes (every pair shares a link)", "SPEC: per-link true-set F1 and how many of the seven link sets each method holds "
                "(V4:229).", "V4:71-82,122,229", "28 surges (variant cap: capdrops), each of the 7 links in turn, shuffled",
                "Hayes et al., LCN 2014, Fig. 4 (V4:71)"),
    "hytb": ("teacup replication", "GUESS: replication of the TEACUP testbed (two access links and a shared link, 100 ms RTT, pfifo "
             "0.5 / 1 / 2 BDP, BG-ONOFF; variant rev). The spec has no per-block question for HY-TB.", "V4:84-85,123,197",
             "24 surges on a, b, up, one at a time", "Hayes et al., ToN 2020, Fig. 1 (V4:84)"),
    "sbnsb": ("sbnsb (shared vs not shared)", "SPEC: SB should give one group of eight and NSB two groups of four; pair precision in "
              "NSB (V4:230).", "V4:124,230", "18 surges, same plan and seed in both; in NSB every surge hits both leaves at once",
              "MPTCP-SBD style pair (PN:344)"),
    "hshift": ("hshift (shifting bottleneck)", "SPEC: per phase the group each client is reported in, and how long after a phase "
               "change the output follows (V4:231).", "V4:125,231", "phases of 60 s, one target per phase (a, up, b, a+b, ...)", ""),
    "spersist": ("persistent overload", "SPEC: grouping inside the first persistent episode and after 2-4 episodes (V4:228).",
                 "V4:99,126,228", "one link: persist 30 / 60 / 120 s x u 1.1 / 1.3, 30 s calm between", ""),
    "hchurn": ("churn (join / leave)", "SPEC: the groups of a client after it left, time for a joining or returning client to be "
               "grouped, what the missing forgetting costs (V4:232).", "V4:127,232", "H-INDEPL timing; clients join / leave / rejoin", ""),
    "hconc": ("hconc (share of concurrent events)", "SPEC: leaf F1 and the number of union groups against the share f of events "
              "that hit both leaves at the same instant (V4:233).", "V4:128,233", "40 surges; a share f in {0, 0.25, 0.5, 1} hits "
              "both leaves at the same instant, the rest one leaf", ""),
    "hsparse": ("sparse mild events (hierarchy)", "SPEC reason: sparse mild events (V4:13). No per-block question.", "V4:129; V4:13",
                "12 mild surges, gaps U(45, 75) s, one target at a time", ""),
    "hjoin": ("join (hierarchy)", "GUESS: viewer-join congestion on a, b and up of the hierarchy. No per-block question.", "V4:130",
              "12 joins of 40 s, one target at a time", ""),
    "negcalm": ("negatives", "SPEC: every group declared counts as false (V4:234).", "V4:131,234", "no stimulus", ""),
    "negpriv": ("negatives", "SPEC: as NEG-CALM (V4:234), with private access capacity drops only.", "V4:132,234",
                "24 private capdrops, one client at a time", ""),
    "neglossh": ("negatives / random loss", "SPEC: as NEG-CALM (V4:234), with random loss on single clients.", "V4:133,234",
                 "loss windows, one client at a time", ""),
    "sshort": ("short TCP flows", "GUESS: overload made of salvos of short CUBIC flows (our own stimulus, not from an RFC, PN:347).",
               "V4:100,134; PN:347", "one link; salvos for d = 10 s, u3, each three times", ""),
    "sshortrfc": ("short TCP flows (RFC model)", "SPEC: do light, bursty TCP arrivals cause false alarms or spurious groups; scored "
                  "like CALM (PN:349-353).", "PN:349", "10 short flows on and off for the whole run, no overload", "RFC 8867 s5.7 / RFC 8868 s5.1 (PN:349)"),
    "spause": ("pause (client stops receiving)", "GUESS: a client paused for 5 / 20 s with no load change: false alarms or group "
               "changes caused by a pause.", "V4:101,135", "S-BURST plan + 6 pauses (one during a surge)", ""),
    "sdense": ("dense events", "GUESS: 60 short surges with gaps of 2-4 s.", "V4:136", "one link; 60 surges of 2 s, gaps U(2, 4) s", ""),
    "smild": ("mild on/off overload", "SPEC reason: sparse mild events (V4:13); on/off overload as in the old K2 campaign.",
              "V4:137; V4:13", "one link; on U(1, 4) s (15 %: U(10, 20) s), off U(5, 20) s", "the earlier K2 on/off law (own)"),
    "dclean": ("background start", "SPEC: detector recall and delay before and after the background load starts (V4:235).",
               "V4:139,235", "no background for 60 s, background from 60 s, S-BURST plan from 90 s", ""),
}

# (campaign, block) -> (family override or None, purpose, source); used before TYPES
BLOCKS = {
    ("v3", "G1"): ("gate", "SPEC: load, share, keyframe peak, health (gate run).", "V3:211"),
    ("v3", "G2"): ("gate", "SPEC: load, share, keyframe peak, health per topology (gate run).", "V3:212"),
    ("v3", "G3"): ("gate", "SPEC: stimulus sizing, truth windows, health under surge (gate run).", "V3:213"),
    ("v3", "C1a"): ("calm / share s / load U", "GUESS: calm statistics and false alarms at the nine (s, U) rows of T-BASE "
                    "(s 0.10 / 0.30 / 0.65 x U 0.50 / 0.70 / 0.85, plus legacy).", "V3:110-120,231"),
    ("v3", "C3a"): ("share s", "GUESS: effect of the stream share (s 0.10 and 0.65 at U 0.70) on detection.", "V3:234"),
    ("v3", "C3b"): ("legacy setup", "GUESS: link to the setup of the earlier campaigns (no background, pfifo 100 packets).", "V3:120,235"),
    ("v3", "C8"): ("hhier / share s", "GUESS: H-HIER at s 0.65.", "V3:240"),
    ("v3", "M1"): ("queue depth", "SPEC: one change relative to C2 (V3:252): pfifo depth 100 / 300 ms. GUESS: effect of a deeper queue.", "V3:256"),
    ("v3", "M2"): ("capacity drop", "SPEC: one change relative to C2 (V3:252): capacity drop instead of surge.", "V3:257"),
    ("v3", "M3"): ("background mode", "SPEC: one change relative to C2 (V3:252): background BG-BURSTY, BG-MIX.", "V3:258"),
    ("v3", "M4"): ("RTT", "SPEC: one change relative to C2 (V3:252): all delays x0.5, x4, wide set.", "V3:259"),
    ("v3", "M5"): ("frame rate", "SPEC: one change relative to C2 (V3:252): 15 / 60 fps.", "V3:260"),
    ("v3", "M6"): ("keyframe phases", "SPEC: one change relative to C2 (V3:252): staggered keyframe phases, S-BURST and CALM.", "V3:261"),
    ("v3", "M7"): ("hhier no shared up (noroot)", "SPEC: H-HIER with the up link unshaped (V3:262). GUESS: grouping of two leaves "
                   "without a shared bottleneck.", "V3:139,262"),
    ("v3", "M8"): ("mixed queue types (mixab)", "SPEC: H-HIER with a pfifo, b fq_codel (V3:140,263).", "V3:140,263"),
    ("v3", "M9"): (None, "SPEC: S-STRESS microbenchmark (V3:264).", "V3:200,264"),
    ("v3", "M10"): ("I/P ratio", "SPEC: one change relative to C2 (V3:252): I/P size ratio 2 / 8.", "V3:265"),
    ("v3", "M11"): ("bitrate", "SPEC: one change relative to C2 (V3:252): bitrate sets 4x1000, 4x8000, 1000-12000 at s 0.65.", "V3:266"),
    ("v3", "M12"): ("jitter", "SPEC: one change relative to C2 (V3:252): access jitter 10 ms forward / reverse.", "V3:267"),
    ("v3", "M13"): ("congestion controller (Copa)", "SPEC: one change relative to C2 (V3:252): sender CC Copa.", "V3:268"),
    ("v3", "M14"): (None, "SPEC: S-SPARSE microbenchmark (V3:269).", "V3:201,269"),
    ("K1", "A1"): ("calm", "SPEC reason: DEF (s 0.30, U 0.50) is the new default (V4:9). GUESS: calm false alarms at DEF on five topologies.", "V4:151; V4:9"),
    ("K1", "A2"): (None, "SPEC reason: DEF default (V4:9). GUESS: S-BURST at DEF on six queue types, 5 seeds (detector main row).", "V4:152; V4:9"),
    ("K1", "A3"): (None, "SPEC reason: DEF default (V4:9); S-RAMP / S-TCP / S-JOIN at DEF.", "V4:153"),
    ("K1", "A4"): (None, "SPEC reason: five seeds on the core grouping blocks at DEF (V4:10).", "V4:154; V4:10"),
    ("K1", "A5"): (None, "SPEC reason: five seeds on the core grouping blocks at DEF (V4:10).", "V4:155; V4:10"),
    ("K1", "A6"): (None, "SPEC reason: five seeds on the core grouping blocks at DEF (V4:10).", "V4:156; V4:10"),
    ("K1", "A7"): (None, "SPEC reason: five seeds on the core grouping blocks at DEF (V4:10).", "V4:157; V4:10"),
    ("K1", "A8"): (None, "SPEC reason: five seeds on the core grouping blocks at DEF (V4:10).", "V4:158; V4:10"),
    ("K1", "A9"): (None, "SPEC reason: DEF default (V4:9); N-LOSS and R-REV at DEF.", "V4:159"),
    ("K1", "G1"): ("gsize (group size)", "SPEC: miss rate, false inclusion, split onset waves and leaf F1 against group size (V4:11; V4:227).", "V4:58-65,160,227"),
    ("K1", "G2"): ("gsize (group size)", "SPEC: as G1, two leaves of n under a shared up (V4:227).", "V4:69,161,227"),
    ("K1", "G3"): ("gsize / RTT spread", "SPEC: onset waves split against group size and RTT spread (V4:227); n 16, base RTT 20-200 ms.", "V4:67,162,227"),
    ("K2", "X1"): (None, "SPEC: top-up to five seeds on the key v3 blocks at EXT (V4:10).", "V4:168; V4:10"),
    ("K2", "X2"): (None, "SPEC: top-up to five seeds on the key v3 blocks at EXT (V4:10).", "V4:169; V4:10"),
    ("K2", "X3"): (None, "SPEC: top-up to five seeds on the key v3 blocks at EXT (V4:10).", "V4:170; V4:10"),
    ("K2", "X4"): ("hhier / bridge", "SPEC: H-HIERL at EXT, bridge to the low rendition set (V4:171).", "V4:171"),
    ("K2", "X5"): ("share s / load U", "SPEC: high stream share points HS50 / HS70 (V4:9, V4:172).", "V4:26-27,172"),
    ("K2", "X6"): ("hhier / share s", "SPEC: H-HIERL at HS50 (V4:173).", "V4:173"),
    ("K2", "N6"): ("background mode (hierarchy)", "SPEC reason: other background modes in a hierarchy (V4:13).", "V4:179; V4:13"),
    ("K2", "T1"): (None, "SPEC: detector recall and delay before and after the load starts (V4:235).", "V4:182,235"),
    ("K2", "T2"): ("jitter", "SPEC: detector delay against jitter level, p50 / p90 (V4:235); forward access jitter 2 / 5 / 10 ms.", "V4:183,235"),
    ("K3", "L10"): ("background mode (BG-ONOFF)", "GUESS: H-HIERL under the on/off background of Rubenstein et al. (V4:91).", "V4:91,199"),
    ("K3", "C1"): ("congestion controller (Copa)", "SPEC: everything of items 2 and 3 for Copa next to the same cells with BBR (V4:236).", "V4:201,236"),
    ("K3", "I1"): ("I/P ratio", "SPEC: keyframe queue peak, detector and grouping against the I/P ratio (V4:237).", "V4:202,237"),
    ("K3", "M"): (None, "SPEC: all v3 microbenchmarks M1-M12 and M14 again at DEF, relative to A2 (V4:14, V4:203).", "V4:203; V4:14"),
    ("K5", "S1"): ("sender queue", "SPEC: sender policy and CC-driven adaptation (K5:1): sender queue 600 / 3000 / unlimited, BBR and "
                   "Copa (K5:15). Why: a live sender does not send stale video (PN:372).", "K5:15; PN:367-372"),
    ("K5", "S2"): ("congestion controller (Copa)", "SPEC: missing Copa reference cells, PIE and RED (K5:16).", "K5:16"),
    ("K5", "A1"): ("adaptation", "SPEC: sender rate adaptation on, sender queue 1000 / 3000 (K5:17).", "K5:17; PN:367"),
    ("K5", "P1"): ("sender queue / adaptation (persistent)", "SPEC: adaptation off / on, queue 1000 / 3000, S-PERSIST (K5:18).", "K5:18"),
    ("K5", "G1"): ("adaptation (hierarchy)", "SPEC: adaptation on, H-HIERL (K5:19).", "K5:19"),
    ("K5", "G2"): ("sender policy reference cells", "SPEC: missing reference cells, H-HIERL (K5:20).", "K5:20"),
    ("K5", "G3"): ("sender queue (hierarchy)", "SPEC: sender queue 3000 ms, H-HIERL (K5:21).", "K5:21"),
    ("K6", "E1"): ("GOP", "SPEC: GOP 500 / 2000 ms on a single bottleneck (UN26 E1; AC:39). GUESS from AC:16-23: F3's 1 s window "
                   "holds two GOPs at 500 and half a GOP at 2000; how often keyframes come changes.", "UN26 E1; AC:16-23,39"),
    ("K6", "E2"): ("GOP (hierarchy)", "SPEC: GOP 500 / 2000 ms in one grouping scenario (UN26 E2; AC:45).", "UN26 E2; AC:45"),
    ("K6", "E3"): ("queue coverage (grouping)", "SPEC: queue coverage of the grouping runs: CoDel for hconc and gsize2, fq_codel "
                   "for huneven and hconc, which had none (UN26 E3; user note 2026-11-26 23:55; AC:51).", "UN26 E3; AC:51"),
    ("K6", "E4"): ("chain (routers in series)", "SPEC: several routers in series on the path, only one congested: first, middle or "
                   "last (UN26 E4; UN27; AC:66).", "UN26 E4; UN27; AC:66"),
}

# topology -> (paper name, one-line sketch, access links)
TOPO = {
    "base": ("T-BASE", "pub - router -[main]- switch - 4 clients", "unshaped, delay only"),
    "access": ("T-ACCESS", "T-BASE + one access router per client (25 Mb/s each, capdrop target)", "shaped 25 Mb/s per client"),
    "split4": ("T-SPLIT4", "pub - r1 -[up]- r2 -[a]/[b]- 2 x 4 clients", "unshaped, delay only"),
    "split4l": ("T-SPLIT4L", "T-SPLIT4 with the low rendition set", "unshaped, delay only"),
    "tree16": ("T-TREE16", "pub - rr -[root]- r0 -[X]/[Y]- r1/r2 -[A,B]/[C,D]- 4 x 4 clients", "unshaped, delay only"),
    "uneven": ("T-UNEVEN", "pub - r1 -(unshaped)- r2 -[A]/[B]/[C]- 2 / 5 / 9 clients", "unshaped, delay only"),
    "unevenl": ("T-UNEVENL", "T-UNEVEN with the low rendition set", "unshaped, delay only"),
    "rev": ("T-REV", "T-BASE with r0 in front, reverse (ACK) path r1->r0 at 10 Mb/s", "unshaped, delay only"),
    "par": ("T-PARk", "pub - r1 -(unshaped)- r2 -[leaf 1..k]- k x 4 clients (no shared bottleneck)", "unshaped, delay only"),
    "leaf": ("T-LEAFn", "T-BASE shape, one leaf of n identical 500 kb/s clients", "unshaped, delay only"),
    "leaf16w": ("T-LEAF16W", "T-LEAFn, n 16, base RTT 20-200 ms", "unshaped, wide delays"),
    "splitn": ("T-SPLITn", "T-SPLIT4 shape, two leaves of n clients", "unshaped, delay only"),
    "hayes": ("T-HAYES", "4 stages of parallel links R0..R4; every pair of 4 groups shares one link in turn (7 links)", "unshaped, delay only"),
    "teacup": ("T-TEACUP", "T-SPLIT4L shape, 100 ms RTT, up = 2.5 x leaf", "unshaped, 100 ms base RTT"),
    "chain3": ("T-CHAIN3", "pub - r1 - r2 - r3 - switch - 4 clients, one of the 3 hops shaped", "unshaped, delay only"),
    "sb": ("SB (of SB-NSB)", "the 8 clients of T-PAR2 behind one shared link", "unshaped, delay only"),
}

HELD_OUT = [  # scripts/v4_suite.py:802-808 (prepared, never run); v3 version scripts/v3_suite.py:889-895
    ("HO-N1", "hindep", "split4l", "pfifo, pie, fq_codel"), ("HO-N2", "huneven", "unevenl", "pfifo, pie, fq_codel"),
    ("HO-N3", "n3cross (tcp or surge, independent timing on up, a, b)", "split4l", "pfifo, fq_codel"),
    ("HO-N4", "n4trace (cellular trace replay on every access link + shared surges)", "access", "pfifo, fq_codel"),
    ("HO-N5", "n5churn (clients alternate on / off)", "largel (low set twice)", "pfifo, fq_codel"),
]
