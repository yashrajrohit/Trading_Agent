# PS-09 Test & End-to-End Smoke Verification Report

## 1. Automated Test Suite Summary
- **Complete Platform Offline Regression Suite**:
  - Command: `python -m pytest tests/ -v -m "not integration"`
  - Result: **`150 passed, 4 deselected in 105.82s`** (0 failed, 0 skipped assertions).
  - Deselected (`4`): Existing `@pytest.mark.integration` network tests deselected by `-m "not integration"`.
- **Dedicated PS-09 Suite (`6 passed in 5.06s`)**:
  - [`test_portfolio_candidates_and_ranking.py`](file:///C:/TRADING%20AGENT/tests/test_portfolio_candidates_and_ranking.py): `1 passed` — candidate validation, duplicate consolidation, conflict detection, missing-sector honesty, PS-08A point-in-time event penalty vs future disclosure isolation, and explainable ranking.
  - [`test_portfolio_covariance_correlation_and_optimizers.py`](file:///C:/TRADING%20AGENT/tests/test_portfolio_covariance_correlation_and_optimizers.py): `2 passed` — `SAMPLE`/`EWMA`/`LEDOIT_WOLF` estimators, constant-price guard, correlation clusters (`>= 0.90`), all 6 optimizers (`Equal Weight`, `Volatility Adjusted`, `Risk Parity`, `Mean Variance`, `Maximum Diversification`, `Constrained Risk Budgeting`), `MRC_i`/`RC_i`, `NaN` expected-return fallback, and explicit `FALLBACK_USED` provenance.
  - [`test_portfolio_constraints_allocation_and_rebalancing.py`](file:///C:/TRADING%20AGENT/tests/test_portfolio_constraints_allocation_and_rebalancing.py): `2 passed` — hard caps (`10%` single stock, `20%` industry, `<= 10` holdings, `>= 5%` cash floor), whole-share integer rounding, liquidity participation trim, infeasibility rejection, zero unnecessary trades when within tolerance, feasible turnover-capped rebalance, and residual violation detection on 80% extreme skew.
  - [`test_portfolio_no_lookahead_research_and_safety.py`](file:///C:/TRADING%20AGENT/tests/test_portfolio_no_lookahead_research_and_safety.py): `1 passed` — 7 explicit no-look-ahead invariants (future prices, covariance, trailing expected returns, momentum ranking, test-fold isolation, untouched holdout, hard `allow_real_money=False` / `allow_broker_execution=False` / `allow_paper_execution=False`, and DB isolation).

## 2. Live NIFTY 50 Research-Only Smoke Verification (`data/market_data.db`)
Executed end-to-end against real stored NIFTY 50 OHLCV (`2025-11-01..2026-11-06`) and metadata:
1. **`portfolio-candidates --as-of-date 2026-11-06`**: Aggregated `49` raw candidates (`5` `ELIGIBLE`, `44` `ELIGIBLE_WITH_LIMITATIONS` carrying `STOCK_SECTOR_MISSING`), `0` rejected.
2. **`portfolio-correlations --as-of-date 2026-11-06`**: Ledoit-Wolf shrinkage matrix across top `15` ranked stocks (`condition_number = 14.0`, `mean_pairwise_corr = 0.2003`, `0` pairs >= `0.80`).
3. **`portfolio-allocate --optimizer risk_parity --as-of-date 2026-11-06`**: `10` holdings, annualized portfolio vol `12.5918%`, Diversification Ratio `2.0039`, `Effective N = 9.97`, max stock `9.90%`, max industry `19.52%`, top 7 risk shares balanced (`10.68%`–`10.95%`).
4. **Standalone Runner (`equal_weight`, `2026-11-06`)**: `PCALLOC_82B9DA82AB`, `10` integer holdings totaling `₹941,897.10`, cash reserve `₹56,514.66` (`5.65%`), est. costs `₹1,117.30`, est. slippage `₹470.94`, aggregate stop-loss risk `₹47,094.44`, threshold check `PS9REB_8244B49A1E` (`should_rebalance=False`).
5. **Fresh Cash Rebalance Simulation (`PS9REB_CCBE384E4F`, `risk_parity`)**: `10` buy proposals capped strictly at `29.67%` one-way turnover (`<= 30%`), `paper_execution_performed=False`, `post_rebalance_cash_inr=₹405,587.02`.
6. **1-Year Multi-Allocator Research (`PS9RES_5545725600`, `2025-11-01..2026-11-06`)**: All 6 allocators executed with `0` fallbacks and `0` infeasible rebalances against Equal Weight (`-3.59%`, Max DD `9.90%`, vs `^NSEI -2.85%`); all other methods trailed Equal Weight slightly (`-0.02%` to `-2.23%`), reported honestly.
7. **Walk-Forward (`PS9WF_45EDAC5C06`) & Untouched Holdout (`2026-10-08..2026-11-06`)**: Rolling OOS folds + untouched holdout evaluated once (`+6.76%` to `+7.50%` across allocators in holdout).
8. **Robustness (`PS9ROB_54B91FCC42`)**: Evaluated 16 combinations (`4` scenarios × `4` allocators) with `0` solver fallbacks.
9. **Protected DB Verification**: BEFORE and AFTER counts identical across PS-02 (`10`), PS-03 (`paper_nifty50_default` `₹1,000,000.00`, `0` orders), PS-05 (`1` snapshot), PS-06 (`0` journal), PS-07 (`19` experiments), and PS-08A (`2/1/1/2/1`).

