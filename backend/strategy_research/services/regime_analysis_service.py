"""
Market Regime Research Analysis Service for PS-07.
Reuses PS-02 BacktestEngine point-in-time non-look-ahead regime breakdowns (`WatchlistMarketRegimeDetector`)
to quantify regime dependence cleanly without retroactive classification.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import ExperimentStatus
from backend.strategy_research.schemas import (
    RegimeAnalysisResult,
    ResearchExperiment,
    ResearchExperimentRun,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.utils.helpers import get_current_ist_time


class MarketRegimeResearchService:
    """Evaluates strategy performance stratified across non-look-ahead market regimes."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        experiment_service: Optional[ExperimentService] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.exp_service = experiment_service or ExperimentService(research_config=self.config)

    def analyze_regimes(
        self,
        exp: ResearchExperiment,
        strategy_config: Optional[StrategyConfig] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> RegimeAnalysisResult:
        self.exp_service.ensure_eligible(exp)
        started_iso = get_current_ist_time().isoformat()
        run_id = f"REGRUN_{uuid.uuid4().hex[:10].upper()}"
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.RUNNING, started_at=started_iso
        )

        bt_cfg = self.exp_service.build_backtest_config(
            strategy_id=exp.strategy_id,
            start_date=exp.start_date,
            end_date=exp.end_date,
            strategy_config=strategy_config,
            risk_profile=self.config.risk_profile,
            universe=exp.universe_id,
            benchmark=exp.benchmark_id,
            warmup_period=200,
            tag="PS07_REGIME",
        )
        res = self.exp_service.run_isolated_backtest(bt_cfg, point_in_time_records=point_in_time_records)

        rows = [
            {
                "regime": gb.group_key,
                "total_trades": gb.total_trades,
                "winning_trades": gb.winning_trades,
                "losing_trades": gb.losing_trades,
                "win_rate_pct": gb.win_rate_pct,
                "gross_pnl": gb.gross_pnl,
                "transaction_cost": gb.transaction_cost,
                "net_pnl": gb.net_pnl,
                "profit_factor": gb.profit_factor,
                "expectancy": gb.expectancy,
                "avg_holding_days": gb.average_holding_period,
            }
            for gb in res.regime_breakdowns
        ]

        total_tr = sum(r["total_trades"] for r in rows)
        dominant = max(rows, key=lambda r: r["total_trades"])["regime"] if rows else None
        notes: List[str] = []
        fragile = False

        if not rows or total_tr == 0:
            notes.append("Zero trades executed across any regime during period.")
        else:
            dom_share = max(r["total_trades"] for r in rows) / total_tr
            if len(rows) == 1 or dom_share >= 0.85:
                fragile = True
                notes.append(f"Trades heavily concentrated in regime '{dominant}' ({dom_share * 100:.1f}%).")
            neg_regimes = [r["regime"] for r in rows if r["net_pnl"] < 0]
            if neg_regimes:
                notes.append(f"Negative net P&L observed in regimes: {neg_regimes}.")

        out = RegimeAnalysisResult(
            experiment_id=exp.experiment_id,
            run_id=run_id,
            strategy_id=exp.strategy_id,
            breakdown=rows,
            regime_fragile=fragile,
            dominant_regime=dominant,
            notes=notes,
        )

        done_iso = get_current_ist_time().isoformat()
        self.exp_service.repository.save_run(
            ResearchExperimentRun(
                run_id=run_id,
                experiment_id=exp.experiment_id,
                status=ExperimentStatus.COMPLETED,
                config_hash=exp.experiment_config_hash,
                random_seed=exp.random_seed,
                started_at=started_iso,
                completed_at=done_iso,
                summary={"regimes_observed": len(rows), "total_trades": total_tr, "dominant_regime": dominant},
            )
        )
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.COMPLETED, completed_at=done_iso
        )
        return out

