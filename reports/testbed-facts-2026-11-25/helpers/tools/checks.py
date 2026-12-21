import json,sys,collections
from pathlib import Path
S=Path('/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/setup')
for name in ['dev-runs.txt','heldout-runs.txt']:
    runs=[Path(l.strip()) for l in open(S/name) if l.strip()]
    cnt=collections.Counter(); fails=collections.defaultdict(list); miss=[]
    for r in runs:
        camp=r.parent.name.split('_')[-1]
        p=r/'v3-checks.json'
        if not p.exists(): miss.append(str(r)); continue
        d=json.load(open(p))
        for k in ['1_load_share','2_ecn','3_mtu','4_health','5_surge','6_phase']:
            v=d.get(k); ok=v.get('ok') if isinstance(v,dict) else v
            if ok is False: fails[k].append((camp,r.name))
        q=r/'v4-checks.json'
        if q.exists():
            e=json.load(open(q))
            for k in ['path','pause','salvo']:
                v=e.get(k); ok=v.get('ok') if isinstance(v,dict) else v
                if ok is False: fails['v4_'+k].append((camp,r.name))
                if v is not None: cnt['v4_'+k+'_applied']+=1
        else: cnt['no_v4checks']+=1
    print(name,len(runs),'missing v3-checks',len(miss),dict(cnt))
    for k,v in fails.items(): print('  FAIL',k,len(v),collections.Counter(c for c,_ in v),[n for _,n in v][:40])
