"""Risk Analyst agent: synthesizes Python risk flags, metrics, and news into RiskAnalysis."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from app.agents.errors import AgentError
from app.llm.base import LLMError, LLMOutputError, LLMProvider, LLMRateLimitError
from app.research.context import ResearchContext, metric_evidence_id, profile_evidence_id
from app.research.evidence import check_evidence_references
from app.schemas.agents import EvidenceCheckResult, RiskAnalysis, RiskItem

logger = logging.getLogger(__name__)

AGENT_NAME = "risk_analyst"
PROMPT_PATH = Path(__file__).parent / "prompts" / "risk_analyst.md"


def load_system_instruction() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def format_risk_context(context: ResearchContext) -> str:
    """Serialize profile, Python risk flags, latest metrics, and news with evidence IDs."""
    evidence = context.evidence_by_id()
    currency = context.reported_currency or "unknown currency"
    lines: list[str] = [
        f"# Risk Analysis Context: {context.ticker}",
        f"Company: {context.company_name or 'Unknown'} | Currency: {currency}",
        "",
        "## Company Profile",
    ]
    for field in ("company_name", "sector", "industry", "country", "exchange"):
        eid = profile_evidence_id(field)
        item = evidence.get(eid)
        if item is not None and item.value is not None:
            lines.append(f"- [{eid}] {item.label}: {item.value}")

    lines.extend(["", "## Python-Computed Financial Risk Flags (deterministic heuristics)"])
    if not context.risk_flags:
        lines.append(
            "- (none triggered — do NOT emit any `category='financial'` risk "
            "with `severity='high'`)"
        )
    else:
        for flag in context.risk_flags:
            underlying = ", ".join(flag.evidence_ids)
            lines.append(
                f"- [{flag.evidence_id}] code={flag.code} | severity={flag.severity} | "
                f"{flag.title}: {flag.summary}"
            )
            lines.append(f"  Underlying evidence: {underlying} | Note: {flag.threshold_note}")

    lines.extend(["", "## Latest Fiscal Year Metrics"])
    if not context.metrics:
        lines.append("- (no financial metrics available)")
    else:
        latest_fy = context.metrics[0].fiscal_year
        for metric in context.metrics:
            if metric.fiscal_year != latest_fy:
                continue
            eid = metric_evidence_id(metric.name, metric.fiscal_year)
            if metric.value is None:
                reason = metric.unavailable_reason or "unavailable"
                lines.append(f"- [{eid}] {metric.name}: UNAVAILABLE ({reason})")
            elif metric.unit == "fraction":
                lines.append(
                    f"- [{eid}] {metric.name}: {metric.value:.6f} ({metric.value * 100:.2f}%)"
                )
            elif metric.unit == "multiple":
                lines.append(f"- [{eid}] {metric.name}: {metric.value:.4f}x")
            else:
                lines.append(f"- [{eid}] {metric.name}: {metric.value} {currency}")

    lines.extend(["", f"## Recent Company News ({len(context.news)} articles, newest first)"])
    if not context.news:
        lines.append("- (no recent news articles available)")
    else:
        for item in context.news:
            date_str = item.published_at.strftime("%Y-%m-%d")
            lines.append(f"- [{item.evidence_id}] ({date_str}, {item.source}) {item.headline}")
            if item.summary:
                lines.append(f"  Summary: {item.summary}")

    return "\n".join(lines)


def build_risk_analyst_prompt(context: ResearchContext) -> str:
    """Build the user prompt for the Risk Analyst strictly from `context`."""
    return (
        f"{format_risk_context(context)}\n\n"
        "Produce a structured `RiskAnalysis` grounded strictly in the Risk Analysis Context above. "
        "Remember: every `category='financial'` risk with `severity='high'` MUST cite an existing "
        "`risk_flag:...` ID from the list above and set `backed_by_flag` to its code."
    )


def find_unbacked_high_financial_risks(
    risks: Sequence[RiskItem], context: ResearchContext
) -> list[RiskItem]:
    """Return any high-severity financial risks not backed by a Python-computed risk flag."""
    valid_flag_ids = {flag.evidence_id for flag in context.risk_flags}
    valid_flag_codes = {flag.code for flag in context.risk_flags}
    unbacked: list[RiskItem] = []
    for item in risks:
        if item.category != "financial" or item.severity != "high":
            continue
        cites_flag = any(eid in valid_flag_ids for eid in item.evidence_ids)
        code_ok = item.backed_by_flag is None or item.backed_by_flag in valid_flag_codes
        if not cites_flag or not code_ok:
            unbacked.append(item)
    return unbacked


def _check_risk_evidence(analysis: RiskAnalysis, context: ResearchContext) -> EvidenceCheckResult:
    id_groups = [
        *(risk.evidence_ids for risk in analysis.risks),
        *(claim.evidence_ids for claim in analysis.claims),
    ]
    return check_evidence_references(id_groups, context)


async def run_risk_analyst(
    context: ResearchContext,
    llm: LLMProvider,
    *,
    max_validation_retries: int = 1,
) -> tuple[RiskAnalysis, EvidenceCheckResult]:
    """Run the Risk Analyst agent with schema + flag-backing validation and one retry."""
    system_instruction = load_system_instruction()
    base_prompt = build_risk_analyst_prompt(context)
    prompt = base_prompt

    last_reason = "unknown error"
    last_cause: Exception | None = None

    for attempt in range(max_validation_retries + 1):
        try:
            analysis = await llm.generate_structured(
                prompt,
                RiskAnalysis,
                system_instruction=system_instruction,
            )
        except LLMOutputError as exc:
            last_reason = exc.message
            last_cause = exc
            if attempt < max_validation_retries:
                logger.warning(
                    "Risk analyst validation failed for %s (attempt %d/%d): %s",
                    context.ticker,
                    attempt + 1,
                    max_validation_retries + 1,
                    exc.message,
                )
                prompt = (
                    f"{base_prompt}\n\n"
                    f"CORRECTION: Your previous response failed schema validation ({exc.message}). "
                    "Return valid JSON matching the exact `RiskAnalysis` schema."
                )
                continue
            raise AgentError(
                AGENT_NAME,
                f"Risk analyst failed after {max_validation_retries + 1} attempts: {exc.message}",
                cause=exc,
            ) from None
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            raise AgentError(
                AGENT_NAME,
                f"Risk analyst LLM call failed: {exc.message}",
                cause=exc,
            ) from None

        unbacked = find_unbacked_high_financial_risks(analysis.risks, context)
        if unbacked:
            titles = ", ".join(r.title for r in unbacked)
            last_reason = f"high-severity financial risk(s) not backed by a Python flag: {titles}"
            if attempt < max_validation_retries:
                logger.warning(
                    "Risk analyst for %s emitted unbacked high financial risk(s): %s; retrying",
                    context.ticker,
                    titles,
                )
                prompt = (
                    f"{base_prompt}\n\n"
                    f"CORRECTION: You emitted high-severity financial risk(s) not backed by a "
                    f"Python risk flag ({titles}). Either cite an existing `risk_flag:...` ID "
                    "from the context (and matching `backed_by_flag` code), or lower their "
                    "severity to 'medium' or 'low'."
                )
                continue
            raise AgentError(
                AGENT_NAME,
                f"Risk analyst failed after {max_validation_retries + 1} attempts: {last_reason}",
            )

        evidence_check = _check_risk_evidence(analysis, context)
        if not evidence_check.all_resolved:
            logger.warning(
                "Risk analyst for %s cited unresolved evidence IDs: %s",
                context.ticker,
                evidence_check.unknown_evidence_ids,
            )
        return analysis, evidence_check

    raise AgentError(
        AGENT_NAME,
        f"Risk analyst failed: {last_reason}",
        cause=last_cause,
    )
