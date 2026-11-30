# QuantLab

**AI-assisted stock market research for non-experts.**

University Challenge — The $15-an-Hour Expert

## Live Demo - if needed, please contact!

**[Open QuantLab — Primary Demo (ngrok)](https://opponent-life-defensive.ngrok-free.dev/)**

**[Alternative Demo (Cloudflare)](https://try-hugh-metal-orientation.trycloudflare.com/)**

If ngrok displays a browser warning, select **Visit Site**. If either tunnel is temporarily unavailable, try the other link. Both connect to the same demo server.

The browser-based demo requires no installation and can be accessed remotely while our demo server is running.

**[Hackathon presentation (PDF)](QuantLab_Hackathon_Pitch.pdf)**

## About

QuantLab is a hackathon prototype designed to make stock market research more accessible to people without professional financial or technical expertise. It combines market data, financial news and machine learning to identify investment opportunities, highlight risks and explain potential decisions.

Instead of simply displaying financial indicators, QuantLab aims to help users understand **what happened, why it matters and what they could consider doing next**.

## Features

- Market scanner covering 40 DAX companies in our selected universe.
- Daily market analysis, anomaly detection and financial news analysis.
- Machine learning-based BUY, HOLD and SELL signals.
- Explainable recommendations with supporting forecasts and news context.
- News-based risk guard and adaptive position management.
- Historical replay, strategy comparisons and backtesting against the DAX.
- Interactive Streamlit dashboard.

## Backtest Results

Historical evaluation: 26 November 2025 – 26 November 2026.

| Strategy | Return | Maximum Drawdown | Average Exposure |
|---|---:|---:|---:|
| **QuantLab – Preferred Strategy** | **+6.65%** | **5.05%** | **31.44%** |
| Buy & Hold | +6.52% | 11.57% | 99.61% |
| DAX | +6.25% | 12.27% | 99.61% |

The preferred strategy combines Market AI V2 with a critical news risk guard and adaptive exit rules. The simulation assumes transaction costs of 0.10% per trade execution. The benchmark is frictionless.

These are exploratory historical results, not independently validated performance. Parameters were selected using the evaluated period. Past performance does not guarantee future results.

## Technology

Python, Streamlit, pandas, NumPy, scikit-learn, CatBoost, SQLite, Yahoo Finance (via yfinance) and RSS-based news collection.

## Project Status & Roadmap

QuantLab is a working proof of concept developed during a hackathon. **The project is not finished** and will be developed further.

Planned improvements include:

- Further automation of data collection, news processing, model retraining and monitoring.
- Deep learning experiments for time-series forecasting and financial news analysis.
- Improved event detection, sentiment analysis and decision explanations.
- More extensive out-of-sample and walk-forward validation, model calibration and risk management.
- Broader market coverage and improved dashboard usability.

## Team

- One Robotics & Artificial Intelligence student — market intelligence, machine learning and software development. Daniel Weckerle
- One Business Administration (BWL) student — business perspective, financial analysis and product development. Nico Stielert

## AI Usage & Disclaimer

Generative AI tools, including ChatGPT, assisted the team with brainstorming, software development, debugging, testing and documentation. The project also uses machine learning for financial forecasts and decision support. AI-generated code, predictions and explanations may contain errors or limitations and require human review.

QuantLab is an educational and research prototype, not a financial advisory service. Its signals are not personalized investment advice or guarantees of performance. No real trades are executed automatically. Users remain responsible for their investment decisions.


## Run Locally

There are two ways to test QuantLab locally. The bundled historical event case and automated tests work without the team's trained V2 models; the full V2 workflow requires additional data and training. The hosted demo above is the quickest way to explore the exact hackathon deployment.

### 1. Installation

Prerequisites: Git (or the repository ZIP), Python 3.14 (the team's Windows development environment), pip, sufficient disk space for dependencies and generated artifacts. The pinned dependencies include CPU PyTorch; installation on other Python versions or operating systems has not been independently verified. Internet access is required for dependency installation, live data, historical news retrieval and the initial sentiment-model download.

Clone the repository, or [download the source ZIP](https://github.com/chillyBlackfoot/QuantLab/archive/refs/heads/main.zip), extract it and enter the extracted project directory.

```powershell
git clone https://github.com/chillyBlackfoot/QuantLab.git
cd QuantLab
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

On macOS/Linux, the virtual environment activation command is `source .venv/bin/activate`; platform-compatible dependency builds may be needed. Run all remaining commands from the repository root in the activated environment. No secret keys are required for the core historical example, the standard market-data workflow or the automated tests.

### 2. Quick local test (no V2 training)

```powershell
python -m pytest -q
python -m demo.replay step event
python -m streamlit run dashboard/app.py
```

Open [http://localhost:8501](http://localhost:8501). In the sidebar, select **Historical Replay → Saved event case**, then the Siemens Energy case (26 October 2023). Explore Overview, Reports and Results; use **Reveal what happened next** when available. The bundled historical OHLC files and contemporaneous evidence are used; the case's original news rubric is manually scored and explicitly labelled, not a trained V2 prediction. The replay command initializes the local report database. The UI may indicate that live news or V2 forecasts are unavailable; these are expected before full setup.

For the CLI version, use the report ID printed by the replay command (replace REPORT_ID with that value):

```powershell
python -m demo.replay decide REPORT_ID BUY
python -m demo.replay reveal REPORT_ID
```

This is a simulation only. The decision is stored locally; no orders are sent. Use `python -m demo.replay step event --new-run` for a new independent case.

### 3. Full V2 setup (market, news and combined models)

The repository includes historical raw prices at `data/ml/prices.csv`, plus the separate historical example. It does **not** include our full news archive, generated SQLite databases, serialized trained models, forecasts, snapshots or backtest outputs. These can be generated locally using the pipeline below, or obtained separately from the team as trusted, authorized artifacts. A fresh clone cannot immediately reproduce the complete hosted dashboard.

**A. Prepare historical prices and news.** The included price CSV can be reused. Only run the optional price collector if you need to rebuild it; the end date is exclusive and raw prices are required for this configuration.

```powershell
# Optional: regenerate historical raw prices (overwrites the local price CSV).
python -m ml_engine.collect_prices --start 2021-01-01 --end 2026-11-27
# Retrieve the historical headline archive (all configured companies).
python -m intelligence_engine.historical_fetcher --start 2022-01-01 --end 2026-11-27 --provider both --reconstruct --delay 1 --output data/ml/articles.archive.full.2022-2026.jsonl
# Enrich the archive with retrospective sentiment, impact and risk scores.
python -m ml_engine.enrich_news --research-reconstructed
```

Historical retrieval depends on external sources and may take substantial time. If interrupted, repeat the exact historical fetch command with `--resume` to reuse its checkpoint. Enrichment uses the configured multilingual FinBERT model (downloaded automatically on first use). The historical availability assumption and retrospective enrichment are research-only, not proof of point-in-time news coverage.

**B. Validate inputs and train the V2 models.**

```powershell
python -m ml_engine.train_v2 --output data/ml/v2-temporal --test-start 2025-11-26T17:00:00Z --check-only
python -m ml_engine.train_v2 --output data/ml/v2-temporal --test-start 2025-11-26T17:00:00Z
```

The preflight checks usable news scores and chronological splits; stop if it reports an error. The training step creates `models.joblib`, `metrics.csv`, `selected_models.csv`, `forecasts.csv` and `metadata.json` inside `data/ml/v2-temporal/`. CPU training may take substantial time. Do not load untrusted joblib files. Reconstructed source data, library versions and model selection can affect results; the reported hackathon backtest is not guaranteed to be exactly reproducible from a new download.

**C. Generate predictions and historical evaluation.**

```powershell
python -m ml_engine.live_v2 --replay
python -m demo.backtest_preferred
python -m ml_engine.live_v2 --refresh-news
```

The first command uses historical forecasts without fetching live data. The backtest writes its summary and trade/equity CSV files to `data/ml/v2-temporal/backtest-preferred/`. Live inference retrieves completed daily prices and observed news, then creates `live.latest.json` and its associated price artifact. On weekends and holidays, the last completed trading session is expected. Newly observed news cannot be retroactively used at an earlier market cutoff.

**D. Launch the dashboard and optional automation.**

```powershell
python -m streamlit run dashboard/app.py
```

In a separate terminal, with the same virtual environment active:

```powershell
python -m quantlab_autopilot
```

The autopilot independently refreshes news (default every 30 minutes), market data and daily inference. It does not train models or place real orders. Navigate to **AI predictions** for model signals and **Developer → Historical evaluation** for the preferred strategy and benchmark comparison.

Optional LLM report enrichment uses `GROQ_API_KEY` from the environment; it is not required for deterministic reports or core model decisions. Never commit API keys. For a standalone enrichment example, see `python -m intelligence_engine.llm_research_analyst --help`.

### 4. Public hosting

For a public demo on Windows, disable visitor-triggered backend updates before starting Streamlit:

```powershell
$env:QUANTLAB_PUBLIC_DEMO = '1'
python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8501
```

Then use a tunnel in a separate terminal, for example:

```powershell
cloudflared tunnel --url http://localhost:8501
```

Keep the host and processes running. Quick tunnel URLs can change after restart. Demo mode limits manual update controls; it is not authentication or access control. The two hosted links at the top of this README connect to the same host.

### 5. Troubleshooting and verification

- Run `python -m pytest -q` from the repository root for the automated test suite.
- If V2 signals are missing, check that the five training outputs above exist in `data/ml/v2-temporal/` and generate the snapshots.
- If historical performance is missing, run `python -m demo.backtest_preferred` with the prepared data.
- If live updates are stopped, start `python -m quantlab_autopilot` separately and inspect `data/automation_logs/`.
- If external providers are unavailable, use the bundled historical example or the hosted demo instead. Do not treat missing inputs as valid zero-valued news or trading signals.
- The older experimental workflows (`ml_engine.multihorizon`, legacy backtests and `scripts/run_historical_ml.ps1`) remain for research comparison; they are not required for the preferred V2 strategy.

Further notes: [Dashboard setup](DASHBOARD_SETUP.md) · [ML pipeline](ML_START.md).
