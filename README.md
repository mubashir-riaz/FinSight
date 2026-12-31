# FinSight

AI-powered multi-agent financial research and risk analysis for publicly traded companies.
You enter a ticker, and FinSight collects financial statements and news. Python computes the financial metrics, and specialized AI agents (Financial Analyst, Market Intelligence, Risk Analyst, Bull/Bear debate, Critic/Verifier) produce a balanced, evidence-cited report.

> **Educational research tool only.** Not a stock-price predictor, trading bot, or personalized investment advice.

## Backend quickstart (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

Copy-Item ..\.env.example ..\.env

# optional: start PostgreSQL for persistent research history (host port 5433)
docker compose up -d db

uvicorn app.main:app --reload
# -> http://127.0.0.1:8000/health
# -> http://127.0.0.1:8000/docs
```

## Available API endpoints

- `GET /health` — health check (works with no API keys and no database)
- `GET /api/companies/search?q=<query>&limit=10` — search tickers via FMP
- `GET /api/companies/{ticker}/financials` — company profile, annual statements, Python-computed metrics, and evidence IDs (requires `FMP_API_KEY`)
- `POST /api/analysis/financial/{ticker}` — Financial Analyst agent structured analysis with evidence-ID verification (requires `FMP_API_KEY` and `GEMINI_API_KEY`)
- `POST /api/analysis/market/{ticker}` — Market Intelligence agent news synthesis with evidence-ID verification (requires `FMP_API_KEY`, `FINNHUB_API_KEY`, and `GEMINI_API_KEY`)
- `POST /api/analysis/risk/{ticker}` — Risk Analyst agent grounded in deterministic Python risk flags and news (requires `FMP_API_KEY`, `FINNHUB_API_KEY`, and `GEMINI_API_KEY`)
- `POST /api/research` (`{"ticker": "AAPL"}`) — starts a full multi-agent LangGraph research run in the background (returns `202` with `run_id`; requires `FMP_API_KEY` and `GEMINI_API_KEY`; `FINNHUB_API_KEY` optional with graceful degradation)
- `GET /api/research?ticker=&limit=20` — lists research run history (newest first; persists in PostgreSQL when `DATABASE_URL` is configured)
- `GET /api/research/{run_id}` — returns run status, per-node agent event timeline, and the verified `FinalReport`

## Tests and lint

```powershell
cd backend
pytest             # offline tests (default; live API tests are skipped)
pytest -m live     # tests that call real external APIs (need keys in .env)
ruff check .
```

## Configuration

All settings come from environment variables or the repo-root `.env` file (see [.env.example](.env.example)).
`FMP_API_KEY`, `FINNHUB_API_KEY`, and `GEMINI_API_KEY` are **optional at startup**. If a key is missing, only the feature that needs it fails, with a clear error naming that variable.

## Layout

Each module folder starts as an empty package with a one-line docstring and gets filled in as features are built.

```
backend/
  app/
    main.py        FastAPI app factory
    config.py      settings + on-use API key validation
    api/           HTTP routes (FastAPI routers)
    data/          external clients: FMP (financials), Finnhub (news), raw-response cache
    schemas/       shared Pydantic models: financials, news, agent outputs, report
    analysis/      deterministic Python: financial metrics, risk flags, claim checks (no LLM)
    research/      builds the shared research context (with evidence IDs) and the final report
    llm/           LLM provider interface: Gemini + fake provider for tests
    agents/        Financial Analyst, Market Intelligence, Risk, Bull, Bear, Critic
    workflow/      LangGraph orchestration of one research run
    db/            PostgreSQL persistence for research history
  eval/            single-agent vs multi-agent evaluation
  tests/           pytest suite (offline by default)
    fixtures/      recorded API responses used by tests
frontend/          React + Vite dashboard (placeholder for now)
docs/              planning notes: spec, phase plan, progress log (temporary)
```

## How a research run flows

```mermaid
flowchart LR
  T["Ticker"] --> D["data: FMP + Finnhub"]
  D --> A["analysis: Python metrics + risk flags"]
  A --> C["research: context with evidence IDs"]
  C --> AG["agents: Financial / Market / Risk"]
  AG --> BB["agents: Bull vs Bear"]
  BB --> CR["agents: Critic + analysis claim checks"]
  CR --> R["research: final report"]
  R --> DB["db: history"]
  R --> UI["frontend: dashboard"]
```

`workflow/` wires the agent steps together. `api/` exposes them over HTTP. `llm/` is the only place that talks to Gemini.
