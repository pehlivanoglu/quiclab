import sys, json, time
sys.path[:0] = ['.', '..']
import npr_b_incr  # noqa  frozen first
import step12, nprc, synth_groups as S
S.RHO = None
clients, truth, events = S.synth()
leaves = {n: frozenset(v['members']) for n, v in truth.items() if v['level'] == 'leaf'}
for mode, ebh in (("doubling", False), ("fixed", False), ("doubling", True)):
    rd = nprc.Reader(clients, refresh=mode, ebh=ebh); t = time.process_time(); out = []
    for i, e in enumerate(events[:300], 1):
        rd.add(step12.matrix_col(e, clients))
        if i in (50, 100, 300):
            G = [frozenset(g) for g in rd.read()['groups'][0.05]]
            whole = sum(g in leaves.values() for g in G)
            part = sum(1 for g in G if sum(1 for m in leaves.values() if g & m) == 1 and g not in leaves.values())
            out.append((i, len(G), whole, part, round(time.process_time() - t, 1)))
    print(mode, 'ebh' if ebh else '', out, 'accepted', rd.accepted[:8])
