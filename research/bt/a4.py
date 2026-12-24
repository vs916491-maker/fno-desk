exec(open('ana.py').read().split("if __name__=='__main__'")[0])
v=b[b.v2].copy()
for th in (.5,1,1.41,1.75,2,2.5,3): show(f'nd5>{th}',v[v.nd5>th]); show(f'  long',v[(v.nd5>th)&(v.d>0)]); show(f'  short',v[(v.nd5>th)&(v.d<0)])
g=v[v.nd5>1.5]; l=g[g.d>0]
show('nd5>1.5',g); show('nd5>1.5 long',l); show('nd5<=1.5',v[v.nd5<=1.5]); show('nd5<=1.5 long',v[(v.nd5<=1.5)&(v.d>0)])
print('days',l.groupby('per').day.nunique().to_dict(),'of',v.groupby('per').day.nunique().to_dict())
print(l.groupby('q').net.agg(['size','mean']).round(2).T.to_string()); print(g[g.d<0].groupby('q').net.agg(['size','mean']).round(2).T.to_string())
l=l.copy(); l['rank']=l.groupby('t').score.rank(ascending=False,method='first'); show('long nd5>1.5 Top5',l[l['rank']<=5])
z=l.copy(); z[['net','r']]=run(z,mode='trail',T=None,hold=10); show('  + trail',z[z.net.notna()])
# day bootstrap
rng=np.random.default_rng(1)
for p in 'AB':
  x=l[l.per==p]; d=x.groupby('day').net.agg(['sum','size']).to_numpy(); m=[(lambda s:s[:,0].sum()/s[:,1].sum())(d[rng.integers(0,len(d),len(d))]) for _ in range(4000)]; print(p,'90% range',np.percentile(m,[5,95]).round(2),'P>0',np.mean(np.array(m)>0).round(2))
# market effect: Nifty 5-day forward from same days
f5=(N.shift(-5)/N-1)*100
print('nifty next 5d on those signals',{p:round(f5.reindex(x.day).mean(),2) for p,x in l.groupby('per')},'all v2 longs',{p:round(f5.reindex(x.day).mean(),2) for p,x in v[v.d>0].groupby('per')})
c=v[v.t>='2026-12-08']; print('since 8 Dec: v2',len(c),c.net.mean().round(2),'| long nd5>1.5',((c.d>0)&(c.nd5>1.5)).sum()); print('nifty nd5 since 8 Dec',M.n5['2026-12-08':].round(1).tolist())
