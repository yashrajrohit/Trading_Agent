# PS-10 Research-Only Execution Simulator

Implemented in [`ResearchExecutionSimulator`](file:///C:/TRADING AGENT/backend/execution_research/simulation/execution_simulator.py#L28-L100).

## 1. Strict Separation from PS-03 MockBroker
[`ResearchExecutionSimulator`](file:///C:/TRADING AGENT/backend/execution_research/simulation/execution_simulator.py#L28-L100) is an isolated counterfactual evaluator for research experiments. It reuses PS-02's deterministic [`SlippageModel`](file:///C:/TRADING AGENT/backend/backtesting/execution/slippage_model.py) and [`TransactionCostModel`](file:///C:/TRADING AGENT/backend/backtesting/execution/transaction_cost_model.py) mathematically without modifying any PS-03 `PaperAccountRecord`, `PaperOrderRecord`, or `PaperFillRecord` rows.

## 2. Safeguards & Participation Constraints
1. **Intraday Mode Gate**: Requesting `TWAP_STYLE` or `VWAP_STYLE` when `enable_true_vwap_twap = False` raises `UnsupportedMicrostructureModeError`.
2. **Invalid Order Guard**: Non-positive quantity or missing/non-positive reference price returns `rejected_by_policy = True` with `rejection_reason = "INVALID_QUANTITY_OR_PRICE"`.
3. **ADV Floor Gate**: Policies with `min_adv_value_inr > 0` reject symbols whose `(adv_shares or 0.0) * reference_price < policy.min_adv_value_inr`.
4. **Zero/Unavailable Volume Guard**: `unavailable_volume_behavior = "HOLD_ZERO_FILL"` refuses to fabricate fill volume when `adv_shares` is missing/zero.
5. **Partial Fills & Horizon**: Maximum fillable quantity on day 1 equals `floor(adv_shares * (max_participation_pct / 100.0))`, reporting `filled_quantity`, `unfilled_quantity`, `completion_ratio`, and `estimated_days_to_complete`.
6. **Determinism**: Uses `ExecutionSimulatorSettings.random_seed` (default `42`) recorded directly in `ExecutionSimulationOutput.assumptions`.

