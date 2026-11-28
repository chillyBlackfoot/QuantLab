# QuantLab — final dashboard

The entry point is `dashboard/app.py`. The dashboard is a read-only frontend for the existing QuantLab backend. No new ML or trading logic is included.

## Install and start (Windows / PowerShell)

From the repository root, with the existing virtual environment active:

```powershell
# Back up the old UI before extracting the ZIP into the repository.
Copy-Item dashboard/app.py dashboard/app.backup.py
# If .streamlit/config.toml already exists, merge only the [theme] section.
python -m pip install "streamlit>=1.37" plotly
python -m pytest dashboard_tests/test_presentation.py -v
python -m streamlit run dashboard/app.py
```

The package replaces only `dashboard/app.py` and adds `dashboard/presentation.py`, `dashboard_tests/test_presentation1.py`, and the optional `.streamlit/config.toml` theme. It expects the existing repository's `dashboard/backend.py`, `dashboard/outcomes.py`, `dashboard/research_data.py`, `core/database.py`, `configs/market.py`, `market_engine/collector.py`, and `market_engine/live_data.py`. The prior `QuantLab_Finish_V2.zip` supplies `ml_engine/live_v2.py` and the V2 snapshot generation; no older entry point needs to be deleted.

## Populate actual data

```powershell
python -m ml_engine.live_v2 --replay
# Or run the existing daily scan and refresh observed news:
python -m ml_engine.live_v2 --refresh-news
```

Run the existing report worker independently with the real news analyzer when it is connected. The dashboard does not start a worker, write reports, retrain models, place orders, or create virtual positions. It refreshes the saved-data view every 30 seconds; daily price queries are cached. A saved V2 replay snapshot is not an event report. Reports and event tracking require actual records in the report database (`data/quantlab.db`). If needed, generate a report using the existing `demo.replay` CLI (`python -m demo.replay --help`); do not invent report data. The replay report and model replay may have different timestamps.

## Data contracts

- Live and replay data are separated; mock reports are not included.
- Market charts use the existing collector and completed daily bars. The live 1-day chart uses the existing intraday session validation with provider candles; historical replay has daily bars only and labels that limitation.
- Investment reports use `get_reports` / `get_report` through `dashboard.backend`. Opportunity scores and weights are read unchanged. A daily V2 prediction is attached to a report only on an exact timestamp and ticker match.
- News comes from the stored observed news records or original historical report sources, not from a new LLM call. An economic relevance score is not a signed economic impact score.
- Event performance uses the latest three distinct report events, original stored detection price and actual completed sessions. Missing session data is not filled; the benchmark uses the event-day daily close rather than a synchronized intraday quote. Stored `get_outcome` is not used for the tracker because it requires a virtual user decision and has different evaluation semantics. Price paths after detection appear only in Event Performance, not in original reports.
- Model scores are uncalibrated; selected validation metrics remain research-only. Backtest diagnostics are restricted to Developer. Special recovery cases and experimental trading controls are not exposed.
- A worker heartbeat is not stored by the inspected worker. The header shows actual saved run / news / report timestamps rather than falsely asserting that a scan is running.

## Verification

`test_presentation.py` covers 11 adapter cases. These passed in an isolated test environment using the relevant original backend functions and the Xetra calendar. The Python files compile. Actual Streamlit rendering, external Yahoo downloads, and end-to-end integration with the user's local database must be tested locally. No changes have been pushed to GitHub.
