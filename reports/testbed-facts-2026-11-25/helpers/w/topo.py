import json,sys,statistics as st,collections as C,os,re,math
S=sys.argv[1]
T=C.defaultdict(lambda:{'dev':0,'heldout':0,'nc':set(),'hops':C.Counter(),'unshaped':set(),'pts':set(),'caps':[], 'acc':set()})
capby=C.defaultdict(list); lim=C.defaultdict(list); qd=C.defaultdict(C.Counter); ecn=C.Counter(); missq=0
cc=C.Counter()
for grp in ['dev','heldout']:
    for r in [l.strip() for l in open(f'{S}/{grp}-runs.txt') if l.strip()]:
        d=json.load(open(os.path.join(r,'v3-plan.json')))
        t=T[d['topology']]; t[grp]+=1
        t['nc'].add(len(d['access_delay_ms'])); t['pts'].add((d['s'],d['U'],d.get('point')))
        t['acc'].update(d['access_delay_ms'].values())
        cc[(grp,str(d.get('topology_opts')))]+=1
        for e,v in d['egress'].items():
            if v['shaped']:
                t['hops'][f"{e}:{v['hop']}"]+=1; t['caps'].append(v['C_e_mbps']); capby[(grp,d['s'],d['U'])].append(v['C_e_mbps'])
                if d['aqm'] in('pfifo','mixab'): lim[(grp,d['pfifo_limit_ms'])].append(math.ceil(v['C_e_mbps']*1e6*d['pfifo_limit_ms']/1000/12000))
            else: t['unshaped'].add(f"{e}:{v['hop']}")
        p=os.path.join(r,'qdiscs.txt')
        if not os.path.exists(p): missq+=1; continue
        for line in open(p):
            if line.startswith('qdisc'):
                kind=line.split()[1]
                if kind in('htb','netem','clsact'): continue
                g=re.sub(r'qdisc \S+ \S+ parent \S+ ','',line.strip())
                g=re.sub(r'(limit|memory_limit|quantum|flows|drop_batch|target|interval|tupdate|alpha|beta) \S+',lambda m:m.group(0),g)
                qd[(grp,d['aqm'],kind)][g]+=1
                if re.search(r'\becn\b',g): ecn[(grp,kind,'ecn')]+=1
                else: ecn[(grp,kind,'no-ecn-word')]+=1
print('missing qdiscs.txt',missq)
for k,t in T.items():
    print(k,'dev',t['dev'],'ho',t['heldout'],'clients',sorted(t['nc']),'acc',sorted(t['acc']),'pts',sorted(t['pts'],key=str),'unshaped',sorted(t['unshaped']))
    print('   shaped',dict(t['hops']),'C',min(t['caps']),st.median(t['caps']),max(t['caps']))
for k,v in sorted(capby.items(),key=str): print('cap',k,min(v),st.median(v),max(v),len(v),sorted(set(v)))
for k,v in sorted(lim.items(),key=str): print('pfifo pkts',k,min(v),st.median(v),max(v),len(v))
for k,v in sorted(qd.items()):
    print('QD',k); [print('     ',n,g) for g,n in v.most_common(6)]
print(dict(ecn)); print(dict(cc))
