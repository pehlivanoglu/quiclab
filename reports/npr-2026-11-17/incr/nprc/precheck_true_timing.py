import sys,json,numpy as np
from math import log
sys.path[:0]=['.','..']
import precheck as P
rows=[json.loads(x) for x in open('../../../npr-step0b-2026-11-17/rows.jsonl') if x.strip()]
out=[]
for r in rows:
    if 'error' in r or not r['truth']: continue
    lv=[sorted(v['members']) for v in r['truth'].values() if v['level']=='leaf' and len(v['members'])>=2]
    evn=[P.norm(e) for e in r['cands']['E1-0.5']]
    for i in range(len(lv)):
        for j in range(i+1,len(lv)):
            A,B=lv[i],lv[j]; s=P.Split(); first=None; dis=0
            for t,e in enumerate(evn,1):
                oa=[c for c in A if c not in e['na']]; ob=[c for c in B if c not in e['na']]
                xa=sum(c in e['ones'] for c in oa); xb=sum(c in e['ones'] for c in ob)
                if oa and ob and (2*xa>=len(oa))!=(2*xb>=len(ob)): dis+=1
                s.add(len(oa),xa,len(ob),xb)
                if first is None and s.logE>=log(20): first=(t,dis)
            out.append((first,dis,len(evn)))
acc=[o for o in out if o[0]]; rej=[o for o in out if not o[0]]
print('accepted',len(acc),'rejected',len(rej),'rejected disagree counts',sorted(o[1] for o in rej))
print('events to accept p50/p90/max',np.percentile([o[0][0] for o in acc],[50,90,100]),'disagreements at accept p50/max',np.median([o[0][1] for o in acc]),max(o[0][1] for o in acc),'of events p50',np.median([o[2] for o in acc]))
