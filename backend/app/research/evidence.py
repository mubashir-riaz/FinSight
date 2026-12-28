"""Deterministic evidence-ID resolution checks against a ResearchContext."""

from collections.abc import Sequence

from app.research.context import EvidenceItem, ResearchContext
from app.schemas.agents import Claim, EvidenceCheckResult


def check_claims_evidence(claims: Sequence[Claim], context: ResearchContext) -> EvidenceCheckResult:
    """Verify every evidence ID cited by `claims` resolves in `context`.

    Flags:
    - `unknown_evidence_ids`: cited IDs that do not exist in `context.evidence`.
    - `unavailable_evidence_ids`: cited IDs that exist in `context.evidence` with `value=None`
      (e.g. a metric that could not be computed due to missing or zero denominator).
    - `claims_missing_evidence`: indices of claims that cite no evidence IDs.
    """
    evidence_map = context.evidence_by_id()
    unknown: set[str] = set()
    unavailable: set[str] = set()
    missing_evidence_indices: list[int] = []
    valid_claims = 0

    for idx, claim in enumerate(claims):
        if not claim.evidence_ids:
            missing_evidence_indices.append(idx)
            continue

        claim_ok = True
        for eid in claim.evidence_ids:
            item = evidence_map.get(eid)
            if item is None:
                unknown.add(eid)
                claim_ok = False
            elif item.value is None:
                unavailable.add(eid)

        if claim_ok:
            valid_claims += 1

    return EvidenceCheckResult(
        total_claims=len(claims),
        claims_with_valid_evidence=valid_claims,
        unknown_evidence_ids=sorted(unknown),
        unavailable_evidence_ids=sorted(unavailable),
        claims_missing_evidence=missing_evidence_indices,
        all_resolved=not unknown and not missing_evidence_indices,
    )


def resolve_cited_evidence(claims: Sequence[Claim], context: ResearchContext) -> list[EvidenceItem]:
    """Return unique resolved EvidenceItems cited across `claims`, preserving first-cited order."""
    evidence_map = context.evidence_by_id()
    resolved: list[EvidenceItem] = []
    seen: set[str] = set()
    for claim in claims:
        for eid in claim.evidence_ids:
            if eid in seen:
                continue
            item = evidence_map.get(eid)
            if item is not None:
                seen.add(eid)
                resolved.append(item)
    return resolved
