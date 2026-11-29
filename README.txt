QuantLab dual-cutoff news repair
Run from QuantLab root: python "$HOME\Downloads\quantlab_news_fix\apply_news_fix.py"
Supports the known 75e0c95 baseline and the preceding unified report refactor.
Checks matching source versions and refuses unexpected replacements; review git diff.
No downloads of news, no new dependencies, no model retraining, no change to legacy
Opportunity Engine, decision rules or trading signals. Current news shown separately
only in live daily company reports. Historical reports remain point-in-time.
Live news has disjoint 72h / 3-30d / 30-90d age bands, using stored article versions.
Article risk uses the existing ML heuristic when stored probabilities are available;
it is not company risk or probability of losses. Current news excluded from decision-
time LLM evidence. Streamlit cache key stays stable as current news updates.
Tests: python -m pytest tests/test_current_news_context.py -v
Then: python -m pytest -q
75 isolated report/news tests passed (7 new; other modules not exercised/stubbed as needed).
Full local test suite and Streamlit/Groq live verification remain necessary.
