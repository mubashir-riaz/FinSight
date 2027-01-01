"""Market Intelligence agent: synthesizes Finnhub news into cited MarketIntelligence."""

from __future__ import annotations

import logging
from pathlib import Path

from app.agents.errors import AgentError
from app.llm.base import LLMError, LLMOutputError, LLMProvider, LLMRateLimitError
from app.research.context import ResearchContext
from app.research.evidence import check_evidence_references
from app.schemas.agents import EvidenceCheckResult, MarketIntelligence

logger = logging.getLogger(__name__)

AGENT_NAME = "market_intelligence"
PROMPT_PATH = Path(__file__).parent / "prompts" / "market_intelligence.md"


def load_system_instruction() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def format_news_context(context: ResearchContext) -> str:
    """Serialize company metadata and normalized Finnhub news with `[news:*]` evidence IDs."""
    lines: list[str] = [
        f"# Market Intelligence Context: {context.ticker}",
        f"Company: {context.company_name or 'Unknown'}",
        f"Sector: {context.financials.profile.sector or 'Unknown'} | "
        f"Industry: {context.financials.profile.industry or 'Unknown'}",
        "",
        f"## Recent Company News ({len(context.news)} articles, newest first)",
    ]
    if not context.news:
        lines.append("- (no recent news articles available)")
    else:
        for item in context.news:
            date_str = item.published_at.strftime("%Y-%m-%d")
            lines.append(f"- [{item.evidence_id}] ({date_str}, {item.source}) {item.headline}")
            if item.summary:
                lines.append(f"  Summary: {item.summary}")
    return "\n".join(lines)


def build_market_intelligence_prompt(context: ResearchContext) -> str:
    """Build the user prompt for the Market Intelligence agent strictly from `context`."""
    return (
        f"{format_news_context(context)}\n\n"
        "Produce a structured `MarketIntelligence` object summarizing key themes, concrete "
        "developments, and factual claims grounded strictly in the news articles above. "
        "Cite exact news evidence IDs (without brackets) in every development and claim."
    )


def _check_market_evidence(
    analysis: MarketIntelligence, context: ResearchContext
) -> EvidenceCheckResult:
    id_groups = [
        *(dev.evidence_ids for dev in analysis.developments),
        *(claim.evidence_ids for claim in analysis.claims),
    ]
    return check_evidence_references(id_groups, context)


def _empty_news_analysis(
    context: ResearchContext,
) -> tuple[MarketIntelligence, EvidenceCheckResult]:
    name = context.company_name or context.ticker
    analysis = MarketIntelligence(
        summary=(
            f"No recent company news articles were available for {name} ({context.ticker}) "
            "in the requested lookback window."
        ),
        themes=[],
        developments=[],
        claims=[],
        news_coverage_note="No Finnhub company-news articles were returned for this ticker.",
    )
    return analysis, _check_market_evidence(analysis, context)


async def run_market_intelligence(
    context: ResearchContext,
    llm: LLMProvider,
    *,
    max_validation_retries: int = 1,
) -> tuple[MarketIntelligence, EvidenceCheckResult]:
    """Run Market Intelligence agent; returns a valid empty-news output without calling the LLM
    when `context.news` is empty.
    """
    if not context.news:
        return _empty_news_analysis(context)

    system_instruction = load_system_instruction()
    base_prompt = build_market_intelligence_prompt(context)
    prompt = base_prompt

    last_error: LLMOutputError | None = None
    for attempt in range(max_validation_retries + 1):
        try:
            analysis = await llm.generate_structured(
                prompt,
                MarketIntelligence,
                system_instruction=system_instruction,
            )
            evidence_check = _check_market_evidence(analysis, context)
            if not evidence_check.all_resolved:
                logger.warning(
                    "Market intelligence for %s cited unresolved evidence IDs: %s",
                    context.ticker,
                    evidence_check.unknown_evidence_ids,
                )
            return analysis, evidence_check
        except LLMOutputError as exc:
            last_error = exc
            if attempt < max_validation_retries:
                logger.warning(
                    "Market intelligence validation failed for %s (attempt %d/%d): %s",
                    context.ticker,
                    attempt + 1,
                    max_validation_retries + 1,
                    exc.message,
                )
                prompt = (
                    f"{base_prompt}\n\n"
                    f"CORRECTION: Your previous response failed schema validation ({exc.message}). "
                    "Return valid JSON matching the exact `MarketIntelligence` schema."
                )
                continue
            raise AgentError(
                AGENT_NAME,
                f"Market intelligence failed after {max_validation_retries + 1} attempts: "
                f"{exc.message}",
                cause=exc,
            ) from None
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            raise AgentError(
                AGENT_NAME,
                f"Market intelligence LLM call failed: {exc.message}",
                cause=exc,
            ) from None

    raise AgentError(
        AGENT_NAME,
        f"Market intelligence failed: {last_error.message if last_error else 'unknown error'}",
        cause=last_error,
    )
