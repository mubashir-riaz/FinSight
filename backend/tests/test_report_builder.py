from app.research.context import build_research_context
from app.research.report_builder import build_final_report
from app.schemas.agents import Claim, FinancialAnalysis, RiskAnalysis, RiskItem
from app.schemas.report import DebateArgument, DebateCase, DebateConclusion, WorkflowError


def _sample_parts():
    financial = FinancialAnalysis(
        summary="Strong margins and positive free cash flow.",
        revenue="Revenue grew 20% YoY.",
        profitability="Gross margin was 40%.",
        cash_flow="FCF reached 210M USD.",
        debt="Debt-to-equity stood at 0.50x.",
        claims=[
            Claim(
                text="FY2024 gross margin was 40%.",
                claim_type="numeric",
                value=0.40,
                metric="gross_margin",
                fiscal_year="2024",
                evidence_ids=["metric:gross_margin:2024"],
            )
        ],
    )
    risk = RiskAnalysis(
        summary="Baseline sector competition.",
        overall_risk_level="low",
        risks=[
            RiskItem(
                category="market",
                severity="low",
                title="Sector competition",
                description="Technology sector remains competitive.",
                evidence_ids=["fmp:profile:sector"],
            )
        ],
        claims=[],
        methodology_note="Heuristic thresholds vary by sector.",
    )
    bull = DebateCase(
        stance="bull",
        thesis="Consistent revenue expansion and cash generation.",
        arguments=[
            DebateArgument(
                title="Expanding top line",
                rationale="Revenue grew 20% YoY in FY2024.",
                evidence_ids=["metric:revenue_growth_yoy:2024"],
            )
        ],
        key_counter_risks=["Slower enterprise demand"],
        claims=[
            Claim(
                text="FY2024 revenue grew 20%.",
                claim_type="numeric",
                value=0.20,
                metric="revenue_growth_yoy",
                fiscal_year="2024",
                evidence_ids=["metric:revenue_growth_yoy:2024"],
            )
        ],
    )
    bear = DebateCase(
        stance="bear",
        thesis="Valuation depends on maintaining high margins.",
        arguments=[
            DebateArgument(
                title="Debt obligations remain",
                rationale="Debt-to-equity is 0.50x.",
                evidence_ids=["metric:debt_to_equity:2024"],
            )
        ],
        key_counter_risks=["Continued margin expansion"],
        claims=[
            Claim(
                text="FY2024 debt-to-equity was 0.50x.",
                claim_type="numeric",
                value=0.50,
                metric="debt_to_equity",
                fiscal_year="2024",
                evidence_ids=["metric:debt_to_equity:2024"],
            )
        ],
    )
    conclusion = DebateConclusion(
        summary="Both sides cite valid financial metrics.",
        key_tensions=["Growth vs leverage"],
        bull_strength="Backed by 20% revenue growth and 40% gross margin.",
        bear_strength="Highlights leverage baseline.",
        evidence_balance_note="Full annual statements available.",
    )
    return financial, risk, bull, bear, conclusion


def test_report_sources_match_cited_evidence(synthetic_financials):
    context = build_research_context(synthetic_financials)
    financial, risk, bull, bear, conclusion = _sample_parts()
    report = build_final_report(
        "TSTC",
        context=context,
        financial=financial,
        risk=risk,
        bull=bull,
        bear=bear,
        debate_conclusion=conclusion,
    )
    source_ids = [s.id for s in report.sources]
    assert source_ids == [
        "metric:gross_margin:2024",
        "fmp:profile:sector",
        "metric:revenue_growth_yoy:2024",
        "metric:debt_to_equity:2024",
    ]
    assert "Not financial advice" in report.disclaimer


def test_bull_and_bear_both_present(synthetic_financials):
    context = build_research_context(synthetic_financials)
    financial, risk, bull, bear, conclusion = _sample_parts()
    report = build_final_report(
        "TSTC",
        context=context,
        financial=financial,
        risk=risk,
        bull=bull,
        bear=bear,
        debate_conclusion=conclusion,
    )
    assert report.bull_case is not None and report.bull_case.stance == "bull"
    assert report.bear_case is not None and report.bear_case.stance == "bear"
    assert report.debate_conclusion is not None


def test_partial_report_when_errors_or_missing_sections(synthetic_financials):
    context = build_research_context(synthetic_financials)
    err = WorkflowError(
        node="fetch_data", error_type="UpstreamError", message="News unavailable (Finnhub 503)"
    )
    report = build_final_report("TSTC", context=context, errors=[err])
    assert report.partial is True
    assert len(report.errors) == 1
    assert report.errors[0].node == "fetch_data"
    assert report.company is not None and report.company.symbol == "TSTC"
