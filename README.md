# QuantLab

**AI-assisted stock market research for non-experts.**

University Challenge — The $15-an-Hour Expert

## Live Demo

**[Open QuantLab — Primary Demo (ngrok)](https://opponent-life-defensive.ngrok-free.dev/)**

**[Alternative Demo (Cloudflare)](https://try-hugh-metal-orientation.trycloudflare.com/)**

If ngrok displays a browser warning, select **Visit Site**. If either tunnel is temporarily unavailable, try the other link. Both connect to the same demo server.

The browser-based demo requires no installation and can be accessed remotely while our demo server is running.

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

- One Robotics & Artificial Intelligence student — market intelligence, machine learning and software development.
- One Business Administration (BWL) student — business perspective, financial analysis and product development.

## AI Usage & Disclaimer

Generative AI tools, including ChatGPT, assisted the team with brainstorming, software development, debugging, testing and documentation. The project also uses machine learning for financial forecasts and decision support. AI-generated code, predictions and explanations may contain errors or limitations and require human review.

QuantLab is an educational and research prototype, not a financial advisory service. Its signals are not personalized investment advice or guarantees of performance. No real trades are executed automatically. Users remain responsible for their investment decisions.

## Run Locally

The repository contains the source code, but local model artifacts, news archives, databases and generated backtest results are intentionally excluded. A fresh clone alone cannot reproduce the complete prepared demo.

For the full demo, use the prepared local `data/ml/` directory, including `prices.csv`, `articles.enriched.jsonl` and the `v2-temporal/` run (model bundle, forecasts, selected model metrics, metadata, snapshots and preferred backtest summary). Install the dependencies and launch the dashboard:

```bash
pip install -r requirements.txt
python -m streamlit run dashboard/app.py
```

Open http://localhost:8501 in your browser.

For a public demo on Windows, disable visitor-triggered backend updates before starting Streamlit:

```powershell
$env:QUANTLAB_PUBLIC_DEMO = '1'
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Then run `cloudflared tunnel --url http://localhost:8501` in another terminal and share the resulting HTTPS URL with the jury. The tunnel is temporary; keep the demo host and both processes running. Demo mode limits manual update controls; it is not an authentication or access-control system.
