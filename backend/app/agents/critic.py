"""Critic/Verifier agent: deterministic claim checks first, then LLM qualitative review.

Deterministic verdicts (missing evidence IDs, unknown evidence IDs, numeric matches or
mismatches against Python/FMP values) are final and are NEVER overridden by the LLM.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from app.agents.errors import AgentError
from app.analysis.claim_checks import (
    DEFAULT_RELATIVE_TOLERANCE,
    build_verification_summary,
    run_deterministic_claim_checks,
)
from app.llm.base import LLMError, LLMOutputError, LLMProvider, LLMRateLimitError
from app.research.context import ResearchContext
from app.schemas.agents import Claim, FinancialAnalysis, MarketIntelligence, RiskAnalysis
from app.schemas.report import (
    ClaimSourceAgent,
    ClaimVerification,
    CriticOutput,
    DebateCase,
    DebateConclusion,
    DeterministicClaimCheck,
    QualitativeVerdictItem,
    VerificationSummary,
)

logger = logging.getLogger(__name__)

AGENT_NAME = "critic"
PROMPT_PATH = Path(__file__).parent / "prompts" / "critic.md"


def load_system_instruction() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def collect_claims(
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    bull: DebateCase | None = None,
    bear: DebateCase | None = None,
) -> list[tuple[ClaimSourceAgent, Claim]]:
    """Gather all claims across agents in deterministic workflow order."""
    tagged: list[tuple[ClaimSourceAgent, Claim]] = []
    sources: list[tuple[ClaimSourceAgent, Sequence[Claim] | None]] = [
        ("financial_analyst", financial.claims if financial else None),
        ("market_intelligence", market.claims if market else None),
        ("risk_analyst", risk.claims if risk else None),
        ("bull", bull.claims if bull else None),
        ("bear", bear.claims if bear else None),
    ]
    for agent, claims in sources:
        if claims:
            for claim in claims:
                tagged.append((agent, claim))
    return tagged


def build_critic_prompt(
    context: ResearchContext,
    pending_checks: Sequence[DeterministicClaimCheck],
    *,
    bull: DebateCase | None = None,
    bear: DebateCase | None = None,
) -> str:
    """Build the Critic prompt with pending qualitative claims + cited evidence and debate cases."""
    evidence_map = context.evidence_by_id()
    lines: list[str] = [
        f"# Critic Verification & Debate Synthesis: {context.ticker} "
        f"({context.company_name or 'Unknown'})",
        "",
        f"## Pending Qualitative Claims ({len(pending_checks)} to judge)",
    ]

    if not pending_checks:
        lines.append("- (none — all claims were resolved deterministically)")
    else:
        for check in pending_checks:
            lines.append(
                f"- claim_index={check.claim_index} | agent={check.agent} | "
                f"text: {check.claim.text}"
            )
            for eid in check.claim.evidence_ids:
                item = evidence_map.get(eid)
                if item is not None:
                    lines.append(f"  Cited [{eid}] ({item.source}): {item.label} -> {item.value}")

    lines.extend(["", "## Bull Case"])
    if bull is None:
        lines.append("- (unavailable)")
    else:
        lines.append(f"Thesis: {bull.thesis}")
        for arg in bull.arguments:
            lines.append(f"- {arg.title}: {arg.rationale} [cites: {', '.join(arg.evidence_ids)}]")

    lines.extend(["", "## Bear Case"])
    if bear is None:
        lines.append("- (unavailable)")
    else:
        lines.append(f"Thesis: {bear.thesis}")
        for arg in bear.arguments:
            lines.append(f"- {arg.title}: {arg.rationale} [cites: {', '.join(arg.evidence_ids)}]")

    lines.extend(
        [
            "",
            "Return JSON conforming to `CriticOutput` with a qualitative verdict for every "
            "`claim_index` listed above and a balanced `debate_conclusion`.",
        ]
    )
    return "\n".join(lines)


def merge_verdicts(
    deterministic_checks: Sequence[DeterministicClaimCheck],
    qualitative_verdicts: Sequence[QualitativeVerdictItem],
    *,
    fallback_reason: str = "Qualitative LLM verification did not return a verdict for this claim.",
) -> VerificationSummary:
    """Combine final deterministic verdicts with LLM qualitative verdicts."""
    llm_by_index = {item.claim_index: item for item in qualitative_verdicts}
    verdicts: list[ClaimVerification] = []

    for check in deterministic_checks:
        if check.verdict is not None:
            # Deterministic verdict is final and cannot be overridden.
            verdicts.append(
                ClaimVerification(
                    claim_index=check.claim_index,
                    agent=check.agent,
                    claim_text=check.claim.text,
                    claim_type=check.claim.claim_type,
                    claimed_value=check.claim.value,
                    expected_value=check.expected_value,
                    evidence_ids=list(check.claim.evidence_ids),
                    verdict=check.verdict,
                    check_method="deterministic",
                    reason=check.reason,
                )
            )
        else:
            llm_item = llm_by_index.get(check.claim_index)
            if llm_item is not None:
                verdicts.append(
                    ClaimVerification(
                        claim_index=check.claim_index,
                        agent=check.agent,
                        claim_text=check.claim.text,
                        claim_type=check.claim.claim_type,
                        claimed_value=check.claim.value,
                        expected_value=check.expected_value,
                        evidence_ids=list(check.claim.evidence_ids),
                        verdict=llm_item.verdict,
                        check_method="llm_qualitative",
                        reason=llm_item.reason,
                    )
                )
            else:
                verdicts.append(
                    ClaimVerification(
                        claim_index=check.claim_index,
                        agent=check.agent,
                        claim_text=check.claim.text,
                        claim_type=check.claim.claim_type,
                        claimed_value=check.claim.value,
                        expected_value=check.expected_value,
                        evidence_ids=list(check.claim.evidence_ids),
                        verdict="partially_supported",
                        check_method="deterministic",
                        reason=fallback_reason,
                    )
                )

    return build_verification_summary(deterministic_checks, verdicts)


async def run_critic_agent(
    context: ResearchContext,
    llm: LLMProvider,
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    bull: DebateCase | None = None,
    bear: DebateCase | None = None,
    extra_claims: Sequence[tuple[ClaimSourceAgent, Claim]] = (),
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
    max_validation_retries: int = 1,
) -> tuple[VerificationSummary, DebateConclusion | None]:
    """Run deterministic claim verification first, then LLM qualitative check & debate synthesis."""
    tagged_claims = [
        *collect_claims(financial=financial, market=market, risk=risk, bull=bull, bear=bear),
        *extra_claims,
    ]
    deterministic_checks = run_deterministic_claim_checks(
        tagged_claims, context, relative_tolerance=relative_tolerance
    )
    pending = [c for c in deterministic_checks if c.verdict is None]

    # Skip LLM call only when there are neither pending qualitative claims nor any debate cases.
    if not pending and bull is None and bear is None:
        return merge_verdicts(deterministic_checks, []), None

    system_instruction = load_system_instruction()
    base_prompt = build_critic_prompt(context, pending, bull=bull, bear=bear)
    prompt = base_prompt

    last_error: LLMOutputError | None = None
    for attempt in range(max_validation_retries + 1):
        try:
            output = await llm.generate_structured(
                prompt,
                CriticOutput,
                system_instruction=system_instruction,
            )
            summary = merge_verdicts(deterministic_checks, output.qualitative_verdicts)
            return summary, output.debate_conclusion
        except LLMOutputError as exc:
            last_error = exc
            if attempt < max_validation_retries:
                logger.warning(
                    "Critic validation failed for %s (attempt %d/%d): %s",
                    context.ticker,
                    attempt + 1,
                    max_validation_retries + 1,
                    exc.message,
                )
                prompt = (
                    f"{base_prompt}\n\n"
                    f"CORRECTION: Your previous response failed schema validation ({exc.message}). "
                    "Return valid JSON matching `CriticOutput`."
                )
                continue
            raise AgentError(
                AGENT_NAME,
                f"Critic failed after {max_validation_retries + 1} attempts: {exc.message}",
                cause=exc,
            ) from None
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            raise AgentError(
                AGENT_NAME,
                f"Critic LLM call failed: {exc.message}",
                cause=exc,
            ) from None

    raise AgentError(
        AGENT_NAME,
        f"Critic failed: {last_error.message if last_error else 'unknown error'}",
        cause=last_error,
    )
