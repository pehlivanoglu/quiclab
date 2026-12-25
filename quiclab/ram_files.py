"""Keep a run's files in memory while the traffic runs, then copy them to disk (user, 2026-12-24).

Why: with ~5-19 MB/s of logs the disk stalled for seconds. Every program that writes a log waited with it: the video
server stopped sending and the router tracer lost events. A memory file system never waits for the disk.

mount() puts a tmpfs over the run folder inside the (privileged) container, so every path stays the same; from the host
the folder looks empty until to_disk() has copied the files, right after the traffic and the tracers stop and before
the traces are converted (the conversion needs much memory itself).
events.csv is copied last: runtime.run_finished looks for its end row, so a half-copied run counts as unfinished.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from quiclab.exceptions import OrchestratorError

RAM_ROOT = Path("/mnt/quiclab-ram")   # inside the container
SIZE_GB = 20                          # the heaviest run of the 2026-12-21 campaign wrote ~12 GB
MIN_AVAILABLE_GB = 25                 # a run does not start below this
FULL_MARGIN_BYTES = 64 * 2**20        # less room than this left at the end: some writer may have hit the limit
LAST = "events.csv"


def available_gb(meminfo: Path = Path("/proc/meminfo")) -> float:
    for line in meminfo.read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024 / 1e9
    raise OrchestratorError(f"no MemAvailable in {meminfo}")


def _mount(*argv: str) -> None:
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.returncode:
        raise OrchestratorError(f"{' '.join(argv)} failed: {r.stderr.strip()}")


def require_memory() -> None:
    free = available_gb()
    if free < MIN_AVAILABLE_GB:
        raise OrchestratorError(f"{free:.1f} GB memory available < {MIN_AVAILABLE_GB} GB: the run's files are kept "
                                "in memory while it runs; stop other work and try again")


def mount(run_dir: Path) -> Path:
    """Put a tmpfs over the (empty) run folder; return its second mount point, which to_disk() copies from."""
    ram = RAM_ROOT / run_dir.name
    ram.mkdir(parents=True)
    # noswap: swapped-out pages would bring the disk back in
    _mount("mount", "-t", "tmpfs", "-o", f"size={SIZE_GB}g,noswap", "tmpfs", str(ram))
    _mount("mount", "--bind", str(ram), str(run_dir))
    return ram


def copy_run(ram: Path, run_dir: Path) -> int:
    """Copy every file, LAST at the end; return the bytes copied. Raises if a copy is incomplete."""
    files = sorted((p for p in ram.rglob("*") if p.is_file()), key=lambda p: (p == ram / LAST, p))
    for d in sorted(p for p in ram.rglob("*") if p.is_dir()):
        (run_dir / d.relative_to(ram)).mkdir(exist_ok=True)
    total = 0
    for src in files:
        dst = run_dir / src.relative_to(ram)
        shutil.copyfile(src, dst)
        if dst.stat().st_size != src.stat().st_size:
            raise OrchestratorError(f"copy of {src.relative_to(ram)} to disk is incomplete")
        total += dst.stat().st_size
    return total


def to_disk(ram: Path, run_dir: Path) -> tuple[int, str]:
    """Uncover the run folder, copy the files into it, free the memory.
    Returns (bytes copied, "" or why the files may be cut short)."""
    if subprocess.run(["umount", str(run_dir)], capture_output=True).returncode:
        _mount("umount", "-l", str(run_dir))   # a leftover open log; `ram` still shows every file
    space = os.statvfs(ram)
    left = space.f_bavail * space.f_frsize
    total = copy_run(ram, run_dir)
    subprocess.run(["umount", "-l", str(ram)], capture_output=True)
    why = f"the run's files filled the {SIZE_GB} GB memory area" if left < FULL_MARGIN_BYTES else ""
    return total, why
