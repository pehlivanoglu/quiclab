import sys,json,numpy as np
sys.path[:0]=['.']
import npr_b_incr as I, step12
rows='../../npr-step0b-2026-11-17/rows.jsonl'
for x in open(rows):
    r=json.loads(x)
    if not (r['run'].startswith('v4-G1-sburst-n24') or r['run'].startswith('v4-G1-sburst-n40')): continue
    cl=list(r['clients']); ev=r['cands']['E1-0.5']; rd=I.ReaderBIncr(cl)
    for e in ev: rd.add(step12.matrix_col(e,cl))
    G=[frozenset(g) for g in rd.read((0.05,))['groups'][0.05]]
    leaf=frozenset(cl)
    def z(g,e):
        obs=[c for c in g if c not in e['na']]
        return None if not obs else sum(c in e['ones'] for c in obs)*2>=len(obs)
    out=[]
    for g in G:
        if g==leaf or len(leaf-g)<1: continue
        d=sum(1 for e in ev if (a:=z(g,e)) is not None and (b:=z(leaf-g,e)) is not None and a!=b)
        out.append((len(g),d))
    print(r['run'],len(ev),'events; groups',len(G),'fragments (size, disagree events):',sorted(out,reverse=True))
