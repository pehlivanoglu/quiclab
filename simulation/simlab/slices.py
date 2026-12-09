"""Scoring in client slices (S2, user GO 2026-11-26): the per-client scoring steps of the stage C driver run on
slices of the clients, one process per slice and part, so that memory and the tick cache scale with the slice and
not with the run (10,000 clients: one process for the whole run would need ~100-140 GB).

    slices.py run <run_dir> --of K [--parallel P] [--work DIR] [--drop-cache]
    slices.py part <run_dir> <part> <i> <K> <work>        (internal)
    slices.py merge <run_dir> detector|events|gt3 <K> <work>  (internal; one process each)

Parts per slice i (clients = topology subscriber order, contiguous slice i of K):
  detector  frozen v2-owd episodes of the slice (fz.episodes on a Run whose subs are the slice; tick files of the
            slice only), carried onsets dropped as frozen.episodes_clean does
  qdelay    qdelay.build on the slice, from the slice's tick files and episodes
  events    r1.onsets_at (grouping_adapter.build at T100) with every det_eval.Run in the process restricted to the
            slice: the slice's meta / obs / onset records
  gt3       gt3.run_truth on the slice, with the GT1 / GT2 queue episodes of the whole run (computed once, part
            'queues': GT2 needs every client's demand)
Then the slice's tick files are deleted (--drop-cache) and the merge writes the files the whole-run steps write:
  sim/episodes-v2-owd.json    slices concatenated in subscriber order (= the whole-run dict order)
  sim/qdelay-ticks.npz        rows reordered to the sorted client list, padded as qdelay.build pads, alarms rebuilt
  sim/events-E0.json, sim/events-E1-0.5.json   the slices' sorted records streamed from disk and merged
            (heapq.merge) under grouping_adapter.build's own key (t, kind, flow), a total order, so the stream equals
            the whole run's sorted list; then stagec_events.write_from on the whole run (the grouping cost proper:
            its wall time is written to <work>/grouping-cost.json)
  truth/gt3.csv, truth/gt3-labels.csv   episodes sorted with run_truth's own key (t_on, flow); labels written
            per slice with det_eval.write_csv and concatenated (one header), so the labels are never all in memory
Nothing in scripts/ or reports/ is edited; everything is patched in the part's own process. Equivalence with the
whole-run steps: reports/sim-quic/s1s2-2026-11-26/ (checked on a 100-client stage C run before any use).
Each part runs under /usr/bin/time; wall and peak RSS per part are written to <work>/cost.jsonl.
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scale_ext  # noqa: E402,F401
import frozen  # noqa: E402,F401  (sys.path for scripts/; tick cache location)

PARTS = ("detector", "qdelay", "events", "gt3")
CHUNK = 200_000
RANK = {"meta": 0, "obs": 1, "onset": 2}


def rec_key(r):   # grouping_adapter.build's sort key: (t, kind, flow), a total order (one record per flow and kind)
    return (r[1], RANK[r[0]], r[2].flow)


class Stream:
    """The slices' sorted records as one sorted stream, re-readable (the E0 replay and E1 forming each read it once);
    heapq.merge of sorted runs under a total-order key gives exactly the sorted concatenation."""

    def __init__(self, files: list[Path]):
        self.files = files

    @staticmethod
    def _read(f: Path):
        with f.open("rb") as h:
            while True:
                try:
                    yield from pickle.load(h)
                except EOFError:
                    return

    def __iter__(self):
        import heapq
        return heapq.merge(*(self._read(f) for f in self.files), key=rec_key)


def subs_of(rd: Path) -> list[str]:
    import det_eval as d
    return list(d.Run(rd).subs)


def slice_of(subs: list[str], i: int, k: int) -> list[str]:
    n = len(subs)
    return subs[i * n // k:(i + 1) * n // k]


def restrict_runs(keep: list[str]) -> None:
    """Every det_eval.Run made in this process (also inside frozen code) sees only `keep` as subscribers."""
    import det_eval as d
    orig = d.Run.__init__
    ks = set(keep)

    def init(self, *a, **kw):
        orig(self, *a, **kw)
        self.subs = [s for s in self.subs if s in ks]

    d.Run.__init__ = init


def part(rd: Path, what: str, i: int, k: int, work: Path) -> None:
    import det_eval as d
    keep = slice_of(subs_of(rd), i, k)
    if what == "queues":
        import gt1
        import gt2
        run = d.Run(rd)
        q = (gt1.run_truth(run, gt1.Params()), gt2.run_truth(run, gt2.Params()))
        (work / "queues.pkl").write_bytes(pickle.dumps(q))
        return
    if what == "detector":
        import frozen
        run = d.Run(rd)
        run.subs = keep
        eps, n = frozen.drop_carried_onsets(frozen.fz.episodes(run, "v2", mode="OWD", hold=True))
        (work / f"det-{i}.json").write_text(json.dumps({s: [list(x) for x in v] for s, v in eps.items()}))
        return
    if what == "qdelay":
        import numpy as np
        import frozen
        import qdelay
        run = d.Run(rd)
        run.subs = keep
        ticks = next(iter(frozen._tick_files(run, "OWD").values())).parent
        ep = json.loads((work / f"det-{i}.json").read_text())
        out = qdelay.build(run, ticks, ticks.parent / "v1-samples-owd", ep)
        np.savez(work / f"qd-{i}.npz", **out)
        return
    if what == "events":
        restrict_runs(keep)
        import stageb_compare  # noqa: F401
        import r1
        cfg, records, onsets = r1.onsets_at(rd, r1.LEVELS["T100"])   # sorted with grouping_adapter.build's key
        (work / f"ev-{i}.pkl").write_bytes(pickle.dumps((cfg, onsets, len(records))))
        with (work / f"rec-{i}.pkl").open("wb") as f:   # streamed to the merge in chunks (memory, 10,000 clients)
            for j in range(0, len(records), CHUNK):
                pickle.dump(records[j:j + CHUNK], f)
        return
    if what == "gt3":
        import gt1
        import gt2
        import gt3
        q1, q2 = pickle.loads((work / "queues.pkl").read_bytes())
        gt1.run_truth = lambda run, p: q1
        gt2.run_truth = lambda run, p: q2
        run = d.Run(rd)
        run.subs = keep
        eps, labels = gt3.run_truth(run, gt3.Params())
        (work / f"gt3-{i}.pkl").write_bytes(pickle.dumps(eps))
        d.write_csv(work / f"labels-{i}.csv", labels)   # concatenated by the merge (memory, 10,000 clients)
        return
    raise ValueError(what)


def drop_cache(rd: Path, keep: list[str]) -> int:
    import det_eval as d
    import frozen
    key = Path(rd.parent.name) / rd.name / "shadow-v2"
    n = 0
    for sub in ("ticks-frozen-owd", "v1-samples-owd"):
        for s in keep:
            f = frozen.CACHE / key / sub / f"{s}.csv"
            if f.exists():
                f.unlink()
                n += 1
    return n


MERGES = ("detector", "events", "gt3")   # one process each (memory: 10,000 clients)


def merge(rd: Path, k: int, work: Path, what: str) -> None:
    if what == "detector":
        merge_detector(rd, k, work)
    elif what == "events":
        cost = merge_events(rd, k, work)
        with (work / "grouping-cost.json").open("w") as f:
            json.dump(cost, f)
    elif what == "gt3":
        merge_gt3(rd, k, work)
    else:
        raise ValueError(what)


def merge_detector(rd: Path, k: int, work: Path) -> None:
    import numpy as np
    subs = subs_of(rd)
    # episodes
    eps = {}
    for i in range(k):
        eps.update(json.loads((work / f"det-{i}.json").read_text()))
    assert list(eps) == subs, "slices do not cover the subscribers in order"
    json.dump(eps, open(rd / "sim" / "episodes-v2-owd.json", "w"))
    # qdelay
    parts = [dict(np.load(work / f"qd-{i}.npz")) for i in range(k)]
    K = max(p["F1"].shape[1] for p in parts)
    pad = {"F1": np.nan, "send_k": -1, "no_data": True, "masked": False}
    rows = {}
    for p in parts:
        for j, c in enumerate(p["clients"]):
            rows[str(c)] = {col: p[col][j] for col in pad}
    order = sorted(rows)
    out = {col: np.stack([np.concatenate([rows[c][col], np.full(K - len(rows[c][col]), pad[col],
                                                                 dtype=rows[c][col].dtype)]) for c in order])
           for col in pad}
    ac, on, off, onset = [], [], [], []
    for j, s in enumerate(order):
        for e in eps.get(s, []):
            ac.append(j), on.append(e[0]), off.append(e[1]), onset.append(e[2] if e[2] is not None else np.nan)
    Ts = {float(p["T"]) for p in parts}
    assert len(Ts) == 1, Ts
    out.update(clients=np.array(order), T=np.float64(Ts.pop()), alarm_client=np.array(ac, dtype=np.int32),
               alarm_on=np.array(on, dtype=float), alarm_off=np.array(off, dtype=float),
               alarm_onset=np.array(onset, dtype=float))
    np.savez_compressed(rd / "sim" / "qdelay-ticks.npz", **out)


def merge_events(rd: Path, k: int, work: Path) -> dict:
    """The grouping itself runs here, on all clients."""
    import stagec_events
    cfg, onsets, n_rec = None, [], 0
    for i in range(k):
        c, o, n = pickle.loads((work / f"ev-{i}.pkl").read_bytes())
        cfg = cfg or c
        onsets += o
        n_rec += n
    t0 = time.perf_counter()
    cost = stagec_events.write_from(rd, cfg, Stream([work / f"rec-{i}.pkl" for i in range(k)]), onsets)
    cost["records"] = n_rec
    cost["events_total_s"] = time.perf_counter() - t0
    return cost


def merge_gt3(rd: Path, k: int, work: Path) -> None:
    """Writes truth/gt3-labels.csv and truth/gt3.csv as gt3.score does (det_eval.write_csv: one header from the first
    row's keys, the same for every label row; empty file when there are no rows), without holding the labels."""
    import shutil
    import gt3
    eps3 = []
    for i in range(k):
        eps3 += pickle.loads((work / f"gt3-{i}.pkl").read_bytes())
    eps3.sort(key=lambda e: (e["t_on"], e["flow"]))   # run_truth's key
    (rd / "truth").mkdir(parents=True, exist_ok=True)
    with (rd / "truth" / "gt3-labels.csv").open("w", newline="") as out:
        first = True
        for i in range(k):
            with (work / f"labels-{i}.csv").open(newline="") as f:
                head = f.readline()
                if not head:
                    continue
                if first:
                    out.write(head)
                    first = False
                shutil.copyfileobj(f, out)
    with (rd / "truth" / "gt3.csv").open("w") as f:   # gt3.score's writer
        f.write(",".join(gt3.FIELDS) + "\n")
        for e in eps3:
            f.write(",".join(str(e[x]) for x in gt3.FIELDS) + "\n")
    srcs = sorted({e["owd_source"] for e in eps3}) or ["-"]
    print(f"{rd.name}: gt3_episodes={len(eps3)} sources={','.join(srcs)} (from {k} slices)")


def timed(argv: list[str], work: Path, label: str) -> None:
    tf = work / f"time-{label}.txt"
    r = subprocess.run(["/usr/bin/time", "-f", "%e %M", "-o", str(tf), *argv])
    if r.returncode:
        raise RuntimeError(f"{label}: rc {r.returncode}")
    wall, kb = tf.read_text().split()[-2:]
    with (work / "cost.jsonl").open("a") as f:
        f.write(json.dumps({"part": label, "wall_s": float(wall), "peak_gb": int(kb) / 1e6}) + "\n")


def run(rd: Path, k: int, parallel: int, work: Path, drop: bool) -> None:
    work.mkdir(parents=True, exist_ok=True)
    me = [sys.executable, str(Path(__file__).resolve()), "part", str(rd)]
    timed([*me, "queues", "0", str(k), str(work)], work, "queues")

    def one(i: int) -> None:
        for p in PARTS:
            timed([*me, p, str(i), str(k), str(work)], work, f"{p}-{i}")
        if drop:
            drop_cache(rd, slice_of(subs_of(rd), i, k))

    with ThreadPoolExecutor(parallel) as ex:
        list(ex.map(one, range(k)))
    for m in MERGES:
        timed([sys.executable, str(Path(__file__).resolve()), "merge", str(rd), m, str(k), str(work)], work,
              f"merge-{m}")
    cost = json.loads((work / "grouping-cost.json").read_text())
    with (work / "cost.jsonl").open("a") as f:
        f.write(json.dumps({"part": "grouping", **cost}) + "\n")
    print(f"{rd.name}: {k} slices merged; grouping E0 replay {cost['e0_replay_s']:.1f} s, "
          f"E1 forming {cost['e1_form_s']:.1f} s")


def main(argv: list[str]) -> int:
    if argv and argv[0] == "part":
        part(Path(argv[1]), argv[2], int(argv[3]), int(argv[4]), Path(argv[5]))
        return 0
    if argv and argv[0] == "merge":
        merge(Path(argv[1]), int(argv[3]), Path(argv[4]), argv[2])
        return 0
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("run",))
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--of", type=int, required=True)
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--drop-cache", action="store_true")
    a = ap.parse_args(argv)
    run(a.run_dir, a.of, a.parallel, a.work or Path(os.environ.get("TMPDIR", "/tmp")) / f"slices-{a.run_dir.name}",
        a.drop_cache)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
