# FinSight — Progress Log

Short entries per phase. The plan lives in [PHASES.md](PHASES.md).

## Phase 1 — Foundation (2026-12-25)

**Status:** Done.

**Built**
- `backend/` FastAPI skeleton: app factory (`app/main.py`), `/health` route (`app/api/health.py`).
- `app/config.py`: pydantic-settings reads env vars and the repo-root `.env`. All API keys are optional at startup. `Settings.require_key()` raises `MissingApiKeyError` naming the env var when an integration is used without its key. Keys are stored as `SecretStr`, so they are hidden in reprs and logs.
- Pytest config with a `live` marker that is excluded by default. Ruff lint and format config.
- `.env.example`, `.gitignore`, `README.md`, `AGENTS.md`.

**Verified**
- `pytest`: 8 passed (offline).
- `ruff check .` and `ruff format --check .`: clean.
- `uvicorn app.main:app` with no API keys → `GET /health` returned `200 {"status":"ok"}`.
- `require_key('fmp_api_key')` without a key → `MissingApiKeyError: FMP_API_KEY is not set...`.
- `git status --ignored`: `.env`, `.venv/`, and caches are ignored.

**Installed versions:** fastapi 0.168.5, uvicorn 0.58.0, pydantic 2.14.4, pydantic-settings 2.16.4, httpx 0.29.0, pytest 9.2.0, ruff 0.17.8.

**Notes / open items**
- API key access (FMP, Finnhub, Gemini) is **not yet verified**. It is tracked separately and does not block anything. It must be checked before G2 (FMP) and before Phase 3/4 live runs.
- Pytest warns that Starlette's TestClient with `httpx` is deprecated (suggests `httpx2`). This is harmless for now. TODO verify before changing the test client dependency.
- `npm` is not on PATH. Deferred to Phase 6.

**Skeleton (2026-12-25):** Added empty module packages, each with a one-line docstring and no logic: `app/{data,schemas,analysis,research,llm,agents,workflow,db}`, `backend/eval/`, `tests/fixtures/`, and a `frontend/README.md` placeholder. README now has the layout and a flow diagram. Ruff is clean, all packages import, and 8 tests pass. `PHASES.md` needed no change because the paths match the planned deliverables.

**Docs layout (2026-12-25):** The planning docs are now tracked in Git under `docs/` (`project_context.md`, `PHASES.md`, `PROGRESS.md`). `AGENTS.md` stays at the repo root so agents load it automatically. It is ignored locally via `.git/info/exclude` and is not committed. All of these are temporary and will be deleted at the end of the project.

---

## Phase 2 — Financial data (2026-12-26 – 2026-12-27)

**Status:** Done.

**FMP docs verification (2026-12-26)**
- Legacy `/api/v3` endpoints were deprecated for accounts created after Aug 31, 2025. Client targets `/stable`: `profile`, `search-symbol`, `income-statement`, `balance-sheet-statement`, `cash-flow-statement`.
- Free plan documented at 250 calls/day and up to 5 years of history (`TODO verify` against live account).
- `capitalExpenditure` is documented as a negative cash outflow (`freeCashFlow = operatingCashFlow + capitalExpenditure`); `metrics.py` uses `operating_cash_flow - abs(capital_expenditure)` so the formula is sign-safe.
- Statement year field is `fiscalYear` (with `calendarYear` also accepted as an alias). Unknown symbols return `[]`.

**Built**
- `app/config.py`: added FMP settings (`fmp_base_url`, `fmp_timeout_seconds`, `fmp_max_retries`, `fmp_statement_years`) and cache settings (`cache_dir`, `cache_ttl_seconds`).
- `app/data/errors.py` & `app/api/errors.py`: typed data-source exceptions (`DataSourceError`, `TickerNotFoundError`, `RateLimitError`, `UpstreamError`) and FastAPI exception handlers (`MissingApiKeyError` → 503, `TickerNotFoundError` → 404, `RateLimitError` → 429, `UpstreamError` → 502).
- `app/data/cache.py`: atomic `JsonFileCache` with TTL and secret-free cache keys.
- `app/data/fmp_client.py`: async `FMPClient` with retries/exponential backoff on 429/5xx/transport errors, API key redaction in errors, cache integration, and `httpx` INFO logging silenced in `app/main.py` so query-string keys are not logged.
- `app/schemas/financials.py`: Pydantic v2 models reading camelCase FMP JSON into snake_case optional fields, plus `MetricInput` and `MetricValue`.
- `app/analysis/metrics.py`: 11 pure-Python metrics (`revenue_growth_yoy`, `gross_margin`, `operating_margin`, `net_margin`, `operating_cash_flow`, `free_cash_flow`, `fcf_margin`, `debt_to_equity`, `current_ratio`, `interest_coverage`, `return_on_equity`). Missing inputs and zero/negative denominators return `value=None` with `unavailable_reason`.
- `app/research/context.py`: `build_research_context` combining profile, statements, metrics, and unique `EvidenceItem`s (`fmp:profile:<field>`, `fmp:<income|balance|cashflow>:<fy>:<field>`, `metric:<name>:<fy>`) with `derived_from` links.
- `app/api/companies.py`: `GET /api/companies/search?q=&limit=` and `GET /api/companies/{ticker}/financials`.
- `tests/fixtures/fmp_synthetic/*.json`: clearly labeled synthetic FMP-shaped fixtures for made-up ticker `TSTC` (FY2022–FY2024) used for offline testing.
- Tests: `test_cache.py`, `test_metrics.py`, `test_fmp_client.py` (including 2 `@pytest.mark.live` checks), `test_context.py`, `test_companies_api.py`.

**Verified**
- `pytest`: 56 passed offline, 2 live tests deselected by default; `pytest -m live` cleanly skips both when `FMP_API_KEY` is unset.
- `ruff check .` and `ruff format --check .`: clean across all 31 files.
- Live uvicorn smoke test without API keys: `/health` → `200 {"status":"ok"}`; `/openapi.json` lists `/health`, `/api/companies/search`, `/api/companies/{ticker}/financials`; company endpoints return `503` naming `FMP_API_KEY`.
- Hand-checked synthetic FY2024 metrics (`test_metrics_match_hand_calculated_fixture`): `gross_margin = 480M/1200M = 0.40`, `free_cash_flow = 300M - |-90M| = 210M`, `debt_to_equity = 400M/800M = 0.50`, `current_ratio = 600M/300M = 2.0`, `interest_coverage = 240M/20M = 12.0`, `return_on_equity = 176M/800M = 0.22`.

**Installed versions:** added `respx 0.23.1`; bumped minimum `pydantic>=2.11` in `pyproject.toml`.

**Notes / open items**
- **Live FMP verification (2026-12-27):**
  - `pytest -m live` caught that `/stable/cash-flow-statement` uses `netDividendsPaid` (plus `commonDividendsPaid`/`preferredDividendsPaid`) rather than legacy `dividendsPaid`. Updated `CashFlowStatement.net_dividends_paid` and synthetic cash-flow fixture.
  - Re-ran `pytest -m live` → **2 passed** (`test_live_fmp_fields_match_models`, `test_live_free_cash_flow_matches_fmp`); offline suite → **56 passed**; `ruff check` & `ruff format --check` clean.
  - Verified live `/stable` returns 5 annual statements (AAPL FY2022–FY2026) with `fiscalYear` populated (`calendarYear` absent).
  - Live `uvicorn` checks:
    - `GET /api/companies/AAPL/financials`: returned 5 statements each, 55 metrics, 209 evidence items. Second identical call hit disk cache for all 4 endpoints (`FMP cache hit` in logs).
    - `GET /api/companies/search?q=AAPL&limit=3`: returned 3 matches (`AAPL: Apple Inc.` first).
    - `GET /api/companies/ZZZZZZ/financials`: returned `HTTP 404` (`No company found for ticker 'ZZZZZZ' (FMP).`).
  - Hand-checked AAPL FY2026 live metrics against raw FMP values:
    - `gross_margin`: `233,602,000,000 / 478,834,000,000 = 0.4878559...` (matches `0.48785591666423017`)
    - `free_cash_flow`: `145,097,000,000 - |-9,041,000,000| = 136,056,000,000` (exact match with FMP `freeCashFlow`)
    - `debt_to_equity`: `94,479,000,000 / 112,093,000,000 = 0.8428626...` (matches `0.8428626230005442`)
    - `current_ratio`: `173,857,000,000 / 169,915,000,000 = 1.0231998...` (matches `1.0231998352117235`)
    - `interest_coverage`: `None` (`income.interest_expense (FY2026) is zero`) — gracefully marked unavailable.
- `PHASES.md` updated to mark Phase 2 Done and close the FMP endpoint/field verification items. Finnhub and Gemini keys are still empty and not needed until Phases 3 and 4.

---

## Phase 3 — First AI agent: Financial Analyst (2026-12-28)

**Status:** Done.

**SDK verification (2026-12-28)**
- Installed official `google-genai 3.12.0`.
- Verified `types.HttpOptions.timeout` uses milliseconds, `types.GenerateContentConfig(response_mime_type="application/json", response_schema=FinancialAnalysis, system_instruction=..., temperature=...)` converts `FinancialAnalysis` (including nested `Claim`, `Literal`, and optional fields) cleanly via `_transformers.t_schema`, and `client.aio.models.generate_content` + `client.aio.aclose()` are supported.

**Built**
- `app/config.py`: added `gemini_model` (default `gemini-3.5-flash-lite`), `gemini_timeout_seconds`, `gemini_max_retries`, `gemini_temperature`. `GEMINI_API_KEY` remains optional at startup.
- `app/llm/base.py`: `LLMProvider` abstract interface (`generate_structured`, `aclose`, async context manager) and typed errors (`LLMError`, `LLMRateLimitError`, `LLMOutputError`, `LLMUpstreamError`).
- `app/llm/fake.py`: `FakeLLMProvider` supporting scripted responses/factories and recording every call for prompt assertions.
- `app/llm/gemini.py`: `GeminiLLMProvider` wrapping `google-genai` async structured output with retries/exponential backoff on 429/5xx/timeouts, API key redaction, explicit Pydantic validation, and clean error mapping.
- `app/schemas/agents.py`: `Claim`, `FinancialAnalysis`, `EvidenceCheckResult`, `FinancialAnalysisResponse`, and `EDUCATIONAL_DISCLAIMER`.
- `app/research/evidence.py`: deterministic `check_claims_evidence` (flags unknown IDs, unavailable `value=None` IDs, and missing evidence) and `resolve_cited_evidence`.
- `app/agents/errors.py`: typed `AgentError` reusable across all agents.
- `app/agents/prompts/financial_analyst.md` & `app/agents/financial_analyst.py`: strict evidence-only system prompt, compact `format_financial_context` serializer (profile + key statement lines + Python metrics with `[evidence_id]` tags), one validation retry on `LLMOutputError`, and deterministic evidence-ID checking.
- `app/api/analysis.py`, `app/api/errors.py`, `app/main.py`: `POST /api/analysis/financial/{ticker}` route plus HTTP error mappings (`LLMRateLimitError` → 429, `LLMError`/`AgentError` → 502, `MissingApiKeyError` → 503).
- Tests: `test_evidence.py`, `test_llm_gemini.py` (mocked SDK + `@pytest.mark.live` smoke test), `test_financial_analyst.py` (fake LLM, retry/failure paths, prompt checks, API endpoint tests, `@pytest.mark.live` AAPL check).

**Verified**
- `pytest` (offline): **77 passed**, 4 live tests deselected by default.
- `ruff check .` and `ruff format --check .`: clean across all 43 files.
- Live `uvicorn` smoke test without `GEMINI_API_KEY`: `/health` → `200 {"status":"ok"}`, `/openapi.json` lists `/api/analysis/financial/{ticker}`, `POST /api/analysis/financial/AAPL` → `503` naming `GEMINI_API_KEY`.

**Installed versions:** added `google-genai 3.12.0`.

**Notes / open items**
- **Live Gemini verification (2026-12-28):**
  - Initial live test caught that `models/gemini-2.5-flash` returns HTTP 404 for new API users (Google's response recommended `models/gemini-3.5-flash-lite`). Checked available account models: `gemini-3.5-flash-lite` succeeded cleanly, while `gemini-3.5-flash` timed out (HTTP 504). Updated default model to `gemini-3.5-flash-lite` in `config.py` and `llm/gemini.py`.
  - `pytest -m live -k "gemini or financial_analyst"` → **2 passed** (`test_gemini_live_smoke`, `test_financial_analyst_live_aapl`).
  - Live `POST /api/analysis/financial/AAPL` (10.0s): valid `FinancialAnalysis`, **9/9 claims resolved** (`all_resolved=True`, 0 unknown, 0 unavailable), all 9 numeric values matched context evidence (e.g. FY2026 revenue `478.834B`, gross margin `0.487856`, net margin `0.276035`, FCF `136.056B`, D/E `0.8429`).
  - Live `POST /api/analysis/financial/NVDA` (10.8s): valid `FinancialAnalysis`, **12/12 claims resolved** (`all_resolved=True`, 0 unknown, 0 unavailable), all 12 numeric values matched context evidence (e.g. FY2026 revenue `215.938B`, revenue growth `0.654735`, gross margin `0.710681`, FCF `96.676B`, D/E `0.0726`, interest coverage `503.4247`).
- `PHASES.md` updated to mark Phase 3 Done and record `gemini-3.5-flash-lite` as the verified model. Finnhub key is still empty and not needed until Phase 4.

---

## Phase 4 — Market Intelligence + Risk Analyst agents (2026-12-28)

**Status:** Done.

**Finnhub live verification (2026-12-28)**
- Verified `GET https://finnhub.io/api/v1/company-news` with `X-Finnhub-Token` header auth (keeps token out of URLs and logs).
- Confirmed live fields: `category`, `datetime` (Unix seconds), `headline`, `id` (int), `image`, `related`, `source`, `summary`, `url`. Unknown/no-news symbols (`ZZZZZZ`) return HTTP 200 `[]`.
- Stored fields limited to `article_id`, `headline`, `source`, `url`, `published_at` (UTC), and clipped `summary` (500 chars max).

**Built**
- `app/config.py`: added Finnhub settings (`finnhub_base_url`, timeout, retries, `finnhub_news_days=30`, `finnhub_news_limit=20`). `FINNHUB_API_KEY` remains optional at startup.
- `app/schemas/news.py`: `NewsItem`, `make_news_evidence_id` (`news:<id>` or 12-char hash fallback), and `normalize_and_dedupe_news` (newest-first, dedupes by ID, URL, and normalized headline, caps at limit).
- `app/data/finnhub_client.py`: async `FinnhubClient` with `X-Finnhub-Token` auth, disk cache (`backend/.cache/finnhub/`), retries/backoff on 429/5xx, error mapping, and key redaction.
- `app/analysis/risk_flags.py`: 8 deterministic Python heuristic risk flags (`negative_equity`, `high_leverage`, `low_current_ratio`, `negative_free_cash_flow`, `weak_interest_coverage`, `negative_net_margin`, `declining_revenue`, `margin_compression`), skipping missing metrics cleanly and stating sector limitations.
- `app/research/context.py` & `app/research/evidence.py`: extended `ResearchContext` with `news` and `risk_flags` plus `news:*` and `risk_flag:<code>:<fy>` evidence items (carrying `url`/`published_at` on news items); added generalized `check_evidence_references` and `resolve_evidence_ids`.
- `app/schemas/agents.py`: added `MarketDevelopment`, `MarketIntelligence`, `MarketIntelligenceResponse`, `RiskItem`, `RiskAnalysis`, `RiskAnalysisResponse` (all verified with `google-genai`'s `t_schema`).
- `app/agents/market_intelligence.py` & `prompts/market_intelligence.md`: news-grounded Market Intelligence agent; returns a clean empty-news output without calling the LLM when `context.news` is empty.
- `app/agents/risk_analyst.py` & `prompts/risk_analyst.md`: Risk Analyst agent grounded in Python flags + latest metrics + news; deterministically verifies every high-severity financial risk is backed by a Python `risk_flag:*` (retries once on violation, then raises `AgentError`).
- `app/api/analysis.py`: added `POST /api/analysis/market/{ticker}` and `POST /api/analysis/risk/{ticker}`.
- Fixtures & tests: `tests/fixtures/finnhub/company_news.json`, `test_finnhub_client.py`, `test_risk_flags.py`, `test_market_intelligence.py`, `test_risk_analyst.py`.

**Verified**
- `pytest` (offline): **104 passed**, 7 live tests deselected by default.
- `ruff check .` & `ruff format --check .`: clean across all 54 files.
- `pytest -m live -k "finnhub or market or risk"`: **3 passed** (`test_live_finnhub_company_news_fields`, `test_market_intelligence_live_aapl`, `test_risk_analyst_live_aapl`).
- Live `uvicorn` checks on `AAPL` and `NVDA`:
  - `POST /api/analysis/market/AAPL` & `NVDA`: 20 deduplicated articles each, `all_resolved=True`, 0 unknown IDs.
  - `POST /api/analysis/risk/AAPL`: Python flag `low_current_ratio(medium)` cited (`risk_flag:low_current_ratio:2026`), `all_resolved=True`, 0 unbacked high financial risks.
  - `POST /api/analysis/risk/NVDA`: Python flag `margin_compression(medium)` cited (`risk_flag:margin_compression:2026`), `all_resolved=True`, 0 unbacked high financial risks.
- `PHASES.md` updated to mark Phase 4 Done and close Finnhub TODOs.

---

## Phase 5 — Multi-agent workflow: LangGraph, Bull/Bear, Critic (2026-12-30)

**Status:** Done.

**LangGraph & schema verification (2026-12-30)**
- Installed `langgraph 1.3.6` (pinned `>=1.3.6,<2.0`). Verified `StateGraph`, `START`, `END`, `Annotated[list[...], operator.add]`, and `.ainvoke()`.
- Verified `DebateCase` and `CriticOutput` convert cleanly through `google-genai`'s `_transformers.t_schema`.

**Built**
- `app/schemas/report.py`: `DebateArgument`, `DebateCase`, `DeterministicClaimCheck`, `QualitativeVerdictItem`, `DebateConclusion`, `CriticOutput`, `ClaimVerification`, `VerificationSummary`, `AgentEvent`, `WorkflowError`, `ResearchFindings`, `FinalReport`, `ResearchRunRequest`, `ResearchRunCreated`, `ResearchRunState`.
- `app/analysis/claim_checks.py`: deterministic Python verification (evidence ID resolution, numeric matching within 1% relative / `1e-4` abs tolerance, percentage-vs-fraction detection → `partially_supported`, aggregate citation validity & numeric accuracy rates).
- `app/agents/bull.py`, `app/agents/bear.py`, `app/agents/prompts/{bull,bear}.md`: single-round Bull and Bear debate agents grounded in the shared `ResearchContext` and analyst summaries.
- `app/agents/critic.py` & `app/agents/prompts/critic.md`: runs deterministic checks first (verdicts are final and cannot be overridden by LLM), then invokes Critic LLM only for pending qualitative claims and `DebateConclusion`.
- `app/research/report_builder.py`: deterministic `FinalReport` assembly resolving all cited `EvidenceItem`s into `sources[]`, flagging `partial=True` on missing sections or errors.
- `app/workflow/state.py`, `app/workflow/nodes.py`, `app/workflow/graph.py`, `app/workflow/store.py`: sequential 8-node LangGraph (`fetch_data → financial_analyst → market_intelligence → risk_analyst → bull → bear → critic → build_report`), per-node event streaming, resilient partial-report failure handling (Finnhub errors non-fatal; Critic LLM failures preserve deterministic verdicts), and `InMemoryRunStore`.
- `app/api/research.py` & `app/main.py`: `POST /api/research` (202 Accepted, FastAPI `BackgroundTasks`, validates body before key check so invalid tickers return 422 and missing FMP/Gemini keys return 503) and `GET /api/research/{run_id}` (status, timeline events, final report; 404 if unknown).
- Tests: `test_claim_checks.py`, `test_report_builder.py`, `test_workflow.py` (including `@pytest.mark.live` `test_workflow_live_aapl`), `test_research_api.py`.

**Verified**
- `pytest` (offline): **123 passed**, 8 live tests deselected by default.
- `ruff check .` & `ruff format --check .`: clean across all 72 files.
- Live `uvicorn` runs via `POST /api/research` + polling on `AAPL` (47.1s) and `NVDA` (59.5s), 6 LLM calls per full run:
  - Both hit real transient Gemini HTTP 503 high-demand spikes during initial `max_retries=2` / `1.0s` backoff — proved partial-report resilience works in production (`status=completed`, `partial=True`, `cite_rate=1.0`, `num_acc=1.0`, Critic preserved deterministic verdicts even when Critic LLM returned 503 on AAPL; NVDA Critic completed with 15/15 supported).
  - Bumped Gemini default retry settings (`gemini_max_retries=3`, `backoff_seconds=2.0` → up to 14s backoff window).
- `pytest -m live -k test_workflow_live_aapl`: **1 passed** in **39.90s** (full `FinalReport` with `bull_case`, `bear_case`, `verification_summary`, and `sources`).

**Installed versions:** added `langgraph 1.3.6` (pinned `>=1.3.6,<2.0`).

**Notes / open items**
- In-memory run store loses history on restart (replaced by PostgreSQL in Phase 6).
- `PHASES.md` updated to mark Phase 5 Done, pin `langgraph 1.3.6`, and note `app/workflow/store.py` as the seam Phase 6 swaps to Postgres.

---

## Phase 6 — Database & persistence (2026-12-31)

**Status:** Done; awaiting user review.

**Planning update (2026-12-31)**
- Split the original Phase 6 (Database + Frontend) into Phase 6 (Database & persistence), Phase 7 (Frontend dashboard), and Phase 8 (Testing, polish & evaluation) in `docs/PHASES.md`.
- Mapped Docker Compose PostgreSQL to host port `5433:5432` to avoid clashing with local Windows `postgresql-x64-18` running on port `5432`.

**Built**
- `docker-compose.yml`: `postgres:16-alpine` service (`db`) on host port `5433`, named volume `postgres_data`, and `pg_isready` healthcheck.
- `app/db/models.py`: SQLAlchemy 2.x ORM models using portable `Uuid(as_uuid=False)`, `DateTime(timezone=True)`, and generic `JSON`:
  - `research_runs` (UUID PK, indexed `ticker` and `created_at`)
  - `agent_events` (autoincrement integer PK for deterministic ordering, indexed `run_id` FK `ON DELETE CASCADE`)
  - `reports` (`run_id` UUID PK + FK `ON DELETE CASCADE`, 1-to-1 with `research_runs`, `report_json`)
- `app/db/session.py`: `create_db_engine` (with `pool_pre_ping=True`, SQLite `PRAGMA foreign_keys=ON` + `StaticPool` for offline tests), `init_db` (`create_all`), and `create_session_factory`.
- `app/workflow/store.py` & `app/db/repository.py`: shared `RunStore` protocol implemented by both `InMemoryRunStore` and `DatabaseRunStore` (with UTC normalization, invalid-UUID safe 404 lookup, in-place `started` event updates, atomic report upserts, and cascade deletes).
- `app/schemas/report.py`, `app/api/research.py`, `app/main.py`: added `ResearchRunSummary`, `GET /api/research?ticker=&limit=` history endpoint (newest first), automatic `DatabaseRunStore` activation when `DATABASE_URL` is set (graceful `InMemoryRunStore` fallback when unset), and FastAPI lifespan engine cleanup.
- `tests/test_repository.py`: offline SQLite tests (CRUD, invalid UUID, event ordering, in-place updates, report roundtrip, newest-first history + ticker filter, cascade delete, restart persistence across two `create_app` instances) plus `@pytest.mark.live` `test_live_postgres_persistence`.

**Verified**
- `pytest` (offline): **132 passed**, 9 live tests deselected by default.
- `ruff check .` & `ruff format --check .`: clean across all 76 files.
- Docker Compose `db` (`postgres:16-alpine`): healthy on `0.0.0.0:5433->5432/tcp`; `psql` schema inspection confirmed native `uuid` PKs, autoincrement `integer` event PK, `ON DELETE CASCADE` FKs, and all 3 btree indexes (`ix_research_runs_created_at`, `ix_research_runs_ticker`, `ix_agent_events_run_id`).
- `pytest -m live -k test_live_postgres_persistence`: **1 passed** (5.03s) against Docker Postgres.
- Live backend restart durability check: ran live `AAPL` workflow via `POST /api/research` on uvicorn #1 (36.4s, 8 events, 36 sources), killed uvicorn #1, started fresh uvicorn #2 → `GET /api/research` listed the completed `Apple Inc.` run and `GET /api/research/{run_id}` returned all 8 events, Bull + Bear cases, and 41 verified claims.
- No-DB check (`DATABASE_URL=""`): `/health` returned `200 {"status":"ok"}` and `GET /api/research` returned `200 []`.

**Installed versions:** added `SQLAlchemy 2.1.10`, `psycopg 3.3.11` (`psycopg[binary]`).

**Notes / open items**
- To enable persistence locally, set `DATABASE_URL=postgresql+psycopg://finsight:finsight@localhost:5433/finsight` in `.env` and keep `docker compose up -d db` running.
- `PHASES.md` updated to mark Phase 6 Done. Next is Phase 7 (Frontend dashboard — starting with `npm` PATH check and G6 wireframe/API contract).
