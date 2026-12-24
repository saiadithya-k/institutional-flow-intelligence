"""Deterministic InstitutionalFlowSignalEngine for M2.3.8."""

from datetime import datetime, timezone

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.enums import AggregationStatus, BreadthClassification
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConflictType,
    TimeframeDirection,
)
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.signals.deduplication import (
    AlertDeduplicationAndCooldown,
    compute_signal_fingerprint,
)
from app.market_data.signals.enums import (
    NotificationStatus,
    SignalCategory,
    SignalDirection,
    SignalEntityType,
    SignalLifecycleStatus,
)
from app.market_data.signals.explanations import build_signal_explanation
from app.market_data.signals.lifecycle import SignalLifecycleManager
from app.market_data.signals.rules import SignalRuleRegistry
from app.market_data.signals.schemas import (
    FlowSignalRecord,
    SignalEvaluationInput,
    SignalMetrics,
    SignalRuleDefinition,
)
from app.market_data.signals.severity import compute_signal_severity


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class InstitutionalFlowSignalEngine:
    """Evaluates M2.3.4-M2.3.7 outputs against versioned rules and manages signal lifecycle."""

    def __init__(
        self,
        *,
        rule_registry: SignalRuleRegistry | None = None,
        lifecycle_manager: SignalLifecycleManager | None = None,
        dedup: AlertDeduplicationAndCooldown | None = None,
    ) -> None:
        self.rule_registry = rule_registry or SignalRuleRegistry()
        self.lifecycle = lifecycle_manager or SignalLifecycleManager()
        self.dedup = dedup or AlertDeduplicationAndCooldown()
        self.metrics = SignalMetrics()

    def evaluate(
        self,
        eval_input: SignalEvaluationInput,
    ) -> tuple[list[FlowSignalRecord], list[FlowSignalRecord]]:
        """Evaluate upstream inputs; returns (triggered_or_updated_signals, invalidated_signals)."""
        cutoff_utc = _to_utc(eval_input.evaluation_cutoff)
        triggered: list[FlowSignalRecord] = []
        invalidated: list[FlowSignalRecord] = []

        if eval_input.company_score is not None:
            t_c, inv_c = self._eval_company(eval_input, cutoff_utc)
            triggered.extend(t_c)
            invalidated.extend(inv_c)

        if eval_input.sector_aggregation is not None:
            t_s, inv_s = self._eval_sector(eval_input, cutoff_utc)
            triggered.extend(t_s)
            invalidated.extend(inv_s)

        if eval_input.market_aggregation is not None:
            t_m, inv_m = self._eval_market(eval_input, cutoff_utc)
            triggered.extend(t_m)
            invalidated.extend(inv_m)

        return triggered, invalidated

    def restore(self, signal: FlowSignalRecord) -> None:
        """Load a saved signal. Call oldest first so the newest one per fingerprint is active."""
        self.lifecycle._by_id[signal.signal_id] = signal
        self.lifecycle._active_by_fp[signal.fingerprint] = signal
        self.lifecycle.drop_old_signals()
        if signal.notification_status == NotificationStatus.DELIVERED:
            self.dedup._last_notified_at[signal.fingerprint] = signal.last_updated_at

    def _emit_from_rule(
        self,
        *,
        rule: SignalRuleDefinition,
        entity_id: str,
        provider_code: str,
        market: str,
        exchange: str | None,
        currency: str,
        timeframe: str,
        direction: SignalDirection,
        observed_value: float,
        previous_value: float | None,
        confidence: float,
        coverage: float,
        confirmation_strength: float | None,
        confirmation_summary: str | None,
        context_summary: str | None,
        triggering_metrics: dict,
        cutoff_utc: datetime,
        window_start: datetime | None,
        window_end: datetime | None,
        watermark: datetime | None,
        data_classification: DataClassification,
        entitlement_ref: str | None,
    ) -> FlowSignalRecord | None:
        if not rule.enabled:
            return None
        if rule.applicable_market and rule.applicable_market.upper() != market.upper():
            return None
        if confidence < rule.min_evidence_confidence or coverage < rule.min_data_coverage:
            return None

        fp = compute_signal_fingerprint(
            category=rule.category,
            entity_type=rule.entity_type,
            market=market,
            entity_id=entity_id,
            timeframe=timeframe,
            provider_code=provider_code,
        )
        sev, sev_reason = compute_signal_severity(
            rule=rule,
            observed_value=observed_value,
            confidence=confidence,
            coverage=coverage,
            confirmation_strength=confirmation_strength,
        )
        expl = build_signal_explanation(
            category=rule.category,
            entity_id=entity_id,
            direction=direction,
            observed_value=observed_value,
            threshold=rule.metric_threshold,
            previous_value=previous_value,
            confidence=confidence,
            coverage=coverage,
            severity=sev,
            severity_reason=sev_reason,
            lifecycle_status=SignalLifecycleStatus.DETECTED,
            confirmation_summary=confirmation_summary,
            context_summary=context_summary,
        )
        cand = FlowSignalRecord(
            fingerprint=fp,
            category=rule.category,
            entity_type=rule.entity_type,
            entity_id=entity_id,
            provider_code=provider_code,
            market=market,
            exchange=exchange,
            currency=currency,
            timeframe=timeframe,
            direction=direction,
            severity=sev,
            lifecycle_status=SignalLifecycleStatus.DETECTED,
            rule_id=rule.rule_id,
            rule_version=rule.version,
            triggering_metrics=triggering_metrics,
            observed_value=observed_value,
            configured_threshold=rule.metric_threshold,
            previous_value=previous_value,
            evidence_confidence=confidence,
            data_coverage=coverage,
            confirmation_summary=confirmation_summary,
            context_summary=context_summary,
            evaluation_timestamp=cutoff_utc,
            window_start=window_start,
            window_end=window_end,
            first_detected_at=cutoff_utc,
            last_updated_at=cutoff_utc,
            explanation=expl,
            source_watermark=watermark,
            data_classification=data_classification,
            entitlement_reference=entitlement_ref,
        )
        rec, is_new, is_esc, _ = self.lifecycle.upsert_trigger(
            candidate_signal=cand,
            observed_value=observed_value,
            severity_reason=sev_reason,
        )
        ev_name = "market_flow.signal_detected.v1" if is_new else (
            "market_flow.signal_escalated.v1" if is_esc else "market_flow.signal_updated.v1"
        )
        notif = self.dedup.evaluate_notification(
            signal=rec,
            event_type=ev_name,
            cooldown_seconds=rule.cooldown_seconds,
            now_ts=cutoff_utc,
        )
        rec = rec.model_copy(update={"notification_status": notif})
        self.lifecycle._active_by_fp[rec.fingerprint] = rec
        self.lifecycle._by_id[rec.signal_id] = rec

        if is_new:
            self.metrics.signals_detected += 1
        else:
            self.metrics.signals_updated += 1
        if is_esc:
            self.metrics.signals_escalated += 1
        if notif == NotificationStatus.DELIVERED:
            self.metrics.notifications_delivered += 1
        else:
            self.metrics.notifications_suppressed_cooldown += 1
        if data_classification == DataClassification.PERSONAL_RESTRICTED:
            self.metrics.personal_signals_count += 1
        else:
            self.metrics.shared_signals_count += 1
        return rec

    def _eval_company(
        self, eval_input: SignalEvaluationInput, cutoff_utc: datetime
    ) -> tuple[list[FlowSignalRecord], list[FlowSignalRecord]]:
        sc = eval_input.company_score
        assert sc is not None
        conf = eval_input.company_confirmation
        lb = eval_input.company_leaderboard_entry

        cap = get_provider_trade_capability(sc.provider_code)
        if (cap is not None and not cap.trade_level_supported) or sc.score_status == ScoreStatus.UNSUPPORTED_PROVIDER:
            self.metrics.provider_exclusions += 1
            inv = self.lifecycle.invalidate_entity(
                entity_id=sc.provider_instrument_key,
                reason="UNSUPPORTED_PROVIDER",
                provider_code=sc.provider_code,
                now_ts=cutoff_utc,
            )
            self.metrics.signals_invalidated += len(inv)
            return [], inv

        if _to_utc(sc.window_end) > cutoff_utc or sc.score_status in (
            ScoreStatus.INVALID,
            ScoreStatus.STALE,
            ScoreStatus.REBUILDING,
            ScoreStatus.INSUFFICIENT_DATA,
        ):
            self.metrics.inputs_rejected_quality += 1
            inv = self.lifecycle.invalidate_entity(
                entity_id=sc.provider_instrument_key,
                reason=f"INPUT_{sc.score_status.value}",
                provider_code=sc.provider_code,
                timeframe=sc.timeframe,
                now_ts=cutoff_utc,
            )
            self.metrics.signals_invalidated += len(inv)
            return [], inv

        triggered: list[FlowSignalRecord] = []
        conf_str = conf.overall_confirmation_strength if conf else None
        conf_sum = f"{conf.confirmation_category.value} ({conf.overall_confirmation_strength:.1f})" if conf else None

        def _try(cat: SignalCategory, direction: SignalDirection, obs: float, prev: float | None = None) -> None:
            rule = self.rule_registry.get(cat)
            if rule is None:
                return
            rec = self._emit_from_rule(
                rule=rule,
                entity_id=sc.provider_instrument_key,
                provider_code=sc.provider_code,
                market=sc.market,
                exchange=sc.exchange,
                currency=sc.currency,
                timeframe=sc.timeframe,
                direction=direction,
                observed_value=obs,
                previous_value=prev,
                confidence=sc.evidence_confidence,
                coverage=sc.data_coverage,
                confirmation_strength=conf_str,
                confirmation_summary=conf_sum,
                context_summary=None,
                triggering_metrics={"buying_strength": sc.buying_strength, "selling_strength": sc.selling_strength, "activity_intensity": sc.activity_intensity, "net_bias": sc.net_directional_bias},
                cutoff_utc=cutoff_utc,
                window_start=sc.window_start,
                window_end=sc.window_end,
                watermark=sc.source_watermark,
                data_classification=sc.data_classification,
                entitlement_ref=sc.entitlement_reference,
            )
            if rec is not None:
                triggered.append(rec)

        r_sb = self.rule_registry.get(SignalCategory.STRONG_BUYING_ACTIVITY)
        if r_sb and sc.buying_strength >= r_sb.metric_threshold and sc.net_directional_bias > 0:
            _try(SignalCategory.STRONG_BUYING_ACTIVITY, SignalDirection.BUY, sc.buying_strength, sc.previous_net_bias)

        r_ss = self.rule_registry.get(SignalCategory.STRONG_SELLING_ACTIVITY)
        if r_ss and sc.selling_strength >= r_ss.metric_threshold and sc.net_directional_bias < 0:
            _try(SignalCategory.STRONG_SELLING_ACTIVITY, SignalDirection.SELL, sc.selling_strength, sc.previous_net_bias)

        r_bi = self.rule_registry.get(SignalCategory.BUYING_PRESSURE_INCREASING)
        if r_bi and sc.net_bias_change is not None and sc.net_bias_change >= r_bi.change_threshold and sc.buying_strength >= r_bi.metric_threshold:
            _try(SignalCategory.BUYING_PRESSURE_INCREASING, SignalDirection.BUY, sc.buying_strength, sc.previous_net_bias)

        r_si = self.rule_registry.get(SignalCategory.SELLING_PRESSURE_INCREASING)
        if r_si and sc.net_bias_change is not None and sc.net_bias_change <= -r_si.change_threshold and sc.selling_strength >= r_si.metric_threshold:
            _try(SignalCategory.SELLING_PRESSURE_INCREASING, SignalDirection.SELL, sc.selling_strength, sc.previous_net_bias)

        r_bw = self.rule_registry.get(SignalCategory.BUYING_PRESSURE_WEAKENING)
        if r_bw and sc.previous_net_bias is not None and sc.previous_net_bias >= 30.0 and (sc.net_bias_change or 0.0) <= -r_bw.change_threshold:
            _try(SignalCategory.BUYING_PRESSURE_WEAKENING, SignalDirection.BUY, sc.buying_strength, sc.previous_net_bias)

        r_sw = self.rule_registry.get(SignalCategory.SELLING_PRESSURE_WEAKENING)
        if r_sw and sc.previous_net_bias is not None and sc.previous_net_bias <= -30.0 and (sc.net_bias_change or 0.0) >= r_sw.change_threshold:
            _try(SignalCategory.SELLING_PRESSURE_WEAKENING, SignalDirection.SELL, sc.selling_strength, sc.previous_net_bias)

        if conf is not None:
            r_mb = self.rule_registry.get(SignalCategory.MULTI_TIMEFRAME_BUY_CONFIRMATION)
            if r_mb and conf.eligible_timeframe_count >= r_mb.min_eligible_timeframes and conf.confirmation_category in (ConfirmationCategory.STRONG_BUY_CONFIRMATION, ConfirmationCategory.MODERATE_BUY_CONFIRMATION) and conf.buying_confirmation_strength >= r_mb.metric_threshold:
                _try(SignalCategory.MULTI_TIMEFRAME_BUY_CONFIRMATION, SignalDirection.BUY, conf.buying_confirmation_strength)

            r_ms = self.rule_registry.get(SignalCategory.MULTI_TIMEFRAME_SELL_CONFIRMATION)
            if r_ms and conf.eligible_timeframe_count >= r_ms.min_eligible_timeframes and conf.confirmation_category in (ConfirmationCategory.STRONG_SELL_CONFIRMATION, ConfirmationCategory.MODERATE_SELL_CONFIRMATION) and conf.selling_confirmation_strength >= r_ms.metric_threshold:
                _try(SignalCategory.MULTI_TIMEFRAME_SELL_CONFIRMATION, SignalDirection.SELL, conf.selling_confirmation_strength)

            if any(c.conflict_type.value in ("SHORT_BUY_VS_LONG_SELL", "SHORT_SELL_VS_LONG_BUY") for c in conf.conflicts):
                _try(SignalCategory.SHORT_LONG_TIMEFRAME_CONFLICT, SignalDirection.CONFLICTED, float(len(conf.conflicts)))

        r_ua = self.rule_registry.get(SignalCategory.UNUSUAL_HIGH_ACTIVITY)
        if r_ua and sc.activity_intensity >= r_ua.metric_threshold:
            _try(SignalCategory.UNUSUAL_HIGH_ACTIVITY, SignalDirection.NEUTRAL, sc.activity_intensity)

        r_halc = self.rule_registry.get(SignalCategory.HIGH_ACTIVITY_LOW_CONFIDENCE)
        if r_halc and sc.activity_intensity >= r_halc.metric_threshold and sc.evidence_confidence <= (r_halc.secondary_threshold or 55.0):
            _try(SignalCategory.HIGH_ACTIVITY_LOW_CONFIDENCE, SignalDirection.UNKNOWN, sc.activity_intensity)

        if lb is not None and lb.rank_movement is not None:
            r_ru = self.rule_registry.get(SignalCategory.SIGNIFICANT_RANK_IMPROVEMENT)
            if r_ru and lb.rank_movement >= r_ru.metric_threshold:
                _try(SignalCategory.SIGNIFICANT_RANK_IMPROVEMENT, SignalDirection.BUY if sc.net_directional_bias > 0 else SignalDirection.NEUTRAL, float(lb.rank_movement), float(lb.previous_rank) if lb.previous_rank else None)
            r_rd = self.rule_registry.get(SignalCategory.SIGNIFICANT_RANK_DECLINE)
            if r_rd and lb.rank_movement <= -r_rd.metric_threshold:
                _try(SignalCategory.SIGNIFICANT_RANK_DECLINE, SignalDirection.SELL if sc.net_directional_bias < 0 else SignalDirection.NEUTRAL, float(abs(lb.rank_movement)), float(lb.previous_rank) if lb.previous_rank else None)

        return triggered, []

    def _eval_sector(
        self, eval_input: SignalEvaluationInput, cutoff_utc: datetime
    ) -> tuple[list[FlowSignalRecord], list[FlowSignalRecord]]:
        sec = eval_input.sector_aggregation
        assert sec is not None
        if sec.status in (AggregationStatus.INVALID, AggregationStatus.UNSUPPORTED_PROVIDER, AggregationStatus.INSUFFICIENT_DATA):
            inv = self.lifecycle.invalidate_entity(entity_id=sec.sector_id, reason=f"SECTOR_{sec.status.value}", now_ts=cutoff_utc, provider_code=sec.provider_code, timeframe=sec.timeframe)
            self.metrics.signals_invalidated += len(inv)
            return [], inv

        triggered: list[FlowSignalRecord] = []

        def _try(cat: SignalCategory, direction: SignalDirection, obs: float, prev: float | None = None) -> None:
            rule = self.rule_registry.get(cat)
            if rule is None:
                return
            rec = self._emit_from_rule(
                rule=rule,
                entity_id=sec.sector_id,
                provider_code=sec.provider_code,
                market=sec.market,
                exchange=None,
                currency=sec.currency,
                timeframe=sec.timeframe,
                direction=direction,
                observed_value=obs,
                previous_value=prev,
                confidence=sec.sector_evidence_confidence,
                coverage=round(sec.eligible_company_coverage * 100.0, 2),
                confirmation_strength=sec.sector_confirmation_strength,
                confirmation_summary=f"Breadth={sec.breadth.breadth_classification.value}",
                context_summary=f"Concentration={sec.concentration.concentration_score:.1f}",
                triggering_metrics={"buying": sec.sector_buying_strength, "selling": sec.sector_selling_strength, "pos_ratio": sec.breadth.positive_ratio, "neg_ratio": sec.breadth.negative_ratio},
                cutoff_utc=cutoff_utc,
                window_start=None,
                window_end=sec.evaluation_cutoff,
                watermark=sec.source_watermark,
                data_classification=sec.data_classification,
                entitlement_ref=sec.entitlement_reference,
            )
            if rec is not None:
                triggered.append(rec)

        if sec.breadth.breadth_classification == BreadthClassification.BROAD_BUYING and sec.sector_buying_strength >= 60.0:
            _try(SignalCategory.SECTOR_BROAD_BUYING, SignalDirection.BUY, sec.sector_buying_strength)
        if sec.breadth.breadth_classification == BreadthClassification.BROAD_SELLING and sec.sector_selling_strength >= 60.0:
            _try(SignalCategory.SECTOR_BROAD_SELLING, SignalDirection.SELL, sec.sector_selling_strength)
        if eval_input.previous_sector_bias is not None:
            delta = sec.sector_net_directional_bias - eval_input.previous_sector_bias
            if delta >= 10.0 and sec.sector_buying_strength >= 55.0:
                _try(SignalCategory.SECTOR_BUYING_STRENGTHENING, SignalDirection.BUY, sec.sector_buying_strength, eval_input.previous_sector_bias)
            elif delta <= -10.0 and sec.sector_selling_strength >= 55.0:
                _try(SignalCategory.SECTOR_SELLING_STRENGTHENING, SignalDirection.SELL, sec.sector_selling_strength, eval_input.previous_sector_bias)
        if sec.concentration.concentration_score >= 60.0:
            _try(SignalCategory.SECTOR_CONCENTRATED_ACTIVITY, SignalDirection.NEUTRAL, sec.concentration.concentration_score)
        if "SECTOR_VS_MARKET_CONFLICT" in sec.timeframe_summary.disagreements or (
            eval_input.market_aggregation is not None
            and ((sec.sector_net_directional_bias >= 15.0 and eval_input.market_aggregation.market_net_directional_bias <= -15.0)
                 or (sec.sector_net_directional_bias <= -15.0 and eval_input.market_aggregation.market_net_directional_bias >= 15.0))
        ):
            _try(SignalCategory.SECTOR_VS_MARKET_CONFLICT, SignalDirection.CONFLICTED, abs(sec.sector_net_directional_bias))
        return triggered, []

    def _eval_market(
        self, eval_input: SignalEvaluationInput, cutoff_utc: datetime
    ) -> tuple[list[FlowSignalRecord], list[FlowSignalRecord]]:
        mkt = eval_input.market_aggregation
        assert mkt is not None
        if mkt.status in (AggregationStatus.INVALID, AggregationStatus.UNSUPPORTED_PROVIDER, AggregationStatus.INSUFFICIENT_DATA):
            inv = self.lifecycle.invalidate_entity(entity_id=mkt.market, reason=f"MARKET_{mkt.status.value}", now_ts=cutoff_utc, provider_code=mkt.provider_code, timeframe=mkt.timeframe)
            self.metrics.signals_invalidated += len(inv)
            return [], inv

        triggered: list[FlowSignalRecord] = []

        def _try(cat: SignalCategory, direction: SignalDirection, obs: float, prev: float | None = None) -> None:
            rule = self.rule_registry.get(cat)
            if rule is None:
                return
            rec = self._emit_from_rule(
                rule=rule,
                entity_id=mkt.market,
                provider_code=mkt.provider_code,
                market=mkt.market,
                exchange=None,
                currency=mkt.currency,
                timeframe=mkt.timeframe,
                direction=direction,
                observed_value=obs,
                previous_value=prev,
                confidence=mkt.market_evidence_confidence,
                coverage=round(mkt.data_coverage * 100.0, 2),
                confirmation_strength=mkt.market_confirmation_strength,
                confirmation_summary=f"Breadth={mkt.breadth.breadth_classification.value}",
                context_summary=f"Eligible sectors={mkt.eligible_sector_count}",
                triggering_metrics={"buying": mkt.market_buying_strength, "selling": mkt.market_selling_strength, "net_bias": mkt.market_net_directional_bias, "activity": mkt.market_activity_intensity},
                cutoff_utc=cutoff_utc,
                window_start=None,
                window_end=mkt.evaluation_cutoff,
                watermark=mkt.source_watermark,
                data_classification=mkt.data_classification,
                entitlement_ref=mkt.entitlement_reference,
            )
            if rec is not None:
                triggered.append(rec)

        if mkt.breadth.breadth_classification == BreadthClassification.BROAD_BUYING and mkt.market_buying_strength >= 60.0:
            _try(SignalCategory.MARKET_BROAD_BUYING, SignalDirection.BUY, mkt.market_buying_strength)
        if mkt.breadth.breadth_classification == BreadthClassification.BROAD_SELLING and mkt.market_selling_strength >= 60.0:
            _try(SignalCategory.MARKET_BROAD_SELLING, SignalDirection.SELL, mkt.market_selling_strength)
        if eval_input.previous_market_bias is not None and abs(mkt.market_net_directional_bias - eval_input.previous_market_bias) >= 20.0:
            d = SignalDirection.BUY if mkt.market_net_directional_bias > eval_input.previous_market_bias else SignalDirection.SELL
            _try(SignalCategory.MARKET_DIRECTIONAL_SHIFT, d, abs(mkt.market_net_directional_bias), eval_input.previous_market_bias)
        if mkt.market_activity_intensity >= 70.0:
            _try(SignalCategory.MARKET_ACTIVITY_SURGE, SignalDirection.NEUTRAL, mkt.market_activity_intensity)
        if mkt.market_evidence_confidence < 55.0:
            _try(SignalCategory.MARKET_LOW_CONFIDENCE, SignalDirection.UNKNOWN, mkt.market_evidence_confidence)
        if "SECTOR_VS_MARKET_CONFLICT" in mkt.timeframe_summary.disagreements:
            _try(SignalCategory.MARKET_SECTOR_DISAGREEMENT, SignalDirection.CONFLICTED, 1.0)
        return triggered, []
