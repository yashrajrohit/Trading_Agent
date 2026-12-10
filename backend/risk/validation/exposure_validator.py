"""
Sector & Correlation Exposure Validator for PS-02 Risk Management Engine.
Explicitly tracks missing sectors rather than silently classifying fallback industries
as real sectors, and optionally evaluates strictly historical pairwise return correlation.
"""

from typing import Dict, List, Tuple, Optional
import pandas as pd
import numpy as np

from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import PortfolioState


class ExposureValidator:
    """Validates sector concentration and optional historical return correlation."""

    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()

    def get_sector_context(self, plan: TradePlan, portfolio: PortfolioState) -> Tuple[Optional[str], float, int, Optional[float]]:
        """
        Compute current capital and count already exposed to plan's sector (or missing-sector bucket).
        Returns (effective_bucket, current_sector_invested, current_sector_count, applicable_cap_pct).
        """
        if plan.sector_is_missing or not plan.sector:
            bucket = "__MISSING_SECTOR__"
            invested = sum(
                p.market_value for p in portfolio.open_positions if p.sector_is_missing or not p.sector
            )
            count = sum(
                1 for p in portfolio.open_positions if p.sector_is_missing or not p.sector
            )
            cap_pct = (
                self.config.max_unknown_sector_exposure_pct
                if self.config.missing_sector_policy == "CAP_AS_UNKNOWN"
                else 100.0
            )
            return bucket, invested, count, cap_pct

        sec_key = plan.sector.strip().lower()
        invested = sum(
            p.market_value
            for p in portfolio.open_positions
            if not p.sector_is_missing and p.sector and p.sector.strip().lower() == sec_key
        )
        count = sum(
            1
            for p in portfolio.open_positions
            if not p.sector_is_missing and p.sector and p.sector.strip().lower() == sec_key
        )
        return plan.sector.strip(), invested, count, self.config.max_sector_exposure_pct

    def validate_pre_sizing(
        self, plan: TradePlan, portfolio: PortfolioState
    ) -> Tuple[bool, Dict[str, str], List[str], List[str]]:
        """
        Validate missing-sector policy and per-sector concurrent position count before sizing.
        Returns (passed, checks, rejection_reasons, warnings).
        """
        checks: Dict[str, str] = {"sector_policy": "PASS", "sector_position_count": "PASS"}
        reasons: List[str] = []
        warnings: List[str] = []

        if plan.sector_is_missing or not plan.sector:
            policy = self.config.missing_sector_policy
            if policy == "REJECT":
                checks["sector_policy"] = "FAIL"
                reasons.append(f"MISSING_SECTOR_METADATA_REJECTED:{plan.symbol}")
            elif policy == "CAP_AS_UNKNOWN":
                checks["sector_policy"] = "WARN"
                warnings.append(
                    f"Missing authoritative sector for {plan.symbol}; capped under unknown-sector bucket "
                    f"(max {self.config.max_unknown_sector_exposure_pct}%)"
                )
            else:
                checks["sector_policy"] = "WARN"
                warnings.append(f"Authoritative sector metadata missing for {plan.symbol} (allowed with warning)")
        else:
            _, _, count, _ = self.get_sector_context(plan, portfolio)
            if count >= self.config.max_positions_per_sector:
                checks["sector_position_count"] = "FAIL"
                reasons.append(
                    f"MAX_POSITIONS_PER_SECTOR_REACHED ({count} >= {self.config.max_positions_per_sector} for '{plan.sector}')"
                )

        return len(reasons) == 0, checks, reasons, warnings

    def validate_post_sizing(
        self,
        plan: TradePlan,
        portfolio: PortfolioState,
        proposed_qty: int,
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> Tuple[bool, float, Dict[str, str], List[str], List[str]]:
        """
        Validate projected sector exposure % and optional historical return correlation.
        Returns (passed, projected_sector_exp_pct, checks, rejection_reasons, warnings).
        """
        checks: Dict[str, str] = {"sector_exposure": "PASS", "correlation_exposure": "SKIPPED"}
        reasons: List[str] = []
        warnings: List[str] = []

        bucket, current_sec_inv, _, cap_pct = self.get_sector_context(plan, portfolio)
        new_cap = proposed_qty * plan.entry_price
        proj_sec_inv = current_sec_inv + new_cap
        proj_sec_pct = (
            round((proj_sec_inv / portfolio.account_equity) * 100.0, 2)
            if portfolio.account_equity > 0
            else 100.0
        )

        # Enforce sector cap for real sectors or CAP_AS_UNKNOWN policy
        enforce_cap = (bucket != "__MISSING_SECTOR__") or (self.config.missing_sector_policy == "CAP_AS_UNKNOWN")
        if enforce_cap and cap_pct is not None and proj_sec_pct > cap_pct + 0.01:
            checks["sector_exposure"] = "FAIL"
            reasons.append(
                f"SECTOR_EXPOSURE_EXCEEDED: {proj_sec_pct:.2f}% > {cap_pct:.2f}% ({bucket})"
            )

        # Optional strictly historical correlation check against open positions
        if self.config.enable_correlation_check and portfolio.open_positions:
            if not price_history_map or plan.symbol not in price_history_map:
                checks["correlation_exposure"] = "WARN"
                warnings.append(
                    f"Correlation check skipped: historical returns unavailable for {plan.symbol}"
                )
            else:
                cand_df = price_history_map[plan.symbol]
                lookback = self.config.correlation_lookback_days
                if len(cand_df) < lookback + 1:
                    checks["correlation_exposure"] = "WARN"
                    warnings.append(
                        f"Correlation check skipped: insufficient history ({len(cand_df)} < {lookback + 1})"
                    )
                else:
                    cand_ret = cand_df.set_index("date")["close"].pct_change().dropna().tail(lookback)
                    evaluated_any = False
                    max_corr = -1.0
                    max_corr_sym = None

                    for pos in portfolio.open_positions:
                        pos_df = price_history_map.get(pos.symbol)
                        if pos_df is None or len(pos_df) < lookback + 1:
                            continue
                        pos_ret = pos_df.set_index("date")["close"].pct_change().dropna().tail(lookback)
                        aligned = pd.concat([cand_ret, pos_ret], axis=1, join="inner").dropna()
                        if len(aligned) >= max(20, int(lookback * 0.6)):
                            evaluated_any = True
                            corr = float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1]))
                            if not np.isnan(corr) and corr > max_corr:
                                max_corr = corr
                                max_corr_sym = pos.symbol

                    if not evaluated_any:
                        checks["correlation_exposure"] = "WARN"
                        warnings.append("Correlation check skipped: open positions lack overlapping historical data")
                    elif max_corr > self.config.max_correlation_threshold:
                        checks["correlation_exposure"] = "FAIL"
                        reasons.append(
                            f"HIGH_CORRELATION_EXPOSURE: {plan.symbol} {lookback}d return corr {max_corr:.2f} with {max_corr_sym} > {self.config.max_correlation_threshold:.2f}"
                        )
                    else:
                        checks["correlation_exposure"] = "PASS"

        return len(reasons) == 0, proj_sec_pct, checks, reasons, warnings

