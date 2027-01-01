"""Deterministic evidence-ID resolution checks against a ResearchContext."""

from collections.abc import Sequence

from app.research.context import EvidenceItem, ResearchContext
from app.schemas.agents import Claim, EvidenceCheckResult


def check_evidence_references(
    id_groups: Sequence[Sequence[str]], context: ResearchContext
) -> EvidenceCheckResult:
    """Verify every evidence ID across `id_groups` resolves in `context`.

    Flags:
    - `unknown_evidence_ids`: cited IDs that do not exist in `context.evidence`.
    - `unavailable_evidence_ids`: cited IDs that exist in `context.evidence` with `value=None`
      (e.g. a metric that could not be computed due to missing or zero denominator).
    - `claims_missing_evidence`: indices of groups that cite no evidence IDs.
    """
    evidence_map = context.evidence_by_id()
    unknown: set[str] = set()
    unavailable: set[str] = set()
    missing_indices: list[int] = []
    valid_count = 0

    for idx, group in enumerate(id_groups):
        if not group:
            missing_indices.append(idx)
            continue

        group_ok = True
        for eid in group:
            item = evidence_map.get(eid)
            if item is None:
                unknown.add(eid)
                group_ok = False
            elif item.value is None:
                unavailable.add(eid)

        if group_ok:
            valid_count += 1

    return EvidenceCheckResult(
        total_claims=len(id_groups),
        claims_with_valid_evidence=valid_count,
        unknown_evidence_ids=sorted(unknown),
        unavailable_evidence_ids=sorted(unavailable),
        claims_missing_evidence=missing_indices,
        all_resolved=not unknown and not missing_indices,
    )


def check_claims_evidence(claims: Sequence[Claim], context: ResearchContext) -> EvidenceCheckResult:
    """Verify every evidence ID cited by `claims` resolves in `context`."""
    return check_evidence_references([claim.evidence_ids for claim in claims], context)


def resolve_evidence_ids(
    id_groups: Sequence[Sequence[str]], context: ResearchContext
) -> list[EvidenceItem]:
    """Return unique resolved EvidenceItems across `id_groups`, preserving first-cited order."""
    evidence_map = context.evidence_by_id()
    resolved: list[EvidenceItem] = []
    seen: set[str] = set()
    for group in id_groups:
        for eid in group:
            if eid in seen:
                continue
            item = evidence_map.get(eid)
            if item is not None:
                seen.add(eid)
                resolved.append(item)
    return resolved


def resolve_cited_evidence(claims: Sequence[Claim], context: ResearchContext) -> list[EvidenceItem]:
    """Return unique resolved EvidenceItems cited across `claims`, preserving first-cited order."""
    return resolve_evidence_ids([claim.evidence_ids for claim in claims], context)
