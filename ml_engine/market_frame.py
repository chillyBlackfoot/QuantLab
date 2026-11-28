"""Vectorized, causal daily features; parity-tested against assess_daily."""
import exchange_calendars as xc
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from configs import market as cfg
from ml_engine.dataset import session_cutoff, BENCHMARK
from ml_engine.features import MARKET_FEATURES

HISTORY = 253
OHLC = ['open', 'high', 'low', 'close']


def market_frame(prices):
    p = prices.copy()
    p['date'] = pd.to_datetime(p['date'], format='%Y-%m-%d').dt.normalize()
    from datetime import datetime, timezone
    if not p.empty and session_cutoff(p.date.max().date()) > pd.Timestamp(datetime.now(timezone.utc)):
        raise ValueError('Price file includes a future or incomplete daily decision session')
    if p.duplicated(['ticker','date']).any():
        raise ValueError('Duplicate prices')
    for c in OHLC + ['volume']:
        p[c] = pd.to_numeric(p[c], errors='coerce').replace([np.inf,-np.inf], np.nan)
    groups = {t:g.set_index('date').sort_index() for t,g in p.groupby('ticker')}
    benchmark = groups.pop(BENCHMARK)
    cal = xc.get_calendar('XETR')
    days = cal.sessions_in_range(benchmark.index.min(), benchmark.index.max())
    if days.tz is not None:
        days = days.tz_localize(None)
    b = benchmark.reindex(days)
    stamps = [session_cutoff(d.date()).isoformat() for d in days]
    br = b.close.pct_change(fill_method=None) * 100
    frames = []
    for ticker, group in groups.items():
        s = group.reindex(days)
        c = s.close
        r = c.pct_change(fill_method=None) * 100
        ok = ((s[OHLC]>0).all(axis=1) & (b[OHLC]>0).all(axis=1))
        eligible = ok.rolling(HISTORY).sum().eq(HISTORY)
        f = pd.DataFrame(index=days)
        f['daily_return_pct'] = r
        f['benchmark_return_pct'] = br
        f['relative_return_pp'] = r-br
        v = s.volume.where(s.volume>0)
        f['volume_ratio'] = v / v.shift(1).rolling(cfg.VOLUME_WINDOW).mean()
        f['historical_volatility'] = r.shift(1).rolling(cfg.VOLATILITY_WINDOW).std()
        old = r.shift(1).rolling(cfg.Z_SCORE_WINDOW)
        std = old.std()
        f['z_score'] = (r-old.mean()) / std.where(std>1e-12)
        scores = pd.concat([(r.abs()/cfg.DAILY_RETURN_THRESHOLD*50).clip(upper=100),
            (f.relative_return_pp.abs()/cfg.RELATIVE_RETURN_THRESHOLD*50).clip(upper=100),
            ((f.volume_ratio-1).clip(lower=0)/(cfg.VOLUME_RATIO_THRESHOLD-1)*50).clip(upper=100),
            (f.z_score.abs()/cfg.Z_SCORE_THRESHOLD*50).clip(upper=100)],axis=1)
        f['anomaly_score'] = (cfg.ANOMALY_PEAK_WEIGHT*scores.max(axis=1)+(1-cfg.ANOMALY_PEAK_WEIGHT)*scores.mean(axis=1)).round(2)
        w=cfg.MOMENTUM_WINDOW
        momentum=c.pct_change(w,fill_method=None)*100
        f['momentum_change_pp']=momentum-momentum.shift(w)
        f['relative_momentum_pp']=momentum-b.close.pct_change(w,fill_method=None)*100
        f['drawdown_pct']=(c/s.high.rolling(cfg.DRAWDOWN_WINDOW).max()-1)*100
        f['close_location']=(c-s.low)/(s.high-s.low).where(s.high>s.low)*100
        f['price_recovery_pct']=(c/s.low-1)*100
        def signed(x): return (50+x/cfg.MOMENTUM_SCORE_SCALE*50).clip(0,100)
        f['stabilization_score']=(cfg.RECOVERY_WEIGHT*f.close_location+cfg.MOMENTUM_WEIGHT*signed(f.momentum_change_pp)+cfg.RELATIVE_MOMENTUM_WEIGHT*signed(f.relative_momentum_pp)).round(2)
        for n in (5,10,20,60): f[f'return_{n}d_pct']=c.pct_change(n,fill_method=None)*100
        for n in (20,50,200): f[f'ma{n}_gap_pct']=(c/c.rolling(n).mean()-1)*100
        f['volatility_annual_pct']=r.rolling(60).std()*np.sqrt(252)
        variance=br.rolling(60).var()
        f['beta']=r.rolling(60).cov(br)/variance.where(variance>1e-12)
        f['benchmark_correlation']=r.rolling(60).corr(br).clip(-1,1).where((variance>1e-12)&(r.rolling(60).std()>1e-12))
        if len(days)<HISTORY: continue
        # All windows end at the decision session, never after it.
        closes=sliding_window_view(c.to_numpy(dtype=float),61)
        dd=(closes/np.maximum.accumulate(closes,axis=1)-1).min(axis=1)*100
        f['max_drawdown_60d_pct']=np.r_[np.full(60,np.nan),dd]
        losses=sliding_window_view(-r.to_numpy(dtype=float),252)
        q=np.quantile(losses,.95,axis=1)
        mask=losses>=q[:,None]
        es=np.divide(np.where(mask,losses,0).sum(axis=1),mask.sum(axis=1),out=np.full(len(q),np.nan),where=mask.sum(axis=1)>0)
        f['var_95_daily_pct']=np.r_[np.full(251,np.nan),q]
        f['expected_shortfall_95_daily_pct']=np.r_[np.full(251,np.nan),es]
        f['ticker']=ticker
        f['as_of']=stamps
        frames.append(f.loc[eligible,['ticker','as_of',*MARKET_FEATURES]])
    if not frames: raise ValueError('No complete feature windows')
    result=pd.concat(frames,ignore_index=True).replace([np.inf,-np.inf],np.nan)
    if result.empty: raise ValueError('No complete feature windows')
    return result.sort_values(['as_of','ticker']).reset_index(drop=True)
