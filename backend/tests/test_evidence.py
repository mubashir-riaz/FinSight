import pytest
from pydantic import ValidationError

from app.research.context import ResearchContext, build_research_context
from app.research.evidence import check_claims_evidence, resolve_cited_evidence
from app.schemas.agents import Claim


@pytest.fixture
def context(synthetic_financials) -> ResearchContext:
    return build_research_context(synthetic_financials)


def test_all_valid_evidence_ids_resolved(context):
    claims = [
        Claim(
            text="FY2024 gross margin was 40.0%.",
            claim_type="numeric",
            value=0.40,
            metric="gross_margin",
            fiscal_year="2024",
            evidence_ids=["metric:gross_margin:2024", "fmp:income:2024:revenue"],
        ),
        Claim(
            text="Synthetic Test Co operates in the Technology sector.",
            claim_type="qualitative",
            evidence_ids=["fmp:profile:sector"],
        ),
    ]
    result = check_claims_evidence(claims, context)
    assert result.total_claims == 2
    assert result.claims_with_valid_evidence == 2
    assert result.unknown_evidence_ids == []
    assert result.unavailable_evidence_ids == []
    assert result.claims_missing_evidence == []
    assert result.all_resolved is True


def test_unknown_evidence_id_flagged(context):
    claims = [
        Claim(
            text="Revenue grew strongly.",
            claim_type="numeric",
            value=0.20,
            metric="revenue_growth_yoy",
            fiscal_year="2024",
            evidence_ids=["metric:revenue_growth_yoy:2024"],
        ),
        Claim(
            text="Invented ratio was 1.5x.",
            claim_type="numeric",
            value=1.5,
            metric="invented_ratio",
            fiscal_year="2024",
            evidence_ids=["metric:invented_ratio:2024", "fmp:income:2099:revenue"],
        ),
    ]
    result = check_claims_evidence(claims, context)
    assert result.total_claims == 2
    assert result.claims_with_valid_evidence == 1
    assert result.unknown_evidence_ids == [
        "fmp:income:2099:revenue",
        "metric:invented_ratio:2024",
    ]
    assert result.all_resolved is False


def test_unavailable_evidence_id_flagged(context):
    # FY2022 revenue_growth_yoy exists in context with value=None (no prior year).
    claims = [
        Claim(
            text="FY2022 revenue growth is unavailable due to missing prior-year data.",
            claim_type="qualitative",
            metric="revenue_growth_yoy",
            fiscal_year="2022",
            evidence_ids=["metric:revenue_growth_yoy:2022"],
        )
    ]
    result = check_claims_evidence(claims, context)
    assert result.all_resolved is True
    assert result.unknown_evidence_ids == []
    assert result.unavailable_evidence_ids == ["metric:revenue_growth_yoy:2022"]


def test_resolve_cited_evidence_deduplicates_in_order(context):
    claims = [
        Claim(
            text="First claim",
            claim_type="numeric",
            value=0.40,
            evidence_ids=["metric:gross_margin:2024", "fmp:income:2024:revenue"],
        ),
        Claim(
            text="Second claim with duplicate and unknown",
            claim_type="numeric",
            value=0.20,
            evidence_ids=[
                "fmp:income:2024:revenue",
                "metric:does_not_exist:2024",
                "metric:operating_margin:2024",
            ],
        ),
    ]
    items = resolve_cited_evidence(claims, context)
    assert [item.id for item in items] == [
        "metric:gross_margin:2024",
        "fmp:income:2024:revenue",
        "metric:operating_margin:2024",
    ]


def test_claim_schema_requires_at_least_one_evidence_id():
    with pytest.raises(ValidationError):
        Claim(text="Unsupported statement", claim_type="qualitative", evidence_ids=[])
