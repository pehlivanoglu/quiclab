import yaml,json,os,sys,glob,collections
S='/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/setup'
dev=set(x.rstrip('/') for x in open(S+'/dev-runs.txt').read().split())
ho=set(x.rstrip('/') for x in open(S+'/heldout-runs.txt').read().split())
C=['/home/ubuntu/Research/Repos/multirelay/quiclab/.runs/'+c for c in ['2026-11-14_1818_v3','2026-11-16_0105_v4-K1','2026-11-16_0105_v4-K2','2026-11-16_0105_v4-K3','2026-11-19_2030_v4-rerun']]+['/mnt/sbddisk/quiclab/.runs/2026-11-19_2213_v4-K5','/mnt/sbddisk/quiclab/.runs/2026-11-20_2211_v4-K5-rerun']
out=[]
for c in C:
    for r in sorted(glob.glob(c+'/v*-r[0-9]*')):
        if not os.path.isdir(r): continue
        n=os.path.basename(r)
        pj=r+'/v3-plan.json'
        if not os.path.exists(pj): print('noplan',r); continue
        p=json.load(open(pj)); t=yaml.safe_load(open(r+'/topology.yaml'))
        pub=list(t['publishers'].values())[0]
        subs={k:v for k,v in t['subscribers'].items() if k!='sub-ctrl'}
        jit=set();loss=set();lim=set()
        for l in t.get('links',[]):
            for d in ('forward','reverse','both','params'):
                pass
        s=yaml.safe_dump(t.get('links',[]))
        import re
        jit=sorted(set(re.findall(r'jitter_ms: ([0-9.]+)',s)))
        loss=sorted(set(re.findall(r'loss[a-z_]*: ([0-9.]+)',s)))
        sc=yaml.safe_load(open(r+'/scenario.yaml'))
        jf=set();jr=set();lossv=set();labs=collections.Counter()
        for l in sc.get('links',[]):
            for d,st in (('forward',jf),('reverse',jr)):
                if isinstance(l.get(d),dict) and l[d].get('jitter_ms') is not None: st.add(l[d]['jitter_ms'])
        for e in sc.get('events',[]):
            if e.get('loss_pct'): lossv.add(e['loss_pct'])
            lb=(e.get('label') or e.get('type') or '').split(' ')[0]; labs[lb]+=1
        rec=dict(jf=sorted(jf),jr=sorted(jr),lossv=sorted(lossv),labs=dict(labs),run=n,camp=os.path.basename(c),block=p['block'],type=p['type'],variant=p['variant'],topo=p['topology'],aqm=p['aqm'],seed=p['seed'],
          s=p.get('s'),U=p.get('U'),point=p.get('point'),bg=p.get('bg_mode'),rtt=p.get('rtt_set'),pf=p.get('pfifo_limit_ms'),stim=p.get('stimulus'),phase=p.get('phase'),
          topo_opts=p.get('topology_opts'),cc=pub.get('cc_algo'),fps=pub.get('fps'),gop=pub.get('gop_ms'),ip=pub.get('ip_ratio'),sb=pub.get('send_buffer_ms'),ax=pub.get('adapt_x'),af=pub.get('adapt_floor'),
          nsub=len(subs),rates=sorted(v.get('rate_kbps') for v in subs.values()),buf=sorted(set(v.get('buffer_ms') for v in subs.values()),key=str),
          phases=sorted(set(v.get('phase_ms') for v in subs.values()),key=str),acc=sorted(set((p.get('access_delay_ms') or {}).values())),jit=jit,loss=loss,
          set='dev' if r in dev else ('ho' if r in ho else ''))
        out.append(rec)
json.dump(out,open(S+'/var/runs.json','w'))
print(len(out))
