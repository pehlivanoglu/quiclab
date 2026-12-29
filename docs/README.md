# quiclab: plain-QUIC synthetic video testbed

`quiclab` runs a YAML topology of QUIC video senders, clients, IP routers
(with AQMs), Linux-bridge switches and iperf3 cross traffic, all inside **one
privileged Docker container** with Mininet. Every node is a Mininet host, i.e.
its own network namespace. There is no MoQ: the sender is plain QUIC (mvfst),
so congestion control sees only the video and the path.

It is a fork of the moqlab router/link/AQM machinery (schema, routing,
shaping, router metrics, link schedule, designer, visualizer) with the MoQ
parts removed.

## Documentation

| Page | Content |
|---|---|
| [TODO.md](TODO.md) | open work |
| [NOTES.md](NOTES.md) | decisions, working rules, verified facts |
| [design/experiment-matrix.md](design/experiment-matrix.md) | the K8 campaign, starting point for the new one: which scenarios and why ([references](design/experiment-matrix-references.md)) |
| [design/training.md](design/training.md) | the recordings to train a learned detector on: 15 kinds of run, drawn at random |
| [design/learned-detector.md](design/learned-detector.md) | the learned congestion detector: inputs, time scales and how little the result depends on them |
| [design/testbed.md](design/testbed.md) | traffic, link sizing, events, queues |
| [design/abr.md](design/abr.md) | bitrate adaptation of the sender: rule, logs, tests |
| [design/ground-truth.md](design/ground-truth.md) | when a client counts as congested |
| [design/grouping.md](design/grouping.md) | which clients are congested on the same link, and how groupings are scored |
| [design/ground-truth-obsolete.md](design/ground-truth-obsolete.md) | old ground truths and lessons for the scorer; the papers' own truths |
| [design/packet-trace.md](design/packet-trace.md) | per-packet router trace |
| [design/per-flow-queue-counters.md](design/per-flow-queue-counters.md) | client queues under fq_codel and cake |
| [design/simulation.md](design/simulation.md), [design/simulation-quic.md](design/simulation-quic.md) | ns-3 simulation |
| [design/baselines.md](design/baselines.md) | the methods and scenarios of other papers |
| [design/research/](design/research/) | literature notes behind the design |

## Layout

```
quiclab/
├── quiclab/         Python package (`python -m quiclab`): topology, scenario, running, recording; web/ = browser pages
├── qvideo/          C++ video sender, client and traffic generator (mvfst)
├── simulation/      ns-3 simulation; batch_guard.py keeps batches away from testbed runs
├── experiments/     what we run: run.py starts every campaign; emulation.py and simulation.py = the scenarios, training.py = recordings to train a detector on, robustness.py = the same with one thing changed, as a test, parts.py = what they share; pilot.py, audit.py; k8/ (last campaign)
├── evaluation/      what we compute from a recorded run: campaign.py evaluates a campaign, viewer/ shows it in the browser
│   ├── truth/       who was congested, when, why and on which link; the ground truths of the baseline papers
│   ├── detector/    GCC-based detector
│   ├── scoring/     the one detector scorer ([rules](design/detector-scoring.md)) and the one grouping scorer ([rules](design/grouping.md))
│   └── baselines/   methods and scenarios of other papers
├── configs/         example topologies and scenarios, capacity traces
├── tests/           unit tests; probes/ = checks that need a privileged container
├── docker/          the one image
├── deps/moxygen/    pinned submodule
├── docs/            all documentation; papers/ = local PDFs, not in git
├── .runs/           testbed runs, not in git
└── .sim-runs/       simulation runs, not in git
```

## Dependencies

quiclab is self-contained. [facebookexperimental/moxygen](https://github.com/facebookexperimental/moxygen)
is a git submodule at `deps/moxygen`, pinned to `6b14c57d` (2026-10-29);
clone with `git clone --recursive https://github.com/pehlivanoglu/quiclab.git`
(`build qvideo` also initializes it). qvideo builds moxygen through its
`standalone/` CMake entry. qvideo pins mvfst directly in `qvideo/CMakeLists.txt`
to [v2026.12.14.00](https://github.com/meta/mvfst/tree/v2026.12.14.00)
(`84930a7be0aaa6db21ab1f49582b2bd3dabdd944`). Its FetchContent declaration
precedes moxygen's, so this override is local to quiclab. The moxygen submodule
and its dependency pins remain unchanged. The other dependencies come from
`deps/moxygen/build/deps/github_hashes/`:

| dep | commit |
|-----|--------|
| folly | `41068ce3` |
| fizz | `60d6b223` |
| wangle | `0622f3d8` |
| mvfst | `84930a7b` (`v2026.12.14.00`, qvideo override) |
| proxygen | `8b295f9f` |

Only the targets qvideo links are compiled, inside `qvideo/build/_deps`. Why
not main: the next upstream commit (`399e61ba`, "Updating hashes") deleted
the folly/wangle/mvfst/proxygen pins, so the standalone build of main stops
at configure. The 19 later commits change only MoQ protocol code, getdeps
tooling and a WebTransport proxygen patch; nothing qvideo uses.

The supported BBR controllers are `bbr` (BBRv1, still the default), `bbr2`
(BBRv2), and `bbr3` (BBRv3). This release removes `bbr2modular`; change any
older custom configuration using that name to `bbr2`. The bundled CC sweep
includes one entry each for `bbr`, `bbr2`, and `bbr3`, alongside Copa, Cubic,
and NewReno. BBR3 has its own labeled endpoints and is not an alias for BBR2.

To roll back, revert the qvideo mvfst pin and BBR phase API change together
with the schema and sweep changes, then run `python -m quiclab build qvideo`.
Moxygen's original `4b691f3c34f93080626b9a2984fd9e516326b87c` pin then applies.

## qvideo

- **qvideo-server** (publisher): live synthetic video. Frames follow a
  wall-clock schedule (`fps`, keyframe every `gop_ms`, I-frame mean =
  `ip_ratio` x P-frame mean, mean-preserving lognormal size noise `size_sigma`,
  deterministic in `seed`). Every client of one rendition and phase gets the
  same frames. **One QUIC unidirectional stream per frame**, older frames first. Frames go
  straight to QUIC; there is no queue in front of it. A frame of
  which no byte has left within `send_buffer_ms` (default 500 ms) is cancelled
  (stream reset), as a live sender discards media past its deadline. Every frame
  counts by itself: P-frames after a cancelled frame are still sent. The client
  counts cancelled frames as `skipped_frames`. The schedule is
  anchored at one stream start (T0, `--start_unix_us`): the orchestrator sets
  T0 `startup.stream_start_s` after the publisher launch, checks that every
  t=0 client connected before it, and makes T0 the scenario's t=0, so events
  hit the same point of the GOP grid in every run. A client that joins later
  tunes in at the next keyframe. Frames are produced on schedule whether or not the
  transport is ready, so a congested path builds a sender backlog the way a
  live encoder would, bounded by `send_buffer_ms`. CC: any supported controller (`bbr`, `bbr2`, `bbr3`,
  `copa`, `cubic`, `newreno`), pacing on, no GSO. One worker thread
  (EventBase) per client by default, capped by mvfst at the CPU count; the
  kernel's SO_REUSEPORT hash assigns connections to workers, so several
  clients can share one. Each connection's state lives on its worker only.
  Measured: 40 clients x 12 Mb/s cost ~0.4 cores in total, <= 4 % per thread.
- **qvideo-client** (subscriber): requests one fixed rendition on a bidi
  stream (`QV1 <id> <kbps> <phase_ms>`; the server checks it against its
  ladder), reads the frame streams, simulates playback with a fixed buffer
  (`buffer_ms`). The first frame plays after the buffer; a late frame stalls
  playback until it arrives.
- All namespaces share one kernel, so the sender's `CLOCK_REALTIME`
  timestamps give **exact one-way delay** at the client.

## Prerequisites

- Docker. Your user must be able to run `docker run --privileged`.
- Build toolchain and the system libraries moxygen's standalone build needs
  (`deps/moxygen/standalone/install-system-deps.sh` lists them): cmake,
  ninja, g++, OpenSSL, glog, gflags, double-conversion, libevent, libsodium,
  zstd, boost, fmt, c-ares, gperf.
- Host Python 3.11+ with `requirements.txt` for `design`, `validate` and the
  `run` launcher: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.

## Usage

```bash
python -m quiclab build qvideo     # init pinned moxygen submodule, cmake + ninja + selftest -> qvideo/build/
python -m quiclab build image      # quiclab:latest
python -m quiclab validate -c configs/topologies/shared.yaml -s configs/scenarios/shared-cross.yaml
python -m quiclab design           # drag/drop topology designer on http://127.0.0.1:8765/
python -m quiclab run -c configs/topologies/shared.yaml -s configs/scenarios/shared-cross.yaml --vis
```

### Campaigns: run, evaluate, look

`experiments/run.py` is the one way to run experiments. A suite is a list of plans in Python (`plans(seed)`); there are no scripts per experiment.

```bash
.venv/bin/python experiments/run.py list                              # the suites and the campaigns on disk
.venv/bin/python experiments/run.py plan pilot                        # check and show the plans, run nothing
.venv/bin/python experiments/run.py start pilot --background          # 9 runs, about 20 min, then the evaluation
.venv/bin/python experiments/run.py start pilot --only p1,p9 --repeat 3
.venv/bin/python experiments/run.py start pilot --campaign .runs/<campaign>    # go on with a stopped campaign
.venv/bin/python experiments/run.py status --watch
.venv/bin/python experiments/run.py start emulation --only Q1,S8 --background    # of the 26 scenarios; --repeat 10 for the campaign
.venv/bin/python experiments/run.py start simulation --only SIM3 --background   # in the simulator; goes to .sim-runs/
.venv/bin/python experiments/run.py start simulation --repeat 2 --parallel 8 --truth-only --background    # eight at once; only the ground truth, no detector and no grouping method
.venv/bin/python -m evaluation.partial .sim-runs/<folder> --without rmcat    # evaluated without the slowest grouping method
.venv/bin/python -m evaluation.partial .sim-runs/<folder> --fill    # adds that method later
.venv/bin/python experiments/run.py stop [--now]                      # after the run that is on; --now: at once, that run is lost
```

Every recording is checked. A faulty one is moved to `<campaign>-failed_runs` and made once more; after three faulty runs in a row the campaign stops. It also stops below 20 GB of free disk. Only one campaign runs on a computer at a time.

```bash
.venv/bin/python -m evaluation.campaign .runs/<campaign>              # truth, detector, grouping methods, scores; run.py does this at the end
.venv/bin/python -m evaluation.viewer                                 # http://127.0.0.1:8770
```

The evaluation writes `<campaign>/evaluation/` (`results.json` and CSV tables). It computes a run again only when its recording or the evaluation code has changed.

**Score** in the viewer does the same as the first command. It refuses while runs are being recorded, and only one campaign is scored at a time. The viewer changes no recording and deletes nothing. It has three views: the results of a campaign, one run (labels, alarms, groups and charts on the same time axis), and runs beside each other. A row in a list of missed congestions or wrong groups opens the run at that moment. Every view and time window has its own address, so it can be copied. The page is based on the experiment inspector of Sextant (`evaluation/viewer/LICENSE-sextant`). For simulation runs: `--runs-dir .sim-runs`.

What the pilot contains is described at the top of `experiments/pilot.py`.

### What `run` does

`run` on the host starts `docker run --rm --privileged quiclab:latest` with
the checkout, the topology and scenario directories and the runs dir
bind-mounted at the same paths, plus `/lib/modules` (read-only, for
`modprobe sch_*` / `tcp_bbr`). Inside, the same command builds the topology,
applies the scenario's t=0 conditions, runs its events on time and tears
everything down at `duration_s` (Ctrl-C tears down early). `--cli` opens the
Mininet CLI instead (`sub-a ping pub`, `router tc -s qdisc show`, ...); the
scenario keeps running and exiting the CLI tears down. The qvideo binaries
and the Python code come from the mount, so code changes need no image
rebuild. `--vis` serves the visualizer on `http://127.0.0.1:8765/`: live
per-link rates, live link/AQM editing (recorded as `manual_*` events),
subscriber playback, and per-connection sender CC state (SRTT, min RTT,
cwnd, inflight, pacing rate from the mvfst pacer observer (0 = unpaced),
bandwidth estimate, losses, backlog).

## Run output (`.runs/<run-id>/`)

Tables are CSV; packet traces are Parquet, or CSV when the image has no pyarrow (then `python -m quiclab.trace_compact RUN`). Every run also gets the ground truths of the baseline papers (`gt-flowbot/`, `gt-hayes/`).

| path | content |
|------|---------|
| `topology.yaml`, `scenario.yaml` | config copies |
| `events.csv` | ground truth: `epoch` (t=0), every scenario event and live edit with planned `at_s`, applied time (`applied_s` from the epoch, monotonic and unix ns), target, detail, status, error; `end`, `teardown` |
| `code.json` | what the run was made with: git commit, files that differed from it, a hash of the differences, hashes of the video and traffic programs |
| `qdiscs.txt` | what `tc` reported at the start (qdiscs and classes) on both ends of every link; the health check compares it with the scenario |
| `publishers/<pub>/<sub>-frames.csv` | every frame sent: index, keyframe, size, send time, stream |
| `publishers/<pub>/<sub>-cc.csv` | sender CC samples every `stats_ms`, plus the age of the oldest frame not yet acknowledged (`oldest_frame_age_us`), bytes QUIC has not sent yet (`backlog_bytes`) and `dropped_frames` |
| `publishers/<pub>/<sub>-applimited.csv` | one row per change: from `mono_us` on, the connection is app-limited (1: nothing left to send) or not (0); the last row holds to the end. The same for every congestion controller; `app_limited` in `-acks.csv` is the controller's own flag, always 0 with CUBIC and Copa |
| `publishers/<pub>/<sub>-owd.csv` | exact one-way delay of the video's own QUIC packets every 5 ms (FlowBot's step; runs before 2026-11-03: 10 ms) (bins of send time, gap-free grid): `packets_sent`, `packets_timed` (with a receive timestamp; the rest were lost or untimed), `owd_min_us` / `owd_mean_us` / `owd_max_us`. Oracle, not an estimate: the client reports each packet's receive time in its ACKs (QUIC ACK receive timestamps, IETF draft-02, 1 us) relative to its connection start, which it sends in its request; both ends share one CLOCK_MONOTONIC. Includes propagation + transmission + queuing. `--owd=false` on the server turns it off. Clients send a QUIC PING every 50 ms (`--ping_ms`): without an ack-eliciting packet the client never retires old ACK ranges, they fill its ACK packets after enough losses and the timestamps stop (runs before this fix: high-rate clients lose OWD coverage mid-run) |
| `publishers/<pub>/<sub>-owd-est.csv` | sender-side OWD estimate without an oracle, written by `evaluation/baselines/sbd/owd_estimate.py` from `-acks.csv`: RTT sample minus min RTT (forward + reverse queueing), same 5 ms send-time grid as `-owd.csv`, one sample per ACK. Relative only (zero-mean it per window, as FlowBot does) |
| `publishers/<pub>/<sub>-acks.csv`, `-sent.csv` | per-ACK congestion-detector inputs (RTT sample, delivery rate, BBR estimate, cwnd, inflight, sender backlog, BBR phase, losses) and AppData bytes written |
| `publishers/<pub>/<sub>-drops.csv` | every cancelled frame: time, index, keyframe, size, age, stream, `sent` (0: no byte had left within `send_buffer_ms`; 1: all had left, but a packet was lost and the frame was too old to send again) |
| `clients/<sub>-frames.csv` | every frame received: send/recv time, OWD, lateness vs playback |
| `clients/<sub>-playback.csv` | goodput, buffer, stalls, mean OWD every `stats_ms` |
| `router-metrics/<router>/<iface>*.csv` | qdisc counters and queue occupancy (`queue_metrics`) |
| `traffic/<flow>.csv` | iperf3 per-interval result (converted from iperf3's JSON, which is deleted) |
| `traffic/<id>-bursts.csv`, `-sent.csv`, `-recv.csv` | PPBP: every burst (offered-load truth); sent bytes and active bursts per 100 ms; received bytes, loss and one-way delay per 100 ms |
| `router-trace/<iface>-packets.parquet` | GT-Q logging (on by default, see [packet trace](design/packet-trace.md); CSV without pyarrow): one row per packet that left or was dropped by a bottleneck egress qdisc: enqueue / dequeue / drop time (mono ns), drop reason, 5-tuple, length, `skb->hash`, `skb->priority`; `interfaces.csv`, `tracer-counts.csv` |
| `publishers/<pub>/<sub>-pkts.csv`, `-pktacks.csv` | GT-Q logging: every sent QUIC packet (send time, packet number, size, streams it carries) and every ACK's newly acked packet-number ranges, with the one-way delay of each packet (`owd_us`, since 2026-12-26) |
| `gtq-health.csv`, `host-cpu.csv` | per-run GT-Q logging health (tracer start / stop, lost events, enqueue = dequeue + drops, oversize skbs, inter-dequeue vs ideal, CPU idle, sender match rate, bytes; `gt_q_invalid`) and host CPU idle once per second |
| `truth/congestion.csv`, `-clients.csv`, `-timeline.csv`, `-params.json` | congestion ground truth per client ([spec](design/ground-truth.md)), written after every run: episodes; normal latency and time per label; the labels over time; the parameters. Other parameters: `python -m evaluation.truth.congestion RUN --late 200 --out DIR` |
| `truth/congestion-cause.csv`, `-cause-parts.csv` | why each episode happened, and its parts over time (network, recovering, slow sender, other), from the router records; for scoring only, written by `python -m evaluation.truth.cause RUN` |
| `detector/gcc.csv` | alarms of the GCC-based detector (on, off, run time in s), written by `python -m evaluation.detector.gcc RUN` |
| `detector/gcc_30ms.csv` | the same alarms with the second condition ([rules](design/detector-scoring.md#second-detector-gcc--30-ms)), written by the campaign evaluation |
| `logs/` | stdout/stderr of every process |

Timestamps: `*_us` columns are `CLOCK_REALTIME` microseconds. `*_mono_ns` are
the monotonic clock (same kernel, so the same clock as the host).

## Topology (`configs/topologies/`)

What exists and how it is wired; no conditions. See
`quiclab/config/schema.py`.

- `publishers`: `listen_port`, `cc_algo`, `ladder_kbps`, `fps`, `gop_ms`,
  `ip_ratio`, `size_sigma`, `seed`, `stats_ms`, `workers`, `send_buffer_ms`
  (sender queue limit in media time, default 1000; 0 = unlimited).
- `subscribers`: `connects_to` (a publisher), `rate_kbps` (on its ladder),
  `phase_ms` (keyframe phase; equal phases mean in-sync keyframes),
  `buffer_ms`, `stats_ms`, `path` (forces the route; default: the shortest).
- `routers` (`queue_metrics`), `switches`, `links` (`from`, `to` only).
  Congestion belongs on router egresses: to put clients in one queue, send them
  through one router egress into a switch, which only distributes. A scenario
  `link` event cannot change the capacity of a switch egress. A client that needs
  a private bottleneck gets its own access router.
- `traffic`: iperf3 `senders`, `receivers` and named `routes`. Each route gets
  its own /32 alias pair, so its flows follow exactly the declared path.

## Scenario (`configs/scenarios/`)

What the network does over one run. See `quiclab/config/scenario.py`.

- `duration_s`.
- `link_defaults`, `links`: t=0 conditions per link direction
  (`forward` = from→to, `reverse` = to→from): `bandwidth_mbps`, `delay_ms`,
  `jitter_ms`, `loss_pct`. Listed links lay their fields over the defaults;
  unlisted links get the defaults.
- `routers`: AQM per router (`aqm`: `dualpi2`, `red`, `pie`, `fq_codel`,
  `codel`, `cake`, `pfifo`; `dualpi2_target_ms`, `red_min_bytes`, `red_max_bytes`), applied to
  every router egress. `queue_limit_packets` sets the hard queue limit for any
  AQM (tc `limit`; RED converts it at 1500 B per packet); unset, the kernel
  default applies (pie 1000, fq_codel 10240, codel 1000, dualpi2 10000 packets;
  cake sizes its own buffer and ignores it).
  `egress: { <neighbor>: { aqm: ..., ... } }` replaces the whole queue on the
  egresses it names, e.g. a different AQM per downstream branch.
- `events` (each with `at_s`, optional `label`):
  - `link`: change one direction in place (`tc change`, queued packets
    survive). It can only change fields whose qdisc exists at t=0: give the
    direction a `bandwidth_mbps`, and `delay_ms` or `loss_pct: 0`, to keep it
    editable.
  - `aqm`: replace a router's AQM leaf on every egress (`router`, `aqm` +
    parameters); earlier `egress` overrides end unless the event declares its own.
  - `flow`: start an iperf3 flow (`id`, `route`, `duration_s`; `kind: tcp`
    with `cc`, `parallel`, or `kind: udp` with `rate_mbps`, `packet_size_bytes`).
  - `ppbp`: PPBP cross traffic from `qtraffic` (FlowBot-style): Poisson
    burst arrivals, Pareto burst lengths (shape 3 - 2·`hurst`), `burst_mbps`
    per active burst, long-run load `mean_mbps`, `mean_burst_s`, `seed`,
    `packet_size_bytes`, `route`, `duration_s`. The seed fixes every burst and
    the sender starts at exactly T0 + `at_s`, so runs repeat. Over a short run
    the realized load of a heavy-tailed process can differ from `mean_mbps`;
    `traffic/<id>-bursts.csv` gives the realized offered load.
  - `join` / `leave`: a subscriber connects late / stops. Subscribers without
    a `join` start at t=0. A subscriber connects once: a viewer that comes later is
    another subscriber.
  - `bursts`, `bg`, `salvo`, `pause`: UDP bursts, steady background traffic, groups of
    short TCP flows, and a pause of one client's video. Fields: `quiclab/config/scenario.py`.

## Tests

```bash
python -m pytest                                      # everything except the next line, no root
python -m pytest evaluation/baselines/hayes-2020      # same file names as flowbot-2023, so its own call
qvideo/build/qvideo-selftest
```

`tests/unit/test_qvideo_transport.py` exercises every controller allowed by
the schema with two loopback clients, checking video delivery, congestion
control logs, ACK receive timestamps, and clean shutdown. It skips when the
qvideo binaries have not been built. Set `QVIDEO_TEST_SERVER_DIR` and/or
`QVIDEO_TEST_CLIENT_DIR` to test saved binaries or mixed versions.
