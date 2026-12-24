import sys; sys.path.insert(0,'/home/claude/fno-desk')
import pandas as pd, numpy as np, time
from multiprocessing import Pool
from desk import setups, config, signals
from desk.screener import ema
D='/home/claude/fno-desk/research/'
def one(a):
    s,df=a
    df=df[(df.index.strftime('%H:%M')<='15:15')&(df.index.strftime('%H:%M')>='09:15')]; df=df[~df.index.duplicated()]
    n=len(df)
    if n<300: return []
    e=ema(df.Close,config.EF_EMA)
    O,H,L,C=(df[k].to_numpy(float) for k in('Open','High','Low','Close')); E=e.to_numpy(float)
    day=np.array([x.toordinal() for x in df.index.date]); sess=np.cumsum(np.r_[0,np.diff(day)!=0])
    hh=pd.Series(H).rolling(7).max().shift(1).to_numpy(); ll=pd.Series(L).rolling(7).min().shift(1).to_numpy()
    cand=np.where(((C>hh)&(C>E))|((C<ll)&(C<E)))[0]; cand=cand[(cand>=200)&(cand<n-1)]
    gd=df.groupby(sess).agg(H=('High','max'),L=('Low','min'),C=('Close','last'))
    out=[]
    for j in cand:
        r=H[j]-L[j]
        if r<=0: continue
        lo=max(0,j-420); w=df.iloc[lo:j+1]; ew=e.iloc[lo:j+1]; jj=j-lo
        for st in setups.detect(w,ew,jj):
            if st['reject'] or st.get('late') or st['kind']!='base': continue
            d=st['dir']; en=O[j+1]; risk=(en-st['stop'])*d
            if risk<=0 or risk/en*100>config.BB_MAX_RISK: continue
            tr,vs=signals.daily_trend(w,jj); sj=sess[j]; dc=gd.C.to_numpy()
            out.append(dict(sym=s,j=j,t=df.index[j],d=d,entry=en,stop=st['stop'],rk=risk/en*100,state=st['state'],base_no=st['base_no'],setup=st['setup'],
              n=st['base']['n'],tight=st['base']['range_pct']/st['base']['adr_pct'],adr=st['base']['adr_pct'],hi=st['base']['hi'],lo=st['base']['lo'],cpct=st['candle_pct'],
              size=st['size_ratio'],vol=st['vol_ratio'],trend=tr,vs20=vs,slope=st['slope'],emad=(C[j]/E[j]-1)*100*d,crosses=signals.ema_crosses(w,ew,jj),
              ret20=(C[j]/dc[sj-20]-1)*100 if sj>=20 else np.nan,ret5=(C[j]/dc[sj-5]-1)*100 if sj>=5 else np.nan,
              hi20=(C[j]/gd.H.to_numpy()[max(0,sj-20):sj].max()-1)*100 if sj else np.nan,lo20=(C[j]/gd.L.to_numpy()[max(0,sj-20):sj].min()-1)*100 if sj else np.nan,
              day=(C[j]/dc[sj-1]-1)*100*d,score=setups.score(st['parts'],config.BB_W_PA)['score'],**{'p_'+k:v for k,v in st['parts'].items()}))
    return out
if __name__=='__main__':
    a=pd.read_csv(D+'stocks_60m.csv.gz',parse_dates=['t'],index_col='t'); t0=time.time()
    g=[(s,x.drop(columns='sym')) for s,x in a.groupby('sym')]
    with Pool(2) as p: res=[r for x in p.imap_unordered(one,g,4) for r in x]
    b=pd.DataFrame(res); b.to_pickle('setups.pkl'); a.to_pickle('candles.pkl'); print(len(b),b.t.min(),b.t.max(),time.time()-t0)
