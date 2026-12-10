"""
Transactional Persistence Engine for Strategy & Risk Orchestration.
Persists runs, signals, trade plans, and risk decisions into SQLite
and writes atomic JSON artifacts in data/trading/.
"""

from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
from sqlalchemy import desc

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.models import (
    StrategyRun,
    StrategySignalRecord,
    TradePlanRecord,
    RiskDecisionRecord,
)
from backend.utils.helpers import atomic_write
from backend.utils.logger import get_logger
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.trading.trading_schema import TradingPipelineResult

logger = get_logger("trading_storage")


class TradingStorage:
    """Manages transactional SQLite persistence and JSON archival for Strategy+Risk runs."""

    def __init__(self, trading_dir: Optional[Path] = None):
        self.trading_dir = trading_dir or settings.trading_dir
        self.trading_dir.mkdir(parents=True, exist_ok=True)

    def save_run(self, result: TradingPipelineResult) -> bool:
        """Transactionally persist complete pipeline output to SQLite and JSON."""
        try:
            t_date = datetime.strptime(result.trading_date, "%Y-%m-%d").date()

            with get_db_session() as session:
                existing = session.query(StrategyRun).filter_by(run_id=result.run_id).first()
                if existing:
                    session.delete(existing)
                    session.flush()

                run_row = StrategyRun(
                    run_id=result.run_id,
                    trading_date=t_date,
                    universe=result.universe,
                    watchlist_id=result.watchlist_id,
                    market_regime=result.market_regime.value,
                    strategy_config_hash=result.strategy_config_hash,
                    risk_config_hash=result.risk_config_hash,
                    risk_profile=result.risk_profile,
                    candidates_evaluated=result.candidates_evaluated,
                    signals_generated=result.valid_signals_count,
                    valid_plans_count=result.valid_plans_count,
                    approved_count=result.approved_count + result.approved_with_restrictions_count,
                    rejected_count=result.rejected_count,
                    status=result.status,
                    evaluated_at=result.evaluated_at,
                    payload_json=result.model_dump_json(),
                    created_at=datetime.utcnow(),
                )
                session.add(run_row)
                session.flush()

                # Track inserted signal_ids to respect unique constraint
                saved_sig_ids = set()
                for c_res in result.strategy_batch.candidate_results:
                    sig = c_res.signal
                    if sig.signal_id in saved_sig_ids:
                        continue
                    # Remove prior run's signal row if same deterministic ID regenerated on same date
                    old_sig = session.query(StrategySignalRecord).filter_by(signal_id=sig.signal_id).first()
                    if old_sig:
                        # Clean dependent risk/plans first if regenerating
                        old_plans = session.query(TradePlanRecord).filter_by(signal_id=sig.signal_id).all()
                        for op in old_plans:
                            session.query(RiskDecisionRecord).filter_by(trade_plan_id=op.trade_plan_id).delete()
                            session.delete(op)
                        session.delete(old_sig)
                        session.flush()

                    sig_row = StrategySignalRecord(
                        signal_id=sig.signal_id,
                        run_id=result.run_id,
                        watchlist_id=sig.watchlist_id,
                        trading_date=t_date,
                        symbol=sig.symbol,
                        strategy_id=sig.strategy_id,
                        strategy_version=sig.strategy_version,
                        signal_type=sig.signal_type.value,
                        direction=sig.direction.value,
                        reference_price=sig.reference_price,
                        signal_strength=sig.signal_strength,
                        confidence=sig.confidence,
                        market_regime=sig.market_regime,
                        data_quality_status=sig.data_quality_status,
                        signal_json=sig.model_dump_json(),
                        created_at=datetime.utcnow(),
                    )
                    session.add(sig_row)
                    saved_sig_ids.add(sig.signal_id)
                session.flush()

                # Save final proposals (plans + decisions)
                saved_plan_ids = set()
                for prop in result.final_proposals:
                    tp = prop.trade_plan
                    rd = prop.risk_decision
                    if tp.trade_plan_id not in saved_plan_ids:
                        plan_row = TradePlanRecord(
                            trade_plan_id=tp.trade_plan_id,
                            signal_id=tp.signal_id,
                            run_id=result.run_id,
                            watchlist_id=tp.watchlist_id,
                            trading_date=t_date,
                            symbol=tp.symbol,
                            strategy_id=tp.strategy_id,
                            direction=tp.direction.value,
                            entry_price=tp.entry_price,
                            stop_loss=tp.stop_loss,
                            target_price=tp.target_price,
                            reward_risk_ratio=tp.reward_risk_ratio,
                            plan_status=tp.plan_status.value,
                            plan_json=tp.model_dump_json(),
                            created_at=datetime.utcnow(),
                        )
                        session.add(plan_row)
                        saved_plan_ids.add(tp.trade_plan_id)
                    session.flush()

                    dec_row = RiskDecisionRecord(
                        risk_decision_id=rd.risk_decision_id,
                        trade_plan_id=rd.trade_plan_id,
                        run_id=result.run_id,
                        watchlist_id=tp.watchlist_id,
                        trading_date=t_date,
                        symbol=rd.symbol,
                        decision=rd.decision.value,
                        approved_quantity=rd.approved_quantity,
                        approved_capital=rd.approved_capital,
                        risk_amount=rd.risk_amount,
                        risk_percentage=rd.risk_percentage,
                        risk_config_hash=rd.risk_config_hash,
                        decision_json=rd.model_dump_json(),
                        created_at=datetime.utcnow(),
                    )
                    session.add(dec_row)

                # Also persist invalid plans that didn't reach proposals
                for inv_tp in result.strategy_batch.rejected_or_invalid_plans:
                    if inv_tp.trade_plan_id not in saved_plan_ids and inv_tp.signal_id in saved_sig_ids:
                        inv_row = TradePlanRecord(
                            trade_plan_id=inv_tp.trade_plan_id,
                            signal_id=inv_tp.signal_id,
                            run_id=result.run_id,
                            watchlist_id=inv_tp.watchlist_id,
                            trading_date=t_date,
                            symbol=inv_tp.symbol,
                            strategy_id=inv_tp.strategy_id,
                            direction=inv_tp.direction.value,
                            entry_price=inv_tp.entry_price,
                            stop_loss=inv_tp.stop_loss,
                            target_price=inv_tp.target_price,
                            reward_risk_ratio=inv_tp.reward_risk_ratio,
                            plan_status=inv_tp.plan_status.value,
                            plan_json=inv_tp.model_dump_json(),
                            created_at=datetime.utcnow(),
                        )
                        session.add(inv_row)
                        saved_plan_ids.add(inv_tp.trade_plan_id)

                session.commit()
                logger.info(f"Persisted strategy/risk run '{result.run_id}' into SQLite.")

            # Save atomic JSON artifacts
            json_path = self.trading_dir / f"trading_{result.trading_date}_{result.universe}_{result.run_id}.json"
            latest_path = self.trading_dir / f"latest_{result.universe}.json"
            payload = result.model_dump_json(indent=2)
            atomic_write(json_path, lambda tmp: tmp.write_text(payload, encoding="utf-8"))
            atomic_write(latest_path, lambda tmp: tmp.write_text(payload, encoding="utf-8"))
            return True

        except Exception as exc:
            logger.error(f"Failed to persist run '{result.run_id}': {exc}", exc_info=True)
            return False

    def load_by_id(self, run_id: str) -> Optional[TradingPipelineResult]:
        with get_db_session() as session:
            row = session.query(StrategyRun).filter_by(run_id=run_id).first()
            if row and row.payload_json:
                return TradingPipelineResult.model_validate_json(row.payload_json)
        return None

    def load_by_date(self, trading_date: str, universe: str = "NIFTY_50") -> Optional[TradingPipelineResult]:
        t_date = datetime.strptime(trading_date, "%Y-%m-%d").date()
        with get_db_session() as session:
            row = (
                session.query(StrategyRun)
                .filter_by(trading_date=t_date, universe=universe)
                .order_by(desc(StrategyRun.id))
                .first()
            )
            if row and row.payload_json:
                return TradingPipelineResult.model_validate_json(row.payload_json)
        return None

    def load_latest(self, universe: str = "NIFTY_50") -> Optional[TradingPipelineResult]:
        with get_db_session() as session:
            row = (
                session.query(StrategyRun)
                .filter_by(universe=universe)
                .order_by(desc(StrategyRun.trading_date), desc(StrategyRun.id))
                .first()
            )
            if row and row.payload_json:
                return TradingPipelineResult.model_validate_json(row.payload_json)

        latest_json = self.trading_dir / f"latest_{universe}.json"
        if latest_json.exists():
            return TradingPipelineResult.model_validate_json(latest_json.read_text(encoding="utf-8"))
        return None

    def load_trade_plan(self, trade_plan_id: str) -> Optional[TradePlan]:
        with get_db_session() as session:
            row = session.query(TradePlanRecord).filter_by(trade_plan_id=trade_plan_id).first()
            if row and row.plan_json:
                return TradePlan.model_validate_json(row.plan_json)
        return None

    def list_runs(self, universe: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            q = session.query(StrategyRun)
            if universe:
                q = q.filter_by(universe=universe)
            rows = q.order_by(desc(StrategyRun.trading_date), desc(StrategyRun.id)).limit(limit).all()
            return [
                {
                    "run_id": r.run_id,
                    "trading_date": r.trading_date.isoformat(),
                    "watchlist_id": r.watchlist_id,
                    "universe": r.universe,
                    "market_regime": r.market_regime,
                    "risk_profile": r.risk_profile,
                    "candidates_evaluated": r.candidates_evaluated,
                    "signals_generated": r.signals_generated,
                    "valid_plans_count": r.valid_plans_count,
                    "approved_count": r.approved_count,
                    "rejected_count": r.rejected_count,
                    "status": r.status,
                }
                for r in rows
            ]

