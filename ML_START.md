# QuantLab — ML integration / repository audit

This patch is based on the uploaded QuantLab ZIP (developer-a at merge 8e5fca6). Apply the ZIP contents over the project root. It does not replace the local databases, price CSV, historical reports, Git metadata or virtual environment.

## 1. Run the validated baseline locally

```powershell
python -m pip install feedparser
python -m pytest -q
python -m ml_engine.multihorizon --mode market-only --test-start 2025-11-26T17:00:00Z
python -m ml_engine.shadow_replay
python -m streamlit run dashboard/app.py
```

Use `Historical Strategy` > `market-only` > `Profit protection` > `Show ML shadow scores`. `AI Model Performance` displays the horizon-specific metrics. The dashboard reads precomputed results; it does not train or execute orders. The older `ml_engine.dataset` / `ml_engine.train` CLI is the single-horizon legacy workflow; use `multihorizon` for the new pipeline.

Outputs: `data/ml/market-only/models.joblib`, `metrics.json`, `shadow_forecasts.csv`; `data/history/strategy.market-only.protected.ml-shadow.json`. To annotate the original replay too:

```powershell
python -m ml_engine.shadow_replay --replay data/history/strategy.market-only.json
```

The separate results ZIP includes actual metrics and shadow outputs from the uploaded price data, but not Python-version-dependent serialized model objects. Train locally to generate those. The selected 2025–2026 interval is an out-of-fit holdout, not a pristine final research test, because the team already reviewed strategy behavior in that period. Forecasts are class-balanced model scores, not calibrated probabilities. The model never changes BUY/HOLD/SELL in this update.

## 2. Combined historical training (requires real archive)

The uploaded snapshot contained no `quantlab_news.db`, `articles.jsonl`, `coverage.csv`, historical `NewsAssessment` export, or worker-compatible news assessment adapter. Existing `economic_score` means economic relevance, not signed impact. There is no genuine directional sentiment/business-outlook model yet in the uploaded news engine.

If your teammate has a populated SQLite news DB:

```powershell
python -m ml_engine.news_export --db data/quantlab_news.db
```

This exports stored observed title versions, ticker mappings, source metadata and relevance scores. `available_at` is the recorded observation time, **never** backdated to the publication date. Old articles newly scraped today do not become historical training observations. The stored source has no full article text; the exporter leaves it empty. Signed scores remain missing unless supplied by a separate, verified analysis. Do not infer coverage from the first/last article or the presence of snapshots. A real historical source archive with reliable original version timestamps is needed. Coverage must describe the actually verified source scope, not all news on the internet.

`data/ml/articles.jsonl` contract (one version per line): ticker, article_id, provider, title, optional text, published_at and available_at (timezone-aware), optional url and scores_available_at, optional signed sentiment_score/economic_impact_score in [-100,100], risk_score in [0,100], separate relevance_score/economic_relevance_score/source_score/priority_score in [0,100]. `data/ml/coverage.csv` header: `ticker,start,end` (timezone-aware). Each row certifies an independently verified complete interval for the chosen archive scope. Do not invent coverage or replace unavailable data with zero articles.

After adding real historical data and verified coverage spanning both splits:

```powershell
python -m ml_engine.multihorizon --mode combined --test-start 2025-11-26T17:00:00Z
```

All three model variants (market, news, combined) use identical covered rows per horizon: 24 classifiers in total. The CLI rejects missing coverage or insufficient chronological samples. Choose a later untouched evaluation period if the earlier interval has already been used to choose features and parameters. For a combined strategy replay, separately export real structured news assessments to `data/history/news_assessments.jsonl` and use `python -m demo.strategy_history --mode combined --news-assessments data/history/news_assessments.jsonl --profit-protection`. Each source must explicitly include `available_at`, `published_at`, provider and URL. Assessment `as_of` and all source times must be valid. The historical manual demo is deliberately kept separate. Do not use current news or a hindsight-aware LLM as if its outputs had existed in the past.

## 3. Price adjustments and deployment

Existing prices are raw, so this baseline is explicitly diagnostic. To collect provider-adjusted historical OHLC without replacing raw replay data:

```powershell
python -m ml_engine.collect_prices --start 2021-01-01 --end 2026-11-27 --adjusted --output data/ml/prices.adjusted.csv
python -m ml_engine.multihorizon --mode combined --prices data/ml/prices.adjusted.csv --price-basis adjusted --test-start 2025-11-26T17:00:00Z
```

Provider adjustments help reduce dividend/split distortions but do not guarantee point-in-time historical correctness. Raw replay execution prices and adjusted research prices must not be mixed; the annotation tool refuses adjusted forecasts for the existing raw-price replay. A like-for-like return benchmark, point-in-time universe and corporate-action verification are still needed before interpreting strategy profitability. `LIVE_ENABLED` remains false; no model-based trading or live assessment integration is enabled.

## Audit findings and changes

- Existing 104 tests passed; new tests cover vectorized feature parity, future prices, missing dates, news version observation, source availability, combined training, and read-only shadow annotation. Full post-patch suite: 113 passed in the audit environment. The 24-model combined run in tests uses synthetic fixtures only; the actual eight-model market baseline uses your real price CSV.
- The old live news boundary checked publication against the requested cutoff, not source availability against assessment time. Fixed central validation and explicit availability for combined historical replay.
- Risk and longer-horizon returns were not in ML features. Added 26 market features, 253-session warm-up and exact date alignment. Compared 40 actual snapshots with existing calculations; max absolute difference ~7.1e-14.
- Existing dashboard navigation lacked the historical strategy page and new metric artifact discovery. Added both; Streamlit runtime is not installed in the audit environment, so frontend was syntax-checked but not interactively tested.
- The requirements file was UTF-16 and omitted feedparser. Normalized to UTF-8 and retained original package pins where possible; dependency installation not tested in this environment.
- Live worker still has no actual `analyze_news` / `find_relevant_event` adapter from teammate; current news importance scores must not be passed off as signed financial assessments. A 72h article archive is needed for training, and separate fresh structured assessments for the trade policy.
- Live scanner can miss GEA/Qiagen intraday bars; no daily fallback added. Daily-close ML cannot be fed partial/reconstructed intraday candles. Current live risk review uses the prior complete daily bar; model integration must use verified daily input at 18:00 Europe/Berlin and matching price basis.
- Live and replay differ in entry review triggers, and missing news resets the fundamental confirmation streak; evaluate this after defining consistent news freshness/assessment policy. Pending live orders with missing scheduled session prices need explicit data-gap handling. Neither fixed in this patch to avoid changing trade semantics before combined validation.
- Profit protection does not prevent all losses, and may exit early. No new strategy thresholds are selected using the test results. Average closed-trade return is not portfolio return; capital, cash, transaction costs, dividends, execution gaps, overlapping positions and survivorship bias need separate treatment.
- Gitignore now excludes local ML and replay artifacts; already tracked data will not automatically become untracked. No credentials, .git or environment copied to deliverables.
