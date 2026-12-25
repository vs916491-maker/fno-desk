import sys; sys.path.insert(0,'/home/claude/fno-desk')
import pandas as pd, numpy as np, pickle, time
from multiprocessing import Pool
from desk import setups, config as c, signals
R='/home/claude/fno-desk/research/'; T0=pd.Timestamp('2026-11-25'); lin=setups.lin
V={'H  1-hour (today)':('60m',{},None),
 'M1 15-min, same rules':('15m',{},None),
 'M2 15-min, limits halved':('15m',dict(BB_FLAT_PCT=.25,BB_BASE_ADR=.75,BB_FLAT_SHORT_GAP=.5,BB_ROLL_FLAT_PCT=.075,BB_BIG_CANDLE_PCT=1.0),'half'),
 'M3 15-min, same clock time':('15m',dict(EF_EMA=200,BB_SLOPE_BARS=80,BB_BASE_MIN=28,BB_BASE_MAX=120,BB_HOLD_BARS=28,BB_ROLL_BARS=28,BB_COUNT_LOOKBACK=600,BB_REJ_PRIOR_BARS=28,BB_REJ_TOUCH_BARS=84,CHOP_BARS=84),'clock')}
def load(iv):
    a=pd.read_csv(R+f'stocks_{iv}.csv.gz',parse_dates=['t'],index_col='t'); h=a.index.strftime('%H:%M'); a=a[(h<='15:15')&(h>='09:15')]
    return {s:x[~x.index.duplicated()].sort_index() for s,x in a.groupby('sym')}
def oi_all():
    f=pd.read_csv(R+'fut_oi_15m.csv.gz',parse_dates=['t']); p=f.pivot_table(index='t',columns=['sym','expiry'],values='oi').sort_index().ffill()
    d=pd.read_csv(R+'fut_oi_day.csv.gz',parse_dates=['day']); return p.T.groupby(level=0).sum().T, d.groupby(['sym','day']).oi.sum().unstack(0).sort_index()
N=pd.read_csv(R+'nifty_1d.csv',index_col=0,parse_dates=True).Close.dropna(); N.index=N.index.normalize(); N=N[~N.index.duplicated(keep='last')]
MK=pd.DataFrame({'c':N,'s':N.rolling(20).mean()}).shift(1)      # previous close
def one(a):
    name,sym,df,oi,eod=a; iv,cfg,mode=V[name]
    for k,v in cfg.items(): setattr(c,k,v)
    O,H,L,C,Vol=(df[k].to_numpy(float) for k in('Open','High','Low','Close','Volume')); n=len(df); ix=df.index
    e=df.Close.ewm(span=c.EF_EMA,adjust=False).mean(); E=e.to_numpy()
    day=ix.normalize(); days=day.unique(); dn=day.map({d:i for i,d in enumerate(days)}).to_numpy()
    g=df.groupby(day).agg(h=('High','max'),l=('Low','min'),c=('Close','last')); rr=((g.h-g.l)/g.c*100).rolling(20,min_periods=5).mean().shift(1); adr={d.date():(None if np.isnan(v) else float(v)) for d,v in rr.items()}
    setups.adr_pct=lambda _d,q: adr.get(q)
    tod=ix.strftime('%H:%M'); rat={}
    for col,x in (('range',pd.Series(H-L)),('volume',pd.Series(Vol))):
        y=x.where(x>0); u=y.groupby(tod.to_numpy()).transform(lambda z:z.shift(1).rolling(10,min_periods=3).mean()); rat[col]=(y/u).to_numpy()
    setups._same_hour_ratio=lambda _d,j,col:(None if np.isnan(rat[col][j]) else float(rat[col][j]))
    step=pd.Timedelta(minutes=15 if iv=='15m' else 60)
    # futures OI at each candle's close
    last=[min(t+step,t.normalize()+pd.Timedelta(hours=15,minutes=30))-pd.Timedelta(minutes=15) for t in ix]
    o1=oi.reindex(last).to_numpy(float) if oi is not None else np.full(n,np.nan)
    pe=eod.shift(1).reindex(day).to_numpy(float) if eod is not None else np.full(n,np.nan)
    first=np.r_[True,dn[1:]!=dn[:-1]]; o0=np.where(first,pe,np.r_[np.nan,o1[:-1]]); ch=(o1/o0-1)*100
    ch[~np.isfinite(ch)]=np.nan
    dayoi=(o1/pe-1)*100; pc=g.c.shift(1).reindex(day).to_numpy(); daypx=C/pc-1; i0=int(np.searchsorted(ix,T0)); floor=c.HOUR_FLAT_PCT if iv=='60m' else c.HOUR_FLAT_PCT/2
    def usual(j):
        lo=max(i0,int(np.searchsorted(dn,dn[j]-10))); w=ch[lo:j]; f=first[lo:j]; a_=np.abs(w[~f]); a_=a_[~np.isnan(a_)]
        if len(a_)<4: return None
        u=max(float(a_.mean()),floor)
        if not first[j]: return u
        b=np.abs(w[f]); b=b[~np.isnan(b)]
        return float(b.mean()) if len(b)>=3 else u*c.BB_FIRST_HOUR_FACTOR
    def chk(j,d): return setups.oi_check(None if np.isnan(ch[j]) else float(ch[j]),usual(j),C[j]-C[j-1],d)
    def res(k,stop,d,**kw):                          # entry at open of candle k
        en=O[k]; risk=(en-stop)*d
        if risk<=0 or risk/en*100>c.BB_MAX_RISK: return None
        intr=kw.get('intra'); tg=en+d*2*risk
        for q in range(k,n):
            ls=(L[q]<=stop) if d>0 else (H[q]>=stop); lt=(H[q]>=tg) if d>0 else (L[q]<=tg)
            if ls: px=stop if q==k else (min(stop,O[q]) if d>0 else max(stop,O[q])); why='stop'      # both in one candle = stop (cautious)
            elif lt: px=tg if q==k else (max(tg,O[q]) if d>0 else min(tg,O[q])); why='target'
            elif (q+1==n or dn[q+1]!=dn[q]) and (intr or dn[q]-dn[k]>=c.EF_MAX_DAYS-1): px=C[q]; why='time'
            elif q==n-1: px=C[q]; why='open'
            else: continue
            return ((px/en-1)*100*d-c.COST_PCT,(px-en)*d/risk-c.COST_PCT/(risk/en*100),why,risk/en*100,ix[q])
    out=[]
    for j in range(max(i0,1),n-1):
        for st in setups.detect(df,e,j):
            if st['reject'] or st.get('late'): continue
            d=st['dir']; kin=j; k=st['kind']
            if k=='shakeout' and st.get('check_fail'): continue
            if k=='rejection':
                if st.get('check_fail') or j+2>=n or (C[j+1]-C[j])*d<=0 or ((L[j+1]<=st['stop']) if d>0 else (H[j+1]>=st['stop'])): continue
                kin=j+1
            r=res(kin+1,st['stop'],d)
            if r is None: continue
            tr,_=signals.daily_trend(df.iloc[max(0,j-700):j+1],min(j,700)); cr=signals.ema_crosses(df,e,j); m=MK.loc[day[j]] if day[j] in MK.index else MK.iloc[-1]
            v2=cr<c.WARN_CHOP_CROSSES and tr!=('down' if d>0 else 'up') and st['state']!='flat' and ((m.c>m.s)==(d>0))
            P=dict(st['parts']); b=st['base']
            if b and k=='base':
                if mode=='half': P['tight']=1-lin(b['range_pct']/b['adr_pct'],.25,.75); P['ema']=1-lin(abs(C[j]/E[j]-1)*100,1,3); P['margin']=min(1,P['margin']*2)
                if mode=='clock': P['length']=lin(b['n'],28,84)
            base=dict(v=name,sym=sym,t=ix[j],d=d,kind=k,v2=v2,state=st['state'])
            def add(tab,kk,sc):
                r=res(kk+1,st['stop'],d) if kk+1<n else None
                if r is None: return
                ri=res(kk+1,st['stop'],d,intra=True); dl=res(kk+2,st['stop'],d) if kk+2<n and not (r[2]!='open' and r[4]<=ix[kk+1]) else None
                out.append({**base,'tab':tab,'scan':ix[kk],'ent':ix[kk+1],'score':sc,'net':r[0],'r':r[1],'why':r[2],'risk':r[3],'intra':ri[0],'late':dl[0] if dl else np.nan,'oim':h})
            h=None; add('PA',kin,setups.score(P,c.BB_W_PA)['score'])
            x=chk(j,d); kk=None
            if x['ok']: kk,h=kin,x['mult']
            elif j+2<n:
                x2=chk(j+1,d); still=(C[j+1]-st['level'])*d>0; held=(L[j+1]>st['stop']) if d>0 else (H[j+1]<st['stop'])
                if x2['ok'] and still and held: kk,h=j+1,x2['mult']
            if kk is None: continue
            withd=dayoi[kk]>0 and daypx[kk]*d>0
            if st['state'] in('rising','falling') and not withd: continue
            add('PO',kk,setups.score(P,c.BB_W_PO,hour_mult=h,day_oi=dayoi[kk],day_with=withd)['score'])
    return out
if __name__=='__main__':
    oi,eod=oi_all(); D={iv:load(iv) for iv in('60m','15m')}; al=[]
    for nm in V:
        t=time.time()
        with Pool(2,maxtasksperchild=None) as p: r=[x for y in p.imap_unordered(one,[(nm,s,x,oi.get(s),eod.get(s)) for s,x in D[V[nm][0]].items()],4) for x in y]
        al+=r; print(nm,len(r),round(time.time()-t),flush=True)
    pd.DataFrame(al).to_pickle('/home/claude/bt/ev.pkl')
