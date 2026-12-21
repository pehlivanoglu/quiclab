import json,numpy as np
from collections import Counter
D=[]
for x in open('../../npr-step0b-2026-11-17/rows.jsonl'):
    r=json.loads(x)
    if 'error' in r or not r['truth']: continue
    lv=[frozenset(v['members']) for v in r['truth'].values() if v['level']=='leaf' and len(v['members'])>=2]
    ev=r['cands']['E1-0.5']
    def z(g,e):
        obs=[c for c in g if c not in e['na']]
        return None if not obs else sum(c in e['ones'] for c in obs)*2>=len(obs)
    for i in range(len(lv)):
        for j in range(i+1,len(lv)):
            D.append(sum(1 for e in ev if (a:=z(lv[i],e)) is not None and (b:=z(lv[j],e)) is not None and a!=b))
D=np.array(D); print('true leaf pairs',len(D),'disagree events min/p5/p10/p50',D.min(),np.percentile(D,5),np.percentile(D,10),np.median(D))
c=Counter(np.minimum(D,6)); print({k:c[k] for k in sorted(c)})
