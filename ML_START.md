# QuantLab — V2 machine learning pipeline

The preferred hackathon strategy uses the current V2 implementation. The complete commands are in [README — Full V2 setup](README.md#3-full-v2-setup-market-news-and-combined-models).

## Workflow

1. Reuse the bundled raw-price CSV or generate it with `ml_engine.collect_prices`.
2. Retrieve historical headlines with `intelligence_engine.historical_fetcher` and enrich them using `ml_engine.enrich_news --research-reconstructed`.
3. Run `python -m ml_engine.train_v2 --output data/ml/v2-temporal --test-start 2025-11-26T17:00:00Z --check-only` before training with the same arguments without `--check-only`.
4. Generate historical snapshots with `python -m ml_engine.live_v2 --replay`, historical evaluation with `python -m demo.backtest_preferred`, and live signals with `python -m ml_engine.live_v2 --refresh-news`.

The preferred configuration is defined in `configs/preferred_strategy.py`; it uses Market AI V2, the critical news guard, adaptive exits, a 12% close-based loss threshold and zero grace sessions. The V2 trailing parameters are 5% activation, 6% distance and two confirmed closes, with a 5% maximum loss for thesis renewal. Thresholds are not guaranteed execution prices; fills occur at the next available opening price in backtests.

Artifacts are generated locally and are intentionally excluded from Git, except the included raw price CSV. News reconstruction, retrospective enrichment, raw prices, current-universe selection and reuse of the evaluated period limit the interpretation of historical results. Do not claim independent validation or guaranteed performance.

Legacy `multihorizon`, older backtests and `scripts/run_historical_ml.ps1` are retained as earlier research workflows, not the preferred V2 setup.
