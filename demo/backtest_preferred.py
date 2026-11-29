"""Preferred research strategy replay; unchanged reference/control strategies."""
import argparse
import json
from datetime import date
from pathlib import Path
import pandas as pd
from configs import preferred_strategy as cfg
from configs.market import WATCHLIST
from core.decision_ai_v2 import decide, load_forecasts, load_quality, stamp
from core.critical_events import build_event_index
from core.preferred_strategy import preferred_decision
from demo.backtest_adaptive_exit import replay, read_prices
from ml_engine.dataset import read_articles


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir', type=Path, default=Path('data/ml/v2-temporal'))
    p.add_argument('--prices', type=Path, default=Path('data/ml/prices.csv'))
    p.add_argument('--news', type=Path, default=Path('data/ml/articles.enriched.jsonl'))
    p.add_argument('--output', type=Path)
    p.add_argument('--start', type=date.fromisoformat)
    p.add_argument('--end', type=date.fromisoformat)
    p.add_argument('--cost-bps', type=float, default=cfg.COST_BPS)
    a = p.parse_args()
    meta = json.loads((a.run_dir/'metadata.json').read_text(encoding='utf-8'))
    f = load_forecasts(a.run_dir/'forecasts.csv', require_base_rates=True)
    q = load_quality(a.run_dir/'selected_models.csv')
    if not f or min(at for _, at in f) < stamp(meta['test_start']):
        raise ValueError('Forecast before test boundary or no forecasts')
    if any(row['price_basis'] != meta['price_basis'] for sources in f.values()
           for horizons in sources.values() for row in horizons.values()):
        raise ValueError('Forecast price basis mismatch')
    price_meta = a.prices.with_suffix('.metadata.json')
    if price_meta.exists() and json.loads(price_meta.read_text(encoding='utf-8'))['price_basis'] != meta['price_basis']:
        raise ValueError('Price basis mismatch')
    articles = read_articles(a.news)
    if not articles:
        raise ValueError('No news archive; cannot reproduce guarded strategy')
    index, diagnostics = build_event_index(articles, sorted({at for _, at in f}))

    def evaluate(ticker, at, forecasts, quality, *, in_position, enabled_sources):
        if tuple(enabled_sources) == cfg.SOURCES:
            return preferred_decision(ticker, at, forecasts, quality, in_position=in_position,
                                      events=index.get((ticker,at), ()))
        return decide(ticker, at, forecasts, quality, in_position=in_position,
                      enabled_sources=enabled_sources)

    report, curves, trades, closed = replay(read_prices(a.prices), f, q, list(WATCHLIST),
        decision_fn=evaluate, exit_policy=cfg.EXIT_POLICY, hard_stop_pct=cfg.HARD_STOP_PCT,
        grace_sessions=cfg.GRACE_SESSIONS, cost_bps=a.cost_bps, start=a.start, end=a.end)
    report.update(preferred_strategy=cfg.settings(), preferred_strategy_key='market_ai',
                  event_diagnostics=diagnostics, price_basis=meta['price_basis'],
                  price_metadata_verified=price_meta.exists(), test_start=meta['test_start'],
                  limitations=['Parameters selected on reused holdout, not independent validation',
                               'Raw prices may include splits and omit dividends; not total return',
                               'Current universe, potential survivorship bias; fixed equal cash sleeves',
                               'Reconstructed news availability; headline guard not independently verified',
                               'DAX benchmark frictionless; next-open fills may exceed stop limits',
                               'Open positions marked, no forced liquidation; no real trading'])
    report['preferred_strategy']['cost_bps_per_side'] = a.cost_bps
    out = a.output or a.run_dir/'backtest-preferred'
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in [('equity',curves),('trades',trades),('closed_trades',closed),('stock_results',report['stock_results'])]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv', index=False)
    (out/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print(f"{report['start']} to {report['end']} | Preferred: {cfg.STRATEGY_ID}")
    for name, r in report['strategies'].items():
        label = 'market_ai_guard' if name == 'market_ai' else name
        print(f"{label:17} | Return {r['return_pct']:+.2f}% | MDD {r['max_drawdown_pct']:.2f}% | BUY {r.get('executed_buy',0)} | SELL {r.get('executed_sell',0)}")
    print('Saved:',out)


if __name__ == '__main__':
    main()
