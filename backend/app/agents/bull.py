"""Bull agent: builds an evidence-cited positive case from ResearchContext and analyst summaries."""

from __future__ import annotations

import logging
from pathlib import Path

from app.agents.errors import AgentError
from app.agents.financial_analyst import format_financial_context
from app.llm.base import LLMError, LLMOutputError, LLMProvider, LLMRateLimitError
from app.research.context import ResearchContext
from app.research.evidence import check_evidence_references
from app.schemas.agents import (
    EvidenceCheckResult,
    FinancialAnalysis,
    MarketIntelligence,
    RiskAnalysis,
)
from app.schemas.report import DebateCase, DebateStance

logger = logging.getLogger(__name__)

AGENT_NAME = "bull"
PROMPT_PATH = Path(__file__).parent / "prompts" / "bull.md"


def format_debate_context(
    context: ResearchContext,
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
) -> str:
    """Build the shared evidence-annotated debate prompt block for Bull and Bear agents."""
    lines: list[str] = [format_financial_context(context)]

    lines.extend(["", "## Python-Computed Risk Flags"])
    if not context.risk_flags:
        lines.append("- (no automated financial risk flags triggered)")
    else:
        for flag in context.risk_flags:
            lines.append(f"- [{flag.evidence_id}] ({flag.severity}) {flag.title}: {flag.summary}")

    lines.extend(["", f"## Recent Company News ({len(context.news)} articles)"])
    if not context.news:
        lines.append("- (no recent news articles available)")
    else:
        for item in context.news[:15]:
            date_str = item.published_at.strftime("%Y-%m-%d")
            lines.append(f"- [{item.evidence_id}] ({date_str}, {item.source}) {item.headline}")
            if item.summary:
                lines.append(f"  Summary: {item.summary}")

    lines.extend(["", "## Analyst Summaries (for context; cite raw evidence IDs above)"])
    if financial is not None:
        lines.append(f"- Financial Analyst: {financial.summary}")
    else:
        lines.append("- Financial Analyst: (unavailable)")

    if market is not None:
        themes = ", ".join(market.themes) if market.themes else "none"
        lines.append(f"- Market Intelligence: {market.summary} (Themes: {themes})")
    else:
        lines.append("- Market Intelligence: (unavailable)")

    if risk is not None:
        risk_titles = ", ".join(f"{r.title} [{r.category}/{r.severity}]" for r in risk.risks)
        lines.append(
            f"- Risk Analyst ({risk.overall_risk_level}): {risk.summary} "
            f"(Risks: {risk_titles or 'none'})"
        )
    else:
        lines.append("- Risk Analyst: (unavailable)")

    return "\n".join(lines)


def check_debate_evidence(case: DebateCase, context: ResearchContext) -> EvidenceCheckResult:
    id_groups = [
        *(arg.evidence_ids for arg in case.arguments),
        *(claim.evidence_ids for claim in case.claims),
    ]
    return check_evidence_references(id_groups, context)


async def run_debate_agent(
    stance: DebateStance,
    prompt_path: Path,
    context: ResearchContext,
    llm: LLMProvider,
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    max_validation_retries: int = 1,
) -> tuple[DebateCase, EvidenceCheckResult]:
    """Run either the Bull or Bear agent with schema + stance validation and one retry."""
    system_instruction = prompt_path.read_text(encoding="utf-8").strip()
    base_prompt = (
        f"{format_debate_context(context, financial=financial, market=market, risk=risk)}\n\n"
        f"Construct the strongest evidence-supported `{stance}` case (`stance='{stance}'`) "
        "using strictly the evidence IDs shown in square brackets above (without brackets)."
    )
    prompt = base_prompt

    last_reason = "unknown error"
    last_cause: Exception | None = None
    for attempt in range(max_validation_retries + 1):
        try:
            case = await llm.generate_structured(
                prompt,
                DebateCase,
                system_instruction=system_instruction,
            )
        except LLMOutputError as exc:
            last_reason = exc.message
            last_cause = exc
            if attempt < max_validation_retries:
                logger.warning(
                    "%s agent validation failed for %s (attempt %d/%d): %s",
                    stance,
                    context.ticker,
                    attempt + 1,
                    max_validation_retries + 1,
                    exc.message,
                )
                prompt = (
                    f"{base_prompt}\n\n"
                    f"CORRECTION: Your previous response failed schema validation ({exc.message}). "
                    f"Return valid JSON matching `DebateCase` with `stance='{stance}'`."
                )
                continue
            raise AgentError(
                stance,
                f"{stance.capitalize()} agent failed after {max_validation_retries + 1} "
                f"attempts: {exc.message}",
                cause=exc,
            ) from None
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            raise AgentError(
                stance,
                f"{stance.capitalize()} agent LLM call failed: {exc.message}",
                cause=exc,
            ) from None

        if case.stance != stance:
            case = case.model_copy(update={"stance": stance})

        evidence_check = check_debate_evidence(case, context)
        if not evidence_check.all_resolved:
            logger.warning(
                "%s agent for %s cited unresolved evidence IDs: %s",
                stance,
                context.ticker,
                evidence_check.unknown_evidence_ids,
            )
        return case, evidence_check

    raise AgentError(stance, f"{stance.capitalize()} agent failed: {last_reason}", cause=last_cause)


async def run_bull_agent(
    context: ResearchContext,
    llm: LLMProvider,
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    max_validation_retries: int = 1,
) -> tuple[DebateCase, EvidenceCheckResult]:
    """Run the Bull debate agent."""
    return await run_debate_agent(
        "bull",
        PROMPT_PATH,
        context,
        llm,
        financial=financial,
        market=market,
        risk=risk,
        max_validation_retries=max_validation_retries,
    )
