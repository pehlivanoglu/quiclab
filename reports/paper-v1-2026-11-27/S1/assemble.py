#!/usr/bin/env python3
"""Assemble ../S1-scenarios.md from the hand-written parts below and S1/tables.md (s1tables.py). Part 3 class counts measured
from S1/cells.json; the class of each family is my proposal (P)."""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
C = json.load(open(HERE / "cells.json"))
camp = [c for c in C if c["status"] == "campaign"]

CLASSES = [  # (class, sentence, main table?, families)
    ("1. No congestion (false-alarm controls)",
     "Calm links, private-only impairments and light TCP arrivals: does the detector stay quiet, and does the grouping declare no group?",
     "main: one row per queue type (CALM at DEF, NEG-*, S-SHORT-RFC); the rest in the appendix",
     ["calm", "calm / share s / load U", "negatives", "negatives / random loss", "short TCP flows (RFC model)", "background start",
      "pause (client stops receiving)", "legacy setup"]),
    ("2. One shared bottleneck, how congestion is made (detector)",
     "A single bottleneck congested in different ways: does the detector find the onset, how fast, and how precisely?",
     "main: S-BURST at DEF per queue type + one row per stimulus kind; appendix: per cell",
     ["sburst (surge on one bottleneck)", "ramp", "TCP cross traffic", "join (viewers joining)", "stress (u 2.0, very short events)",
      "sparse events", "dense events", "mild on/off overload", "persistent overload", "short TCP flows", "capacity drop",
      "random loss", "reverse path"]),
    ("3. Sender and video settings",
     "The same single-bottleneck plan with one setting of the video or the sender changed: is the detector robust to it?",
     "appendix (one side table per setting, as B5 / B7); main text: one sentence per setting",
     ["GOP", "frame rate", "I/P ratio", "keyframe phases", "bitrate", "sender queue", "adaptation", "congestion controller (Copa)",
      "sender policy reference cells", "sender queue / adaptation (persistent)"]),
    ("4. Network settings",
     "The same plan with one property of the network changed (share, load, RTT, jitter, queue depth, background, routers in series).",
     "appendix (side tables); main text: share s / load U and the chain in one sentence each",
     ["share s", "share s / load U", "RTT", "jitter", "queue depth", "background mode", "chain (routers in series)"]),
    ("5. Leaves in a tree (grouping)",
     "Several leaves under shared and unshared links, congested at planned or independent times: is each client placed in its "
     "leaf, and how fast?",
     "main: H-HIER(L), H-INDEP(L), H-UNEVEN(L), H-DEPTH, A-MIXED, G-SIZE; appendix: the variations",
     ["hhier (two-level hierarchy)", "hhier / bridge", "hhier / share s", "hdepth (three-level tree)", "hindep (independent timing)",
      "huneven (uneven leaf sizes)", "amixed (shared + private congestion)", "long events", "gsize (group size)", "gsize / RTT spread",
      "background mode (hierarchy)", "background mode (BG-ONOFF)", "GOP (hierarchy)", "queue coverage (grouping)",
      "adaptation (hierarchy)", "sender queue (hierarchy)", "mixed queue types (mixab)", "hhier no shared up (noroot)"]),
    ("6. Changing situations (grouping over time)",
     "The bottleneck moves, clients join and leave, events are sparse, or several leaves congest at the same instant.",
     "main: H-SHIFT, H-CHURN, H-CONC (leaf F1 against f); appendix: H-SPARSE, H-JOIN",
     ["hshift (shifting bottleneck)", "churn (join / leave)", "hconc (share of concurrent events)", "sparse mild events (hierarchy)",
      "join (hierarchy)"]),
    ("7. Literature scenarios",
     "Scenarios taken from earlier shared-bottleneck work, to compare on their own ground.",
     "main: one row per source (FlowBot FB-*, Hayes LCN HY-COMBO, TEACUP HY-TB, MPTCP-SBD SB-NSB); appendix: per cell",
     ["fb* (FlowBot)", "fb* (FlowBot) / share s", "fb* (FlowBot) / RTT", "fb* (FlowBot) / scale", "fb* (FlowBot) cold start",
      "parallel leaves", "hayes (every pair shares a link)", "teacup replication", "sbnsb (shared vs not shared)"]),
]

HEAD = """# S1: every emulation scenario cell and what it is for (2026-11-28)

Read only: specs, generators, run plans and existing reports. Nothing was run, nothing in use changed, nothing was written into a
run folder.
- Code: `S1/s1.py`, `S1/s1tables.py`, `S1/purposes.py` (hand-entered facts with file:line), `S1/assemble.py`.
- Cell table: **`S1/s1-cells.csv`** (one row per cell, all columns of the note). Part 2 CSVs: `S1/s1-part2*.csv`.
- Cores / memory: 1 core, < 2 GB.

**Input.** The inventory scanner `reports/inventory-2026-11-26/scripts/inv.py` was re-run unchanged on 2026-11-28. Its output went
to the scratchpad (`scratchpad/s1/runs.csv`), so that K6 is included.
- Run folders: 1057 (971 of the 2026-11-26 inventory, plus 76 K6 runs and 10 K6 smoke runs).
- Usable runs: 929, by the inventory's own rule. Usable = manifest done, raw logs complete, not a gate, smoke or probe run, and not
  an original that a re-run replaced. This rule is a FLAG: it is the inventory's definition, not one from the user.
- Cells: one cell = a run name without `-r<rep>`. There are 484 cells:

| status | cells |
|---|---|
| campaign cells with usable runs | 383 |
| gate cells | 50 |
| smoke cells | 41 |
| pinfix probe cells | 5 |
| held-out cells (prepared, never run) | 5 |

**Measured / hand-entered / guessed.**
- **Measured** (counted from files):
  - all counts and the topology columns: levels, routers on the path, leaves and clients, shaped and unshaped links (from each
    run's `v3-plan.json`);
  - the timing columns (from `v3-stimuli.csv`), and the data set and scored columns;
  - the detector v3 and grouping v2 results per cell. These were recomputed per cell from the same rows and with the same unchanged
    scorers as `B-detector-v3.md` and `C10` / `C11`.
- **Hand-entered**, with the source file and line, in `S1/purposes.py`:
  - family, purpose, planned timing, topology sketch, "modelled on".
  - The purpose is marked **SPEC** when the source states it, and **GUESS** when the source gives only the scenario.
- **Guessed:** every GUESS purpose, and the Part 3 proposal.

**Sources:**
- `V3` = `reports/v3-suite/spec.md`, `V4` = `reports/v4-suite/spec.md`.
- `PN` = `docs/paper-notes-ground-truth.md`, `K5` = `scripts/k5_suite.py` (docstring).
- `AC` = `reports/paper-v1-2026-11-26/A-campaign.md`.
- `UN26` / `UN27` = the user notes of 2026-11-26 18:00 / 2026-11-27 00:25. They are pasted in the analysis chat and are not on disk.

## Flags found while doing this (please read first)

1. **K7: nothing on disk.** There is no spec, generator, plan or run folder anywhere under the repository, and no note in
   `reports/TODO.md`. "K7" appears only in the note of today. Its cells cannot be listed. Please give me the K7 spec, or its path.
2. **`claude/scenario-review.md` is missing.** V3:3 names it as the background and reasons for the v3 scenario set, but it is not on
   disk. For the v3 types the spec gives the scenario, not the question it answers. Those purposes are therefore mostly GUESS.
   The only v3 reasons written down are V3:7-15 and PN:134-136.
3. **Two different "N1-N5".**
   - The K2 blocks N1-N5 were run: H-SHIFT, S-PERSIST, H-CHURN, H-CONC, H-SPARSE (V4:174-178). 29 of their runs are in the A.4
     held-out list ("second development set").
   - The **held-out validation set N1-N5** (V3:275; V4:210; `scripts/v4_suite.py:802-808`) is a different set: hindep, huneven,
     n3cross, n4trace and n5churn, seeds 101-105. It was **never run**.
   - **Consequence for C12:** there I left out the K2 N1/N3/N4/N5 runs (29 of the second development set and 3 together runs). That
     was most likely a wrong reading of "do not use the held-out set N1 to N5". If so, C12 should be re-read with those runs; this
     takes ~5 min. Please confirm which set was meant.
4. **Held-out runs are renamed in the C tables.** The C7-C11 rows name the A.4 held-out runs `HO-<campaign>-<run>`. They are the same
   run folders as the plain names in the inventory; S1 maps them back.
5. **Purposes stated only at block level.** V4:227-237 states a per-block question for about half of the v4 blocks. The other v4
   blocks and all v3 core types have no stated question: their purpose is GUESS.

"""

TAIL_E = """
### e) What is missing

**Purposes named in the specs that no usable run serves** (from the sources):

| purpose | source | status |
|---|---|---|
| Held-out validation set N1-N5 (hindep, huneven, n3cross, n4trace cellular traces, n5churn) | V3:275; V4:210; scripts/v4_suite.py:802-808 | prepared, never run (5 cells, seeds 101-105) |
| K7 | user note 2026-11-28 | nothing on disk (flag 1) |
| H-CHURN variant "move" (a client continues behind another leaf with the same identity) | V4:127,176; PN:356-357 | not possible in the testbed (a host stays behind its switch); not run |
| s 0.10 / U 0.50 on T-BASE | V3:122 | left out by the spec (needs 103 Mb/s) |
| T-TREE16 and T-SPLIT4 at DEF (U 0.50) | V4:38 | do not fit at DEF; these topologies exist only at EXT (U 0.70) |
| Copa block C1 in full | V4:201; PN:363 | 22 of the 24 planned runs (accepted deviation) |
| shared + private congestion in the same instant on T-ACCESS (paired surge + access capdrop) | reports/TODO.md:157 (item 66); inventory part 5 #10 | generator `scripts/v3_access_pairs.py` prepared (9 runs, ~1.7 h); not run. The existing A-MIXED runs have no such case (n = 0) |
| BBRv2, CUBIC, mixed controllers | reports/TODO.md:305 (item 40); inventory part 5 #7 | parked, never planned in detail |
| CAKE in grouping | V3:233; V4:152 | CAKE exists only in S-BURST (C2, A2): detector only |
| fq_codel / CAKE per-flow truth for grouping | PN:310-315 ("same link" truth) | fq_codel grouping runs exist (A4, A5, A7, C7, C9, C10, C12, E3); CAKE none |
| K4 | reports/TODO.md:305 (item 40) | named only, never defined |
"""

TAIL_3 = """
## Part 3. Proposal for the paper (P: the user decides)

Seven classes. Every campaign cell belongs to exactly one class through its family (`S1/s1-part3-classes.csv` lists every cell
with its class). The appendix list keeps every cell, including the gate, smoke and probe cells and the held-out cells. Cell and
run counts below are measured.

"""


def main():
    fam2cls = {f: k for k, (_n, _s, _m, fs) in enumerate(CLASSES) for f in fs}
    rows, cnt = [], defaultdict(lambda: [0, 0, Counter()])
    for c in camp:
        k = fam2cls.get(c["family"])
        name = CLASSES[k][0] if k is not None else "UNCLASSIFIED"
        cnt[name][0] += 1
        cnt[name][1] += c["usable_runs"]
        cnt[name][2][c["campaign"]] += 1
        rows.append([c["cell"], c["campaign"], c["family"], name, c["usable_runs"]])
    for c in C:
        if c["status"] != "campaign":
            rows.append([c["cell"], c["campaign"], c["family"], f"appendix only ({c['status']})", c.get("usable_runs", 0)])
    with open(HERE / "s1-part3-classes.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["cell", "campaign", "family", "class (P)", "usable runs"])
        w.writerows(rows)
    t3 = ["| class | what it tests and why it is there (P) | cells | usable runs | campaigns (cells) | main table / appendix (P) |",
          "|---|---|---|---|---|---|"]
    for n, s, m, fs in CLASSES:
        x = cnt[n]
        t3.append(f"| {n} | {s} | {x[0]} | {x[1]} | {', '.join(f'{a} {b}' for a, b in x[2].most_common())} | {m} |")
    if "UNCLASSIFIED" in cnt:
        t3.append(f"| UNCLASSIFIED | families without a class: check | {cnt['UNCLASSIFIED'][0]} | {cnt['UNCLASSIFIED'][1]} | | |")
    t3 += ["", "Families in each class:", ""]
    for n, s, m, fs in CLASSES:
        t3.append(f"- **{n}**: " + "; ".join(fs))
    t3 += ["",
           "Notes on the proposal (P):",
           "- The **together** runs are kept apart in every class, as a stated limitation:",
           "  - fb* LOAD / CROSS / LAG / SCALE / COLD, SB-NSB nsb and H-CONC f100;",
           "  - in every planned episode of these runs, every leaf is congested and no upstream link is shaped.",
           "- Class 7 cells are shown against their source's own question:",
           "  - FB-*: grouping inside the first episode (V4:228);",
           "  - HY-COMBO: per-link sets (V4:229);",
           "  - SB-NSB: one group against two (V4:230);",
           "  - HY-TB: no stated question; replication only.",
           "- Classes 3 and 4 are variations of a class-2 or class-5 cell. In the paper they would be one sentence each, with the "
           "side table in the appendix, as B5 / B7 already do.",
           "- The gate, smoke and probe cells and the held-out cells go only into the appendix list. They are not usable runs.", ""]
    head = HEAD
    tables = (HERE / "tables.md").read_text()
    md = head + tables.replace("### e2) Cells with fewer than 3 usable runs", TAIL_E + "\n### e2) Cells with fewer than 3 usable runs") \
        + TAIL_3 + "\n".join(t3) + "\n"
    (HERE.parent / "S1-scenarios.md").write_text(md)
    print("written", len(md.splitlines()), "lines;", dict((k, v[0]) for k, v in cnt.items()))


if __name__ == "__main__":
    main()
