"""The nine specialists. Each applies fixed, readable rules to the dossier and may decline to judge.

The thresholds are general rules of thumb, the same for every company. They are not fitted to prices.
"""

from collections.abc import Callable
from datetime import timedelta
from statistics import median, pstdev

from app.fundamental.calculators.base import AnomalySeverity, MetricStatus
from app.fundamental.enums import PeriodType
from app.intelligence.dossier import INSIDER_DAYS, NEWS_DAYS, Dossier
from app.intelligence.schemas import EvidenceKind, EvidencePoint, SpecialistFinding, SpecialistRole, Stance
from app.surveillance.enums import ProvenanceKind, SurveillanceDirection

RULES_VERSION = "1.0.0"
MIN_PEERS = 3

# 8-K item number -> (effect, text). Only what the filing itself states; no guess about its tone.
_SEC_ITEMS: dict[str, tuple[float, str]] = {
    "1.03": (-2.0, "Bankruptcy or receivership"),
    "2.04": (-1.5, "An event that speeds up a debt repayment"),
    "2.05": (-0.5, "Costs for closing or restructuring a business"),
    "2.06": (-1.0, "A material write-down"),
    "3.01": (-1.5, "A delisting notice or a broken listing rule"),
    "4.01": (-0.5, "A change of auditor"),
    "4.02": (-2.0, "Earlier financial statements can no longer be relied on"),
    "1.01": (0.0, "A material agreement"),
    "2.01": (0.0, "A completed purchase or sale of a business"),
    "2.02": (0.0, "Published results"),
    "5.02": (0.0, "A change of directors or senior officers"),
}
_CRITICAL_ITEMS = {"1.03", "4.02", "3.01"}


class _Sheet:
    """Collects the points of one specialist and turns them into a score and a confidence."""

    def __init__(self, role: SpecialistRole, title: str, source: str | None, as_of: str | None = None) -> None:
        self.role, self.title, self.source, self.as_of = role, title, source or "", as_of
        self.points: list[EvidencePoint] = []
        self.missing: list[str] = []
        self.red_flags: list[str] = []
        self.expected = 0

    def add(
        self, text: str, effect: float, *, weight: float = 1.0, kind: EvidenceKind = EvidenceKind.MEASURED,
        source: str | None = None, as_of: str | None = None, url: str | None = None,
    ) -> None:
        self.points.append(
            EvidencePoint(
                text=text, effect=round(max(-weight, min(weight, effect)), 3), max_effect=weight, kind=kind,
                source=source or self.source, as_of=as_of or self.as_of, url=url,
            )
        )

    def grade(
        self, value: float | None, *, bad: float, good: float, text: str, gap: str, weight: float = 1.0,
        kind: EvidenceKind = EvidenceKind.MEASURED,
    ) -> None:
        """Score a number on a straight line from `bad` (-weight) to `good` (+weight)."""
        self.expected += 1
        if value is None:
            self.missing.append(gap)
            return
        position = (value - bad) / (good - bad) * 2 - 1
        self.add(text.format(v=value), position * weight, weight=weight, kind=kind)

    def finish(self, *, quality: float = 1.0, min_points: int = 1) -> SpecialistFinding:
        """`quality` lowers the confidence when the inputs are old, unverified or inferred."""
        if len(self.points) < min_points:
            return SpecialistFinding(
                role=self.role, title=self.title, stance=Stance.NO_OPINION, points=self.points,
                missing=self.missing or ["There is not enough evidence."], red_flags=self.red_flags,
            )
        score = 100 * sum(p.effect for p in self.points) / sum(p.max_effect for p in self.points)
        answered = len(self.points) / max(self.expected, len(self.points))
        stance = Stance.FAVOURABLE if score >= 20 else Stance.UNFAVOURABLE if score <= -20 else Stance.NEUTRAL
        return SpecialistFinding(
            role=self.role, title=self.title, stance=stance, score=round(score, 1),
            confidence=round(100 * answered * max(0.0, min(1.0, quality)), 1),
            points=sorted(self.points, key=lambda p: -abs(p.effect)), missing=self.missing, red_flags=self.red_flags,
        )


def _period(d: Dossier) -> str | None:
    if d.analysis is None:
        return None
    ends = [m.period_end for m in (*d.analysis.ttm_metrics, *d.analysis.annual_metrics) if m.value is not None]
    return max(ends).isoformat() if ends else None


def _financial_quality(d: Dossier) -> float:
    """1.0 for recent, complete, verified figures; lower when they are old, incomplete or unverified."""
    if d.analysis is None:
        return 0.0
    period = _period(d)
    if period is None:
        return 0.0
    age_days = (d.now.date() - max(m.period_end for m in d.analysis.annual_metrics or d.analysis.ttm_metrics)).days
    age = 1.0 if age_days <= 460 else 0.6 if age_days <= 800 else 0.25
    metrics = [m for m in d.analysis.annual_metrics if m.status == MetricStatus.CALCULATED]
    unverified = sum(1 for m in metrics if m.verification_status.value == "UNVERIFIED")
    return age * (0.7 if metrics and unverified > len(metrics) / 2 else 1.0)


def _annual_history(d: Dossier, metric_id: str) -> list[float]:
    if d.analysis is None:
        return []
    rows = [
        m for m in d.analysis.trends
        if m.metric_id == metric_id and m.period_type == PeriodType.ANNUAL and m.value is not None
    ]
    return [float(m.value) for m in sorted(rows, key=lambda m: m.period_end)][-6:]


def financial_statement(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.FINANCIAL_STATEMENT, "Financial statements", d.financials_source, _period(d))
    if d.analysis is None:
        s.missing.append("No financial statements are stored for this company.")
        return s.finish()
    m = d.metrics()
    s.grade(m.get("REVENUE_GROWTH"), bad=-10, good=15, text="Revenue changed {v:+.1f}% from a year earlier.", gap="Revenue growth")
    s.grade(m.get("NET_PROFIT_GROWTH"), bad=-20, good=20, text="Net profit changed {v:+.1f}% from a year earlier.", gap="Net profit growth")
    s.grade(m.get("OPERATING_PROFIT_MARGIN"), bad=0, good=20, text="Operating margin is {v:.1f}%.", gap="Operating margin")
    s.grade(m.get("CURRENT_RATIO"), bad=0.8, good=1.8, text="Current assets are {v:.2f} times current liabilities.", gap="Current ratio", weight=0.7)
    s.grade(m.get("DEBT_TO_EQUITY"), bad=2.0, good=0.3, text="Debt is {v:.2f} times equity.", gap="Debt to equity")
    s.grade(m.get("INTEREST_COVERAGE"), bad=1.5, good=8, text="Operating profit covers interest {v:.1f} times.", gap="Interest coverage", weight=0.7)
    s.grade(m.get("FREE_CASH_FLOW"), bad=-1, good=1, text="Free cash flow is {v:,.0f}.", gap="Free cash flow")
    return s.finish(quality=_financial_quality(d), min_points=3)


def valuation(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.VALUATION_CAPITAL, "Valuation", d.financials_source, _period(d))
    if d.analysis is None:
        s.missing.append("Valuation needs financial statements.")
        return s.finish()
    if d.price is None:
        s.missing.append("There is no usable market price from the last 10 days.")
        return s.finish()
    m = d.metrics()
    price_note = {"source": f"{d.financials_source}; price from {d.price_source}", "as_of": d.price_at.date().isoformat()}
    s.expected += 3
    pe, fcf_yield, ev = m.get("PE_RATIO"), m.get("FCF_YIELD"), m.get("EV_TO_EBITDA")
    if pe is None:
        s.missing.append("Price to earnings (profit may be negative or shares unknown)")
    else:
        s.add(f"The price is {pe:.1f} times yearly earnings.", (22 - pe) / 14, **price_note)
    if ev is None:
        s.missing.append("Enterprise value to EBITDA")
    else:
        s.add(f"Enterprise value is {ev:.1f} times EBITDA.", (13 - ev) / 8, **price_note)
    if fcf_yield is None:
        s.missing.append("Free cash flow yield")
    else:
        bond = d.macro.get("DGS10")
        base = bond[1] if bond else 4.0
        compared = f"The 10-year US government bond pays {bond[1]:.1f}%." if bond else "It is compared with 4%."
        s.add(f"Free cash flow is {fcf_yield:.1f}% of the market value. {compared}", (fcf_yield - base) / 3, **price_note)
    peers = [p["PE_RATIO"] for p in d.peers if p.get("PE_RATIO")]
    if pe is not None and len(peers) >= MIN_PEERS:
        mid = median(peers)
        s.add(f"The middle of {len(peers)} sector peers is {mid:.1f} times earnings.", (mid - pe) / (0.4 * mid), **price_note)
    return s.finish(quality=_financial_quality(d), min_points=2)


def business_quality(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.BUSINESS_MOAT, "Business quality", d.financials_source, _period(d))
    if d.analysis is None:
        s.missing.append("Business quality needs several years of financial statements.")
        return s.finish()
    m = d.metrics()
    s.grade(m.get("ROIC", m.get("ROCE")), bad=4, good=18, text="Return on the capital in the business is {v:.1f}%.", gap="Return on capital", weight=1.5)
    s.grade(m.get("GROSS_PROFIT_MARGIN"), bad=15, good=50, text="Gross margin is {v:.1f}%.", gap="Gross margin", weight=0.7)
    margins = _annual_history(d, "OPERATING_PROFIT_MARGIN")
    s.expected += 2
    if len(margins) >= 3:
        spread = pstdev(margins)
        s.add(f"Operating margin moved by about {spread:.1f} points a year over {len(margins)} years.", (5 - spread) / 4)
    else:
        s.missing.append("At least three years of margins")
    growth = _annual_history(d, "REVENUE_GROWTH")
    if len(growth) >= 3:
        up = sum(1 for g in growth if g > 0)
        s.add(f"Revenue grew in {up} of the last {len(growth)} years.", up / len(growth) * 2 - 1)
    else:
        s.missing.append("At least three years of growth")
    s.missing.append("Market share, brands and contracts are not in the stored data, so they are not judged.")
    return s.finish(quality=0.85 * _financial_quality(d), min_points=2)


def ownership_governance(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.OWNERSHIP_GOVERNANCE, "Ownership and governance", "Exchange filings")
    if d.shareholding:
        now, before = d.shareholding[0], d.shareholding[1] if len(d.shareholding) > 1 else None
        note = {"kind": EvidenceKind.REPORTED, "as_of": now.as_of_date.isoformat(), "url": now.source_url, "source": now.source_name}
        s.expected += 3
        if now.promoter_pledge_pct is not None:
            pledge = float(now.promoter_pledge_pct)
            s.add(f"Promoters pledged {pledge:.1f}% of their shares.", 1 - pledge / 12, weight=1.5, **note)
            if pledge >= 50:
                s.red_flags.append(f"Promoters pledged {pledge:.0f}% of their shares.")
        else:
            s.missing.append("Promoter share pledges")
        if before is not None:
            change = float(now.promoter_pct - before.promoter_pct)
            s.add(f"The promoter holding changed {change:+.2f} points, to {float(now.promoter_pct):.1f}%.", change / 2, **note)
            if now.fii_pct is not None and before.fii_pct is not None:
                inst = float(now.fii_pct + (now.dii_pct or 0) - before.fii_pct - (before.dii_pct or 0))
                s.add(f"Reported institutional holdings changed {inst:+.2f} points.", inst / 2, **note)
            else:
                s.missing.append("Reported institutional holdings")
        else:
            s.missing.append("An earlier shareholding report to compare with")
        return s.finish()
    if not d.has_sec_company:
        s.missing.append("No shareholding reports or ownership filings are stored.")
        return s.finish()
    s.source = "SEC filings"
    s.expected += 3
    buys = [t for t in d.insider_trades if t.transaction_code == "P"]
    sells = [t for t in d.insider_trades if t.transaction_code == "S"]
    if d.insider_trades:
        buyers = len({t.reporting_owner_name for t in buys})
        sellers = len({t.reporting_owner_name for t in sells})
        # Insiders sell for many private reasons, so selling counts for much less than buying.
        effect = min(1.0, buyers / 3) - min(0.4, sellers / 15)
        s.add(
            f"In {INSIDER_DAYS} days {buyers} insider(s) bought and {sellers} sold shares on the market.",
            effect, kind=EvidenceKind.REPORTED, as_of=max(t.filing_date for t in d.insider_trades).isoformat(),
        )
    else:
        s.missing.append("Insider trades (Form 4 details are not loaded)")
    active = [h for h in d.large_holders if "13D" in h.disclosure_type.upper()]
    if d.large_holders:
        newest = d.large_holders[0]
        s.add(
            f"{len(d.large_holders)} filing(s) by holders of 5% or more are stored; {len(active)} by active holders.",
            0.0, weight=0.5, kind=EvidenceKind.REPORTED, as_of=newest.filing_date.isoformat(), url=newest.source_url,
        )
    else:
        s.missing.append("Holders of 5% or more (13D/13G details are not loaded)")
    if d.filings:
        late = [f for f in d.filings if f.form_type.upper().startswith("NT 10")]
        latest = d.filings[0].filing_date.isoformat()
        if late:
            s.add("The company told the SEC that a financial report would be late.", -1.0, kind=EvidenceKind.REPORTED, as_of=late[0].filing_date.isoformat(), url=late[0].filing_url)
            s.red_flags.append("A financial report was filed late.")
        else:
            s.add("No late-filing notice in the last 13 months.", 0.4, weight=0.5, kind=EvidenceKind.REPORTED, as_of=latest)
    else:
        s.missing.append("Recent filings")
    return s.finish(quality=0.9, min_points=2)


def forensic_risk(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.FORENSIC_RISK, "Accounting risk", d.financials_source, _period(d))
    if d.analysis is None:
        s.missing.append("Accounting checks need financial statements.")
        return s.finish()
    m = d.metrics()
    s.grade(m.get("CFO_TO_PAT"), bad=0.4, good=1.1, text="Operating cash flow is {v:.2f} times net profit.", gap="Cash flow compared with profit", weight=1.5)
    s.grade(m.get("RECEIVABLES_VS_REVENUE_GROWTH_GAP"), bad=20, good=-5, text="Unpaid customer bills grew {v:+.1f} points faster than revenue.", gap="Receivables growth")
    s.grade(m.get("INVENTORY_VS_REVENUE_GROWTH_GAP"), bad=20, good=-5, text="Inventory grew {v:+.1f} points faster than revenue.", gap="Inventory growth", weight=0.7)
    s.expected += 1
    severe = [a for a in d.analysis.anomalies if a.severity in (AnomalySeverity.HIGH, AnomalySeverity.CRITICAL)]
    for a in severe[:3]:
        s.add(f"{a.explanation} ({a.period_label})", -1.0)
    if not severe:
        s.add("The automatic checks found no serious warning signs.", 0.5)
    if d.analysis.data_quality.restated_facts:
        n = d.analysis.data_quality.restated_facts
        s.add(f"{n} reported figure(s) were changed in a later filing. Many such changes are routine.", -0.3, weight=0.5, kind=EvidenceKind.REPORTED)
    for f in d.filings:
        if "4.02" in (f.items or []):
            s.add("The company said earlier financial statements can no longer be relied on.", -2.0, weight=2.0, kind=EvidenceKind.REPORTED, as_of=f.filing_date.isoformat(), url=f.filing_url, source="SEC filings")
            s.red_flags.append("Earlier financial statements were withdrawn.")
            break
    return s.finish(quality=_financial_quality(d), min_points=2)


def material_news(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.MATERIAL_NEWS, "News and disclosures", "SEC filings")
    since = d.now.date() - timedelta(days=NEWS_DAYS)
    for f in [f for f in d.filings if f.form_type.upper().startswith("8-K") and f.filing_date >= since]:
        for item in f.items or []:
            if item not in _SEC_ITEMS:
                continue
            effect, text = _SEC_ITEMS[item]
            s.add(f"{text} (8-K item {item}).", effect, weight=max(0.5, abs(effect)), kind=EvidenceKind.REPORTED, as_of=f.filing_date.isoformat(), url=f.filing_url)
            if item in _CRITICAL_ITEMS:
                s.red_flags.append(f"{text}, filed {f.filing_date.isoformat()}.")
    for e in d.events:
        s.add(e.headline, 0.0, weight=0.5, kind=EvidenceKind.REPORTED, as_of=e.publication_date.isoformat(), url=e.source_url, source=e.source_name)
    if not s.points:
        s.missing.append(f"No company disclosures from the last {NEWS_DAYS} days are stored.")
    s.missing.append("Only official disclosures are read. Press articles are not collected.")
    finding = s.finish(quality=0.7)
    finding.points = sorted(finding.points, key=lambda p: (-abs(p.effect), p.as_of or ""), reverse=False)[:12]
    return finding


def peer_comparison(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.PEER_COMPETITIVE, "Compared with peers", d.financials_source, _period(d))
    m = d.metrics()
    for metric, label, scale in (
        ("OPERATING_PROFIT_MARGIN", "Operating margin", 10.0),
        ("REVENUE_GROWTH", "Revenue growth", 12.0),
        ("ROE", "Return on equity", 12.0),
    ):
        s.expected += 1
        others = [p[metric] for p in d.peers if metric in p]
        if metric not in m or len(others) < MIN_PEERS:
            continue
        mid = median(others)
        s.add(f"{label} is {m[metric]:.1f}%. The middle of {len(others)} sector peers is {mid:.1f}%.", (m[metric] - mid) / scale)
    if not s.points:
        s.missing.append(
            f"At least {MIN_PEERS} companies in the same sector need a report first. Add peers to your watchlist."
        )
    return s.finish(quality=0.8 * _financial_quality(d), min_points=2)


def macro_sector(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.MACRO_SECTOR, "Economy", "FRED")
    if d.market != "UNITED_STATES":
        s.missing.append("The stored economic data covers only the United States.")
        return s.finish()
    s.expected += 3
    if "T10Y2Y" in d.macro:
        at, v = d.macro["T10Y2Y"]
        s.add(f"Long-term US interest rates are {v:+.2f} points above short-term rates.", v / 1.0, as_of=at.isoformat())
    if "FEDFUNDS" in d.macro and "FEDFUNDS" in d.macro_year_ago:
        at, v = d.macro["FEDFUNDS"]
        change = v - d.macro_year_ago["FEDFUNDS"]
        s.add(f"The US central bank rate changed {change:+.2f} points in a year, to {v:.2f}%.", -change / 1.5, as_of=at.isoformat())
    if "UNRATE" in d.macro and "UNRATE" in d.macro_year_ago:
        at, v = d.macro["UNRATE"]
        change = v - d.macro_year_ago["UNRATE"]
        s.add(f"US unemployment changed {change:+.1f} points in a year, to {v:.1f}%.", -change / 0.8, as_of=at.isoformat())
    if not s.points:
        s.missing.append("No recent economic data is stored. Switch on FRED to load it.")
    # The same economy applies to every US stock, so it says little about one company.
    return s.finish(quality=0.5, min_points=2)


def institutional_activity(d: Dossier) -> SpecialistFinding:
    s = _Sheet(SpecialistRole.INSTITUTIONAL_ACTIVITY, "Unusual trading activity", "IFI surveillance")
    sig = d.activity
    if sig is None or sig.data_provenance.kind == ProvenanceKind.UNAVAILABLE:
        s.missing.append("There is no recent individual-trade data for this stock.")
        return s.finish()
    ev = sig.evidence
    s.as_of = ev.as_of.date().isoformat() if ev.as_of else None
    s.missing.extend(ev.missing)
    if ev.freshness in ("STALE", "UNKNOWN") or sig.data_provenance.kind == ProvenanceKind.SYNTHETIC:
        return s.finish(min_points=99)
    sign = {SurveillanceDirection.BUY: 1.0, SurveillanceDirection.SELL: -1.0}.get(sig.direction, 0.0)
    side = {1.0: "Buying", -1.0: "Selling"}.get(sign, "Balanced")
    s.expected += 3
    s.add(f"{side} pressure scores {sig.activity_score:.0f} out of 100.", sign * sig.activity_score / 100, kind=EvidenceKind.INFERRED)
    for p in ev.patterns[:3]:
        psign = {SurveillanceDirection.BUY: 1.0, SurveillanceDirection.SELL: -1.0}.get(p.direction, 0.0)
        s.add(f"{p.label} ({p.timeframe}, confidence {p.confidence:.0f}%).", psign * p.confidence / 100, kind=EvidenceKind.INFERRED)
    if sig.persistence_windows >= 2:
        s.add(f"It lasted {sig.persistence_windows} data windows.", sign * min(1.0, sig.persistence_windows / 6), weight=1.0)
    s.missing.append(ev.notice)
    reliability = {"HIGH": 0.7, "MEDIUM": 0.45, "LOW": 0.2}.get(ev.source_reliability, 0.1)
    return s.finish(quality=reliability)


SPECIALISTS: dict[SpecialistRole, Callable[[Dossier], SpecialistFinding]] = {
    SpecialistRole.FINANCIAL_STATEMENT: financial_statement,
    SpecialistRole.VALUATION_CAPITAL: valuation,
    SpecialistRole.BUSINESS_MOAT: business_quality,
    SpecialistRole.OWNERSHIP_GOVERNANCE: ownership_governance,
    SpecialistRole.FORENSIC_RISK: forensic_risk,
    SpecialistRole.MATERIAL_NEWS: material_news,
    SpecialistRole.PEER_COMPETITIVE: peer_comparison,
    SpecialistRole.MACRO_SECTOR: macro_sector,
    SpecialistRole.INSTITUTIONAL_ACTIVITY: institutional_activity,
}
