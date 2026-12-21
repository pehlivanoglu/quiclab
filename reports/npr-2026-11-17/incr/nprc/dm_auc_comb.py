import sys,json,numpy as np
from collections import defaultdict
sys.path[:0]=['.']
import dm_eval as E, het2
from scipy.stats import mannwhitneyu
F=E.load_feat(); rows={json.loads(x)['run']:json.loads(x) for x in open('../../../npr-step0b-2026-11-17/rows.jsonl') if x.strip()}
sb=het2.stepb_index()
for key in ('alarm|2|0.5','w|2|0.5'):
    d=defaultdict(lambda:defaultdict(list))
    for run,j in F.items():
        if run not in sb: continue
        r=rows[run]; b=json.loads(sb[run]); tr=r["truth"]
        stims=defaultdict(list)
        for st in b.get('stimuli',[]):
            if st[2] in tr:
                for c in tr[st[2]]['members']: stims[c].append((st[0],st[1]))
        gq={c:[(g['t0'],g['t1']) for g in f.get('gtq',[]) if g.get('dir','forward')=='forward'] for c,f in b['flows'].items()}
        ev=r['cands']['E1-0.5']
        for e in j['events']:
            E1=ev[e['i']]
            for c,fc in e['c'].items():
                f=fc.get(key)
                if f is None or f[E.F_SLOPE] is None or fc['x'] is None: continue
                if fc['member']: cls='m1' if fc['x']==1 else 'm0'
                else:
                    S=het2.ovl(stims[c],E1['t0'],E1['close']); Q=het2.ovl(gq.get(c,[]),E1['t0'],e['ends']['alarm'])
                    cls='S' if S else ('Q' if Q else 'calm')
                d[j.get('aqm')][cls].append(f[E.F_SLOPE])
    print(key)
    for a in sorted(d,key=str):
        x=d[a]
        au=lambda p,q: mannwhitneyu(p,q).statistic/(len(p)*len(q)) if p and q else float('nan')
        print('   %-9s members vs calm %.2f | non-alarmed vs calm %.2f | members vs all non-members %.2f | n m %d m0 %d calm %d Q %d S %d'%(a,au(x['m1']+x['m0'],x['calm']),au(x['m0'],x['calm']),au(x['m1']+x['m0'],x['calm']+x['Q']+x['S']),len(x['m1']),len(x['m0']),len(x['calm']),len(x['Q']),len(x['S'])))
