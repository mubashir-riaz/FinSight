"""Deterministic Python claim verification against a shared ResearchContext.

Checks run before any LLM Critic step and cannot be overridden by the LLM:
1. Every claim must cite at least one evidence ID present in `context.evidence`.
2. Numeric claims citing numeric evidence items (metrics or statement fields) are checked
   against the exact Python/FMP value within a configurable relative tolerance (default 1%).
3. Qualitative claims whose cited evidence IDs resolve are left with `verdict=None` so the
   Critic LLM can judge qualitative support.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.research.context import EvidenceItem, ResearchContext
from app.schemas.agents import Claim
from app.schemas.report import (
    ClaimSourceAgent,
    ClaimVerification,
    DeterministicClaimCheck,
    VerificationSummary,
)

DEFAULT_RELATIVE_TOLERANCE = 0.01  # 1% relative tolerance (accommodates rounding)
DEFAULT_ABSOLUTE_TOLERANCE = 1e-4  # near-zero guard for small fractions


def is_numeric_value(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def compute_relative_error(claimed: float, expected: float) -> float:
    if expected == 0:
        return 0.0 if claimed == 0 else abs(claimed)
    return abs(claimed - expected) / abs(expected)


def is_within_tolerance(
    claimed: float,
    expected: float,
    *,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
    absolute_tolerance: float = DEFAULT_ABSOLUTE_TOLERANCE,
) -> bool:
    return abs(claimed - expected) <= max(absolute_tolerance, relative_tolerance * abs(expected))


def _pick_target_evidence(claim: Claim, numeric_items: list[EvidenceItem]) -> EvidenceItem:
    """Select the cited numeric EvidenceItem most relevant to `claim`."""
    if len(numeric_items) == 1:
        return numeric_items[0]

    # Prefer exact metric/field name match inside the evidence ID if claim.metric is provided.
    if claim.metric:
        metric_token = claim.metric.strip().lower()
        name_matches = [
            item for item in numeric_items if metric_token in item.id.lower().split(":")
        ]
        if len(name_matches) == 1:
            return name_matches[0]
        if name_matches:
            numeric_items = name_matches

    # Among remaining candidates, pick the item closest to the claimed value.
    assert claim.value is not None
    return min(
        numeric_items,
        key=lambda item: compute_relative_error(claim.value, float(item.value)),  # type: ignore[arg-type]
    )


def check_single_claim(
    claim_index: int,
    agent: ClaimSourceAgent,
    claim: Claim,
    context: ResearchContext,
    *,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
    absolute_tolerance: float = DEFAULT_ABSOLUTE_TOLERANCE,
) -> DeterministicClaimCheck:
    """Run deterministic citation and numeric accuracy checks on one claim."""
    if not claim.evidence_ids:
        return DeterministicClaimCheck(
            claim_index=claim_index,
            agent=agent,
            claim=claim,
            evidence_resolved=False,
            verdict="unsupported",
            reason="Claim cites no evidence IDs.",
        )

    evidence_map = context.evidence_by_id()
    unknown: list[str] = []
    unavailable: list[str] = []
    resolved_items: list[EvidenceItem] = []

    for eid in claim.evidence_ids:
        item = evidence_map.get(eid)
        if item is None:
            unknown.append(eid)
        else:
            resolved_items.append(item)
            if item.value is None:
                unavailable.append(eid)

    if unknown:
        return DeterministicClaimCheck(
            claim_index=claim_index,
            agent=agent,
            claim=claim,
            evidence_resolved=False,
            unknown_evidence_ids=sorted(set(unknown)),
            unavailable_evidence_ids=sorted(set(unavailable)),
            verdict="unsupported",
            reason=f"Unknown evidence ID(s): {', '.join(sorted(set(unknown)))}.",
        )

    if claim.claim_type == "numeric":
        if claim.value is None:
            return DeterministicClaimCheck(
                claim_index=claim_index,
                agent=agent,
                claim=claim,
                evidence_resolved=True,
                unavailable_evidence_ids=sorted(set(unavailable)),
                numeric_checked=True,
                numeric_match=False,
                verdict="unsupported",
                reason="Numeric claim is missing a numeric `value`.",
            )

        numeric_items = [item for item in resolved_items if is_numeric_value(item.value)]
        if not numeric_items:
            if unavailable:
                return DeterministicClaimCheck(
                    claim_index=claim_index,
                    agent=agent,
                    claim=claim,
                    evidence_resolved=True,
                    unavailable_evidence_ids=sorted(set(unavailable)),
                    numeric_checked=True,
                    numeric_match=False,
                    verdict="unsupported",
                    reason=(
                        "Numeric claim cites unavailable evidence item(s): "
                        f"{', '.join(sorted(set(unavailable)))}."
                    ),
                )
            # Numeric claim citing only text evidence (e.g. a number reported in a news headline).
            return DeterministicClaimCheck(
                claim_index=claim_index,
                agent=agent,
                claim=claim,
                evidence_resolved=True,
                numeric_checked=False,
                verdict=None,
                reason="Cited evidence is non-numeric text; deferred to qualitative Critic review.",
            )

        target = _pick_target_evidence(claim, numeric_items)
        expected = float(target.value)  # type: ignore[arg-type]
        rel_err = compute_relative_error(claim.value, expected)

        if is_within_tolerance(
            claim.value,
            expected,
            relative_tolerance=relative_tolerance,
            absolute_tolerance=absolute_tolerance,
        ):
            return DeterministicClaimCheck(
                claim_index=claim_index,
                agent=agent,
                claim=claim,
                evidence_resolved=True,
                unavailable_evidence_ids=sorted(set(unavailable)),
                numeric_checked=True,
                numeric_match=True,
                matched_evidence_id=target.id,
                expected_value=expected,
                relative_error=rel_err,
                verdict="supported",
                reason=(
                    f"Matches {target.id} ({expected:g}) within "
                    f"{relative_tolerance * 100:.1f}% tolerance (error {rel_err * 100:.3f}%)."
                ),
            )

        # Detect percentage-vs-fraction scaling mismatch on fraction metrics (e.g. 40.0 vs 0.40).
        if (
            target.unit == "fraction"
            and abs(claim.value) > 1.0
            and is_within_tolerance(
                claim.value / 100.0,
                expected,
                relative_tolerance=relative_tolerance,
                absolute_tolerance=absolute_tolerance,
            )
        ):
            return DeterministicClaimCheck(
                claim_index=claim_index,
                agent=agent,
                claim=claim,
                evidence_resolved=True,
                unavailable_evidence_ids=sorted(set(unavailable)),
                numeric_checked=True,
                numeric_match=False,
                matched_evidence_id=target.id,
                expected_value=expected,
                relative_error=rel_err,
                verdict="partially_supported",
                reason=(
                    f"Claimed {claim.value:g} appears scaled as a percentage; "
                    f"{target.id} stores decimal fraction {expected:g}."
                ),
            )

        return DeterministicClaimCheck(
            claim_index=claim_index,
            agent=agent,
            claim=claim,
            evidence_resolved=True,
            unavailable_evidence_ids=sorted(set(unavailable)),
            numeric_checked=True,
            numeric_match=False,
            matched_evidence_id=target.id,
            expected_value=expected,
            relative_error=rel_err,
            verdict="unsupported",
            reason=(
                f"Numeric mismatch against {target.id}: claimed {claim.value:g}, "
                f"expected {expected:g} (relative error {rel_err * 100:.2f}%)."
            ),
        )

    # Qualitative claim with all evidence IDs resolved -> ready for Critic LLM review.
    return DeterministicClaimCheck(
        claim_index=claim_index,
        agent=agent,
        claim=claim,
        evidence_resolved=True,
        unavailable_evidence_ids=sorted(set(unavailable)),
        numeric_checked=False,
        verdict=None,
        reason="All cited evidence IDs resolved; pending qualitative review.",
    )


def run_deterministic_claim_checks(
    tagged_claims: Sequence[tuple[ClaimSourceAgent, Claim]],
    context: ResearchContext,
    *,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
    absolute_tolerance: float = DEFAULT_ABSOLUTE_TOLERANCE,
) -> list[DeterministicClaimCheck]:
    """Run deterministic checks over all tagged claims in order."""
    return [
        check_single_claim(
            idx,
            agent,
            claim,
            context,
            relative_tolerance=relative_tolerance,
            absolute_tolerance=absolute_tolerance,
        )
        for idx, (agent, claim) in enumerate(tagged_claims)
    ]


def build_verification_summary(
    deterministic_checks: Sequence[DeterministicClaimCheck],
    verdicts: Sequence[ClaimVerification],
) -> VerificationSummary:
    """Compute aggregate verification statistics from deterministic checks and final verdicts."""
    total = len(verdicts)
    supported = sum(1 for v in verdicts if v.verdict == "supported")
    partially = sum(1 for v in verdicts if v.verdict == "partially_supported")
    unsupported = sum(1 for v in verdicts if v.verdict == "unsupported")
    det_count = sum(1 for v in verdicts if v.check_method == "deterministic")
    llm_count = sum(1 for v in verdicts if v.check_method == "llm_qualitative")

    resolved_count = sum(1 for c in deterministic_checks if c.evidence_resolved)
    citation_validity_rate = (
        (resolved_count / len(deterministic_checks)) if deterministic_checks else 1.0
    )

    numeric_checks = [c for c in deterministic_checks if c.numeric_checked]
    numeric_accuracy_rate: float | None = None
    if numeric_checks:
        matched = sum(1 for c in numeric_checks if c.numeric_match is True)
        numeric_accuracy_rate = matched / len(numeric_checks)

    return VerificationSummary(
        total_claims=total,
        supported=supported,
        partially_supported=partially,
        unsupported=unsupported,
        deterministic_checks=det_count,
        llm_checks=llm_count,
        citation_validity_rate=citation_validity_rate,
        numeric_accuracy_rate=numeric_accuracy_rate,
        verdicts=list(verdicts),
    )
