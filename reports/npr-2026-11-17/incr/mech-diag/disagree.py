import sys,json,numpy as np
sys.path[:0]=['.']
import synth_groups as S
for rho,w in ((None,'npr-b'),(None,'npr-a'),(0.0,'npr-b'),(0.0,'npr-a')):
    S.RHO=rho; clients,truth,events=S.synth()
    leaves={n:frozenset(v['members']) for n,v in truth.items() if v['level']=='leaf'}
    R=[json.loads(x) for x in open(f'synth-groups-{w}{S.tag()}.jsonl') if '"members"' in x]
    for r in R[-1:]:
        T=r['event']; ev=events[:T]
        def z(g,e):
            obs=[c for c in g if c not in e['na']]
            if not obs: return None
            return sum(c in e['ones'] for c in obs)*2>=len(obs)
        def dis(a,b):
            d=0
            for e in ev:
                e={'ones':set(e['ones']),'na':set(e['na'])}
                za,zb=z(a,e),z(b,e)
                if za is not None and zb is not None and za!=zb: d+=1
            return d
        fr=[frozenset(g) for g in r['members']]
        fr=[g for g in fr if sum(1 for m in leaves.values() if g&m)==1 and g not in leaves.values()]
        out=[]
        for g in fr:
            L=[m for m in leaves.values() if g&m][0]
            if len(g)<2 or len(L-g)<2: continue
            out.append((len(g),dis(g,L-g)))
        tl=sorted(leaves.values(),key=len); tru=[dis(tl[i],tl[j]) for i in range(5) for j in range(i+1,5)]
        print(w,S.tag() or 'rho0.4','event',T,'false fragments vs rest of leaf: n',len(out),'disagree events p50/max',
              np.median([d for _,d in out]) if out else None, max([d for _,d in out]) if out else None,
              '| true leaf pairs disagree min/p50', min(tru), np.median(tru))
