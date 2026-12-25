# FinSight — Progress Log

Short entries per phase. The plan lives in [PHASES.md](PHASES.md).

## Phase 1 — Foundation (2026-12-25)

**Status:** Done; awaiting G1 review.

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
