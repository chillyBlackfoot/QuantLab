param([switch]$FetchOnly)

$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

# Reuse the Python interpreter in the activated virtual environment.
function Invoke-QuantLabPython {
    param([string[]]$Arguments)
    & python @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "QuantLab step failed (exit $LASTEXITCODE). Correct the problem and rerun this script."
    }
}

$news = 'data/ml/articles.archive.full.2022-2026.jsonl'
$models = 'data/ml/archive-experiment'
$testStart = '2025-11-26T17:00:00Z'

if (-not (Test-Path $news -PathType Leaf)) {
    Write-Host "`n[1/4] Historical news backfill (all 40 companies)"
    $fetchArgs = @('-m', 'intelligence_engine.historical_fetcher', '--start', '2022-01-01', '--end', '2026-11-27', '--provider', 'both', '--reconstruct', '--output', $news)
    $fetchArgs += @('--delay', '1')
    if (Test-Path "$news.checkpoint.sqlite" -PathType Leaf) { $fetchArgs += '--resume' }
    Invoke-QuantLabPython -Arguments $fetchArgs
} else {
    Write-Host "`n[1/4] Existing completed archive: $news"
}
if ($FetchOnly) { return }

Write-Host "`n[2/4] Dataset preflight"
$trainArgs = @('-m', 'ml_engine.multihorizon', '--mode', 'event-only', '--news', $news, '--test-start', $testStart, '--output', $models)
Invoke-QuantLabPython -Arguments ($trainArgs + '--check-only')

Write-Host "`n[3/4] Train market, news and combined models"
Invoke-QuantLabPython -Arguments $trainArgs

Write-Host "`n[4/4] Evaluate all 40 companies"
Invoke-QuantLabPython -Arguments @('-m', 'demo.strategy_evaluation', '--event', "$models/shadow_forecasts.csv")
Write-Host "`nFinished. Research-only forecasts: $models. Open the existing Streamlit dashboard."
