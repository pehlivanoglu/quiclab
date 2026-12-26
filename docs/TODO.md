# TODO

The only to-do list. Delete an item when it is done; git keeps it. Decisions and facts are in [NOTES.md](NOTES.md). "User" means the user starts it or decides it.

The old campaigns before K8, our own detectors and grouping, and the GT1 / GT2 / GT3 (GT-L) / GT-Q code were removed on 2026-12-25. They are in git at `985546a`.

## 1. Rewrite (user writes these from scratch)

- [ ] Congestion ground truth. Questions that were open:
  - When is a link congested, and which clients are affected? How is a partly affected leaf handled?
  - Does an episode need a queue on the path? Which queue counts?
  - Episodes whose delay is only in the sender's queue: show separately or leave out?
  - How early may an alarm start: 0.5 s or 1 s?
- [ ] Scenarios and the campaign runner, starting from K8 (`scripts/k8_suite.py` with `v3_suite.py` and `v4_suite.py`). K8 can still make its plans (`--plan-only`), but not run: its checks after each run used the removed truths. Remove it when the new campaign works. Worth taking over: a bad recording (`quiclab/recording.py`) is moved out and recorded once more, and three bad ones in a row stop the campaign.
- [ ] One scorer for all experiments: `python -m scoring <run or campaign>`

## 2. Before the first campaign

- [ ] User: short check runs of the testbed. The fixes of 2026-12-25 (recording fixes, PIE / CoDel queue limit, 1 % loss) were unit tested but never run on the testbed.
- [ ] Read them: health checks, no sending pauses, no lost trace events, new queue limit in place
- [ ] Check the load of tcp and web events

## 3. Detector and baselines

- [ ] GCC-based detector: `detector/gcc.py` is only the algorithm. Add the reader for a run, with alarms timed at the ACK's arrival at the sender, and tests. The hold rules are on `grouping-v2` (`analysis/scripts/persistence`).
- [ ] User decides: unit of the variability and the distance limit in Hayes's clustering. The paper gives neither ([baselines](design/baselines.md)).
- [ ] Controlled pairs, same path: Copa with and without jitter; synchronised and shifted keyframes
- [ ] User decides: Copa limits itself on jitter paths. Keep mvfst's default or try `copaUseRttStanding`?
- [ ] Run the baselines on the new recordings

## 4. Code

- [ ] `baselines/papersim/test_papersim.py::test_plan_unchanged_for_simulator_plans` fails: it needs a deleted run
- [ ] Correct code comments that name moved or removed pages (`shaping.py`, `router_metrics.py`, `sbd_baselines.py`, `requirements.txt`, `batch_guard.py`)

## 5. Later

- [ ] ABR in sender and client
- [ ] Simulation: the simulator stays, its old batch planners and scoring were removed. It needs new plans from the new scenarios; 10,000 clients last
- [ ] Next rebuild of the QUIC simulation: correct the comment in `video_quic.h` about the 10th timeout
- [ ] ECN and L4S
- [ ] Fixed client player for QoE
- [ ] Live detector on the server (today everything is replayed offline)
- [ ] Scenario designer in the browser
