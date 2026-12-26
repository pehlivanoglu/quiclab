"""The "Score" button: runs `python -m evaluation.campaign` on a campaign in the background, one at a time."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
from pathlib import Path

from evaluation.viewer import data
from quiclab import campaign as runner

ROOT = Path(__file__).resolve().parents[2]


class Busy(Exception):
    pass


class Job:
    def __init__(self, command: list[str] | None = None):
        self.command = command or [sys.executable, "-u", "-m", "evaluation.campaign"]
        self.lock, self.process, self.campaign, self.lines = threading.Lock(), None, "", []

    def start(self, root: Path, campaign: str) -> dict:
        folder = data.folder(root, campaign)
        with self.lock:
            if self.process and self.process.poll() is None:
                raise Busy(f"{self.campaign} is being scored; wait until it is done")
            if now := runner.running() or runner.running(root / ".campaign-lock"):
                raise Busy(f"runs are being recorded ({Path(now).name}); scoring now would disturb them")
            self.campaign, self.lines = campaign, []
            env = os.environ | {"PYTHONPATH": str(ROOT)}
            self.process = subprocess.Popen([*self.command, str(folder)], cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, start_new_session=True)
            threading.Thread(target=self._read, args=(self.process, self.lines), daemon=True).start()
        return self.status()

    @staticmethod
    def _read(process, lines: list[str]) -> None:
        for line in process.stdout:
            lines.append(line.rstrip())
        process.wait()

    def status(self) -> dict:
        if self.process is None:
            return {"state": "none", "campaign": ""}
        code, lines = self.process.poll(), list(self.lines)
        steps = [m for x in lines if (m := re.match(r"(\d+)/(\d+) ", x))]
        return {"state": "running" if code is None else "failed" if code else "done", "campaign": self.campaign,
                "done": int(steps[-1][1]) if steps else 0, "total": int(steps[-1][2]) if steps else 0, "text": "\n".join(lines[-8:])}

    def stop(self) -> None:
        """The viewer ends: its scoring ends too. The runs that are done are kept"""
        if self.process and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
