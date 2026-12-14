# cardwise-ai

Credit card spending intelligence with agentic AI recommendations (synthetic data, no ML training).

## Status
- [x] Day 1: transaction analytics engine (this commit)
- [ ] Day 2: first agent and tool calling
- [ ] Day 3-7: customer intelligence, RAG, recommendations, multi-agent workflow, API/MCP

## Run Day 1
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# download fraudTrain.csv from Kaggle (Sparkov simulated credit card transactions) into data/raw/
python run_pipeline.py
pytest
```
Outputs: `data/processed/` (cleaned parquet, customer profiles, metrics CSVs, SQLite `cardwise.db`, injection log) and `reports/figures/`.

## Layout
`analytics/` cleaning, enrichment, metrics, profiling, charts, validation | `database/` SQLite helpers and SQL metrics | `tests/` pytest | `docs/` data dictionary, glossary, findings, code walkthrough.

## Safety stance
Synthetic data only. Card numbers are pseudonymised on load. Marketing eligibility and consent will be deterministic rules, never LLM decisions. This is a recommendation prototype, not a banking decision engine.