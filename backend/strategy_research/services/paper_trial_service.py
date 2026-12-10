"""
Isolated Forward Paper Trial & Historical-vs-Forward Validation Analytics Service for PS-07.
Reuses PS-03 (MockBroker / PaperTradingStorage), PS-04 (ForwardDataRecorder),
PS-05 (PortfolioMonitoringService), and PS-06 (TradeJournalService) without duplicating engines.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionMode
from backend.paper_trading.schemas.account_schema import AccountType
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_monitoring.services.portfolio_monitoring_service import PortfolioMonitoringService
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import (
    ForwardDiscrepancyStatus,
    PaperTrialStatus,
    PromotionStatus,
)
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.schemas import (
    CompactPerformanceSummary,
    PaperTrialState,
    PromotionDecision,
)
from backend.trade_journal.services.trade_journal_service import TradeJournalService
from backend.utils.helpers import get_current_ist_time


class PaperTrialService:
    """Manages isolated paper-trading research trials linked to immutable strategy versions."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        repository: Optional[ResearchRepository] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
        feed_recorder: Optional[ForwardDataRecorder] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.repository = repository or ResearchRepository()
        self.paper_storage = paper_storage or PaperTradingStorage()
        self.broker = MockBroker(storage=self.paper_storage)
        self.feed_recorder = feed_recorder or ForwardDataRecorder()
        self.pm_service = PortfolioMonitoringService(
            paper_storage=self.paper_storage,
            feed_recorder=self.feed_recorder,
        )
        self.tj_service = TradeJournalService(paper_storage=self.paper_storage)

    def launch_paper_trial(
        self,
        promotion: PromotionDecision,
        execution_mode: Optional[str] = None,
        confirm_automated: bool = False,
        initial_capital: Optional[float] = None,
        start_date: Optional[str] = None,
    ) -> PaperTrialState:
        """Create an isolated PS-03 account for forward validation of an approved research candidate."""
        if promotion.status != PromotionStatus.PAPER_TRIAL_ELIGIBLE:
            raise ValueError(
                f"Promotion '{promotion.promotion_id}' is '{promotion.status.value}', not PAPER_TRIAL_ELIGIBLE."
            )
        if promotion.manual_review_required and not promotion.manual_review_approved:
            raise ValueError(
                f"Promotion '{promotion.promotion_id}' requires explicit manual review sign-off before trial launch."
            )

        ver = self.repository.get_strategy_version(promotion.strategy_version_id)
        if ver is None:
            raise ValueError(f"Strategy version '{promotion.strategy_version_id}' missing from registry.")
        if ver.config_hash != promotion.config_hash:
            raise ValueError("Strategy version config_hash mismatch vs promotion record; re-evaluation required.")

        mode_str = (execution_mode or self.config.paper_trials.default_execution_mode).upper()
        if mode_str == PaperExecutionMode.AUTOMATED_PAPER.value and self.config.paper_trials.require_explicit_automated_confirmation and not confirm_automated:
            raise ValueError("AUTOMATED_PAPER trial requires explicit `confirm_automated=True` flag.")

        now_ist = get_current_ist_time()
        now_iso = now_ist.isoformat()
        s_date = start_date or now_ist.strftime("%Y-%m-%d")
        cap = float(initial_capital or self.config.paper_trials.default_initial_capital)
        trial_id = f"PTRIAL_{ver.strategy_id[:6].upper()}_{uuid.uuid4().hex[:8].upper()}"
        acc_name = f"trial_{ver.strategy_id}_{trial_id[-6:].lower()}"

        s_cfg = StrategyConfig.model_validate(ver.full_config.get("strategy_config", {"enabled_strategies": [ver.strategy_id]}))
        p_cfg = PaperAccountConfig(
            universe=ver.universe if ver.universe in {"NIFTY_50", "NIFTY_100"} else "NIFTY_50",
            initial_capital=cap,
            risk_profile=self.config.risk_profile,
            strategy_config=s_cfg,
        )
        acc = self.broker.create_account(
            account_name=acc_name,
            initial_capital=cap,
            account_type=AccountType.STRATEGY_ISOLATED,
            config=p_cfg,
            as_of=now_ist,
        )

        trial = PaperTrialState(
            trial_id=trial_id,
            promotion_id=promotion.promotion_id,
            experiment_id=promotion.experiment_id,
            strategy_version_id=ver.version_id,
            strategy_id=ver.strategy_id,
            account_id=acc.account_id,
            account_name=acc.account_name,
            execution_mode=mode_str,
            trial_status=PaperTrialStatus.PAPER_TRIAL_INITIALIZED,
            start_date=s_date,
            initial_capital=cap,
            universe=ver.universe,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self.repository.save_paper_trial(trial)
        return trial

    def evaluate_trial(
        self,
        trial: PaperTrialState,
        historical_reference: Optional[CompactPerformanceSummary] = None,
    ) -> PaperTrialState:
        """Observe live trial state via PS-04, PS-05, and PS-06 without touching PS-03 ledger."""
        now_iso = get_current_ist_time().isoformat()

        # 1. PS-05 Portfolio Monitoring observation (read-only)
        pm_res = self.pm_service.get_portfolio_status(account_id_or_name=trial.account_id)
        # 2. PS-06 Trade Journal sync & metrics (strictly scoped to trial.account_id)
        tj_sync = self.tj_service.sync_trade_lifecycle(account_id_or_name=trial.account_id)
        tj_overall = self.tj_service.get_overall_performance(account_id_or_name=trial.account_id)
        tj_exec = self.tj_service.get_execution_summary(account_id_or_name=trial.account_id)
        # 3. PS-04 Data quality / gaps inspection
        gaps = self.feed_recorder.load_gaps(limit=100)
        incidents = self.feed_recorder.load_incidents(limit=100)

        obs: Dict[str, Any] = {
            "total_equity": pm_res.valuation.total_equity,
            "valuation_status": pm_res.valuation.valuation_status.value,
            "drawdown_pct": pm_res.drawdown.current_drawdown_pct,
            "signal_only_candidates": tj_sync.signal_only_candidates_count,
            "executed_trades": tj_overall.executed_trades_count,
            "completed_trades": tj_overall.completed_trades_count,
            "open_trades": tj_overall.open_trades_count,
            "net_realized_pnl": tj_overall.net_realized_pnl,
            "expectancy_inr": tj_overall.expectancy_inr,
            "win_rate_pct": tj_overall.win_rate_pct,
            "avg_slippage_bps": tj_exec.avg_adverse_slippage_bps,
            "total_costs": tj_exec.total_transaction_costs,
            "order_completion_rate_pct": tj_exec.order_completion_rate_pct,
            "feed_gaps_observed": len(gaps),
            "feed_incidents_observed": len(incidents),
        }

        # Classify forward discrepancy honestly
        notes: List[str] = []
        if tj_overall.completed_trades_count < 10:
            disc = ForwardDiscrepancyStatus.INSUFFICIENT_FORWARD_SAMPLE
            notes.append(
                f"Forward trial has {tj_overall.completed_trades_count} completed trade(s) (< 10); "
                "cannot establish statistically meaningful divergence yet."
            )
        elif pm_res.valuation.stale_positions_count > 0 or len(incidents) > 5:
            disc = ForwardDiscrepancyStatus.DATA_QUALITY_ISSUE
            notes.append("PS-04 feed staleness/incidents degraded forward observation quality.")
        elif tj_exec.avg_adverse_slippage_bps is not None and tj_exec.avg_adverse_slippage_bps > 15.0:
            disc = ForwardDiscrepancyStatus.EXECUTION_DEGRADATION
            notes.append(f"Observed forward slippage {tj_exec.avg_adverse_slippage_bps:.1f} bps exceeds backtest baseline assumptions.")
        elif historical_reference is not None and historical_reference.expectancy_inr is not None and tj_overall.expectancy_inr is not None:
            if historical_reference.expectancy_inr > 0 and tj_overall.expectancy_inr < 0:
                disc = ForwardDiscrepancyStatus.MODEL_MISMATCH
                notes.append("Forward expectancy turned negative compared with positive historical expectation.")
            else:
                disc = ForwardDiscrepancyStatus.EXPECTED_VARIATION
                notes.append("Forward metrics within qualitative historical range.")
        else:
            disc = ForwardDiscrepancyStatus.EXPECTED_VARIATION

        updated = trial.model_copy(
            update={
                "trial_status": PaperTrialStatus.FORWARD_OBSERVATION,
                "observed_metrics": obs,
                "forward_discrepancy_status": disc,
                "discrepancy_notes": notes,
                "updated_at": now_iso,
            }
        )
        self.repository.save_paper_trial(updated)
        return updated

    def list_trials(self) -> List[PaperTrialState]:
        return self.repository.list_paper_trials()

