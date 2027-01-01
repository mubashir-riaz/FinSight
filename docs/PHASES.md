# FinSight — Phase Plan

Working reference for every session. Source of truth for *what* to build: `docs/project_context.md`. Progress log: `docs/PROGRESS.md`. Agent rules: root `AGENTS.md`. All planning docs are temporary and will be removed when the project is finished.

**Rules:**
- No phase numbers, phase names, or phase comments in code. Code is organized by feature/module. Phase tracking lives only here and in `PROGRESS.md`.
- After each phase, update this file **only if needed** (scope/deliverable/stack changes, new risks, resolved TODOs) so later phases don't conflict with what was actually built. Agent instructions: root `AGENTS.md`.

**Environment (checked 2026-12-25):** Python 3.11.9, Node 22.12.0, Docker 29.10.2, PostgreSQL 18.4 (psql), Git 2.53. `npm` was **not found** on PATH. This is deferred to Phase 7 (check PATH, or the PowerShell execution policy for `npm.ps1`).

---

## Critical path

```mermaid
flowchart LR
  P1["1 Foundation"] --> P2["2 Financial data"]
  P2 --> P3["3 Financial Analyst agent"]
  P3 --> P4["4 Market Intel + Risk agents"]
  P4 --> P5["5 Multi-agent workflow"]
  P5 --> P6["6 Database & persistence"]
  P6 --> P7["7 Frontend dashboard"]
  P7 --> P8["8 Testing + polish + evaluation"]
  P1 -. "Finnhub client can start early" .-> P4
  P2 -. "frontend scaffold + charts can start early" .-> P7
```

Strictly sequential in principle: do not start a phase until the previous phase meets its acceptance criteria. The dotted lines are optional head starts, to use only if blocked.

| # | Phase | Est. days | Cumulative |
|---|-------|-----------|------------|
| 1 | Foundation | 2 | 2 |
| 2 | Financial data | 4 | 6 |
| 3 | First AI agent | 3 | 9 |
| 4 | Market Intel + Risk agents | 4 | 13 |
| 5 | Multi-agent workflow | 6 | 19 |
| 6 | Database & persistence | 2 | 21 |
| 7 | Frontend dashboard | 4 | 25 |
| 8 | Testing + polish + evaluation | 4 | 29 |
| — | Buffer | 3 | **32 working days (~6.5 weeks)** |

## Risk register

| Risk | Impact | Mitigation |
|------|--------|------------|
| FMP free-tier limits (daily call cap, endpoint availability, history depth, US-only symbols) and terms of use | Data gaps, blocked development | Verified live (2026-12-27): 5 annual years returned on `/stable` endpoints (AAPL FY2022–FY2026); free plan documented at 250 calls/day. Raw responses cached on disk (`backend/.cache/fmp/`). Offline tests use synthetic fixtures (`tests/fixtures/fmp_synthetic/`). Scope to US tickers. |
| FMP endpoint paths/fields (legacy `/api/v3` vs `/stable`) | Wrong parsing | Verified live via `pytest -m live` (2026-12-27): all 5 `/stable` endpoints and every modeled field match live responses (updated `dividendsPaid` → `netDividendsPaid`). Missing fields → `None` + `unavailable_reason`. |
| Finnhub free-tier limits, news coverage, and ToS for storing/displaying news | Thin news, legal issues | Verified live (2026-12-28): `/api/v1/company-news` with `X-Finnhub-Token` header returns up to 250 articles (capped at 20 deduplicated items) and `[]` when empty. Stores only headline, source, URL, published date, and clipped summary; links out to original URL. Empty news returns a valid output without calling the LLM. |
| LLM reliability (invalid JSON, hallucinated numbers, rate limits, latency) | Broken runs, false claims | Verified live (2026-12-28): `google-genai 3.12.0` + `gemini-3.5-flash-lite` (`gemini-2.5-flash` deprecated for new API users; `gemini-3.5-flash` hit 504 timeout). Structured output via `response_schema` validated by Pydantic; one validation retry, then typed `AgentError`. Numbers come only from Python-computed context. `FakeLLMProvider` for offline tests. |
| Claim verification ("LLM grading LLM") | Weak differentiator | Deterministic checks first: cited evidence ID exists, and numeric claims match computed metrics within tolerance. The LLM judges only qualitative support. Report verdict counts openly. |
| LangGraph API changes | Rework | Verified live (2026-12-30): `langgraph 1.3.6` (`StateGraph`, `START`, `END`, `Annotated[list, operator.add]`, `.ainvoke`), pinned `>=1.3.6,<2.0`. Sequential graph; node logic lives in plain async functions in `app/workflow/nodes.py`. |
| Timeline (solo, 1–1.5 months) | Unfinished project | MVP cuts below. 3-day buffer. Approval gates catch drift early. No new features after Phase 5 starts. |

## Minimum viable version per phase (what to cut if late)

| Phase | Must have (MVP) | Cut first |
|-------|-----------------|-----------|
| 1 | FastAPI `/health` (runs with zero API keys), optional keys validated on use, pytest running | Ruff/pre-commit, Dockerfile |
| 2 | Profile + 3 annual statements from FMP, ~8 core ratios, fixtures | Company search endpoint, quarterly data, cache TTL tuning |
| 3 | Financial Analyst with Gemini + fake provider, validated schema, evidence IDs | Live smoke test, prompt tuning |
| 4 | Finnhub news + Market Intel agent, Risk agent with Python risk flags | News dedup refinements, SEC EDGAR (deferred) |
| 5 | Sequential LangGraph: data → 3 analysts → Bull → Bear → Critic → report; deterministic claim checks | Parallel fan-out, rebuttal round, LLM qualitative verification |
| 6 | Postgres persistence of runs, events, and reports; `GET /api/research` history route | Alembic migrations, pagination/filtering |
| 7 | React pages: search, run status/report, history; 2 Recharts financial charts; CORS | Advanced charts, styling polish, frontend tests |
| 8 | Offline test suite green, failure handling, single vs multi-agent evaluation on ~5 tickers, README | Full Docker stack for frontend, SEC EDGAR cross-check, coverage targets |

## Approval gates (I stop and wait for your review)

- **G0** — This `PHASES.md` → approve before Phase 1.
- **G1** — End of Phase 1: repo layout and tooling.
- **G2** — Start of Phase 2: verified FMP endpoints/fields list and metric formulas, before writing the client.
- **G3** — Start of Phase 3: agent output schemas (`Claim`, `FinancialAnalysis`), evidence-ID scheme, and LLM provider interface.
- **G4** — Start of Phase 5: LangGraph state and graph design, critic rules, final report schema.
- **G5** — Start of Phase 6: DB schema, repository seam, and test DB strategy.
- **G6** — Start of Phase 7: Frontend page list/wireframe and CORS/API contract.
- **G7** — Start of Phase 8: evaluation design (tickers, metrics) before running it.
- Plus: end of **every** phase. I report test results and what works; you approve before the next phase starts.

## Open questions (defaults used unless you say otherwise)

1. Frontend language: **TypeScript** (default) or JavaScript?
2. FMP plan: **free tier** (default) or paid? This affects history depth and endpoints.
3. Ticker scope: **US-listed only** (default).
4. Migrations: **`create_all` at startup** (default, simpler) or Alembic?

---

## Phase 1 — Foundation

- **Status:** Done
- **Goal:** A runnable, tested FastAPI backend skeleton with env-based config and project conventions in place.
- **Work:** Backend-only layout (`backend/`; the frontend is added in Phase 7). Virtualenv and dependencies via `pyproject.toml`. pydantic-settings config reads `.env`, and **all API keys are optional at startup**: each integration calls `settings.require_key(...)` when it is used and gets a clear `MissingApiKeyError` if the key is not set. Also a `/health` endpoint, basic logging, pytest config with a `live` marker (skipped by default), `.gitignore`, `.env.example`, README, `PROGRESS.md`, and `AGENTS.md`. Checking API key access happens **separately and does not block** this phase. It is tracked in `PROGRESS.md`.
- **Tech/stack:** Python 3.11, FastAPI, Uvicorn, Pydantic v2, pydantic-settings, httpx, Pytest, Ruff, Git.
- **Deliverables:** `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/config.py`, `backend/app/api/health.py`, `backend/tests/conftest.py`, `backend/tests/test_health.py`, `backend/tests/test_config.py`, `.env.example`, `.gitignore`, `README.md`, `PROGRESS.md`, `AGENTS.md`.
- **Tasks:**
  1. Create the folder layout and `pyproject.toml`; install dependencies in a venv.
  2. `config.py`: optional `FMP_API_KEY`, `FINNHUB_API_KEY`, `GEMINI_API_KEY`, `DATABASE_URL`; `require_key()` validates on use.
  3. `main.py` app factory + `/health` router.
  4. Pytest setup + `live` marker; write tests.
  5. `.env.example`, `.gitignore`, README quickstart, `PROGRESS.md`, `AGENTS.md`.
  6. (Non-blocking, separate) Manually verify the 3 API keys; record the result in `PROGRESS.md`.
- **Depends on:** —
- **Acceptance:**
  - `cd backend; pytest` → all pass.
  - `uvicorn app.main:app` with **no API keys set** → `GET /health` returns `200 {"status":"ok"}`.
  - `settings.require_key("fmp_api_key")` with no key → `MissingApiKeyError` naming `FMP_API_KEY`.
  - `ruff check .` clean; `git status` shows `.env` ignored.
- **Tests:** `test_health_returns_ok`, `test_health_works_without_api_keys`, `test_config_loads_from_env`, `test_keys_optional_at_startup`, `test_require_key_missing_raises`, `test_require_key_blank_raises`, `test_require_key_returns_value`.
- **Risks/unknowns:** API key signup and approval time (non-blocking).
- **Effort:** 2 days.

## Phase 2 — Financial data (FMP + Python ratios)

- **Status:** Done
- **Goal:** Fetch a company's profile and annual statements from FMP and compute financial ratios deterministically in Python, exposed through the API.
- **Work:** **(G2)** Verified FMP `/stable` endpoints and fields against both docs and live responses (`pytest -m live`). Built:
  - an FMP client (timeouts, retry/backoff on 429/5xx, error mapping via `app/data/errors.py` and `app/api/errors.py`: unknown ticker → 404, rate limit → 429, missing key → 503, upstream error → 502)
  - an atomic JSON file cache for raw responses (`backend/.cache/fmp/`, API key excluded from cache keys)
  - Pydantic models normalizing documented `/stable` fields (`camelCase` → `snake_case`, all value fields optional)
  - a pure-function metrics module (11 metrics, zero/negative denominators and missing inputs → `None` + `unavailable_reason`)
  - a `ResearchContext` builder: profile + statements + metrics, each with a stable evidence ID (`fmp:profile:<field>`, `fmp:<income|balance|cashflow>:<fiscal_year>:<field>`, `metric:<name>:<fiscal_year>`)
  - API routes (`GET /api/companies/search`, `GET /api/companies/{ticker}/financials`).
- **Tech/stack:** FMP `/stable` API, httpx, Pydantic v2 (>=2.11), respx (httpx mocking), Pytest, FastAPI.
- **Metrics:** revenue growth YoY, gross margin, operating margin, net margin, operating cash flow, free cash flow (`operating_cash_flow - |capital_expenditure|`, sign-safe; FMP docs show negative capex), FCF margin, debt-to-equity, current ratio, interest coverage (`operating_income / |interest_expense|`), ROE. Zero/negative/missing denominator → `None` with a reason; never guessed.
- **FMP endpoints (`/stable`, verified live 2026-12-27):** `profile`, `income-statement`, `balance-sheet-statement`, `cash-flow-statement`, `search-symbol`.
- **Deliverables:** `backend/app/data/fmp_client.py`, `backend/app/data/cache.py`, `backend/app/data/errors.py`, `backend/app/schemas/financials.py`, `backend/app/analysis/metrics.py`, `backend/app/research/context.py`, `backend/app/api/companies.py`, `backend/app/api/errors.py`, `backend/tests/fixtures/fmp_synthetic/*.json`, `backend/tests/test_cache.py`, `backend/tests/test_metrics.py`, `backend/tests/test_fmp_client.py`, `backend/tests/test_context.py`, `backend/tests/test_companies_api.py`.
- **Tasks:**
  1. Verify endpoints/fields; record them in `PROGRESS.md`; save fixtures (AAPL, NVDA, plus one with missing data if available). → **G2**
  2. Pydantic financial models (verified fields only).
  3. `metrics.py` pure functions + tests against hand-calculated values.
  4. `fmp_client.py` + cache + error mapping + tests (mocked HTTP).
  5. `context.py` builder with evidence IDs.
  6. Routes: `GET /api/companies/search?q=`, `GET /api/companies/{ticker}/financials`.
- **Depends on:** Phase 1.
- **Acceptance:**
  - `pytest tests/test_metrics.py tests/test_fmp_client.py tests/test_context.py` pass **offline**.
  - `GET /api/companies/AAPL/financials` returns statements + metrics + evidence IDs.
  - 3 metrics hand-checked against raw FMP values and noted in `PROGRESS.md`.
  - Unknown ticker → 404 with a message. A second identical request is served from cache (visible in logs).
- **Tests:** `test_gross_margin_basic`, `test_ratio_zero_denominator_returns_none`, `test_revenue_growth_needs_prior_year`, `test_free_cash_flow_capex_sign`, `test_metrics_match_hand_calculated_fixture`, `test_fmp_client_parses_fixture`, `test_fmp_client_retries_on_429`, `test_fmp_client_unknown_ticker`, `test_missing_field_marked_unavailable`, `test_context_evidence_ids_unique`, `test_financials_endpoint_returns_metrics`.
- **Risks/unknowns:** free-tier history depth and daily cap; legacy vs stable paths; field names; capex sign; fiscal vs calendar year labels; currency (limit to USD/US).
- **Effort:** 4 days.

## Phase 3 — First AI agent (Financial Analyst)

- **Status:** Done
- **Goal:** A Financial Analyst agent that turns `ResearchContext` into a Pydantic-validated, evidence-cited analysis using Gemini behind a provider interface.
- **Work:** **(G3)** Built:
  - `LLMProvider` interface (`generate_structured(prompt, schema, *, system_instruction=None) -> model`) and typed errors (`LLMError`, `LLMRateLimitError`, `LLMOutputError`, `LLMUpstreamError`)
  - `GeminiLLMProvider` using `google-genai` (`client.aio.models.generate_content` with `response_mime_type="application/json"` and `response_schema=schema`, retries on 429/5xx/timeouts, key redaction) and `FakeLLMProvider` for offline tests
  - shared agent schemas (`Claim`, `FinancialAnalysis`, `EvidenceCheckResult`, `FinancialAnalysisResponse`) and `AgentError` (`app/agents/errors.py`, reusable in Phases 4–5)
  - prompt template (`app/agents/prompts/financial_analyst.md`) and compact context serializer (`format_financial_context`) injecting only profile fields, key statement lines, and Python-computed metrics with exact evidence IDs
  - validation with one retry on `LLMOutputError`, then typed `AgentError` (mapped cleanly in `app/api/errors.py`: 429 on rate limit, 502 on output/upstream/agent error, 503 on missing key)
  - deterministic evidence-ID resolution check (`app/research/evidence.py`) flagging unknown and unavailable evidence IDs
  - dev route `POST /api/analysis/financial/{ticker}`.
- **Tech/stack:** Gemini API via official `google-genai` Python SDK (`3.12.0`, default model `gemini-3.5-flash-lite`, verified live 2026-12-28), Pydantic v2, Pytest, FastAPI.
- **Deliverables:** `backend/app/llm/base.py`, `backend/app/llm/gemini.py`, `backend/app/llm/fake.py`, `backend/app/schemas/agents.py`, `backend/app/research/evidence.py`, `backend/app/agents/errors.py`, `backend/app/agents/financial_analyst.py`, `backend/app/agents/prompts/financial_analyst.md`, `backend/app/api/analysis.py`, `backend/tests/test_financial_analyst.py`, `backend/tests/test_evidence.py`, `backend/tests/test_llm_gemini.py`.
- **Tasks:**
  1. Draft agent output schemas + LLM provider interface (building on `ResearchContext` and its evidence-ID scheme from `app/research/context.py`). → **G3**
  2. Fake provider; agent logic tested offline.
  3. Gemini provider (mocked unit test + `live` smoke test).
  4. Evidence resolution check (unknown ID → flagged).
  5. Route `POST /api/analysis/financial/{ticker}`.
  6. Live run on AAPL and NVDA; review the output quality.
- **Depends on:** Phase 2 (`ResearchContext`).
- **Acceptance:**
  - Offline tests pass.
  - Live AAPL/NVDA runs return a valid `FinancialAnalysis` where 100% of `evidence_ids` resolve.
  - Every numeric claim maps to a context value (manual spot check).
  - Malformed LLM output → retry, then a clean error response (no 500 stack trace).
- **Tests:** `test_analyst_with_fake_llm_returns_valid_schema`, `test_invalid_llm_output_retries_then_errors`, `test_unknown_evidence_id_flagged`, `test_prompt_includes_only_context_data`, `test_gemini_provider_maps_errors` (mocked), `test_gemini_live_smoke` (`@pytest.mark.live`).
- **Risks/unknowns:** Gemini structured-output limits on nested schemas; token size of context (send metrics + key statement lines, not full raw JSON); free-tier rate limits.
- **Effort:** 3 days.

## Phase 4 — Market Intelligence + Risk Analyst agents

- **Status:** Done
- **Goal:** Add news-based market intelligence and a risk assessment grounded in Python-computed risk flags, both returning validated, cited outputs.
- **Work:** Built:
  - `FinnhubClient` (`/api/v1/company-news` with `X-Finnhub-Token` header, disk cache under `backend/.cache/finnhub/`, retries on 429/5xx, 30-day window, cap 20 deduplicated items)
  - `NewsItem` model with stable evidence IDs (`news:<id>` or `news:<hash>`) and URL/headline/ID deduplication, added to `ResearchContext`
  - deterministic Python risk flags (`app/analysis/risk_flags.py`: negative equity, high leverage, low current ratio, negative FCF, weak interest coverage, negative net margin, declining revenue, operating margin compression) with documented heuristic thresholds and `risk_flag:<code>:<fy>` evidence IDs in `ResearchContext`
  - Market Intelligence agent (`app/agents/market_intelligence.py`): key developments, themes, claims citing news IDs; returns a valid empty-news output directly without calling the LLM when no news is available
  - Risk Analyst agent (`app/agents/risk_analyst.py`): `RiskItem` (`financial|business|market`, `low|medium|high`, `backed_by_flag`, `evidence_ids`) using Python flags + latest metrics + news; deterministically enforces that every high-severity financial risk cites a Python `risk_flag:*` (retries once on violation, then raises `AgentError`)
  - dev routes: `POST /api/analysis/market/{ticker}` and `POST /api/analysis/risk/{ticker}`.
  - SEC EDGAR deferred to Phase 8 as a stretch goal.
- **Tech/stack:** Finnhub API (`/api/v1/company-news`, verified live 2026-12-28), httpx, respx, Pydantic v2, Gemini provider (`gemini-3.5-flash-lite`), Pytest, FastAPI.
- **Deliverables:** `backend/app/data/finnhub_client.py`, `backend/app/schemas/news.py`, `backend/app/analysis/risk_flags.py`, `backend/app/research/context.py` (extended with `news` & `risk_flags`), `backend/app/research/evidence.py` (generalized ID checks), `backend/app/schemas/agents.py` (Market & Risk models), `backend/app/agents/market_intelligence.py`, `backend/app/agents/risk_analyst.py`, `backend/app/agents/prompts/market_intelligence.md`, `backend/app/agents/prompts/risk_analyst.md`, `backend/app/api/analysis.py` (market & risk routes), `backend/tests/fixtures/finnhub/company_news.json`, `backend/tests/test_finnhub_client.py`, `backend/tests/test_risk_flags.py`, `backend/tests/test_market_intelligence.py`, `backend/tests/test_risk_analyst.py`.
- **Tasks:**
  1. Verify the Finnhub endpoint/fields; save fixtures.
  2. Client + news normalization + dedupe + tests.
  3. Extend `ResearchContext` with news.
  4. `risk_flags.py` + tests.
  5. Both agents + prompts + offline tests.
  6. Dev routes; live runs on AAPL/NVDA.
- **Depends on:** Phase 3 (provider, schemas, evidence check); Phase 2 (metrics).
- **Acceptance:**
  - Offline tests pass.
  - Live runs produce valid outputs; all evidence IDs resolve.
  - Every high-severity financial risk is backed by a Python flag.
  - Ticker with no news → empty news section, agent still returns valid output.
- **Tests:** `test_finnhub_client_parses_fixture`, `test_news_dedup`, `test_no_news_returns_empty_list`, `test_risk_flag_high_leverage`, `test_risk_flag_negative_fcf`, `test_risk_flags_skip_missing_metrics`, `test_market_agent_cites_news_ids`, `test_risk_agent_valid_schema_with_fake_llm`.
- **Risks/unknowns:** news coverage and quality; ToS for storing content; token budget; heuristic thresholds varying by sector (state as a limitation).
- **Effort:** 4 days.

## Phase 5 — Multi-agent workflow (LangGraph, Bull/Bear, Critic)

- **Status:** Done
- **Goal:** Orchestrate all agents in a LangGraph workflow that adds a Bull/Bear debate and a Critic/Verifier, producing a final cited report even when parts fail.
- **Work:** **(G4)** Built:
  - `ResearchState` (`app/workflow/state.py`), plain async node functions (`app/workflow/nodes.py`), and sequential LangGraph `StateGraph` (`app/workflow/graph.py`): `fetch_data → financial_analyst → market_intelligence → risk_analyst → bull → bear → critic → build_report`
  - Bull (`app/agents/bull.py`) and Bear (`app/agents/bear.py`) agents: one round each returning `DebateCase` citing the shared `ResearchContext`
  - Critic/Verifier (`app/agents/critic.py`): (a) deterministic Python `claim_checks` (`app/analysis/claim_checks.py` — evidence ID existence + numeric matching within 1% relative / `1e-4` abs tolerance; percentage-scale mismatch marked `partially_supported`; deterministic verdicts are final and cannot be overridden by the LLM) then (b) LLM check for qualitative claims and balanced `DebateConclusion`
  - deterministic report builder (`app/research/report_builder.py`): `FinalReport {company, ticker, reported_currency, generated_at, findings, risk_flags, risks, bull_case, bear_case, debate_conclusion, verification_summary, sources[], errors[], partial, disclaimer}`
  - per-node `AgentEvent` log (`node, status, started_at, ended_at, message`) streamed via callback and recorded in state; node failures (including Finnhub outages or Gemini 503 spikes) recorded in `errors[]` while workflow continues to a partial report (Critic node preserves deterministic verdicts even if Critic LLM fails)
  - research routes (`POST /api/research` → 202 `run_id`, `GET /api/research/{run_id}` → status, events, report) backed by `InMemoryRunStore` (`app/workflow/store.py`) + FastAPI `BackgroundTasks`.
- **Tech/stack:** LangGraph (`1.3.6`, pinned `>=1.3.6,<2.0`), Pydantic v2, FastAPI `BackgroundTasks`, Gemini provider (`gemini-3.5-flash-lite`, default `max_retries=3`, `backoff_seconds=2.0`), Pytest.
- **Deliverables:** `backend/app/workflow/state.py`, `backend/app/workflow/graph.py`, `backend/app/workflow/nodes.py`, `backend/app/workflow/store.py`, `backend/app/agents/bull.py`, `backend/app/agents/bear.py`, `backend/app/agents/critic.py`, `backend/app/agents/prompts/{bull,bear,critic}.md`, `backend/app/analysis/claim_checks.py`, `backend/app/research/report_builder.py`, `backend/app/schemas/report.py`, `backend/app/api/research.py`, `backend/tests/test_workflow.py`, `backend/tests/test_claim_checks.py`, `backend/tests/test_report_builder.py`, `backend/tests/test_research_api.py`.
- **Tasks:**
  1. Design doc in chat: state, nodes, report schema, critic rules. → **G4**
  2. `claim_checks.py` + tests (pure Python).
  3. Bull, Bear, Critic agents (fake-LLM tests).
  4. Report builder + tests.
  5. LangGraph wiring + event log + failure handling.
  6. Routes: `POST /api/research {ticker}` → `run_id`; `GET /api/research/{run_id}` → status, events, report.
  7. Live end-to-end on AAPL and NVDA; record latency and LLM call count.
- **Depends on:** Phases 2–4.
- **Acceptance:**
  - `pytest tests/test_workflow.py` runs the full graph offline with the fake LLM.
  - A live AAPL run completes with a `FinalReport` containing bull, bear, verification summary, and sources.
  - An injected wrong numeric claim is marked `unsupported`.
  - Simulated Finnhub failure → report produced, with news marked unavailable in `errors[]`.
- **Tests:** `test_graph_runs_end_to_end_with_fake_llm`, `test_graph_node_order_and_events`, `test_node_failure_yields_partial_report`, `test_critic_flags_wrong_number`, `test_critic_flags_missing_evidence`, `test_numeric_claim_within_tolerance_supported`, `test_bull_and_bear_both_present`, `test_report_sources_match_cited_evidence`, `test_research_endpoint_returns_run_id_and_status`.
- **Risks/unknowns:** latency and cost (~6–8 LLM calls per run); Gemini rate limits mid-run; tolerance choice for numeric matching (proposed: relative 1% / rounding-aware, confirm at G4); in-memory runs lost on restart (fixed in Phase 6).
- **Effort:** 6 days.

## Phase 6 — Database & persistence (PostgreSQL + SQLAlchemy)

- **Status:** Done (awaiting review)
- **Goal:** Persist research runs, per-node agent events, and final reports in PostgreSQL so research history survives backend restarts.
- **Work:** **(G5)** Built:
  - PostgreSQL 16 service via `docker-compose.yml` mapped to host port `5433:5432` (avoids clashing with local Windows PostgreSQL on `5432`), with named volume and `pg_isready` healthcheck
  - SQLAlchemy 2.x ORM models (`app/db/models.py`) using portable `Uuid(as_uuid=False)`, `DateTime(timezone=True)`, and generic `JSON`:
    - `research_runs` (`id` UUID PK, `ticker` indexed, `status`, `created_at` indexed, `finished_at`, `error`)
    - `agent_events` (`id` autoincrement integer PK for deterministic tie-breaking, `run_id` UUID FK `ON DELETE CASCADE` indexed, `node`, `status`, `started_at`, `ended_at`, `message`)
    - `reports` (`run_id` UUID PK + FK `ON DELETE CASCADE`, `report_json`, `created_at`)
  - engine/session setup (`app/db/session.py`) with `create_all` at startup, SQLite `PRAGMA foreign_keys=ON` + `StaticPool` for offline tests, and graceful fallback to `InMemoryRunStore` when `DATABASE_URL` is unset
  - `DatabaseRunStore` (`app/db/repository.py`) implementing the shared `RunStore` protocol (`app/workflow/store.py`)
  - `GET /api/research?ticker=&limit=` history route returning `list[ResearchRunSummary]` newest-first + FastAPI lifespan engine disposal in `app/main.py`.
- **Tech/stack:** PostgreSQL 16 (`postgres:16-alpine` via Docker Compose on port `5433`), SQLAlchemy (`2.1.10`), psycopg 3 (`3.3.11`), FastAPI, Pytest.
- **Deliverables:** `docker-compose.yml` (db service), `backend/app/db/session.py`, `backend/app/db/models.py`, `backend/app/db/repository.py`, `backend/app/workflow/store.py` (shared `RunStore` protocol), updated `backend/app/api/research.py` (`GET /api/research` history route), updated `backend/app/main.py`, `backend/tests/test_repository.py`.
- **Tasks:**
  1. Confirm DB schema, `DATABASE_URL` startup behavior, and test DB strategy. → **G5**
  2. Add `docker-compose.yml` Postgres service and SQLAlchemy/psycopg dependencies.
  3. Build `db/models.py`, `db/session.py`, and `db/repository.py` matching `RunStore` protocol.
  4. Wire `DatabaseRunStore` when `DATABASE_URL` is set (keeping `InMemoryRunStore` fallback when unset) and add `GET /api/research` history route.
  5. Write offline repository & history API tests (`test_repository.py`) plus live Postgres persistence/restart verification.
- **Depends on:** Phase 5 (`ResearchRunState`, `AgentEvent`, `FinalReport`, `InMemoryRunStore`).
- **Acceptance:**
  - `docker compose up -d db` + backend with `DATABASE_URL` → a research run persists; after restarting the backend, the run and its report are still returned by `GET /api/research` and `GET /api/research/{run_id}`.
  - `pytest` runs green **offline** (including `tests/test_repository.py` without requiring Docker).
  - Backend still starts and `/health` returns `200` when `DATABASE_URL` is unset.
- **Tests:** `test_create_and_get_run`, `test_append_events_ordered`, `test_update_started_event_in_place`, `test_save_and_load_report_roundtrip`, `test_history_lists_newest_first`, `test_history_endpoint`, `test_live_postgres_persistence` (`@pytest.mark.live`).
- **Risks/unknowns:** test DB strategy (SQLite in-memory with SQLAlchemy generic `JSON` for fast offline unit tests + live Postgres test against Docker Compose); timezone handling between SQLite and Postgres (`DateTime(timezone=True)`).
- **Effort:** 2 days.

## Phase 7 — Frontend dashboard (React + Vite + Tailwind + Recharts)

- **Status:** Not started
- **Goal:** Provide a clean React dashboard showing company search, financial charts, live agent activity timeline, verified research reports, and research history.
- **Work:** **(G6)** Present the page list/wireframe and CORS/API contract first. Then build:
  - Backend CORS configuration in `app/main.py` / `app/config.py` (allowing local Vite dev origin)
  - React + Vite + TypeScript + Tailwind CSS app under `frontend/`
  - Typed API client mirroring backend Pydantic schemas (`frontend/src/api/client.ts`, `frontend/src/types/report.ts`)
  - Pages:
    - Search: ticker input + FMP search results + quick-launch research run
    - Research Run: agent timeline polling `GET /api/research/{run_id}` every ~2s, then full report
    - Report view: findings, risk list with severity + Python risk flags, Bull vs Bear side by side, debate conclusion, verification badges per claim (`supported` / `partially_supported` / `unsupported`), clickable sources with URLs, educational disclaimer
    - Financial charts (Recharts): revenue & net income, margins, free cash flow
    - History: past runs from `GET /api/research` linking into each saved report.
- **Tech/stack:** React, Vite, TypeScript (default), Tailwind CSS (**TODO verify** v4 Vite setup), Recharts, React Router, fetch API. Optional: Vitest.
- **Deliverables:** `frontend/` (Vite project), `frontend/src/api/client.ts`, `frontend/src/types/report.ts`, `frontend/src/pages/{SearchPage,ResearchRunPage,HistoryPage}.tsx`, `frontend/src/components/{FinancialCharts,AgentTimeline,ReportView,RiskList,DebateView,ClaimBadge,SourceList,Disclaimer}.tsx`, CORS config in `backend/app/config.py` & `backend/app/main.py`.
- **Tasks:**
  0. Fix `npm` on PATH (it was not found on 2026-12-25).
  1. Confirm page list/wireframe and TypeScript/Tailwind setup. → **G6**
  2. Add CORS middleware to FastAPI backend + test.
  3. Scaffold Vite + TypeScript + Tailwind + React Router; write API client + types mirroring Pydantic schemas.
  4. Search page → start run → Run page with live timeline polling.
  5. Report view + Recharts financial charts.
  6. History page + end-to-end manual walkthrough.
- **Depends on:** Phase 6 (persistent runs + `GET /api/research` history route); Phase 5 (report schema, events, run routes); Phase 2 (financials route for charts).
- **Acceptance:**
  - `npm run build` succeeds with zero TypeScript errors.
  - Manual: enter NVDA → timeline shows each agent progressing → report renders with financial charts, verification badges, clickable sources, and disclaimer → appears in History and reloads cleanly after page refresh.
- **Tests:** TypeScript typecheck (`tsc --noEmit`), production build (`npm run build`), backend CORS test (`test_cors_allows_frontend_origin`), optional Vitest component smoke tests.
- **Risks/unknowns:** `npm` on PATH / PowerShell execution policy; TS types drifting from Pydantic (keep one `report.ts` synced with `schemas/report.py` and `schemas/financials.py`).
- **Effort:** 4 days.

## Phase 8 — Testing, polish, evaluation

- **Status:** Not started
- **Goal:** Harden calculations, verification, and failure handling, and produce a measured single-agent vs multi-agent comparison with a dockerized, documented release.
- **Work:** **(G7)** Present the evaluation design first. Then:
  - Calculations: more edge cases plus hand-verified values for 2–3 tickers.
  - Evidence verification: measure citation validity and numeric accuracy.
  - Failure handling tests, with clean UI messages, for: FMP down/429, Finnhub down, LLM invalid output/timeout, unknown ticker.
  - Single-agent baseline: one LLM call over the same `ResearchContext`, producing the same `FinalReport` schema, scored by the same deterministic checks.
  - Evaluation script over a fixed ticker set (~5–6, chosen at G7). Metrics: citation validity rate, numeric accuracy rate, unsupported-claim rate, risk count/coverage, presence of both bull and bear views, latency, LLM calls. Plus a small manual rubric sample.
  - Dockerfiles + full compose; README (setup, architecture diagram, limitations, disclaimer); `EVALUATION.md`.
  - Stretch: SEC EDGAR cross-check of revenue/net income (**TODO verify** EDGAR API + User-Agent requirement).
- **Tech/stack:** Pytest, pytest-cov, respx, Docker, Docker Compose, Gemini provider, LangGraph workflow (existing).
- **Deliverables:** `backend/app/agents/single_agent.py`, `backend/eval/run_eval.py`, `backend/eval/tickers.json`, `backend/eval/results/*.json`, `EVALUATION.md`, `backend/Dockerfile`, `frontend/Dockerfile`, updated `docker-compose.yml`, `README.md`, `backend/tests/test_failure_handling.py`, `backend/tests/test_single_agent.py`, `backend/tests/test_eval_metrics.py`.
- **Tasks:**
  1. Evaluation design. → **G7**
  2. Edge-case calculation tests + hand-verified fixtures.
  3. Failure handling tests and fixes; UI error states.
  4. Single-agent baseline + tests.
  5. Eval script + metrics + run + `EVALUATION.md`.
  6. Docker full stack; README.
  7. (Stretch) SEC EDGAR check.
- **Depends on:** Phases 1–7.
- **Acceptance:**
  - `pytest` full suite green offline; `pytest --cov=app/analysis` ≥ 90%.
  - `python -m eval.run_eval` writes results JSON and a comparison table in `EVALUATION.md`.
  - `docker compose up --build` → full stack runs; an end-to-end NVDA research run works in the browser.
  - Each simulated failure shows a graceful message, not a crash.
- **Tests:** `test_metrics_negative_equity`, `test_metrics_single_year_only`, `test_fmp_down_returns_503_message`, `test_finnhub_down_partial_report`, `test_llm_timeout_partial_report`, `test_unknown_ticker_404`, `test_single_agent_returns_final_report_schema`, `test_citation_validity_rate`, `test_numeric_accuracy_rate`.
- **Risks/unknowns:** API quotas while running the eval (use cached data; run once); LLM nondeterminism (fixed temperature, report variance across 2 runs if time allows); fairness of the baseline (same context, same schema, same model).
- **Effort:** 4 days.
