# PS-11 Adaptive Allocation Robustness Report
- Robustness ID: `PS11ROB_FC8F074E06` | Span: `2026-01-01..2026-10-30` | Seed: `42`
- Survived Stress Count: `0/8` | Conclusion: **`EQUAL_WEIGHT_SUPERIOR`**

| Scenario | Category | Equal Weight Net % | Adaptive Net % | Diff % |
|---|---|---:|---:|---:|
| `cost_1.5x_tx` | `COST` | -3.20% | -3.17% | +0.03% |
| `cost_2.0x_tx` | `COST` | -3.21% | -3.20% | +0.01% |
| `slippage_30bps_stress` | `SLIPPAGE` | -3.23% | -3.23% | +0.00% |
| `high_turnover_penalty` | `TURNOVER` | -3.21% | -3.24% | -0.03% |
| `tight_liquidity_cap` | `LIQUIDITY` | -3.21% | -3.16% | +0.05% |
| `remove_strategy_breakout` | `UNIVERSE_REDUCTION` | -3.00% | -2.91% | +0.09% |
| `seeded_weight_perturbation_seed_42` | `PERTURBATION` | -3.20% | -3.14% | +0.06% |
| `delayed_regime_10_sessions` | `REGIME_LAG` | -3.20% | -3.18% | +0.02% |
