# PS-09 Portfolio Constraint Engine (`backend/portfolio_construction/constraints/portfolio_constraints.py`)

## 1. Research Default Limits (`ConstraintConfig`)
- `long_only = True` (validator rejects `False`; zero shorting / margin / derivatives)
- `max_invested_capital_pct = 95.0%`
- `min_cash_reserve_pct = 5.0%` (`max_invested_capital_pct + min_cash_reserve_pct <= 100%`)
- `max_single_stock_weight_pct = 10.0%`
- `max_sector_weight_pct = 30.0%`
- `max_industry_weight_pct = 20.0%`
- `max_holdings = 10`
- `max_turnover_pct = 30.0%`
- `max_volume_participation_pct = 5.0%`
- `missing_sector_behavior = ALLOW_WITH_WARNING` (options: `USE_INDUSTRY_PROXY_WITH_WARNING`, `CAP_AS_UNKNOWN`, `REJECT`)

## 2. Infeasibility & Hard Constraint Separation
- `precheck_feasibility()` flags empty eligible sets or incompatible bounds (`min_position_weight_pct > max_single_stock_weight_pct`).
- Hard limits are **never** silently relaxed (`allow_soft_relaxation = False` default). When constraints prevent allocating 95% capital, surplus weight remains explicitly in cash (`cash_reserve_pct`).

