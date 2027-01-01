from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.research.context import (
    EvidenceItem,
    ResearchContext,
    build_research_context,
    metric_evidence_id,
    statement_evidence_id,
)


@pytest.fixture
def context(synthetic_financials) -> ResearchContext:
    return build_research_context(synthetic_financials)


def test_context_evidence_ids_unique(context):
    ids = [item.id for item in context.evidence]
    assert len(ids) == len(set(ids))


def test_context_evidence_id_format(context):
    evidence = context.evidence_by_id()
    revenue = evidence["fmp:income:2024:revenue"]
    assert revenue.value == 1_200_000_000
    assert revenue.unit == "USD"
    assert revenue.source == "FMP /stable/income-statement"
    assert evidence["fmp:income:2024:eps"].unit == "USD per share"
    assert evidence["fmp:balance:2023:total_debt"].value == 500_000_000
    assert evidence["fmp:cashflow:2022:capital_expenditure"].value == -70_000_000
    assert evidence["fmp:profile:company_name"].value.startswith("Synthetic Test Co")
    assert evidence["metric:gross_margin:2024"].value == pytest.approx(0.40)


def test_metric_evidence_links_resolve(context):
    evidence = context.evidence_by_id()
    for item in context.evidence:
        for source_id in item.derived_from:
            assert source_id in evidence, f"{item.id} -> {source_id} does not resolve"
    assert evidence["metric:debt_to_equity:2024"].derived_from == [
        statement_evidence_id("balance", "2024", "total_debt"),
        statement_evidence_id("balance", "2024", "total_stockholders_equity"),
    ]


def test_context_includes_unavailable_metrics(context):
    growth = context.evidence_by_id()[metric_evidence_id("revenue_growth_yoy", "2022")]
    assert growth.value is None
    assert "prior-year" in growth.unavailable_reason


def test_context_summary_fields(context):
    assert context.ticker == "TSTC"
    assert context.reported_currency == "USD"
    assert len(context.metrics) == 33
    assert context.generated_at.tzinfo is not None


def test_context_rejects_duplicate_evidence_ids(synthetic_financials):
    item = EvidenceItem(id="dup", kind="profile", label="x", value="y", source="test")
    with pytest.raises(ValidationError, match="duplicate evidence IDs"):
        ResearchContext(
            ticker="TSTC",
            company_name=None,
            reported_currency=None,
            generated_at=datetime.now(UTC),
            financials=synthetic_financials,
            metrics=[],
            evidence=[item, item],
        )
