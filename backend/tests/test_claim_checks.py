import pytest

from app.agents.critic import run_critic_agent
from app.analysis.claim_checks import (
    build_verification_summary,
    check_single_claim,
    run_deterministic_claim_checks,
)
from app.llm.fake import FakeLLMProvider
from app.research.context import ResearchContext, build_research_context
from app.schemas.agents import Claim
from app.schemas.report import (
    CriticOutput,
    DebateConclusion,
    QualitativeVerdictItem,
)


@pytest.fixture
def context(synthetic_financials) -> ResearchContext:
    return build_research_context(synthetic_financials)


def test_numeric_claim_within_tolerance_supported(context):
    # Actual FY2024 gross_margin is 0.40; claiming 0.403 is 0.75% relative error (< 1%).
    claim = Claim(
        text="FY2024 gross margin was approximately 40.3%.",
        claim_type="numeric",
        value=0.403,
        metric="gross_margin",
        fiscal_year="2024",
        evidence_ids=["metric:gross_margin:2024"],
    )
    check = check_single_claim(0, "financial_analyst", claim, context)
    assert check.evidence_resolved is True
    assert check.numeric_checked is True
    assert check.numeric_match is True
    assert check.verdict == "supported"
    assert check.expected_value == pytest.approx(0.40)


def test_critic_flags_wrong_number(context):
    # Actual FY2024 gross_margin is 0.40; claiming 0.75 is a clear mismatch.
    wrong_claim = Claim(
        text="FY2024 gross margin was 75%.",
        claim_type="numeric",
        value=0.75,
        metric="gross_margin",
        fiscal_year="2024",
        evidence_ids=["metric:gross_margin:2024"],
    )
    check = check_single_claim(0, "financial_analyst", wrong_claim, context)
    assert check.evidence_resolved is True
    assert check.numeric_checked is True
    assert check.numeric_match is False
    assert check.verdict == "unsupported"
    assert "Numeric mismatch" in check.reason


@pytest.mark.anyio
async def test_critic_llm_cannot_override_deterministic_wrong_number(context):
    wrong_claim = Claim(
        text="FY2024 revenue was 999 billion USD.",
        claim_type="numeric",
        value=999_000_000_000.0,
        metric="revenue",
        fiscal_year="2024",
        evidence_ids=["fmp:income:2024:revenue"],
    )
    qualitative_claim = Claim(
        text="Synthetic Test Co operates in the Technology sector.",
        claim_type="qualitative",
        evidence_ids=["fmp:profile:sector"],
    )
    # Even if the Critic LLM tries to mark claim_index=0 supported, deterministic check wins.
    critic_out = CriticOutput(
        qualitative_verdicts=[
            QualitativeVerdictItem(claim_index=0, verdict="supported", reason="LLM tried override"),
            QualitativeVerdictItem(
                claim_index=1, verdict="supported", reason="Profile confirms Technology sector."
            ),
        ],
        debate_conclusion=DebateConclusion(
            summary="Balanced conclusion.",
            key_tensions=["Growth vs valuation"],
            bull_strength="Strong margins.",
            bear_strength="Competition.",
            evidence_balance_note="Complete financial statements.",
        ),
    )
    llm = FakeLLMProvider([critic_out])
    summary, _ = await run_critic_agent(
        context,
        llm,
        extra_claims=[("financial_analyst", wrong_claim), ("bull", qualitative_claim)],
    )
    assert summary.total_claims == 2
    assert summary.verdicts[0].verdict == "unsupported"
    assert summary.verdicts[0].check_method == "deterministic"
    assert summary.verdicts[1].verdict == "supported"
    assert summary.verdicts[1].check_method == "llm_qualitative"
    assert summary.numeric_accuracy_rate == pytest.approx(0.0)


def test_critic_flags_missing_evidence(context):
    unknown_id_claim = Claim(
        text="Invented metric was 2.5x.",
        claim_type="numeric",
        value=2.5,
        metric="invented",
        evidence_ids=["metric:invented:2024"],
    )
    check = check_single_claim(0, "bull", unknown_id_claim, context)
    assert check.evidence_resolved is False
    assert check.unknown_evidence_ids == ["metric:invented:2024"]
    assert check.verdict == "unsupported"

    # Citing an unavailable metric (FY2022 revenue_growth_yoy is None) as a numeric claim.
    unavailable_numeric = Claim(
        text="FY2022 revenue growth was 15%.",
        claim_type="numeric",
        value=0.15,
        metric="revenue_growth_yoy",
        fiscal_year="2022",
        evidence_ids=["metric:revenue_growth_yoy:2022"],
    )
    check2 = check_single_claim(1, "bull", unavailable_numeric, context)
    assert check2.verdict == "unsupported"
    assert "unavailable" in check2.reason.lower()


def test_fraction_percentage_scaling_marked_partially_supported(context):
    # Actual gross_margin is 0.40 (unit=fraction); claiming 40.0 is percentage-scaled.
    claim = Claim(
        text="Gross margin was 40%.",
        claim_type="numeric",
        value=40.0,
        metric="gross_margin",
        fiscal_year="2024",
        evidence_ids=["metric:gross_margin:2024"],
    )
    check = check_single_claim(0, "financial_analyst", claim, context)
    assert check.verdict == "partially_supported"
    assert "percentage" in check.reason.lower()


def test_verification_summary_rates(context):
    checks = run_deterministic_claim_checks(
        [
            (
                "financial_analyst",
                Claim(
                    text="Gross margin 40%",
                    claim_type="numeric",
                    value=0.40,
                    metric="gross_margin",
                    evidence_ids=["metric:gross_margin:2024"],
                ),
            ),
            (
                "bear",
                Claim(
                    text="Wrong debt ratio",
                    claim_type="numeric",
                    value=5.0,
                    metric="debt_to_equity",
                    evidence_ids=["metric:debt_to_equity:2024"],
                ),
            ),
        ],
        context,
    )
    from app.agents.critic import merge_verdicts

    summary = merge_verdicts(checks, [])
    assert summary.total_claims == 2
    assert summary.supported == 1
    assert summary.unsupported == 1
    assert summary.citation_validity_rate == pytest.approx(1.0)
    assert summary.numeric_accuracy_rate == pytest.approx(0.5)
    assert build_verification_summary([], []).citation_validity_rate == pytest.approx(1.0)
