"""Where a run folder or cache lives (user rule 2026-11-21): look under quiclab first; if it is not there, look under
the same relative path on the external disk. No symlinks. The external disk's root is the first line of
quiclab/.external-disk (absolute path; the quiclab-relative layout is mirrored under it); without that file only
quiclab is searched.

    from runpath import resolve, run_dir, ext_root
    resolve(Path(".../quiclab/.runs/<campaign>/<run>"))   -> the existing location (quiclab, else external), or the
                                                            quiclab path when neither exists
    run_dir("<campaign>", "<run>")                        -> resolve(quiclab/.runs/<campaign>/<run>)
Frozen tools are not edited: they are given the resolved path.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # quiclab
_CONF = ROOT / ".external-disk"


def ext_root() -> Path | None:
    if _CONF.exists():
        line = _CONF.read_text().strip().splitlines()
        if line and line[0].strip():
            return Path(line[0].strip())
    return None


def resolve(p) -> Path:
    p = Path(p)
    if p.exists():
        return p
    ext = ext_root()
    if ext is None:
        return p
    try:
        rel = p.resolve().relative_to(ROOT) if p.is_absolute() else p
    except ValueError:
        return p
    q = ext / rel
    return q if q.exists() else p


def run_dir(campaign: str, run: str) -> Path:
    return resolve(ROOT / ".runs" / campaign / run)


def campaign_dir(campaign: str) -> Path:
    return resolve(ROOT / ".runs" / campaign)
