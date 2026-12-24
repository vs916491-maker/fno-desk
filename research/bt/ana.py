import pandas as pd,numpy as np,sys
b=pd.read_pickle('setups.pkl'); a=pd.read_pickle('candles.pkl')
N=pd.read_csv('/home/claude/fno-desk/research/nifty_1d.csv',index_col=0,parse_dates=True).Close.dropna(); N.index=N.index.normalize(); N=N[~N.index.duplicated()]
M=pd.DataFrame({'nc':N,'s20':N.rolling(20).mean(),'s50':N.rolling(50).mean(),'er':(N-N.shift(10)).abs()/N.diff().abs().rolling(10).sum(),'er20':(N-N.shift(20)).abs()/N.diff().abs().rolling(20).sum(),'n20':(N/N.shift(20)-1)*100,'n5':(N/N.shift(5)-1)*100,'sl':(N.rolling(20).mean()/N.rolling(20).mean().shift(5)-1)*100})
dc=a.groupby(['sym',a.index.normalize()]).Close.last().unstack(0).ffill(); M['br']=(dc>dc.rolling(20).mean()).sum(axis=1)/dc.notna().sum(axis=1)*100
M['br']=M['br'].reindex(M.index)
P=M.shift(1)                                  # previous close only
b['day']=b.t.dt.normalize(); b=b.join(P,on='day'); b=b[b.nc.notna()]
S={}
for s,x in a.groupby('sym'):
    h=x.index.strftime('%H:%M'); x=x[(h<='15:15')&(h>='09:15')]; x=x[~x.index.duplicated()]
    dd=np.array([q.toordinal() for q in x.index.date]); S[s]=(x.Open.to_numpy(float),x.High.to_numpy(float),x.Low.to_numpy(float),x.Close.to_numpy(float),np.cumsum(np.r_[0,np.diff(dd)!=0]))
def sim(r,T=2.,hold=5,mode='',ent='next',stopx=None):
    O,H,L,C,D=S[r.sym]; n=len(O); d=r.d; st=r.stop; i=r.j+1
    if ent=='confirm':
        if i+1>=n or (C[i]-C[r.j])*d<=0 or ((L[i]<=st) if d>0 else (H[i]>=st)): return None
        i+=1; en=O[i]
    elif ent=='pull':
        lv=r.hi if d>0 else r.lo; k0=None
        for k in range(i,min(i+7,n)):
            if (L[k]<=lv) if d>0 else (H[k]>=lv): k0=k;break
        if k0 is None: return None
        i=k0; en=min(lv,O[i]) if d>0 else max(lv,O[i])
    else: en=O[i]
    if stopx: st=en*(1-d*stopx*r.adr/100)
    R=(en-st)*d
    if R<=0 or R/en>.05 or R/en<.001: return None
    s0=st; tg=en+d*T*R if T else None; e0=D[i]; best=en
    for k in range(i,n):
        if (L[k]<=st) if d>0 else (H[k]>=st):
            px=min(st,O[k]) if d>0 else max(st,O[k])
            if k==i: px=st
            return (px/en-1)*100*d-.1,(px-en)*d/R
        if tg and ((H[k]>=tg) if d>0 else (L[k]<=tg)):
            px=max(tg,O[k]) if d>0 else min(tg,O[k]); return (px/en-1)*100*d-.1,(px-en)*d/R
        if D[k]-e0>=hold-1 and (k+1==n or D[k+1]!=D[k]): return (C[k]/en-1)*100*d-.1,(C[k]-en)*d/R
        best=max(best*d,(H[k] if d>0 else L[k])*d)*d
        if mode=='be' and (best-en)*d>=R: st=max(st*d,en*d)*d
        if mode=='trail' and (best-en)*d>=R: st=max(st*d,(L[k] if d>0 else H[k])*d)*d
    return None
def run(df,**k):
    o=[sim(r,**k) for r in df.itertuples()]; return pd.DataFrame([(np.nan,np.nan) if x is None else x for x in o],index=df.index,columns=['net','r'])
b[['net','r']]=run(b)
b=b[b.net.notna()]
b['v2']=(b.crosses<4)&~((b.d>0)&(b.trend=='down'))&~((b.d<0)&(b.trend=='up'))&(b.state!='flat')&((b.nc>b.s20)==(b.d>0))
b['q']=b.t.dt.to_period('Q').astype(str); b['per']=np.where(b.t<'2026-04-01','A','B')
b['al']=b.br*(b.d>0)+(100-b.br)*(b.d<0); b['rs']=(b.ret20-b.n20)*b.d; b['nd20']=b.n20*b.d; b['nd5']=b.n5*b.d; b['sld']=b.sl*b.d; b['gap20']=np.where(b.d>0,b.hi20,-b.lo20); b['rv']=b.rk/b.adr; b['hr']=b.t.dt.strftime('%H:%M'); b['vsd']=b.vs20*b.d; b['slo']=b.slope*b.d
b.to_pickle('b.pkl')
def f(x): 
    if len(x)==0: return '-'
    dm=x.groupby('day').net.mean(); w=x.net[x.net>0].sum(); l=-x.net[x.net<0].sum()
    return f'{len(x):5d} {(x.net>0).mean():4.0%} {x.net.mean():+.2f}% {x.r.mean():+.2f}R PF{w/l:.2f} t{x.net.mean()/ (x.groupby("day").net.sum().std()*x.day.nunique()**.5/len(x)):+.1f}'
def show(nm,x): print(nm.ljust(34),'A',f(x[x.per=='A']),'| B',f(x[x.per=='B']))
if __name__=='__main__':
    show('all setups',b); v=b[b.v2].copy(); show('v2',v); show('not v2',b[~b.v2]); show('v2 long',v[v.d>0]); show('v2 short',v[v.d<0])
    v['rank']=v.groupby('t').score.rank(ascending=False,method='first'); t5=v[v['rank']<=5]; show('v2 Top5',t5)
    print(t5.groupby(['q','d']).net.agg(['size','mean']).round(2).unstack().to_string())
    for c in ['er','er20','al','nd5','nd20','sld','rs','score','rk','rv','adr','size','vol','cpct','tight','n','emad','vsd','slo','gap20','day','crosses']:
        col=v[c]
        try: cut=pd.qcut(v.loc[v.per=='A',c],4,retbins=True,duplicates='drop')[1]
        except Exception: continue
        cut[0],cut[-1]=-np.inf,np.inf
        for lo,hi in zip(cut[:-1],cut[1:]): show(f'{c} {lo:.2f}..{hi:.2f}',v[(col>lo)&(col<=hi)])
    for c in ['hr','base_no','state']:
        for k in sorted(v[c].unique()): show(f'{c}={k}',v[v[c]==k])
    for nm,k in [('T1',dict(T=1)),('T1.5',dict(T=1.5)),('T3',dict(T=3)),('no target',dict(T=None)),('hold3',dict(hold=3)),('hold10',dict(hold=10)),('T3 hold10',dict(T=3,hold=10)),('BE at 1R',dict(mode='be')),('trail 1R noT',dict(mode='trail',T=None,hold=10)),('stop 1ADR',dict(stopx=1.)),('stop .6ADR',dict(stopx=.6)),('confirm',dict(ent='confirm')),('pullback',dict(ent='pull'))]:
        z=v.copy(); z[['net','r']]=run(v,**k); show(nm,z[z.net.notna()])
