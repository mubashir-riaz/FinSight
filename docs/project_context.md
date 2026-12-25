# FinSight — Project Context

## What we are building

FinSight is an AI-powered multi-agent financial research and risk analysis platform for publicly traded companies.

A user enters a stock ticker (e.g. NVDA or AAPL). The system collects financial statements, company information and news, then uses specialized AI agents to analyze the company and produce a balanced, evidence-supported research report.

This is an educational research tool, NOT a stock-price predictor, trading bot, or personalized buy/sell advisor.

## Core features

1. Company search and financial data retrieval.
2. Financial metrics calculated using Python.
3. Financial Analyst Agent — evaluates revenue, profitability, cash flow and debt.
4. Market Intelligence Agent — analyzes company news and developments.
5. Risk Analyst Agent — identifies financial and business risks.
6. Bull Agent and Bear Agent — debate positive and negative perspectives.
7. Critic/Verifier Agent — checks claims against available data and sources.
8. Final report with findings, risks, debate conclusions and source references.
9. React dashboard showing company data, agent activity and reports.

## Technology stack

- Backend: Python + FastAPI
- Multi-agent orchestration: LangGraph
- Frontend: React + Vite
- Styling: Tailwind CSS
- Charts: Recharts
- Database: PostgreSQL + SQLAlchemy
- Validation: Pydantic
- Financial data: Financial Modeling Prep (FMP)
- News: Finnhub
- Optional verification: SEC EDGAR
- LLM: Gemini through a provider interface
- Testing: Pytest
- Deployment: Docker

## Important architecture principles

- Use Python for exact financial calculations, not LLMs.
- Agents must use shared, structured research data.
- Agents must return structured outputs validated with Pydantic.
- Use source references for factual claims.
- Keep the workflow understandable and testable.
- Avoid unnecessary complexity. This is a solo academic project with a 1–1.5 month development timeline.

## Main differentiators

- Dedicated Critic/Verifier agent.
- Explicit Bull/Bear debate.
- Deterministic financial calculations.
- Dedicated financial risk analysis.
- Evaluation comparing single-agent and multi-agent results.

## Development rules

- Build incrementally; do not implement the entire application at once.
- Before a large change, inspect the codebase and propose a plan.
- Do not create unnecessary files or abstractions.
- Do not invent API fields, endpoints, or financial data.
- Keep API keys in environment variables.
- Write tests for important calculations and workflow logic.
- Explain important architectural decisions briefly.
- After each task, run relevant tests and report what works and what remains.
- Do not move to the next phase until the current phase works.

## Current status

Project implementation has not started. First inspect the development environment and create the project foundation.

# FinSight Development Rules

- Follow PROJECT_CONTEXT.md as the project specification.
- Build one feature at a time.
- Inspect existing code before modifying it.
- Never rewrite working code unnecessarily.
- Do not invent API responses, endpoints or data.
- Use Python for financial calculations.
- Validate AI outputs using Pydantic.
- Keep secrets in environment variables.
- Write tests for important functionality.
- Explain important changes briefly.
- Run tests after implementation.
- Do not proceed to another phase until the current phase works.
- Avoid unnecessary dependencies and overengineering.
- Ask for approval before major architectural changes or destructive operations.
