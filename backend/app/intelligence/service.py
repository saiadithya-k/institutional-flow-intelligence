"""Runs the specialists and the Jury for a stock, and keeps a history of the reports."""

from datetime import datetime, timedelta
import hashlib
import json
import logging
import re
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.entitlements.policy import DataAccessPolicyService
from app.fundamental.enums import FundamentalResearchRunState
from app.fundamental.llm.schemas import LLMRequest
from app.fundamental.llm.service import LocalAIGatewayService
from app.fundamental.models import FundamentalResearchRun
from app.intelligence.dossier import Dossier, DossierBuilder, may_use, utc_now
from app.intelligence.jury import deliberate, describe_changes
from app.intelligence.models import StockIntelligenceReport
from app.intelligence.schemas import (
    EvidenceKind,
    IntelligenceReport,
    Narrative,
    ReportHistoryItem,
    SpecialistFinding,
    StockSummary,
    ThesisChange,
    Verdict,
)
from app.intelligence.specialists import RULES_VERSION, SPECIALISTS
from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.exchanges.registry import ExchangeRegistry
from app.market_data.instruments.models import Exchange, Instrument
from app.security.dependencies import _LOCAL_OWNER_UUID
from app.security.models import SecurityUserModel, SecurityUserRoleModel
from app.surveillance.models import SurveillanceWatchlist, SurveillanceWatchlistItem
from app.surveillance.service import InstitutionalSurveillanceService

logger = logging.getLogger(__name__)

REFRESH_AFTER = timedelta(hours=24)
PEER_METRICS = ("PE_RATIO", "OPERATING_PROFIT_MARGIN", "REVENUE_GROWTH", "ROE")
KEY_METRICS = (
    *PEER_METRICS, "NET_PROFIT_GROWTH", "GROSS_PROFIT_MARGIN", "ROIC", "ROCE", "DEBT_TO_EQUITY", "CURRENT_RATIO",
    "INTEREST_COVERAGE", "CFO_TO_PAT", "FCF_YIELD", "EV_TO_EBITDA", "PB_RATIO", "PS_RATIO", "REVENUE_CAGR",
)


class StockIntelligenceService:
    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        surveillance: InstitutionalSurveillanceService | None = None,
        local_ai: LocalAIGatewayService | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.policy = policy_service
        self.surveillance = surveillance
        self.local_ai = local_ai
        self.session_factory = session_factory

    async def evaluate(
        self,
        *,
        exchange: str,
        symbol: str,
        owner_user_id: UUID,
        is_owner: bool,
        session: AsyncSession,
        use_local_ai: bool = False,
        trigger: str = "manual",
        now: datetime | None = None,
    ) -> IntelligenceReport:
        """Judge a stock now. A new report is saved only when the evidence changed. The caller commits."""
        at = now or utc_now()
        builder = DossierBuilder(session, self.policy)
        instrument, venue = await self._require_instrument(builder, exchange, symbol)
        dossier = await builder.build(instrument, venue, now=at, is_owner=is_owner)
        dossier.peers = await self._peer_metrics(dossier, owner_user_id, session)
        self._add_activity(dossier, is_owner=is_owner)

        findings = [judge(dossier) for judge in SPECIALISTS.values()]
        result = deliberate(findings)
        digest = _digest(findings)
        latest = await self._latest_row(instrument.id, owner_user_id, session)
        unchanged = (
            latest is not None and latest.evidence_digest == digest and latest.rules_version == RULES_VERSION
        )
        change = None
        if unchanged:
            saved = latest.payload.get("thesis_change")
            change = ThesisChange(**saved) if saved else None
        elif latest is not None:
            old = [SpecialistFinding(**f) for f in latest.payload["specialists"]]
            change = ThesisChange(
                previous_report_id=latest.id,
                previous_at=latest.created_at,
                previous_verdict=Verdict(latest.verdict),
                previous_score=latest.score,
                changes=describe_changes(old, findings),
            )
        metrics = dossier.metrics()
        report = IntelligenceReport(
            report_id=latest.id if unchanged else uuid4(),
            instrument_id=instrument.id,
            symbol=dossier.symbol,
            exchange=dossier.exchange,
            market=dossier.market,
            name=dossier.name,
            sector=dossier.sector,
            verdict=result.verdict,
            score=result.score,
            confidence=result.confidence,
            coverage=result.coverage,
            summary=result.summary,
            specialists=findings,
            conflicts=result.conflicts,
            dissent=result.dissent,
            red_flags=result.red_flags,
            missing=result.missing,
            key_metrics={k: round(metrics[k], 4) for k in KEY_METRICS if k in metrics},
            thesis_change=change,
            rules_version=RULES_VERSION,
            created_at=latest.created_at if unchanged else at,
            checked_at=at,
        )
        if use_local_ai:
            report.narrative = await self._narrate(report)
        if unchanged:
            # Same conclusion: refresh the figures, but add nothing to the history.
            latest.payload = report.model_dump(mode="json")
            latest.score, latest.confidence, latest.checked_at = report.score, report.confidence, at
            await session.flush()
            return report
        session.add(
            StockIntelligenceReport(
                id=report.report_id,
                owner_user_id=owner_user_id,
                instrument_id=instrument.id,
                verdict=report.verdict.value,
                score=report.score,
                confidence=report.confidence,
                coverage=report.coverage,
                rules_version=RULES_VERSION,
                evidence_digest=digest,
                payload=report.model_dump(mode="json"),
                created_at=at,
                checked_at=at,
            )
        )
        # The M3.1 run log already exists for this, so the run is recorded there too.
        session.add(
            FundamentalResearchRun(
                run_id=uuid4(),
                instrument_id=instrument.id,
                trigger_source=trigger,
                state=FundamentalResearchRunState.COMPLETED.value,
                specialist_roles=[f.role.value for f in findings],
                started_at=at,
                completed_at=utc_now(),
                metadata_json={"rules_version": RULES_VERSION},
            )
        )
        await session.flush()
        return report

    async def get_latest(
        self, *, exchange: str, symbol: str, owner_user_id: UUID, session: AsyncSession
    ) -> IntelligenceReport | None:
        instrument, _ = await self._require_instrument(DossierBuilder(session, self.policy), exchange, symbol)
        row = await self._latest_row(instrument.id, owner_user_id, session)
        return _to_report(row) if row else None

    async def history(
        self, *, exchange: str, symbol: str, owner_user_id: UUID, session: AsyncSession, limit: int = 50
    ) -> list[ReportHistoryItem]:
        instrument, _ = await self._require_instrument(DossierBuilder(session, self.policy), exchange, symbol)
        rows = await session.scalars(
            select(StockIntelligenceReport)
            .where(
                StockIntelligenceReport.owner_user_id == owner_user_id,
                StockIntelligenceReport.instrument_id == instrument.id,
            )
            .order_by(StockIntelligenceReport.created_at.desc())
            .limit(limit)
        )
        return [
            ReportHistoryItem(
                report_id=r.id,
                verdict=Verdict(r.verdict),
                score=r.score,
                confidence=r.confidence,
                coverage=r.coverage,
                changes=((r.payload.get("thesis_change") or {}).get("changes") or []),
                created_at=r.created_at,
            )
            for r in rows
        ]

    async def list_watchlist(self, *, owner_user_id: UUID, session: AsyncSession) -> list[StockSummary]:
        """The user's watchlist stocks, each with its newest report if there is one."""
        r = StockIntelligenceReport
        reports = {
            (row.payload["exchange"], row.payload["symbol"]): row
            for row in await session.scalars(
                select(r)
                .where(r.owner_user_id == owner_user_id)
                .distinct(r.instrument_id)
                .order_by(r.instrument_id, r.created_at.desc())
            )
        }
        out = []
        for exchange, symbol, market in await self._watchlist(owner_user_id, session):
            row = reports.get((exchange, symbol))
            brief = None
            if row is not None:
                p = row.payload
                brief = {
                    k: p[k] for k in ("name", "sector", "verdict", "score", "confidence", "coverage", "summary", "red_flags")
                } | {
                    "created_at": row.created_at.isoformat(),
                    "checked_at": row.checked_at.isoformat(),
                    "changes": (p.get("thesis_change") or {}).get("changes", []),
                }
            out.append(
                StockSummary(
                    instrument_key=f"{exchange}:{symbol}", symbol=symbol, exchange=exchange, market=market, report=brief
                )
            )
        return out

    async def refresh_watchlists(self) -> dict[str, int]:
        """Judge every watchlist stock whose last check is a day old. One failure does not stop the others."""
        assert self.session_factory is not None
        async with self.session_factory() as session:
            owners = list(await session.scalars(select(SurveillanceWatchlistItem.owner_user_id).distinct()))
            admins = {_LOCAL_OWNER_UUID}
            admins |= set(
                await session.scalars(
                    select(SecurityUserModel.user_id).where(SecurityUserModel.is_super_admin.is_(True))
                )
            )
            admins |= set(
                await session.scalars(
                    select(SecurityUserRoleModel.user_id).where(SecurityUserRoleModel.role_name == "SUPER_ADMIN")
                )
            )
        counts = {"checked": 0, "failed": 0}
        for owner in owners:
            async with self.session_factory() as session:
                stocks = await self._watchlist(owner, session)
            for exchange, symbol, _ in stocks:
                try:
                    async with self.session_factory() as session:
                        latest = await self.get_latest(
                            exchange=exchange, symbol=symbol, owner_user_id=owner, session=session
                        )
                        if latest is not None and utc_now() - latest.checked_at < REFRESH_AFTER:
                            continue
                        await self.evaluate(
                            exchange=exchange, symbol=symbol, owner_user_id=owner, is_owner=owner in admins,
                            session=session, trigger="daily",
                        )
                        await session.commit()
                    counts["checked"] += 1
                except IFIException as exc:
                    counts["failed"] += 1
                    logger.info("No intelligence report for %s:%s: %s", exchange, symbol, exc.message)
                except Exception:
                    counts["failed"] += 1
                    logger.exception("The intelligence report for %s:%s failed", exchange, symbol)
        return counts

    async def _watchlist(self, owner_user_id: UUID, session: AsyncSession) -> list[tuple[str, str, str]]:
        i, w = SurveillanceWatchlistItem, SurveillanceWatchlist
        rows = await session.execute(
            select(i.exchange, i.symbol, i.market)
            .join(w, i.watchlist_id == w.id)
            .where((w.owner_user_id == owner_user_id) | (w.access_scope == DataAccessScope.TEAM.value))
            .distinct()
            .order_by(i.symbol, i.exchange)
        )
        return [(e, s, m) for e, s, m in rows]

    @staticmethod
    async def _require_instrument(builder: DossierBuilder, exchange: str, symbol: str) -> tuple[Instrument, Exchange]:
        found = await builder.find_instrument(exchange=exchange, symbol=symbol)
        if found is None:
            known = ExchangeRegistry().get(exchange.strip().upper()) is not None
            raise IFIException(
                status_code=404,
                error_code="INSTRUMENT_NOT_FOUND",
                message=(
                    f"{symbol.strip().upper()} on {exchange.strip().upper()} is not in the instrument list."
                    if known
                    else f"{exchange.strip().upper()} is not a known exchange."
                ),
            )
        return found

    @staticmethod
    async def _latest_row(
        instrument_id: int, owner_user_id: UUID, session: AsyncSession
    ) -> StockIntelligenceReport | None:
        return await session.scalar(
            select(StockIntelligenceReport)
            .where(
                StockIntelligenceReport.owner_user_id == owner_user_id,
                StockIntelligenceReport.instrument_id == instrument_id,
            )
            .order_by(StockIntelligenceReport.created_at.desc())
            .limit(1)
        )

    @staticmethod
    async def _peer_metrics(d: Dossier, owner_user_id: UUID, session: AsyncSession) -> list[dict[str, float]]:
        """Metrics of the user's other reports in the same sector and market."""
        if d.sector_id is None:
            return []
        r, c = StockIntelligenceReport, MarketSectorClassification
        rows = await session.scalars(
            select(r)
            .where(
                r.owner_user_id == owner_user_id,
                r.instrument_id != d.instrument_id,
                r.created_at >= d.now - timedelta(days=200),
                r.created_at <= d.now,
                r.instrument_id.in_(
                    select(c.instrument_id).where(
                        c.sector_id == d.sector_id, c.market == d.market, c.is_active.is_(True),
                        c.instrument_id.is_not(None),
                    )
                ),
            )
            .distinct(r.instrument_id)
            .order_by(r.instrument_id, r.created_at.desc())
        )
        out = [{k: v for k, v in row.payload.get("key_metrics", {}).items() if k in PEER_METRICS} for row in rows]
        return [p for p in out if p]

    def _add_activity(self, d: Dossier, *, is_owner: bool) -> None:
        if self.surveillance is None:
            return
        signal = self.surveillance.validator.validate_instrument(
            instrument_key=f"{d.exchange}:{d.symbol}", requested_scope=DataAccessScope.TEAM, now_ts=d.now
        )
        if signal.provider_code != "UNKNOWN" and may_use(self.policy, signal.provider_code, is_owner=is_owner):
            d.activity = signal

    async def _narrate(self, report: IntelligenceReport) -> Narrative:
        """Ask the local model for a short text. It may only restate the findings; new numbers are refused."""
        if self.local_ai is None:
            return Narrative(note="The local AI gateway is not set up.")
        findings = json.dumps(
            {
                "verdict": report.verdict.value,
                "summary": report.summary,
                "specialists": [
                    {"title": f.title, "stance": f.stance.value, "points": [p.text for p in f.points[:4]]}
                    for f in report.specialists
                    if f.points
                ],
                "conflicts": [c.explanation for c in report.conflicts],
            }
        )
        res = await self.local_ai.generate_structured(
            LLMRequest(
                system_instruction=(
                    "Explain these findings about a company in at most four plain sentences. Use only what is "
                    'stated. Add no numbers, opinions, forecasts or advice. Answer as {"text": "..."}.'
                ),
                document_text=findings,
                required_keys=["text"],
            )
        )
        if not res.success or not isinstance(res.parsed_json.get("text"), str):
            return Narrative(
                model=res.model_name,
                note=f"The local model gave no usable answer ({res.error_message or 'wrong format'}). The report does not need it.",
            )
        text = res.parsed_json["text"].strip()[:1500]
        allowed = set(re.findall(r"\d+(?:\.\d+)?", findings.replace(",", "")))
        invented = [n for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")) if n not in allowed]
        if invented:
            return Narrative(
                model=res.model_name, note="The local model added numbers that are not in the evidence, so its text was dropped."
            )
        return Narrative(text=text, model=res.model_name, note="Written by a local model from the findings above. It does not affect the verdict.")


def _to_report(row: StockIntelligenceReport) -> IntelligenceReport:
    return IntelligenceReport(**{**row.payload, "checked_at": row.checked_at})


def _digest(findings: list[SpecialistFinding]) -> str:
    """Identifies the conclusion. Small daily price moves keep it, so the history shows only real changes."""
    parts = [
        (
            f.role.value,
            f.stance.value,
            None if f.score is None else round(f.score / 10),
            sorted(p.text for p in f.points if p.kind == EvidenceKind.REPORTED),
            sorted(f.red_flags),
        )
        for f in findings
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()
