"""
Forward Validation Service for PS-04.
Tracks immutable signal-time snapshots separately from subsequent forward market observations,
evaluating forward returns, MFE, MAE, and stop/target breaches WITHOUT look-ahead leakage
and comparing forward signal characteristics honestly against historical BacktestResult.
"""

from typing import Dict, List, Optional, Any
import uuid

from backend.backtesting.schemas.backtest_schema import BacktestResult
from backend.market_feed.schemas.quote_schema import ForwardValidationSummary, NormalizedQuote
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.schemas.fill_schema import PaperSignalRecordSchema


class ForwardValidationService:
    """Point-in-time forward signal tracker & historical-backtest comparator."""

    def __init__(self, recorder: Optional[ForwardDataRecorder] = None):
        self.recorder = recorder or ForwardDataRecorder()

    def register_signal_snapshot(
        self,
        signal_rec: PaperSignalRecordSchema,
        data_source: str,
        data_quality: str,
        horizon_sessions: int = 5,
    ) -> ForwardValidationSummary:
        """
        Record immutable signal snapshot at generation time BEFORE any subsequent
        forward observations arrive.
        """
        val = ForwardValidationSummary(
            validation_id=f"FVAL_{signal_rec.symbol.replace('.NS', '')}_{uuid.uuid4().hex[:8].upper()}",
            signal_id=signal_rec.signal_id,
            account_id=signal_rec.account_id,
            evaluation_date=signal_rec.trading_date,
            signal_timestamp=signal_rec.created_at,
            strategy_id=signal_rec.strategy_id,
            symbol=signal_rec.symbol,
            risk_decision=signal_rec.risk_decision,
            reference_price=signal_rec.entry_price,
            stop_loss=signal_rec.stop_loss,
            target_price=signal_rec.target_price,
            market_regime=signal_rec.market_regime,
            data_source=data_source,
            data_quality=data_quality,
            outcome_status="INCOMPLETE",
            horizon_sessions=horizon_sessions,
            observations_collected=0,
        )
        self.recorder.save_forward_validation(val)
        return val

    def evaluate_forward_outcomes(
        self,
        signal_id: Optional[str] = None,
    ) -> List[ForwardValidationSummary]:
        """
        Evaluate stored signals strictly using observations with `event_timestamp > signal_timestamp`.
        Marks incomplete horizons cleanly as INCOMPLETE rather than fabricating missing outcomes.
        """
        records = self.recorder.load_forward_validations(limit=500)
        if signal_id:
            records = [r for r in records if r.signal_id == signal_id]

        updated_list: List[ForwardValidationSummary] = []
        for rec in records:
            # Query ONLY observations strictly after signal_timestamp!
            future_obs: List[NormalizedQuote] = self.recorder.load_observations(
                symbol=rec.symbol,
                after_timestamp=rec.signal_timestamp,
                limit=500,
            )
            valid_obs = [o for o in future_obs if o.last_price > 0]
            obs_cnt = len(valid_obs)

            if obs_cnt == 0 or rec.reference_price <= 0:
                upd = rec.model_copy(update={"observations_collected": obs_cnt, "outcome_status": "INCOMPLETE"})
                self.recorder.save_forward_validation(upd)
                updated_list.append(upd)
                continue

            ref = rec.reference_price
            highs = [float(o.high if o.high is not None else o.last_price) for o in valid_obs]
            lows = [float(o.low if o.low is not None else o.last_price) for o in valid_obs]
            last_px = float(valid_obs[-1].last_price)

            fwd_ret = round(((last_px - ref) / ref) * 100.0, 2)
            mfe = round(((max(highs) - ref) / ref) * 100.0, 2)
            mae = round(((min(lows) - ref) / ref) * 100.0, 2)
            stop_hit = any(l <= rec.stop_loss for l in lows) if rec.stop_loss > 0 else None
            tgt_hit = any(h >= rec.target_price for h in highs) if rec.target_price > 0 else None

            status = "EVALUATED" if obs_cnt >= rec.horizon_sessions else "INCOMPLETE"
            upd = rec.model_copy(
                update={
                    "observations_collected": obs_cnt,
                    "outcome_status": status,
                    "forward_return_pct": fwd_ret,
                    "mfe_pct": mfe,
                    "mae_pct": mae,
                    "stop_breached": stop_hit,
                    "target_reached": tgt_hit,
                }
            )
            self.recorder.save_forward_validation(upd)
            updated_list.append(upd)

        return updated_list

    def compare_with_backtest(
        self,
        forward_records: List[ForwardValidationSummary],
        backtest: Optional[BacktestResult] = None,
    ) -> Dict[str, Any]:
        """Compare forward signals, approval rates, and regimes against historical BacktestResult."""
        total_fwd = len(forward_records)
        approved_fwd = sum(1 for r in forward_records if r.risk_decision in {"APPROVED", "APPROVED_WITH_RESTRICTIONS"})
        eval_complete = [r for r in forward_records if r.outcome_status == "EVALUATED"]

        strat_counts: Dict[str, int] = {}
        regime_counts: Dict[str, int] = {}
        for r in forward_records:
            strat_counts[r.strategy_id] = strat_counts.get(r.strategy_id, 0) + 1
            regime_counts[r.market_regime] = regime_counts.get(r.market_regime, 0) + 1

        comp: Dict[str, Any] = {
            "forward_total_signals": total_fwd,
            "forward_approved_signals": approved_fwd,
            "forward_approval_rate_pct": round((approved_fwd / total_fwd) * 100.0, 2) if total_fwd > 0 else None,
            "forward_evaluated_complete_count": len(eval_complete),
            "forward_incomplete_count": total_fwd - len(eval_complete),
            "forward_strategy_distribution": strat_counts,
            "forward_regime_distribution": regime_counts,
            "comparison_disclaimer": "Distinguishes historical simulated backtest fills from forward market observations; incomplete signals excluded from final outcome claims.",
        }
        if backtest is not None:
            tot_risk = backtest.risk_summary.get("total_risk_approvals", 0) + backtest.risk_summary.get("total_risk_rejections", 0)
            bt_app = backtest.risk_summary.get("total_risk_approvals", 0)
            comp["backtest_id"] = backtest.run.backtest_id
            comp["backtest_total_trades"] = backtest.metrics.total_trades
            comp["backtest_approval_rate_pct"] = round((bt_app / tot_risk) * 100.0, 2) if tot_risk > 0 else None
            comp["backtest_win_rate_pct"] = backtest.metrics.win_rate_pct
        return comp

