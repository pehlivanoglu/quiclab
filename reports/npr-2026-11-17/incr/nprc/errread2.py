#!/usr/bin/env python3
"""Error-rate reader without truth (user note 2026-11-23b, item 2; measurement only).

RefineFixed = errread.RefineErr with one fixed pair (p_miss, p_fa), the same for every data set and window.
RefineOnline = errread.RefineErr whose rates are re-estimated by the reader after every event from what it observed,
without the truth: in blocks that were not cut and had a majority (errread's rule),
  p_miss_hat = (N0 * p_miss0 + 0s among observed members of majority-1 blocks) / (N0 + observed members of those blocks)
  p_fa_hat   = (N0 * p_fa0   + 1s among observed members of majority-0 blocks) / (N0 + observed members of those blocks)
starting from the fixed pair (p_miss0, p_fa0); event i is read with the rates from events 1 .. i-1 (causal).
N0 = prior weight in member observations (FLAG: a measurement setting, 200, not a proposal). Rates are rounded to 1e-4
before use (FLAG: bounds the binomial-limit cache).
"""
import errread as ER

N0 = 200


class RefineFixed(ER.RefineErr):
    pass


class RefineOnline(ER.RefineErr):
    def __init__(self, clients, p_miss0, p_fa0, level, n0=N0):
        super().__init__(clients, p_miss0, p_fa0, level)
        self.m0, self.f0, self.n0w = p_miss0, p_fa0, n0
        self.trace = []

    def add(self, inside, outside, na):
        super().add(inside, outside, na)
        self.pm = round((self.n0w * self.m0 + self.d1) / (self.n0w + self.n1), 4)
        self.pf = round((self.n0w * self.f0 + self.d0) / (self.n0w + self.n0), 4)
        self.trace.append((self.pm, self.pf))
