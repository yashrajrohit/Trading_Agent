"""
Stage 2: Point-in-Time Strategy Universe & Eligibility Gate Engine (PS-11).
Preserves inactive, failed, rejected, and future-unavailable strategies cleanly
without retrospective survivorship filtering or silent promotion.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import ProvenanceTag, StrategyEligibilityState
from backend.strategy_intelligence.schemas import (
    StrategyEligibilityEvaluation,
    StrategyEligibilityGateResult,
    StrategyEligibilityReport,
    StrategyUniverseEntry,
    StrategyUniverseReport,
)


class StrategyUniverseEligibilityEngine:
    """Builds point-in-time strategy universes and evaluates configurable eligibility gates."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)

    @staticmethod
    def _evaluate_single_strategy(
        sid: str,
        meta: Dict[str, Any],
        ps07: Optional[Dict[str, Any]],
        bundle: Optional[StrategyBacktestBundle],
        as_of_date: str,
        config: StrategyIntelligenceConfig,
        strategy_registry_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> tuple[StrategyUniverseEntry, StrategyEligibilityEvaluation]:
        gates_cfg = config.eligibility
        eval_id = f"PS11EL_{sid[:8].upper()}_{uuid.uuid4().hex[:6].upper()}"
        ver_str = str(meta.get("implementation_version") or meta.get("version") or "1.0.0")
        ver_id = meta.get("version_id")
        cfg_hash = str(meta.get("config_hash") or "UNVERSIONED")
        fam = config.strategy_families.get(sid, "UNKNOWN")
        supp_regimes = list(meta.get("supported_regimes") or [])

        ov = (strategy_registry_overrides or {}).get(sid, {})
        avail_from = ov.get("available_from_date")
        is_inactive_flag = bool(ov.get("inactive", False))
        is_rejected_flag = bool(ov.get("rejected", False))

        missing: List[str] = []
        reasons: List[str] = []
        gates: List[StrategyEligibilityGateResult] = []

        # Point-in-time availability guard (NEVER leak strategies developed after as_of_date)
        if avail_from and str(avail_from)[:10] > str(as_of_date)[:10]:
            gates.append(
                StrategyEligibilityGateResult(
                    gate_name="point_in_time_availability",
                    passed=False,
                    observed_value=str(avail_from)[:10],
                    threshold_value=f"<= {as_of_date}",
                    detail=f"Strategy not yet available at decision cutoff {as_of_date}.",
                )
            )
            reasons.append(f"FUTURE_STRATEGY_UNAVAILABLE: available_from={avail_from} > as_of={as_of_date}")
            entry = StrategyUniverseEntry(
                strategy_id=sid,
                strategy_name=str(meta.get("strategy_name") or sid),
                strategy_version=ver_str,
                strategy_family=fam,
                config_hash=cfg_hash,
                research_version_id=ver_id,
                available_from_date=avail_from,
                is_active_at_cutoff=False,
                research_status="UNAVAILABLE",
                allocation_eligibility=StrategyEligibilityState.UNAVAILABLE,
                supported_regimes=supp_regimes,
                missing_evidence=["NOT_RELEASED_AT_AS_OF_DATE"],
                as_of_date=as_of_date,
                provenance=ProvenanceTag.UNAVAILABLE,
            )
            ev = StrategyEligibilityEvaluation(
                evaluation_id=eval_id,
                strategy_id=sid,
                strategy_version=ver_str,
                as_of_date=as_of_date,
                eligibility_status=StrategyEligibilityState.UNAVAILABLE,
                positive_allocation_blocked=True,
                gates=gates,
                missing_evidence=["NOT_RELEASED_AT_AS_OF_DATE"],
                reasons=reasons,
                config_hash=config.compute_hash(),
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )
            return entry, ev

        if is_inactive_flag:
            reasons.append("MANUALLY_MARKED_INACTIVE")
            entry = StrategyUniverseEntry(
                strategy_id=sid,
                strategy_name=str(meta.get("strategy_name") or sid),
                strategy_version=ver_str,
                strategy_family=fam,
                config_hash=cfg_hash,
                research_version_id=ver_id,
                is_active_at_cutoff=False,
                research_status="INACTIVE",
                allocation_eligibility=StrategyEligibilityState.INACTIVE,
                supported_regimes=supp_regimes,
                as_of_date=as_of_date,
                provenance=ProvenanceTag.OBSERVED_RESEARCH_RECORD,
            )
            ev = StrategyEligibilityEvaluation(
                evaluation_id=eval_id,
                strategy_id=sid,
                strategy_version=ver_str,
                as_of_date=as_of_date,
                eligibility_status=StrategyEligibilityState.INACTIVE,
                zero_trade_inactive=True,
                positive_allocation_blocked=True,
                gates=[
                    StrategyEligibilityGateResult(
                        gate_name="active_status",
                        passed=False,
                        observed_value="INACTIVE",
                        threshold_value="ACTIVE",
                        detail="Strategy marked inactive in point-in-time registry.",
                    )
                ],
                reasons=reasons,
                config_hash=config.compute_hash(),
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )
            return entry, ev

        # Version consistency gate
        ver_ok = bool(ver_id and cfg_hash and cfg_hash != "UNVERSIONED")
        gates.append(
            StrategyEligibilityGateResult(
                gate_name="version_consistency",
                passed=ver_ok,
                observed_value=ver_id or "UNREGISTERED_PS07",
                threshold_value="PS-07 StrategyResearchVersionRecord",
                detail="PS-07 immutable strategy version present." if ver_ok else "Missing PS-07 immutable version record.",
            )
        )
        if not ver_ok:
            missing.append("PS07_VERSION_MISSING")

        # Research sample & trading sessions gates
        total_trades = bundle.total_trades if bundle is not None else 0
        sessions = len(bundle.dates) if bundle is not None else 0
        zero_trade = total_trades == 0

        if bundle is None or sessions == 0:
            missing.append("BACKTEST_RETURN_SERIES_MISSING")
            gates.append(
                StrategyEligibilityGateResult(
                    gate_name="data_quality_and_history",
                    passed=False,
                    observed_value="0 sessions",
                    threshold_value=f">= {gates_cfg.min_oos_sessions} sessions",
                    detail="No synchronized return observations available before cutoff.",
                )
            )
        else:
            sess_ok = sessions >= gates_cfg.min_oos_sessions
            gates.append(
                StrategyEligibilityGateResult(
                    gate_name="min_oos_observations",
                    passed=sess_ok,
                    observed_value=str(sessions),
                    threshold_value=f">= {gates_cfg.min_oos_sessions}",
                    detail="Observed trading sessions before cutoff.",
                )
            )
            if not sess_ok:
                reasons.append(f"INSUFFICIENT_SESSIONS:{sessions}<{gates_cfg.min_oos_sessions}")

        tr_ok = total_trades >= gates_cfg.min_research_trades
        gates.append(
            StrategyEligibilityGateResult(
                gate_name="min_research_trades",
                passed=tr_ok if bundle is not None else None,
                observed_value=str(total_trades),
                threshold_value=f">= {gates_cfg.min_research_trades}",
                detail="Zero completed trades (inactive / suppressed)." if zero_trade else "Completed sample trades.",
            )
        )
        if zero_trade:
            reasons.append("ZERO_TRADES_INACTIVE")
        elif not tr_ok:
            reasons.append(f"LOW_TRADE_COUNT:{total_trades}<{gates_cfg.min_research_trades}")

        # Statistical & Robustness checks from PS-07
        stat_cls = (ps07 or {}).get("statistical_classifications") or []
        rob_cls = (ps07 or {}).get("robustness_classifications") or []
        promo_cls = (ps07 or {}).get("promotion_statuses") or []
        wf_folds = int((ps07 or {}).get("walk_forward_folds_count", 0))

        has_stat = len(stat_cls) > 0
        has_rob = len(rob_cls) > 0
        if not has_stat:
            missing.append("PS07_STATISTICAL_VALIDATION_MISSING")
        if not has_rob:
            missing.append("PS07_ROBUSTNESS_MISSING")
        if wf_folds == 0:
            missing.append("PS07_WALK_FORWARD_MISSING")

        gates.append(
            StrategyEligibilityGateResult(
                gate_name="statistical_validation",
                passed=(stat_cls[-1] not in {"STATISTICALLY_INSUFFICIENT", "LIKELY_NOISE"}) if has_stat else None,
                observed_value=stat_cls[-1] if has_stat else "MISSING",
                threshold_value="PS-07 StatisticalValidation",
                detail="Missing PS-07 statistical validation." if not has_stat else f"Latest PS-07 statistical tag: {stat_cls[-1]}",
            )
        )
        gates.append(
            StrategyEligibilityGateResult(
                gate_name="robustness",
                passed=(rob_cls[-1] == "ROBUST") if has_rob else None,
                observed_value=rob_cls[-1] if has_rob else "MISSING",
                threshold_value="ROBUST",
                detail="Missing PS-07 robustness test." if not has_rob else f"Latest PS-07 robustness tag: {rob_cls[-1]}",
            )
        )

        # Expectancy, cost drag & drawdown gates
        exp_inr = bundle.expectancy_inr if bundle is not None else None
        neg_exp = (exp_inr is not None and exp_inr <= 0) or (bundle is not None and bundle.net_pnl < 0)
        dd_pct = bundle.max_drawdown_pct if bundle is not None else None
        dd_ok = dd_pct is None or dd_pct <= gates_cfg.max_allowed_drawdown_pct
        cost_viab_ok = bundle is not None and bundle.net_pnl > 0

        gates.append(
            StrategyEligibilityGateResult(
                gate_name="positive_net_expectancy",
                passed=(not neg_exp) if (bundle is not None and not zero_trade) else None,
                observed_value=f"{exp_inr:.2f}" if exp_inr is not None else "NONE",
                threshold_value="> 0.0",
                detail="Negative net expectancy; positive performance allocation blocked." if neg_exp else "Expectancy status.",
            )
        )
        gates.append(
            StrategyEligibilityGateResult(
                gate_name="drawdown_constraint",
                passed=dd_ok,
                observed_value=f"{dd_pct:.2f}%" if dd_pct is not None else "NONE",
                threshold_value=f"<= {gates_cfg.max_allowed_drawdown_pct:.1f}%",
                detail="Max drawdown threshold.",
            )
        )
        gates.append(
            StrategyEligibilityGateResult(
                gate_name="transaction_cost_viability",
                passed=cost_viab_ok if (bundle is not None and not zero_trade) else None,
                observed_value=f"Net=₹{bundle.net_pnl:,.2f}" if bundle is not None else "NONE",
                threshold_value="Net P&L > ₹0",
                detail="Cost-adjusted net P&L check.",
            )
        )
        if not dd_ok:
            reasons.append(f"DRAWDOWN_BREACH:{dd_pct:.2f}%>{gates_cfg.max_allowed_drawdown_pct:.1f}%")
        if neg_exp:
            reasons.append("NEGATIVE_NET_EXPECTANCY")

        # Determine final eligibility classification strictly without auto-promotion
        block_pos_alloc = False
        if is_rejected_flag or not dd_ok:
            state = StrategyEligibilityState.REJECTED
            block_pos_alloc = True
            reasons.append("STRATEGY_REJECTED")
        elif bundle is None or sessions < gates_cfg.min_oos_sessions:
            state = StrategyEligibilityState.INSUFFICIENT_EVIDENCE
            block_pos_alloc = True
        elif zero_trade:
            state = StrategyEligibilityState.INACTIVE
            block_pos_alloc = True
        elif not tr_ok:
            state = StrategyEligibilityState.INSUFFICIENT_EVIDENCE
            block_pos_alloc = True
        elif neg_exp and gates_cfg.require_positive_expectancy_for_full_eligibility:
            # Remains research-only for negative expectancy (eligible only as equal/research control, NOT performance allocation)
            state = StrategyEligibilityState.RESEARCH_ONLY
            block_pos_alloc = True
        elif missing or (gates_cfg.require_ps07_statistical_validation and not has_stat):
            state = StrategyEligibilityState.ELIGIBLE_WITH_LIMITATIONS
        else:
            state = StrategyEligibilityState.ELIGIBLE_FOR_ALLOCATION_RESEARCH

        data_elig = "VALID_WITH_LIMITATIONS" if bundle is not None else "UNAVAILABLE"
        cost_elig = "UNPROFITABLE_AFTER_COSTS" if neg_exp else ("VIABLE" if (bundle and bundle.net_pnl > 0) else "UNKNOWN")
        risk_elig = "PASS" if dd_ok else "BREACH"

        entry = StrategyUniverseEntry(
            strategy_id=sid,
            strategy_name=str(meta.get("strategy_name") or sid),
            strategy_version=ver_str,
            strategy_family=fam,
            config_hash=cfg_hash,
            research_version_id=ver_id,
            available_from_date=avail_from,
            is_active_at_cutoff=not zero_trade,
            research_status=(ps07 and "EVALUATED_PS07") or "BACKTEST_ONLY_NO_PS07",
            validation_status=stat_cls[-1] if has_stat else "MISSING",
            robustness_status=rob_cls[-1] if has_rob else "MISSING",
            promotion_status=promo_cls[-1] if promo_cls else "NONE",
            data_eligibility=data_elig,
            execution_cost_eligibility=cost_elig,
            risk_eligibility=risk_elig,
            allocation_eligibility=state,
            supported_regimes=supp_regimes,
            missing_evidence=missing,
            as_of_date=as_of_date,
            provenance=ProvenanceTag.OBSERVED_RESEARCH_RECORD if ps07 else ProvenanceTag.REPLAYED_BACKTEST_SIMULATION,
        )
        ev = StrategyEligibilityEvaluation(
            evaluation_id=eval_id,
            strategy_id=sid,
            strategy_version=ver_str,
            as_of_date=as_of_date,
            eligibility_status=state,
            negative_expectancy_flagged=neg_exp,
            zero_trade_inactive=zero_trade,
            positive_allocation_blocked=block_pos_alloc,
            gates=gates,
            missing_evidence=missing,
            reasons=reasons,
            config_hash=config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        return entry, ev

    def build_universe_and_eligibility(
        self,
        as_of_date: str,
        start_date: str,
        bundles: Dict[str, StrategyBacktestBundle],
        strategy_registry_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> tuple[StrategyUniverseReport, StrategyEligibilityReport]:
        catalog = self.adapter.load_strategy_metadata_catalog()
        ps07_map = self.adapter.load_ps07_evidence_by_strategy(as_of_date=as_of_date)

        # Include any strategy mentioned in overrides (e.g. retired/historical strategies not in active registry)
        known_sids = {c["strategy_id"] for c in catalog}
        for extra_sid in sorted((strategy_registry_overrides or {}).keys()):
            if extra_sid not in known_sids:
                catalog.append({"strategy_id": extra_sid, "strategy_name": extra_sid, "implementation_version": "1.0.0"})

        entries: List[StrategyUniverseEntry] = []
        evals: List[StrategyEligibilityEvaluation] = []
        for meta in sorted(catalog, key=lambda x: x["strategy_id"]):
            sid = meta["strategy_id"]
            e, ev = self._evaluate_single_strategy(
                sid=sid,
                meta=meta,
                ps07=ps07_map.get(sid),
                bundle=bundles.get(sid),
                as_of_date=as_of_date,
                config=self.config,
                strategy_registry_overrides=strategy_registry_overrides,
            )
            entries.append(e)
            evals.append(ev)

        elig_ids = [
            e.strategy_id
            for e in evals
            if e.eligibility_status
            in {
                StrategyEligibilityState.ELIGIBLE_FOR_ALLOCATION_RESEARCH,
                StrategyEligibilityState.ELIGIBLE_WITH_LIMITATIONS,
                StrategyEligibilityState.RESEARCH_ONLY,
            }
            and not e.zero_trade_inactive
        ]
        excl_ids = [e.strategy_id for e in evals if e.strategy_id not in elig_ids]

        now_utc = datetime.now(timezone.utc).isoformat()
        u_rep = StrategyUniverseReport(
            report_id=f"PS11UNI_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=as_of_date,
            total_strategies=len(entries),
            eligible_count=sum(1 for e in entries if e.allocation_eligibility == StrategyEligibilityState.ELIGIBLE_FOR_ALLOCATION_RESEARCH),
            eligible_with_limitations_count=sum(1 for e in entries if e.allocation_eligibility == StrategyEligibilityState.ELIGIBLE_WITH_LIMITATIONS),
            research_only_count=sum(1 for e in entries if e.allocation_eligibility == StrategyEligibilityState.RESEARCH_ONLY),
            insufficient_evidence_count=sum(1 for e in entries if e.allocation_eligibility == StrategyEligibilityState.INSUFFICIENT_EVIDENCE),
            inactive_or_unavailable_count=sum(
                1
                for e in entries
                if e.allocation_eligibility in {StrategyEligibilityState.INACTIVE, StrategyEligibilityState.UNAVAILABLE, StrategyEligibilityState.REJECTED}
            ),
            is_survivorship_bias_free=False,
            strategies=entries,
            limitations=[
                "Current NIFTY 50 constituent universe is non-survivorship-free (includes TMPV.NS INSUFFICIENT_DATA).",
                "None of the PS-02 strategies hold manual promotion approval; negative expectancy strategies remain RESEARCH_ONLY.",
            ],
            created_at_utc=now_utc,
        )
        e_rep = StrategyEligibilityReport(
            report_id=f"PS11ELIG_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=as_of_date,
            evaluations=evals,
            eligible_strategy_ids=elig_ids,
            excluded_strategy_ids=excl_ids,
            created_at_utc=now_utc,
        )
        return u_rep, e_rep

