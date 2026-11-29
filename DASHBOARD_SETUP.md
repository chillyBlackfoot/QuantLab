# QuantLab — Dashboard setup

The current dashboard is integrated into the repository. No separate ZIP patch is needed.

Follow [README — Run Locally](README.md#run-locally) for environment installation, the bundled historical event, the full V2 workflow and hosting.

From the project root in the activated virtual environment:

```powershell
python -m pytest -q
python -m demo.replay step event
python -m streamlit run dashboard/app.py
```

Open http://localhost:8501, select Historical Replay and the Saved event case. This case is a manually scored historical illustration, not a V2 ML prediction. Full daily ML functionality requires the trained V2 artifacts described in the README.

For trained models, generate historical and live snapshots with `python -m ml_engine.live_v2 --replay` and `python -m ml_engine.live_v2 --refresh-news`. Start `python -m quantlab_autopilot` independently for recurring updates. Developer → Historical evaluation reads the saved preferred backtest summary.

Live and replay data are separate. Decisions use completed daily inputs; later outcome prices are not evidence for the original decision. The UI never places real trades. Public demo mode disables manual backend updates but does not provide authentication.
