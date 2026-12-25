"""Run files kept in memory: the copy to disk and the memory limits (the mounts themselves need a container)."""
import shutil

import pytest

from quiclab import ram_files as rf
from quiclab.exceptions import OrchestratorError
from quiclab.runtime import run_finished


def _run(tmp_path):
    ram, disk = tmp_path / "ram", tmp_path / "disk"
    (ram / "publishers" / "pub").mkdir(parents=True)
    (ram / "empty").mkdir()
    disk.mkdir()
    (ram / "events.csv").write_text("event,at_s\nepoch,0\nend,600\n")
    (ram / "publishers" / "pub" / "a-pkts.csv").write_bytes(b"x" * 100_000)
    (ram / "zz.csv").write_text("last by name\n")
    return ram, disk


def test_copy_run_keeps_every_file_and_folder(tmp_path):
    ram, disk = _run(tmp_path)
    total = rf.copy_run(ram, disk)
    names = lambda d: sorted(str(p.relative_to(d)) for p in d.rglob("*"))  # noqa: E731
    assert names(ram) == names(disk)
    assert all((disk / p.relative_to(ram)).read_bytes() == p.read_bytes() for p in ram.rglob("*") if p.is_file())
    assert total == sum(p.stat().st_size for p in ram.rglob("*") if p.is_file())


def test_an_interrupted_copy_leaves_an_unfinished_run(tmp_path, monkeypatch):
    ram, disk = _run(tmp_path)
    copy = shutil.copyfile

    def fails_on_the_last_name(src, dst):
        if src.name == "zz.csv":
            raise OSError("disk full")
        return copy(src, dst)

    monkeypatch.setattr(rf.shutil, "copyfile", fails_on_the_last_name)
    with pytest.raises(OSError):
        rf.copy_run(ram, disk)
    assert run_finished(ram) and not run_finished(disk)


def test_a_run_needs_enough_memory(monkeypatch):
    monkeypatch.setattr(rf, "available_gb", lambda: rf.MIN_AVAILABLE_GB - 0.1)
    with pytest.raises(OrchestratorError, match="memory available"):
        rf.require_memory()
    monkeypatch.setattr(rf, "available_gb", lambda: rf.MIN_AVAILABLE_GB + 0.1)
    rf.require_memory()


def test_available_gb_reads_meminfo(tmp_path):
    (tmp_path / "m").write_text("MemTotal: 64000000 kB\nMemAvailable: 50000000 kB\n")
    assert rf.available_gb(tmp_path / "m") == pytest.approx(51.2)
