#!/usr/bin/env python3
"""GCC overuse + normalised F1 (A-F1), hold without F4, with its OWN normalisation gate (user 2026-12-02).

Independent of the primary detector: this module imports only numpy and math. It never runs run_cusum, never reads
the primary detector's score g, quiet state or any score-dependent flag, and keeps its own mu / var of F1.

Inputs (per flow; all stateless features of the tick frame, shadow_v2_step1 / ticks_for, computed from the ACK record
and not from any detector state):
  t[k]      end time of tick k (s, run clock; one tick per 33 ms)
  F1[k]     queueing delay estimate (ms): per-tick minimum of the per-ACK one-way delay minus the running minimum
  lost[k]   packets declared lost in tick k
  srtt[k]   smoothed RTT (ms)
  masked[k], no_data[k]   BBR phase mask / no ACK in the tick
  gspans    GCC overuse spans [(start, end)] timed at the ACK's arrival at the sender (R/gccack.py)

Normalisation (same equations as shadow_v2_step3.run_cusum for the F1 feature; only the update gate differs):
  - first T_WARM = 3 s: F1 of the first 91 CALM ticks gives mu = mean, var = population variance; the flow is ARMED on
    the tick that reaches the 91st (no z on that tick), as in the original
  - after arming: z = clip((F1 - mu) / max(sqrt(var), 1 ms), +-4), computed with the baseline BEFORE this tick's update
  - update (EWMA, a = T / 60 s): d = F1 - mu; mu += a d; var += a (d (F1 - mu) - var), only on CALM ticks with a
    valid F1
Own calm gate (replaces "the primary detector's score stayed below 0.125 over the previous 30 ticks"):
  quiet_now[k] = valid F1 and GCC not overusing at t[k] and z[k] < 1 and no loss within T_clear   (pre-arming, where z
                 is not defined: valid F1 and not overusing and no recent loss)
  calm[k]      = quiet_now held on every one of the previous 30 ticks (all available ticks if fewer than 30)
  Invalid ticks (masked, no data, F1 not finite) are never quiet, never update mu / var, and have no z.
Alarm (A-F1, F4-free hold):
  open     the first tick at or after a GCC overuse start: if F1 is valid and z >= 1 the alarm starts at the overuse
           start; otherwise this overuse interval is dropped (confirmation at the initial opportunity only)
  stays    GCC still overusing, or (valid F1 and z >= 1), or a loss within T_clear = max(0.3 s, 2 srtt)
  frozen   on an invalid tick the clearing timer neither advances nor resets (missing evidence is neither congestion
           nor recovery)
  closes   after T_clear of consecutive valid ticks with none of the above
Known limitation (documented, no extra adaptation rule): after a lasting upward shift of the path's base delay F1 stays
>= 1 sigma above mu, quiet_now stays False, mu / var never update and the alarm never clears (the gate freezes).
Deviations from the A-F1 baseline (ourhold): own calm gate; explicit validity (the baseline carries the last valid z
over masked ticks and reads a non-finite F1 as z = 0); the clearing timer counts valid ticks only; loss on any tick
counts as a loss; the baseline's calm ticks are decided by the primary detector's score history.
"""
import math

import numpy as np

DELTA, Z_MAX, TAU_S, T_WARM_S, LAG_S, F1_FLOOR = 2.0, 4.0, 60.0, 3.0, 1.0, 1.0
Z_ON = DELTA / 2


def indep_alarms(t, F1, lost, srtt, masked, no_data, gspans, held_only=False, trace=False, confirm="start"):
    """confirm "start": z(F1) >= 1 on the first tick at or after the overuse start, alarm starts at the overuse start
    (A); "any": z(F1) >= 1 on any tick while that overuse span lasts, alarm starts at that tick (A'). Spans are
    (start, end, overuse start that activated the alarm)."""
    assert confirm in ("start", "any"), confirm
    n = len(t)
    T = round(float(t[1] - t[0]), 6)
    warm, lag, a = int(round(T_WARM_S / T)), int(round(LAG_S / T)), T / TAU_S
    starts = sorted((float(x), float(y)) for x, y in gspans)
    gi = 0                                   # next span whose start has not passed yet
    ov_end = -1.0                            # end of the GCC overuse span covering the current tick, else -1
    cur_spans = []                           # spans that started and not yet ended
    mu = var = 0.0
    armed = None
    init, calm_count = [], 0
    flags = []                               # quiet_now of the previous ticks (at most `lag`)
    last_loss = -math.inf
    out, on, start, quiet_time, below, last_end, engaged = [], False, None, 0.0, False, -1.0, False
    origin = None
    pending = None
    n_valid = 0
    tr = {k: np.full(n, np.nan) for k in ("mu", "sigma", "z", "calm", "update", "quiet", "overusing", "valid", "alarm")} if trace else None
    n_update = 0
    frozen_run = longest_frozen = 0
    for k in range(n):
        tk = float(t[k])
        while gi < len(starts) and starts[gi][0] <= tk:
            cur_spans.append(starts[gi])
            gi += 1
            new_start = starts[gi - 1]
            if on:
                last_end = max(last_end, new_start[1])
            else:
                pending = new_start          # confirmation is decided on this tick (initial opportunity)
        cur_spans = [s for s in cur_spans if s[1] >= tk]
        overusing = any(s[0] <= tk <= s[1] for s in cur_spans)
        if lost[k] > 0:
            last_loss = tk
        t_clear = max(0.3, 2 * (srtt[k] / 1000 if np.isfinite(srtt[k]) else 0.0))
        recent_loss = tk - last_loss <= t_clear
        valid = not (masked[k] or no_data[k]) and np.isfinite(F1[k])
        n_valid += int(valid)
        calm = all(flags)                    # previous <= lag ticks; empty -> True (as the original at k = 0)
        z = None
        if armed is None:
            quiet = valid and not overusing and not recent_loss
            if valid and calm:
                init.append(float(F1[k]))
                calm_count += 1
                if calm_count >= warm:
                    armed = k
                    v = np.array(init)
                    mu, var = float(v.mean()), float(v.var())
        else:
            if valid:
                z = max(-Z_MAX, min(Z_MAX, (float(F1[k]) - mu) / max(math.sqrt(max(var, 0.0)), F1_FLOOR)))
            quiet = valid and z is not None and not overusing and z < Z_ON and not recent_loss
            upd = valid and calm
            if tr is not None:
                tr["update"][k] = float(upd)
            if upd:
                d = float(F1[k]) - mu
                mu += a * d
                var += a * (d * (float(F1[k]) - mu) - var)
                n_update += 1
                longest_frozen = max(longest_frozen, frozen_run)
                frozen_run = 0
            else:
                frozen_run += 1
        flags.append(quiet)
        if len(flags) > lag:
            flags.pop(0)
        if tr is not None:
            tr["mu"][k], tr["sigma"][k] = (mu, math.sqrt(max(var, 0.0))) if armed is not None else (np.nan, np.nan)
            tr["z"][k] = z if z is not None else np.nan
            tr["calm"][k], tr["quiet"][k], tr["overusing"][k], tr["valid"][k] = float(calm), float(quiet), float(overusing), float(valid)
        # ---- alarm
        if armed is not None and k > armed:
            if not on and pending is not None:
                if valid and z is not None and z >= Z_ON:
                    on, quiet_time, below, last_end, engaged = True, 0.0, False, pending[1], False
                    start, origin = (pending[0] if confirm == "start" else tk), pending[0]
                    pending = None
                elif confirm == "start" or tk >= pending[1]:
                    pending = None           # A: initial opportunity only; A': the overuse span has ended
            if on:
                hold = (valid and z is not None and z >= Z_ON) or recent_loss
                if tk > last_end and hold:
                    engaged = True
                if tk <= last_end or hold:
                    below = False
                elif valid:
                    quiet_time = quiet_time + T if below else 0.0
                    below = True
                    if quiet_time >= t_clear:
                        if engaged or not held_only:
                            out.append((start, tk, origin))
                        on, engaged = False, False
        else:
            pending = None
        if tr is not None:
            tr["alarm"][k] = float(on)
    if on and (engaged or not held_only):
        out.append((start, float(t[-1]), origin))
    stats = {"armed_tick": armed, "updates": n_update, "valid_ticks": n_valid,
             "longest_frozen_s": max(longest_frozen, frozen_run) * T, "ticks": n}
    return {"spans": out, "trace": tr, "stats": stats}
