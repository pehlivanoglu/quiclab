"""qdelay series for stage C runs finished before the qdelay step existed (user decision 2026-11-22, item 5).

    qdelay_backfill.py <run_dir> [<run_dir> ...]

Per run, one at a time: the compressed run is restored byte-exactly (zstd -d; sha256 from compress-manifest.json) into a
temporary folder under /home/ubuntu/simcache-stageC/backfill (outside quiclab; removed afterwards), the frozen tick
files are rebuilt there with the same code path as the stage C detector step (frozen.py), the rebuilt alarm episodes
must equal the run's kept sim/episodes-v2-owd.json(.zst), and qdelay.py writes <run_dir>/sim/qdelay-ticks.npz.
Nothing in the run folder is changed except that one new file.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

TMP = Path("/home/ubuntu/simcache-stageC/backfill")
HERE = Path(__file__).resolve().parent


def restore(rd: Path, dst: Path, skip: tuple[str, ...] = ()) -> None:
    """skip: top-level folders not restored (rescore_v3.py: router-trace/)."""
    man = json.loads((rd / "compress-manifest.json").read_text())
    want = {m["file"]: m["sha256"] for m in man["files"]}
    for p in rd.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(rd)
        if rel.parts[0] in skip:
            continue
        if p.name.endswith(".zst") and str(rel)[:-4] in want:
            out = dst / str(rel)[:-4]
            out.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["zstd", "-dq", "-f", str(p), "-o", str(out)], check=True)
            h = hashlib.sha256(out.read_bytes()).hexdigest()
            if h != want[str(rel)[:-4]]:
                raise RuntimeError(f"sha256 mismatch after restore: {rel}")
        else:
            out = dst / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out)


def one(rd: Path) -> str:
    rd = rd.resolve()
    dst_npz = rd / "sim" / "qdelay-ticks.npz"
    if dst_npz.exists():
        return f"{rd.name}: qdelay already there"
    work = TMP / rd.parent.name / rd.name
    if work.exists():
        shutil.rmtree(work)
    try:
        restore(rd, work)
        env = dict(os.environ, QUICLAB_SIM_TICK_CACHE=str(TMP / "cache"), OMP_NUM_THREADS="1",
                   OPENBLAS_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
        ep = work / "sim" / "episodes-rebuilt.json"
        subprocess.run([sys.executable, "-c",
                        f"import sys, json; sys.path.insert(0, {str(HERE)!r}); import frozen; from pathlib import Path; "
                        f"e = frozen.episodes(Path({str(work)!r})); "
                        f"json.dump({{k: [list(x) for x in v] for k, v in e.items()}}, open({str(ep)!r}, 'w'))"],
                       env=env, check=True)
        kept = json.loads((work / "sim" / "episodes-v2-owd.json").read_text())
        if json.loads(ep.read_text()) != kept:
            raise RuntimeError("rebuilt alarm episodes differ from the kept sim/episodes-v2-owd.json")
        tmp_npz = work / "sim" / "qdelay-ticks.npz"
        subprocess.run([sys.executable, str(HERE / "qdelay.py"), str(work), "--out", str(tmp_npz)], env=env, check=True)
        shutil.copy2(tmp_npz, dst_npz)
        return f"{rd.name}: qdelay written ({dst_npz.stat().st_size / 1e6:.1f} MB), episodes identical to the kept ones"
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(TMP / "cache" / rd.parent.name / rd.name, ignore_errors=True)


if __name__ == "__main__":
    bad = 0
    for a in sys.argv[1:]:
        try:
            print(one(Path(a)), flush=True)
        except Exception as e:   # noqa: BLE001 - reported per run, the others continue
            bad += 1
            print(f"{Path(a).name}: FAILED {e}", flush=True)
    sys.exit(1 if bad else 0)
