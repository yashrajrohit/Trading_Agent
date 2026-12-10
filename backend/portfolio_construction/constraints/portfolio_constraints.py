"""
Portfolio Constraint Validator & Iterative Projection Engine for PS-09 (Phase 6).
Enforces long-only Indian cash-equity bounds:
  - No negative weights / zero leverage
  - Single-stock, sector, industry & strategy caps
  - Minimum cash reserve & maximum invested capital
  - Maximum holdings, portfolio volatility, turnover & restricted-symbol limits
Explicitly detects conflicting / infeasible constraints and never relaxes hard limits silently.
"""

from typing import Dict, List, Optional, Tuple
import numpy as np

from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import CandidateEligibilityStatus, MissingSectorBehavior
from backend.portfolio_construction.risk.risk_contribution import compute_risk_contributions
from backend.portfolio_construction.schemas import (
    ConstraintCheckItem,
    ConstraintValidationReport,
    CovarianceMatrixResult,
    PortfolioCandidate,
)


class PortfolioConstraintEngine:
    """Validates weight vectors and detects constraint conflicts cleanly."""

    def __init__(self, config: Optional[PortfolioConstructionConfig] = None):
        self.config = config or PortfolioConstructionConfig()

    def _resolve_sector(self, c: PortfolioCandidate) -> Optional[str]:
        if c.sector and not c.sector_is_missing:
            return c.sector
        beh = self.config.constraints.missing_sector_behavior
        if beh == MissingSectorBehavior.USE_INDUSTRY_PROXY_WITH_WARNING and c.industry:
            return c.industry
        if beh == MissingSectorBehavior.CAP_AS_UNKNOWN:
            return "UNKNOWN_SECTOR"
        return None

    def precheck_feasibility(self, candidates: List[PortfolioCandidate]) -> List[str]:
        """Detect structural infeasibility before solving."""
        c_cfg = self.config.constraints
        conflicts: List[str] = []
        restricted = {s.upper() for s in c_cfg.restricted_symbols}
        eligible = [
            c for c in candidates
            if c.eligibility_status != CandidateEligibilityStatus.REJECTED
            and c.symbol.upper() not in restricted
        ]
        if not eligible:
            conflicts.append("NO_ELIGIBLE_CANDIDATES_FOR_ALLOCATION")
            return conflicts

        if c_cfg.min_position_weight_pct > c_cfg.max_single_stock_weight_pct:
            conflicts.append("MIN_POSITION_WEIGHT_EXCEEDS_MAX_STOCK_WEIGHT")
        if c_cfg.min_position_weight_pct * 1 > c_cfg.max_invested_capital_pct:
            conflicts.append("MIN_POSITION_WEIGHT_EXCEEDS_MAX_INVESTED_CAPITAL")
        if c_cfg.missing_sector_behavior == MissingSectorBehavior.REJECT:
            usable = [c for c in eligible if not c.sector_is_missing]
            if not usable:
                conflicts.append("ALL_CANDIDATES_MISSING_AUTHORITATIVE_SECTOR")
        return conflicts

    def project_weights(
        self,
        raw_weights: Dict[str, float],
        candidates: List[PortfolioCandidate],
        target_invested_fraction: Optional[float] = None,
    ) -> Tuple[Dict[str, float], List[str]]:
        """
        Deterministically project candidate weights into long-only position,
        industry, sector, strategy, and maximum-invested caps without allocating
        excess above achievable constrained capacity (leaving remainder in cash).
        """
        c_cfg = self.config.constraints
        max_inv = min(c_cfg.max_invested_capital_pct / 100.0, 1.0 - c_cfg.min_cash_reserve_pct / 100.0)
        if target_invested_fraction is not None:
            max_inv = min(max_inv, max(0.0, target_invested_fraction))

        restricted = {s.upper() for s in c_cfg.restricted_symbols}
        cand_map = {c.symbol.upper(): c for c in candidates}

        w: Dict[str, float] = {
            s.upper(): max(0.0, float(v))
            for s, v in raw_weights.items()
            if s.upper() in cand_map
            and s.upper() not in restricted
            and cand_map[s.upper()].eligibility_status != CandidateEligibilityStatus.REJECTED
        }
        # Enforce max holdings keeping top weights deterministically
        active = sorted([(s, val) for s, val in w.items() if val > 1e-9], key=lambda x: (-x[1], x[0]))
        if len(active) > c_cfg.max_holdings:
            keep = {s for s, _ in active[: c_cfg.max_holdings]}
            w = {s: (val if s in keep else 0.0) for s, val in w.items()}

        total_w = sum(w.values())
        if total_w <= 0:
            return {s: 0.0 for s in w}, ["ZERO_WEIGHT_AFTER_FILTERING"]

        # Start scaled up to max_inv
        if total_w > max_inv or total_w < max_inv:
            scale = max_inv / total_w
            w = {s: val * scale for s, val in w.items()}

        max_pos = c_cfg.max_single_stock_weight_pct / 100.0
        max_sec = c_cfg.max_sector_weight_pct / 100.0
        max_ind = c_cfg.max_industry_weight_pct / 100.0
        max_strat = c_cfg.max_strategy_weight_pct / 100.0

        notes: List[str] = []
        for _ in range(15):
            changed = False
            # 1. Single-stock cap
            for s in list(w.keys()):
                if w[s] > max_pos + 1e-9:
                    w[s] = max_pos
                    changed = True

            # 2. Industry cap (56/56 populated in Stock)
            ind_sums: Dict[str, float] = {}
            ind_syms: Dict[str, List[str]] = {}
            for s, val in w.items():
                if val <= 0:
                    continue
                ind = cand_map[s].industry if not cand_map[s].industry_is_missing else None
                if ind:
                    ind_sums[ind] = ind_sums.get(ind, 0.0) + val
                    ind_syms.setdefault(ind, []).append(s)
            for ind, tot in ind_sums.items():
                if tot > max_ind + 1e-9:
                    factor = max_ind / tot
                    for s in ind_syms[ind]:
                        w[s] *= factor
                    changed = True

            # 3. Sector cap (when sector resolved per policy)
            sec_sums: Dict[str, float] = {}
            sec_syms: Dict[str, List[str]] = {}
            for s, val in w.items():
                if val <= 0:
                    continue
                sec = self._resolve_sector(cand_map[s])
                if sec:
                    sec_sums[sec] = sec_sums.get(sec, 0.0) + val
                    sec_syms.setdefault(sec, []).append(s)
            for sec, tot in sec_sums.items():
                if tot > max_sec + 1e-9:
                    factor = max_sec / tot
                    for s in sec_syms[sec]:
                        w[s] *= factor
                    changed = True

            # 4. Strategy exposure cap
            st_sums: Dict[str, float] = {}
            st_syms: Dict[str, List[str]] = {}
            for s, val in w.items():
                if val <= 0:
                    continue
                st = cand_map[s].strategy_id
                st_sums[st] = st_sums.get(st, 0.0) + val
                st_syms.setdefault(st, []).append(s)
            for st, tot in st_sums.items():
                if tot > max_strat + 1e-9:
                    factor = max_strat / tot
                    for s in st_syms[st]:
                        w[s] *= factor
                    changed = True

            # Re-distribute freed weight only up to max_inv across uncapped names if headroom exists
            cur_sum = sum(w.values())
            if cur_sum < max_inv - 1e-6 and cur_sum > 0:
                slack = max_inv - cur_sum
                eligible_upscale = []
                for s, val in w.items():
                    if val <= 0 or val >= max_pos - 1e-6:
                        continue
                    c = cand_map[s]
                    ind = c.industry if not c.industry_is_missing else None
                    if ind and ind_sums.get(ind, 0.0) >= max_ind - 1e-6:
                        continue
                    sec = self._resolve_sector(c)
                    if sec and sec_sums.get(sec, 0.0) >= max_sec - 1e-6:
                        continue
                    if st_sums.get(c.strategy_id, 0.0) >= max_strat - 1e-6:
                        continue
                    eligible_upscale.append(s)
                if eligible_upscale:
                    room_sum = sum(w[s] for s in eligible_upscale)
                    if room_sum > 0:
                        for s in eligible_upscale:
                            add = slack * (w[s] / room_sum)
                            w[s] += add
                        changed = True
            elif cur_sum > max_inv + 1e-6:
                factor = max_inv / cur_sum
                w = {s: val * factor for s, val in w.items()}
                changed = True

            if not changed:
                break

        # Zero out sub-minimum dust weights only when min_position_weight_pct > 0
        min_pos = c_cfg.min_position_weight_pct / 100.0
        if min_pos > 0:
            dropped = [s for s, val in w.items() if 0 < val < min_pos - 1e-6]
            if dropped:
                for s in dropped:
                    w[s] = 0.0
                notes.append(f"DROPPED_BELOW_MIN_WEIGHT:{dropped}")

        final_w = {s: round(val, 6) for s, val in w.items() if val > 1e-7}
        return final_w, notes

    def validate(
        self,
        weights: Dict[str, float],
        candidates: List[PortfolioCandidate],
        cov_res: Optional[CovarianceMatrixResult] = None,
        current_weights: Optional[Dict[str, float]] = None,
    ) -> ConstraintValidationReport:
        c_cfg = self.config.constraints
        checks: List[ConstraintCheckItem] = []
        conflicts: List[str] = []
        cand_map = {c.symbol.upper(): c for c in candidates}
        restricted = {s.upper() for s in c_cfg.restricted_symbols}
        tol = 1e-4

        # 1. Long-only check
        neg_syms = [s for s, val in weights.items() if val < -1e-6]
        checks.append(
            ConstraintCheckItem(
                constraint_name="long_only",
                passed=(len(neg_syms) == 0),
                limit_value=0.0,
                observed_value=round(min(weights.values()) * 100.0, 4) if weights else 0.0,
                details=f"Negative weights: {neg_syms}" if neg_syms else "All weights >= 0",
            )
        )

        # 2. Invested capital & cash reserve
        tot_inv_pct = round(sum(max(0.0, float(v)) for v in weights.values()) * 100.0, 4)
        cash_pct = round(max(0.0, 100.0 - tot_inv_pct), 4)
        checks.append(
            ConstraintCheckItem(
                constraint_name="max_invested_capital_pct",
                passed=(tot_inv_pct <= c_cfg.max_invested_capital_pct + 0.05),
                limit_value=c_cfg.max_invested_capital_pct,
                observed_value=tot_inv_pct,
                details=f"Invested={tot_inv_pct:.2f}% vs max {c_cfg.max_invested_capital_pct:.2f}%",
            )
        )
        checks.append(
            ConstraintCheckItem(
                constraint_name="min_cash_reserve_pct",
                passed=(cash_pct + 0.05 >= c_cfg.min_cash_reserve_pct),
                limit_value=c_cfg.min_cash_reserve_pct,
                observed_value=cash_pct,
                details=f"Cash={cash_pct:.2f}% vs min {c_cfg.min_cash_reserve_pct:.2f}%",
            )
        )

        # 3. Single-stock max & min position weight
        active_w = {s: val * 100.0 for s, val in weights.items() if val > 1e-6}
        max_obs_w = max(active_w.values()) if active_w else 0.0
        min_obs_w = min(active_w.values()) if active_w else 0.0
        checks.append(
            ConstraintCheckItem(
                constraint_name="max_single_stock_weight_pct",
                passed=(max_obs_w <= c_cfg.max_single_stock_weight_pct + 0.05),
                limit_value=c_cfg.max_single_stock_weight_pct,
                observed_value=round(max_obs_w, 4),
                details=f"Max stock={max_obs_w:.2f}% vs cap {c_cfg.max_single_stock_weight_pct:.2f}%",
            )
        )
        if c_cfg.min_position_weight_pct > 0 and active_w:
            checks.append(
                ConstraintCheckItem(
                    constraint_name="min_position_weight_pct",
                    passed=(min_obs_w + 0.05 >= c_cfg.min_position_weight_pct),
                    limit_value=c_cfg.min_position_weight_pct,
                    observed_value=round(min_obs_w, 4),
                    details=f"Min stock={min_obs_w:.2f}% vs min {c_cfg.min_position_weight_pct:.2f}%",
                )
            )

        # 4. Maximum holdings
        checks.append(
            ConstraintCheckItem(
                constraint_name="max_holdings",
                passed=(len(active_w) <= c_cfg.max_holdings),
                limit_value=float(c_cfg.max_holdings),
                observed_value=float(len(active_w)),
                details=f"Holdings={len(active_w)} vs max {c_cfg.max_holdings}",
            )
        )

        # 5. Restricted or rejected symbols
        bad_held = [
            s for s in active_w
            if s.upper() in restricted
            or (s.upper() in cand_map and cand_map[s.upper()].eligibility_status == CandidateEligibilityStatus.REJECTED)
        ]
        checks.append(
            ConstraintCheckItem(
                constraint_name="restricted_and_invalid_data",
                passed=(len(bad_held) == 0),
                limit_value=0.0,
                observed_value=float(len(bad_held)),
                details=f"Restricted/rejected held: {bad_held}" if bad_held else "Clean",
            )
        )

        # 6. Industry concentration
        ind_sums: Dict[str, float] = {}
        for s, wpct in active_w.items():
            c = cand_map.get(s.upper())
            if c and c.industry and not c.industry_is_missing:
                ind_sums[c.industry] = ind_sums.get(c.industry, 0.0) + wpct
        max_ind_obs = max(ind_sums.values()) if ind_sums else 0.0
        checks.append(
            ConstraintCheckItem(
                constraint_name="max_industry_weight_pct",
                passed=(max_ind_obs <= c_cfg.max_industry_weight_pct + 0.05),
                limit_value=c_cfg.max_industry_weight_pct,
                observed_value=round(max_ind_obs, 4),
                details=f"Max industry={max_ind_obs:.2f}% vs cap {c_cfg.max_industry_weight_pct:.2f}%",
            )
        )

        # 7. Sector concentration (truthful missing-sector handling)
        sec_sums: Dict[str, float] = {}
        missing_sec_cnt = 0
        for s, wpct in active_w.items():
            c = cand_map.get(s.upper())
            if c:
                resolved = self._resolve_sector(c)
                if resolved:
                    sec_sums[resolved] = sec_sums.get(resolved, 0.0) + wpct
                else:
                    missing_sec_cnt += 1
        max_sec_obs = max(sec_sums.values()) if sec_sums else 0.0
        incomplete_sector_val = missing_sec_cnt > 0
        if c_cfg.missing_sector_behavior == MissingSectorBehavior.REJECT and incomplete_sector_val:
            sec_passed = False
            sec_severity = "HARD"
            sec_detail = f"REJECTED_INCOMPLETE_SECTOR_VALIDATION: missing_sector_positions={missing_sec_cnt}"
        elif incomplete_sector_val and c_cfg.missing_sector_behavior == MissingSectorBehavior.ALLOW_WITH_WARNING:
            # Never claim complete validation when any active position lacks authoritative Stock.sector
            sec_passed = False
            sec_severity = "SOFT"
            sec_detail = (
                f"INCOMPLETE_SECTOR_VALIDATION: max_known_sector={max_sec_obs:.2f}% "
                f"(missing_sector_positions={missing_sec_cnt})"
            )
        else:
            sec_passed = max_sec_obs <= c_cfg.max_sector_weight_pct + 0.05
            sec_severity = "HARD" if sec_sums else "SOFT"
            sec_detail = f"Max sector={max_sec_obs:.2f}% (missing_sector_positions={missing_sec_cnt})"
        checks.append(
            ConstraintCheckItem(
                constraint_name="max_sector_weight_pct",
                passed=sec_passed,
                severity=sec_severity,
                limit_value=c_cfg.max_sector_weight_pct,
                observed_value=round(max_sec_obs, 4),
                details=sec_detail,
            )
        )

        # 8. Strategy concentration
        st_sums: Dict[str, float] = {}
        for s, wpct in active_w.items():
            c = cand_map.get(s.upper())
            if c:
                st_sums[c.strategy_id] = st_sums.get(c.strategy_id, 0.0) + wpct
        max_st_obs = max(st_sums.values()) if st_sums else 0.0
        checks.append(
            ConstraintCheckItem(
                constraint_name="max_strategy_weight_pct",
                passed=(max_st_obs <= c_cfg.max_strategy_weight_pct + 0.05),
                limit_value=c_cfg.max_strategy_weight_pct,
                observed_value=round(max_st_obs, 4),
                details=f"Max strategy={max_st_obs:.2f}% vs cap {c_cfg.max_strategy_weight_pct:.2f}%",
            )
        )

        # 9. Portfolio volatility limit (if configured & covariance available)
        if c_cfg.max_portfolio_volatility_pct is not None and cov_res is not None:
            vol_pct, _, _, _ = compute_risk_contributions(weights, cov_res)
            checks.append(
                ConstraintCheckItem(
                    constraint_name="max_portfolio_volatility_pct",
                    passed=(vol_pct <= c_cfg.max_portfolio_volatility_pct + 0.05),
                    limit_value=c_cfg.max_portfolio_volatility_pct,
                    observed_value=vol_pct,
                    details=f"Portfolio ann vol={vol_pct:.2f}% vs cap {c_cfg.max_portfolio_volatility_pct:.2f}%",
                )
            )

        # 10. Turnover cap (when previous portfolio weights provided)
        if current_weights is not None:
            all_s = set(current_weights.keys()) | set(weights.keys())
            one_way = 0.5 * sum(abs(weights.get(s, 0.0) - current_weights.get(s, 0.0)) for s in all_s) * 100.0
            checks.append(
                ConstraintCheckItem(
                    constraint_name="max_turnover_pct",
                    passed=(one_way <= c_cfg.max_turnover_pct + 0.05),
                    limit_value=c_cfg.max_turnover_pct,
                    observed_value=round(one_way, 4),
                    details=f"One-way turnover={one_way:.2f}% vs cap {c_cfg.max_turnover_pct:.2f}%",
                )
            )

        hard_viol = [c for c in checks if c.severity == "HARD" and not c.passed]
        soft_warn = [c for c in checks if c.severity == "SOFT" and not c.passed]
        for hv in hard_viol:
            conflicts.append(f"{hv.constraint_name}: {hv.details}")

        return ConstraintValidationReport(
            is_feasible=(len(hard_viol) == 0 and len(active_w) > 0),
            hard_violations=len(hard_viol),
            soft_warnings=len(soft_warn),
            conflicting_constraints=conflicts,
            checks=checks,
        )

