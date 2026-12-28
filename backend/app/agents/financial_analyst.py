"""Financial Analyst agent: turns ResearchContext into a validated, cited FinancialAnalysis."""

from __future__ import annotations

import logging
from pathlib import Path

from app.agents.errors import AgentError
from app.llm.base import LLMError, LLMOutputError, LLMProvider, LLMRateLimitError
from app.research.context import ResearchContext, metric_evidence_id, statement_evidence_id
from app.research.evidence import check_claims_evidence
from app.schemas.agents import EvidenceCheckResult, FinancialAnalysis
from app.schemas.financials import StatementKind

logger = logging.getLogger(__name__)

AGENT_NAME = "financial_analyst"
PROMPT_PATH = Path(__file__).parent / "prompts" / "financial_analyst.md"

# Key statement fields included in the prompt to keep token size compact while giving the
# analyst concrete scale numbers alongside all Python-computed metrics.
KEY_STATEMENT_FIELDS: tuple[tuple[StatementKind, tuple[str, ...]], ...] = (
    (
        "income",
        (
            "revenue",
            "gross_profit",
            "operating_income",
            "interest_expense",
            "net_income",
            "eps_diluted",
        ),
    ),
    (
        "balance",
        (
            "cash_and_cash_equivalents",
            "total_current_assets",
            "total_current_liabilities",
            "total_debt",
            "net_debt",
            "total_stockholders_equity",
        ),
    ),
    (
        "cashflow",
        (
            "operating_cash_flow",
            "capital_expenditure",
            "free_cash_flow",
            "stock_based_compensation",
        ),
    ),
)


def load_system_instruction() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def format_financial_context(context: ResearchContext) -> str:
    """Serialize ResearchContext into a compact, evidence-ID-annotated prompt block.

    Injects only profile fields, key statement lines, and Python-computed metrics from
    `context` — never raw unformatted payloads or outside information.
    """
    evidence = context.evidence_by_id()
    currency = context.reported_currency or "unknown currency"
    lines: list[str] = [
        f"# Research Context: {context.ticker}",
        f"Company: {context.company_name or 'Unknown'} | Reported currency: {currency}",
        "",
        "## Company Profile",
    ]

    profile_items = [item for item in context.evidence if item.kind == "profile"]
    if profile_items:
        for item in profile_items:
            unit_suffix = f" {item.unit}" if item.unit else ""
            lines.append(f"- [{item.id}] {item.label}: {item.value}{unit_suffix}")
    else:
        lines.append("- (no profile metadata available)")

    lines.extend(["", "## Key Annual Statement Figures (newest fiscal year first)"])
    years = sorted(
        {m.fiscal_year for m in context.metrics}
        | {e.fiscal_year for e in context.evidence if e.fiscal_year is not None},
        reverse=True,
    )
    if not years:
        lines.append("- (no annual financial statements available)")
    else:
        for fy in years:
            year_lines: list[str] = []
            for stmt_kind, fields in KEY_STATEMENT_FIELDS:
                for field_name in fields:
                    eid = statement_evidence_id(stmt_kind, fy, field_name)
                    item = evidence.get(eid)
                    if item is None or item.value is None:
                        continue
                    unit_suffix = f" {item.unit}" if item.unit else ""
                    year_lines.append(f"  - [{eid}] {item.label}: {item.value}{unit_suffix}")
            if year_lines:
                lines.append(f"### FY{fy}")
                lines.extend(year_lines)

    lines.extend(["", "## Python-Computed Financial Metrics (newest fiscal year first)"])
    if not context.metrics:
        lines.append("- (no metrics computed)")
    else:
        current_fy: str | None = None
        for metric in context.metrics:
            if metric.fiscal_year != current_fy:
                current_fy = metric.fiscal_year
                lines.append(f"### FY{current_fy}")
            eid = metric_evidence_id(metric.name, metric.fiscal_year)
            if metric.value is None:
                reason = metric.unavailable_reason or "unavailable"
                lines.append(f"  - [{eid}] {metric.name}: UNAVAILABLE ({reason})")
            elif metric.unit == "fraction":
                pct = metric.value * 100
                lines.append(
                    f"  - [{eid}] {metric.name}: {metric.value:.6f} ({pct:.2f}%, unit=fraction)"
                )
            elif metric.unit == "multiple":
                lines.append(f"  - [{eid}] {metric.name}: {metric.value:.4f} (unit=multiple)")
            else:
                lines.append(f"  - [{eid}] {metric.name}: {metric.value} (unit={currency})")

    return "\n".join(lines)


def build_financial_analyst_prompt(context: ResearchContext) -> str:
    """Build the user prompt for the Financial Analyst strictly from `context`."""
    return (
        f"{format_financial_context(context)}\n\n"
        "Produce a structured `FinancialAnalysis` grounded strictly in the Research Context above. "
        "Cite exact evidence IDs in square brackets (without the brackets) inside each claim's "
        "`evidence_ids` list."
    )


async def run_financial_analyst(
    context: ResearchContext,
    llm: LLMProvider,
    *,
    max_validation_retries: int = 1,
) -> tuple[FinancialAnalysis, EvidenceCheckResult]:
    """Run the Financial Analyst agent with one validation retry and deterministic evidence check.

    Raises:
        LLMRateLimitError: propagated directly when the LLM provider hits rate limits.
        AgentError: when validation retries are exhausted or the LLM provider fails.
    """
    system_instruction = load_system_instruction()
    base_prompt = build_financial_analyst_prompt(context)
    prompt = base_prompt

    last_error: LLMOutputError | None = None
    for attempt in range(max_validation_retries + 1):
        try:
            analysis = await llm.generate_structured(
                prompt,
                FinancialAnalysis,
                system_instruction=system_instruction,
            )
            evidence_check = check_claims_evidence(analysis.claims, context)
            if not evidence_check.all_resolved:
                logger.warning(
                    "Financial analyst for %s cited unresolved evidence IDs: %s",
                    context.ticker,
                    evidence_check.unknown_evidence_ids,
                )
            return analysis, evidence_check
        except LLMOutputError as exc:
            last_error = exc
            if attempt < max_validation_retries:
                logger.warning(
                    "Financial analyst output validation failed for %s (attempt %d/%d): %s",
                    context.ticker,
                    attempt + 1,
                    max_validation_retries + 1,
                    exc.message,
                )
                prompt = (
                    f"{base_prompt}\n\n"
                    f"CORRECTION: Your previous response failed schema validation ({exc.message}). "
                    "Return valid JSON matching the exact `FinancialAnalysis` schema with "
                    "non-empty fields and at least one evidence-cited claim."
                )
                continue
            raise AgentError(
                AGENT_NAME,
                f"Financial analyst failed after {max_validation_retries + 1} attempts: "
                f"{exc.message}",
                cause=exc,
            ) from None
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            raise AgentError(
                AGENT_NAME,
                f"Financial analyst LLM call failed: {exc.message}",
                cause=exc,
            ) from None

    raise AgentError(
        AGENT_NAME,
        f"Financial analyst failed: {last_error.message if last_error else 'unknown error'}",
        cause=last_error,
    )
