"""
Unified Candidate Aggregation Engine for PS-09 (Phase 2).
Consolidates multi-strategy signals cleanly per symbol, detects conflicting signals,
annotates optional PS-08A point-in-time event risk, and generates an auditable report.
"""

import uuid
from typing import Dict, List, Optional
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.event_risk_research.enums import FilterDecisionType
from backend.event_risk_research.policies.point_in_time import PointInTimeEventFilter
from backend.event_risk_research.policies.policy_registry import EventRiskPolicyRegistry
from backend.portfolio_construction.candidates.candidate_validator import CandidateValidator
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import (
    CandidateEligibilityStatus,
    CandidateRejectionReason,
    DuplicateHandlingRule,
)
from backend.portfolio_construction.schemas import (
    CandidateAggregationReport,
    PortfolioCandidate,
)
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import PortfolioState


class CandidateAggregator:
    """Aggregates, validates, and deduplicates trading candidates into symbol-level opportunities."""

    def __init__(
        self,
        config: Optional[PortfolioConstructionConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        risk_service: Optional[RiskService] = None,
        pit_event_filter: Optional[PointInTimeEventFilter] = None,
    ):
        self.config = config or PortfolioConstructionConfig()
        self.mds = market_data_service or MarketDataService()
        self.validator = CandidateValidator(config=self.config, risk_service=risk_service)
        self.pit_filter = pit_event_filter

    def _apply_event_risk(self, cand: PortfolioCandidate) -> PortfolioCandidate:
        er_cfg = self.config.event_risk
        if not er_cfg.enabled:
            return cand
        filt = self.pit_filter or PointInTimeEventFilter()
        reg = EventRiskPolicyRegistry()
        try:
            pol = reg.get_policy(er_cfg.policy_id)
        except Exception:
            cand.limitations.append(f"EVENT_POLICY_NOT_FOUND:{er_cfg.policy_id}")
            return cand

        dec_ts = cand.decision_timestamp_utc or PointInTimeEventFilter.build_decision_timestamp_utc(
            cand.decision_date, cutoff_ist=er_cfg.decision_cutoff_ist
        )
        ev_dec = filt.evaluate_entry(cand.symbol, cand.decision_date, dec_ts, pol)
        updated = cand.model_copy(deep=True)
        updated.event_risk_status = ev_dec.decision.value
        updated.event_risk_policy_id = er_cfg.policy_id
        updated.event_risk_event_ids = list(ev_dec.matched_event_ids)
        if ev_dec.decision == FilterDecisionType.RESTRICT:
            updated.event_risk_penalty = float(er_cfg.restrict_penalty_points)
            updated.limitations.append(f"EVENT_RISK_RESTRICTED:{er_cfg.policy_id}")
            if er_cfg.exclude_restricted_candidates:
                updated.rejection_reasons.append(CandidateRejectionReason.RISK_ENGINE_REJECTED)
                updated.eligibility_status = CandidateEligibilityStatus.REJECTED
        return updated

    def aggregate(
        self,
        raw_candidates: List[PortfolioCandidate],
        decision_date: str,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
        valid_universe_symbols: Optional[List[str]] = None,
        portfolio_state: Optional[PortfolioState] = None,
    ) -> CandidateAggregationReport:
        validated: List[PortfolioCandidate] = []
        dq_excluded = 0
        risk_excluded = 0
        conflicts_detected = 0

        for rc in raw_candidates:
            sym = rc.symbol.strip().upper()
            df = price_map.get(sym) if price_map else self.mds.get_historical_prices(sym)
            vc = self.validator.validate_candidate(
                rc,
                price_history=df,
                valid_universe_symbols=valid_universe_symbols,
                portfolio_state=portfolio_state,
            )
            vc = self._apply_event_risk(vc)
            if vc.eligibility_status == CandidateEligibilityStatus.REJECTED:
                if any(r in {
                    CandidateRejectionReason.MISSING_PRICE,
                    CandidateRejectionReason.STALE_PRICE,
                    CandidateRejectionReason.POOR_DATA_QUALITY,
                } for r in vc.rejection_reasons):
                    dq_excluded += 1
                if CandidateRejectionReason.RISK_ENGINE_REJECTED in vc.rejection_reasons:
                    risk_excluded += 1
            validated.append(vc)

        # Group by symbol cleanly to merge multi-strategy signals or flag conflicts
        by_sym: Dict[str, List[PortfolioCandidate]] = {}
        for c in validated:
            by_sym.setdefault(c.symbol.upper(), []).append(c)

        consolidated: List[PortfolioCandidate] = []
        dups_merged = 0
        rule = self.config.candidates.duplicate_rule

        for sym in sorted(by_sym.keys()):
            group = by_sym[sym]
            if len(group) == 1:
                consolidated.append(group[0])
                continue

            directions = {g.direction.upper() for g in group if g.eligibility_status != CandidateEligibilityStatus.REJECTED}
            if len(directions) > 1:
                conflicts_detected += 1
                if rule == DuplicateHandlingRule.REJECT_ALL_CONFLICTS:
                    for g in group:
                        g.eligibility_status = CandidateEligibilityStatus.REJECTED
                        g.rejection_reasons.append(CandidateRejectionReason.CONFLICTING_SIGNAL)
                        consolidated.append(g)
                    continue

            elig = [g for g in group if g.eligibility_status != CandidateEligibilityStatus.REJECTED]
            rej = [g for g in group if g.eligibility_status == CandidateEligibilityStatus.REJECTED]
            consolidated.extend(rej)
            if not elig:
                continue

            if len(elig) > 1:
                dups_merged += len(elig) - 1
                if rule == DuplicateHandlingRule.HIGHEST_SIGNAL_STRENGTH:
                    elig.sort(key=lambda x: ((x.signal_strength or 0.0), (x.confidence or 0.0)), reverse=True)
                elif rule == DuplicateHandlingRule.MOST_CONSERVATIVE_STOP:
                    elig.sort(key=lambda x: (x.stop_loss or 0.0), reverse=True)
                else:
                    elig.sort(key=lambda x: ((x.confidence or 0.0), (x.signal_strength or 0.0)), reverse=True)

                primary = elig[0].model_copy(deep=True)
                all_strats = []
                all_sigs = []
                for g in elig:
                    for s_id in g.consolidated_strategy_ids or [g.strategy_id]:
                        if s_id not in all_strats:
                            all_strats.append(s_id)
                    for sig_id in g.consolidated_signal_ids or [g.signal_id]:
                        if sig_id not in all_sigs:
                            all_sigs.append(sig_id)
                primary.consolidated_strategy_ids = all_strats
                primary.consolidated_signal_ids = all_sigs
                primary.limitations.append(f"CONSOLIDATED_STRATEGIES:{','.join(all_strats)}")
                if primary.eligibility_status == CandidateEligibilityStatus.ELIGIBLE:
                    primary.eligibility_status = CandidateEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS
                consolidated.append(primary)
            else:
                consolidated.append(elig[0])

        elig_cnt = sum(1 for c in consolidated if c.eligibility_status == CandidateEligibilityStatus.ELIGIBLE)
        elig_lim_cnt = sum(1 for c in consolidated if c.eligibility_status == CandidateEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS)
        rej_cnt = sum(1 for c in consolidated if c.eligibility_status == CandidateEligibilityStatus.REJECTED)
        pend_cnt = sum(1 for c in consolidated if c.eligibility_status == CandidateEligibilityStatus.PENDING_REVIEW)

        notes: List[str] = []
        if any(c.sector_is_missing for c in consolidated if c.eligibility_status != CandidateEligibilityStatus.REJECTED):
            notes.append("SECTOR_METADATA_SPARSE: Stock.sector missing for some/all symbols; never fabricated.")

        return CandidateAggregationReport(
            report_id=f"PCAGR_{uuid.uuid4().hex[:10].upper()}",
            decision_date=decision_date,
            total_raw_candidates=len(raw_candidates),
            eligible_count=elig_cnt,
            eligible_with_limitations_count=elig_lim_cnt,
            rejected_count=rej_cnt,
            pending_review_count=pend_cnt,
            duplicate_signals_merged=dups_merged,
            conflicting_signals_detected=conflicts_detected,
            excluded_data_quality_count=dq_excluded,
            excluded_risk_count=risk_excluded,
            limitations=notes,
            candidates=consolidated,
        )

