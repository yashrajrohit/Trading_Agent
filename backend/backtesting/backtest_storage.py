"""
Backtest Storage & Persistence Manager for PS-02.
Transactionally saves runs, orders, fills, trades, and daily snapshots to SQLite,
and writes atomic JSON, Parquet (equity curve & trade ledger), and Markdown artifacts.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
import pandas as pd
from sqlalchemy import desc

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.models import (
    BacktestRunRecord,
    BacktestOrderRecord,
    BacktestFillRecord,
    BacktestTradeRecord,
    BacktestSnapshotRecord,
)
from backend.utils.helpers import atomic_write
from backend.utils.logger import get_logger
from backend.backtesting.schemas.backtest_schema import BacktestResult, BacktestStatus

logger = get_logger("backtest_storage")


class BacktestStorage:
    """Manages isolated persistence and historical retrieval of backtest runs."""

    def __init__(self, backtests_dir: Optional[Path] = None, persist_to_db: bool = True):
        self.backtests_dir = backtests_dir or settings.backtests_dir
        self.backtests_dir.mkdir(parents=True, exist_ok=True)
        self.persist_to_db = persist_to_db

    def save_backtest(self, result: BacktestResult) -> bool:
        """
        Transactionally store backtest run, orders, fills, trades, and snapshots in SQLite,
        plus JSON and Parquet files.
        """
        bt_id = result.run.backtest_id
        try:
            if not self.persist_to_db:
                self._save_files(result)
                return True

            s_dt = datetime.strptime(result.run.start_date, "%Y-%m-%d").date()
            e_dt = datetime.strptime(result.run.end_date, "%Y-%m-%d").date()

            with get_db_session() as session:
                existing = session.query(BacktestRunRecord).filter_by(backtest_id=bt_id).first()
                if existing:
                    session.delete(existing)
                    session.flush()

                run_row = BacktestRunRecord(
                    backtest_id=bt_id,
                    backtest_name=result.run.backtest_name,
                    status=result.run.status.value,
                    universe=result.run.universe,
                    historical_universe_mode=result.run.historical_universe_methodology,
                    start_date=s_dt,
                    end_date=e_dt,
                    initial_capital=result.run.initial_capital,
                    final_equity=result.run.final_equity,
                    total_return_pct=result.run.total_return,
                    cagr_pct=result.run.annualized_return,
                    maximum_drawdown_pct=result.run.maximum_drawdown,
                    sharpe_ratio=result.run.sharpe_ratio,
                    sortino_ratio=result.run.sortino_ratio,
                    win_rate_pct=result.run.win_rate,
                    profit_factor=result.run.profit_factor,
                    total_trades=result.run.total_trades,
                    benchmark_return_pct=result.run.benchmark_return,
                    configuration_hash=result.run.configuration_hash,
                    config_json=result.config.model_dump_json(),
                    metrics_json=json.dumps(
                        {
                            "metrics": result.metrics.model_dump(),
                            "benchmark_comparison": result.benchmark_comparison.model_dump(),
                        }
                    ),
                    warnings_json=json.dumps(result.warnings),
                    created_at=result.run.created_at,
                    completed_at=result.run.completed_at,
                )
                session.add(run_row)
                session.flush()

                for o in result.orders:
                    session.add(
                        BacktestOrderRecord(
                            order_id=f"{bt_id}_{o.order_id}",
                            backtest_id=bt_id,
                            trade_plan_id=o.trade_plan_id,
                            signal_id=o.signal_id,
                            symbol=o.symbol,
                            order_type=o.order_type.value,
                            side=o.side.value,
                            quantity=o.quantity,
                            filled_quantity=o.filled_quantity,
                            average_fill_price=o.average_fill_price,
                            order_status=o.order_status.value,
                            submitted_at=o.submitted_at,
                            order_json=o.model_dump_json(),
                        )
                    )

                for f in result.fills:
                    session.add(
                        BacktestFillRecord(
                            fill_id=f"{bt_id}_{f.fill_id}",
                            backtest_id=bt_id,
                            order_id=f.order_id,
                            symbol=f.symbol,
                            side=f.side.value,
                            quantity=f.quantity,
                            fill_price=f.fill_price,
                            slippage=f.slippage,
                            transaction_cost=f.transaction_cost,
                            fill_timestamp=f.fill_timestamp,
                            fill_json=f.model_dump_json(),
                        )
                    )

                for t in result.trades:
                    session.add(
                        BacktestTradeRecord(
                            trade_id=t.trade_id,
                            backtest_id=bt_id,
                            symbol=t.symbol,
                            strategy_id=t.strategy_id,
                            entry_date=t.entry_date,
                            exit_date=t.exit_date,
                            entry_price=t.entry_price,
                            exit_price=t.exit_price,
                            quantity=t.quantity,
                            gross_pnl=t.gross_pnl,
                            transaction_cost=t.transaction_cost,
                            net_pnl=t.net_pnl,
                            realized_r_multiple=t.realized_r_multiple,
                            holding_period=t.holding_period,
                            exit_reason=t.exit_reason,
                            trade_json=t.model_dump_json(),
                        )
                    )

                for sn in result.snapshots:
                    session.add(
                        BacktestSnapshotRecord(
                            snapshot_id=f"{bt_id}_{sn.snapshot_id}",
                            backtest_id=bt_id,
                            timestamp=sn.timestamp,
                            cash=sn.cash,
                            invested_capital=sn.invested_capital,
                            market_value=sn.market_value,
                            total_equity=sn.total_equity,
                            daily_return_pct=sn.daily_return,
                            drawdown_pct=sn.drawdown,
                            open_positions_count=sn.open_positions,
                            portfolio_exposure_pct=sn.portfolio_exposure,
                        )
                    )

                session.commit()
                logger.info(f"Persisted backtest '{bt_id}' into SQLite.")

            self._save_files(result)
            return True

        except Exception as exc:
            logger.error(f"Failed to persist backtest '{bt_id}': {exc}", exc_info=True)
            return False

    def _save_files(self, result: BacktestResult) -> None:
        bt_id = result.run.backtest_id
        json_path = self.backtests_dir / f"backtest_{bt_id}.json"
        latest_path = self.backtests_dir / f"latest_{result.run.universe}.json"
        payload = result.model_dump_json(indent=2)
        atomic_write(json_path, lambda tmp: tmp.write_text(payload, encoding="utf-8"))
        atomic_write(latest_path, lambda tmp: tmp.write_text(payload, encoding="utf-8"))

        # Equity curve Parquet
        if result.snapshots:
            eq_df = pd.DataFrame([s.model_dump() for s in result.snapshots])
            eq_path = self.backtests_dir / f"equity_{bt_id}.parquet"
            atomic_write(eq_path, lambda tmp: eq_df.to_parquet(tmp, index=False, engine="pyarrow"))

        # Trade ledger Parquet
        tr_rows = [t.model_dump() for t in result.trades]
        tr_df = pd.DataFrame(tr_rows)
        tr_path = self.backtests_dir / f"trades_{bt_id}.parquet"
        atomic_write(tr_path, lambda tmp: tr_df.to_parquet(tmp, index=False, engine="pyarrow"))

    def load_by_id(self, backtest_id: str) -> Optional[BacktestResult]:
        json_path = self.backtests_dir / f"backtest_{backtest_id}.json"
        if json_path.exists():
            return BacktestResult.model_validate_json(json_path.read_text(encoding="utf-8"))
        return None

    def load_latest(self, universe: str = "NIFTY_50") -> Optional[BacktestResult]:
        latest_path = self.backtests_dir / f"latest_{universe}.json"
        if latest_path.exists():
            return BacktestResult.model_validate_json(latest_path.read_text(encoding="utf-8"))
        return None

    def list_runs(self, universe: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            q = session.query(BacktestRunRecord)
            if universe:
                q = q.filter_by(universe=universe)
            rows = q.order_by(desc(BacktestRunRecord.id)).limit(limit).all()
            return [
                {
                    "backtest_id": r.backtest_id,
                    "backtest_name": r.backtest_name,
                    "status": r.status,
                    "universe": r.universe,
                    "start_date": r.start_date.isoformat(),
                    "end_date": r.end_date.isoformat(),
                    "final_equity": r.final_equity,
                    "total_return_pct": r.total_return_pct,
                    "sharpe_ratio": r.sharpe_ratio,
                    "maximum_drawdown_pct": r.maximum_drawdown_pct,
                    "total_trades": r.total_trades,
                    "configuration_hash": r.configuration_hash,
                }
                for r in rows
            ]
