# PS-09 No-Look-Ahead Guarantees & Verification

## Enforced Temporal Invariants
1. **Covariance & Volatility**: `PortfolioRiskEstimator.build_return_matrix()` truncates all historical closes to `date <= estimation_date`.
2. **Expected Returns**: Trailing Mean-Variance expected return estimator only accesses closes `<= estimation_date`.
3. **Metadata Honesty**: Authoritative `Stock.sector` (`None` across 56 stocks) is never backfilled or fabricated from future classifications.
4. **Event Risk (`PS-08A`)**: Optional PS-08A candidate tagging delegates strictly to `PointInTimeEventFilter` enforcing `event.available_at_utc <= decision_timestamp_utc`.
5. **Next-Session Execution**: Portfolio research rebalances computed post-close on `cur_dt` execute at the **next** trading session (`next_dt`) open price.
6. **Ranking & Walk-Forward**: Candidate scores, walk-forward estimation, and untouched holdout partitions strictly prevent future information contamination (verified across 7 dedicated test assertions in `tests/test_portfolio_no_lookahead_research_and_safety.py`).

