"""C9 Part 1: deferred hard cut (a new reader variant; C/readers.Reader with the hard cut replaced by a waiting cut).

A block that fails the miss-side tolerance in event i is not cut at i's close. A *waiting cut* is kept:
(block b, marked side I, unmarked side O, origin event i, close_i). Every later event j inside the wait updates it:
a client of O marked in j moves to I (a *late mark*). The wait ends
  - T = 1 / 2 / 5 s: at the first event with t0 > close_i + T (before that event is read), or at the end of the run;
  - T = "next": after the next event (i + 1, whatever its start) has been read.
At the end the event is applied to b with the updated sides (Reader._block with tolerance test): if b now passes the
miss-side tolerance, no cut is made and the event counts as a kept event (its counters move then); otherwise the hard
cut is made with the updated sides (unjudged members pending, as before).

Details (P; policy "absorb" is the proposal, "count" the one alternative):
  1. another event touching b while the cut waits:
       absorb - its marks of b's members are used only by the waiting cut (late marks O -> I); the event is not read
                for b (no tolerance test, no counters, no second cut);
       count  - the event is also read for b as usual (tolerance test, counters, deviation cuts); if b would be
                hard-cut again in it, that cut joins the waiting one (its late marks were already taken).
  2. counters of the waiting event: updated when the wait ends, with the updated marks (both policies). (Alternative
     not run: at once with the marks at the close; a cut afterwards resets them anyway.)
  3. the late mark also counts for the later event: absorb - no; count - yes.
Only the hard cut waits. Deviation cuts and R2's alone cut act at once (they are counts over many events).
If b is split by another rule while its cut waits (possible under "count"), the wait is dropped (counted).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "C"))
import readers as RD  # noqa: E402


class DeferReader(RD.Reader):
    def __init__(self, clients, p_miss, p_fa, level, mode, events, wait, policy):
        super().__init__(clients, p_miss, p_fa, level, mode=mode)
        assert policy in ("absorb", "count") and (wait == "next" or wait > 0)
        self.events, self.wait, self.policy = events, wait, policy
        self.waits = {}           # block id -> {"I", "O", "ev", "j", "close", "late": [(client, j)]}
        self.latelog = []         # (origin idx, client, idx of the later event)
        self.dropped = 0          # waits dropped because the block changed
        self.resolved = []        # (origin idx, applied idx, cut?: bool, seconds waited)
        self.max_waits = self.max_held = 0
        self._resolving = False

    # ------------------------------------------------------------- hooks
    def _hard(self, b, i, o, n, k, ev, hot, extra=None):
        if self._resolving:
            return super()._hard(b, i, o, n, k, ev, hot, extra)
        if b in self.waits:              # "count": a second would-be cut joins the waiting one
            return
        j = ev - 1
        self.waits[b] = {"I": set(i), "O": set(o), "ev": ev, "j": j, "close": self.events[j][1], "late": []}

    def _resolve_wait(self, b, now_j, t_applied):
        w = self.waits.pop(b)
        if b not in self.block or not self.block[b]:
            self.dropped += 1
            return
        g = self.block[b]
        i, o = w["I"] & g, w["O"] & g
        ncut = len(self.cutlog)
        self._resolving = True
        try:
            self._block(b, i, o, w["ev"], set(), set())
        finally:
            self._resolving = False
        cut = any(x[1] == "hard" for x in self.cutlog[ncut:])
        for x in self.cutlog[ncut:]:
            if x[1] == "hard":
                x[5]["origin"] = w["j"]
                x[5]["late"] = list(w["late"])
                x[5]["t_applied"] = t_applied
        self.resolved.append((w["j"], now_j, cut, t_applied - w["close"]))

    # ------------------------------------------------------------- event
    def add(self, inside, outside, na):
        self.t += 1
        j = self.t - 1
        t0, close = self.events[j][0], self.events[j][1]
        if self.wait != "next":
            for b in sorted(self.waits, key=lambda x: self.waits[x]["j"]):
                if t0 > self.waits[b]["close"] + self.wait:
                    self._resolve_wait(b, j, self.waits[b]["close"] + self.wait)
        held = set()
        for b, w in self.waits.items():
            late = w["O"] & inside
            if late:
                w["I"] |= late
                w["O"] -= late
                for c in sorted(late):
                    w["late"].append((c, j))
                    self.latelog.append((w["j"], c, j))
            held |= self.block.get(b, set())
        self.max_waits = max(self.max_waits, len(self.waits))
        self.max_held = max(self.max_held, len(held))
        if self.policy == "absorb" and held:
            ins, outs = inside - held, outside - held
        else:
            ins, outs = inside, outside
        self._event(ins, outs, self.t)
        # pending clients are resolved with the event's full marks (a pending client is in no block, never held)
        if self.wait == "next":
            for b in [b for b, w in self.waits.items() if w["j"] < j]:
                self._resolve_wait(b, j, close)

    def open_at_end(self):
        return len(self.waits)
