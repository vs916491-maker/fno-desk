import pandas as pd,numpy as np,json,glob
t=json.load(open(glob.glob('/tmp/claude-tool-results/*/toolu_019uT9*')[0]))['result']
s=pd.DataFrame(json.JSONDecoder().raw_decode(t[t.index('[{"json_agg"'):])[0][0]['json_agg'],columns='key rank score entry stop res net r kind'.split())
k=s.key.str.split('|',expand=True); s['tab']=k[0].str.upper(); s['sym']=k[1]; s['d']=np.where(k[2]=='Long',1,-1); s['t']=pd.to_datetime(k[3])
b=pd.read_pickle('ev.pkl'); v=pd.read_pickle('v2.pkl'); H=b[b.v.str.startswith('H')]
for tab in('PA','PO'):
    l=s[(s.tab==tab)&(s.t>='2026-12-08')]; m=l.merge(H[H.tab==tab],on=['sym','t','d'],how='left',suffixes=('_l',''))
    f=m[m.v.notna()&m.net_l.notna()]
    print(tab,'live',len(l),'found',m.v.notna().sum(),'v2 also',m.v2.eq(True).sum(),'| finished both',len(f),'live avg %.2f replay %.2f'%(f.net_l.mean(),f.net.mean()),'within .15: %.0f%%'%((f.net_l-f.net).abs().lt(.15).mean()*100),'| not found:',m[m.v.isna()].kind_l.value_counts().to_dict())
    h=v[(v.tab==tab)&v.v.str.startswith('H')&v.top&(v.t>='2026-12-08')]; print('   replay top5 since 8 Dec',len(h),'of which in live',h.merge(l,on=['sym','t','d']).shape[0])
rng=np.random.default_rng(2)
def day(x): return x.groupby('day').net.agg(['sum','size'])
P=v[v.top]
print('difference vs 1-hour, same tab (avg net per trade), 90% range by resampling days')
for tab in('PA','PO'):
    q=P[P.tab==tab]; names=sorted(q.v.unique()); idx=sorted(q.day.unique()); T={n:day(q[q.v==n]).reindex(idx).fillna(0).to_numpy() for n in names}
    for n in names[1:]:
        o=[]
        for _ in range(4000):
            i=rng.integers(0,len(idx),len(idx)); a=T[n][i].sum(0); c=T[names[0]][i].sum(0); o.append(a[0]/a[1]-c[0]/c[1])
        print(tab,n,'%+.2f'%(q[q.v==n].net.mean()-q[q.v==names[0]].net.mean()),np.percentile(o,[5,95]).round(2),'signals/day %.1f'%(len(q[q.v==n])/22))
N=pd.read_csv('/home/claude/fno-desk/research/nifty_1d.csv',index_col=0,parse_dates=True).Close; print(N['2026-11-20':].round(0).to_string())
x=P[(P.tab=='PO')]; print(x.groupby(['v','d',pd.cut(x.oim,[0,2.5,4,1e9])],observed=True).net.agg(['size','mean']).round(2).unstack().to_string())
for tab in('PA','PO'):
  for n,q in P[P.tab==tab].groupby('v'): 
    g=q.sort_values('ent'); g=g[~g.duplicated(['sym','d','day'])]; print(tab,n,'first per stock/day',len(g),round(g.net.mean(),2),'| top 5 best trades removed',round(q.net.sort_values()[:-5].mean(),2))
