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

**Status:** Done; awaiting user review.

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
