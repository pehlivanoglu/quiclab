"""Where simulation run sets and caches are found: under quiclab/ first, else under the same relative path on the
external disk (user 2026-11-21: a 1 TB hard disk at /mnt/sbddisk, slow; READ ONLY for this session: the user keeps
backups there and moves finished, analysed runs there by hand; no running work ever writes to it; no symlinks).

The external root is the first line of quiclab/.external-disk (the same file as the analysis session's
reports/runpath.py): the absolute path of the quiclab mirror on that disk, /mnt/sbddisk/quiclab (attached 2026-11-21,
ext4, fstab). Reads from it are slow: a batch that would read a whole set from there should get the set copied back
first (the user does that). Missing or empty file = no external disk: every function returns its input, so
every tool behaves exactly as before. Emulation output (.runs/) is never looked up there (user: no emulation output on
that disk).

    resolve(p)       an existing path: p if it exists, else the external twin if that exists, else p
    external(p)      the external twin of a quiclab path (None without an external disk)
"""

from __future__ import annotations

import os
from pathlib import Path

QUICLAB = Path(__file__).resolve().parents[2]
EXT_FILE = QUICLAB / ".external-disk"


def ext_root() -> Path | None:
    if not EXT_FILE.exists():
        return None
    line = EXT_FILE.read_text().strip().splitlines()
    return Path(line[0]).expanduser() if line and line[0].strip() else None


def external(p: Path) -> Path | None:
    root = ext_root()
    p = Path(p).absolute()
    if root is None or not p.is_relative_to(QUICLAB) or p.relative_to(QUICLAB).parts[:1] == (".runs",):
        return None
    return root / p.relative_to(QUICLAB)


def resolve(p: Path) -> Path:
    p = Path(p)
    if p.exists():
        return p
    e = external(p)
    return e if e is not None and e.exists() else p
