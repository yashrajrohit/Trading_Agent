# PS-07 Promotion Gates & Isolated Paper Trials

## 1. Multi-Gate Promotion Workflow
[`StrategyPromotionService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/promotion_service.py) evaluates 5 hard gate domains configured in [`PromotionCriteria`](file:///C:/TRADING%20AGENT/backend/strategy_research/config.py#L41-L52):
1. **Data Eligibility (`data_eligible`)**: Experiment must not be `INELIGIBLE`.
2. **Walk-Forward (`walk_forward_present`, `walk_forward_consistency`)**: Non-zero completed folds and negative fold fraction $\le$ `max_wf_negative_fold_fraction` (`0.50`).
3. **Out-of-Sample (`oos_present`, `oos_uncontaminated`, `oos_min_trades`, `oos_positive_expectancy`, `oos_drawdown_limit`)**: Clean unseen evaluation, $n \ge 15$ (`min_oos_trades`), expectancy $> 0$, drawdown $\le 20\%$.
4. **Robustness (`robustness_present`, `robustness_not_fragile`)**: Rejects `PARAMETER_FRAGILE`, `COST_FRAGILE`, `REGIME_FRAGILE`, and `INSUFFICIENT_EVIDENCE`.
5. **Statistical Validation (`statistical_present`, `statistical_non_negative`)**: Blocks `INSUFFICIENT_SAMPLE` and `NEGATIVE_EXPECTANCY`.

Candidates failing any gate receive `RESEARCH_ONLY`, `INSUFFICIENT_EVIDENCE`, or `ROBUSTNESS_REVIEW_REQUIRED` and stay logged in the research database. Passing candidates reach `PAPER_TRIAL_ELIGIBLE` **with `manual_review_approved = False`**, requiring explicit sign-off via `review_promotion(..., approve=True, reviewer=...)`.

## 2. Isolated Forward Paper Trials (PS-03 + PS-04 + PS-05 + PS-06)
Once approved, [`PaperTrialService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/paper_trial_service.py) provisions:
- A dedicated `AccountType.STRATEGY_ISOLATED` paper account via PS-03 [`MockBroker`](file:///C:/TRADING%20AGENT/backend/paper_trading/broker/mock_broker.py) (`default_initial_capital = ₹1,000,000.00`), strictly separate from `paper_nifty50_default`.
- Default execution mode `SIGNAL_ONLY` (promoting to `AUTOMATED_PAPER` requires explicit `confirm_automated=True`).
- Config-hash verification against the promoted `StrategyResearchVersion`.

## 3. Historical vs. Forward Discrepancy Classification
`evaluate_trial()` performs read-only monitoring via PS-04 `ForwardDataRecorder`, PS-05 `PortfolioMonitoringService`, and PS-06 `TradeJournalService`, assigning:
- `INSUFFICIENT_FORWARD_SAMPLE` (`< 10` completed trades — never extrapolates from small forward counts)
- `DATA_QUALITY_ISSUE` (stale valuations or >5 PS-04 incidents)
- `EXECUTION_DEGRADATION` (observed slippage `> 15.0 bps`)
- `MODEL_MISMATCH` (forward expectancy negative vs. positive historical reference)
- `EXPECTED_VARIATION` (within historical tolerance)

