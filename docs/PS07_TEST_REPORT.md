# PS-07 Test & Real-Data Verification Report

## 1. Automated Unit & Offline Integration Suite
Command executed after final code edit (`warmup_period=200` alignment across PS-07 services):
```bash
python -m pytest tests/ -v -m "not integration"
```
Result: **136 passed, 4 deselected (live external integration marker) in 28.78s** — **0 failed**.

### Dedicated PS-07 Test Modules (4/4 Passed)
- [`tests/test_strategy_research_registry_and_validation.py`](file:///C:/TRADING%20AGENT/tests/test_strategy_research_registry_and_validation.py):
  - `test_strategy_registry_immutability_and_comparison` — PASSED
  - `test_data_manifest_survivorship_and_ineligible_dataset` — PASSED
  - `test_search_validation_statistical_bootstrap_promotion_and_paper_trial` — PASSED
- [`tests/test_strategy_research_walkforward_and_integration.py`](file:///C:/TRADING%20AGENT/tests/test_strategy_research_walkforward_and_integration.py):
  - `test_walk_forward_leak_free_oos_contamination_robustness_and_isolation` — PASSED (verifies rejected candidate parameters never touch unseen `_TEST` windows, every fold's train/validation run finishes strictly `< test_start`, repeated OOS runs trigger `is_contaminated=True`, and pre-existing `paper_accounts` / `backtest_runs` stay isolated).

---

## 2. End-to-End Smoke Tests (Real Stored NIFTY 50 Data, A–G)
Protected state snapshot **BEFORE** and **AFTER** all smoke tests confirmed zero side effects:
- `BacktestRunRecord` count: `10` -> `10` (unchanged; PS-07 runs execute with `save=False`).
- `PaperAccountRecord` count: `1` -> `1` (`PACC_papernif_6575AC`, `paper_nifty50_default`, `current_cash = ₹1,000,000.00`, `0` orders).

| Smoke Test | Target / Scope | Observed Result |
|---|---|---|
| **CLI Registry Check** | `python main.py --task research-strategy-registry` | 5 built-in strategy versions loaded with hashes & `StrategyConfig` snapshots |
| **CLI 4-Month Baseline** | `EXP_BASE_TREND__E1D2F3FD_14B8` (`2026-07-01..2026-10-31`) | `ELIGIBLE_WITH_LIMITATIONS` (`is_survivorship_bias_free=False`); `32` trades (`7` W / `25` L, `21.88%`); Net P&L `₹-28,108.20` (`-2.81%`), Costs+Slippage `₹8,259.29`, MaxDD `4.32%`, Sharpe `-2.195`, Benchmark `^NSEI` `-3.97%` |
| **A: Baseline (Active Span)** | `EXP_BASE_TREND__6B545739_C0A7` (`2026-07-01..2026-08-05`) | `24` trades (`10` W / `14` L, `41.67%`); Net P&L `₹+12,993.30` (`+1.30%`), Expectancy `₹541.39`, MaxDD `2.32%`, Sharpe `0.733`; warned `Small completed trade sample (n=24 < 30)` |
| **B: Search, Robustness & Regime** | `trend_following` (`2026-07-01..2026-08-14` search; `07-01..08-05` rob/regime) | Selected `{'trend_rsi_min': 50.0, 'trend_stop_atr_mult': 2.0}` (validation: `14` trades, `₹-5,415.96`); Robustness: `PARAMETER_FRAGILE` (`SLIPPAGE_0BPS`: `₹-1,382.52`, `SLIPPAGE_20BPS`: `₹-7,522.80`); Regime: `BULLISH` dominant (`100%` of trades), `regime_fragile=True` |
| **C: Rolling Walk-Forward & OOS** | `2026-05-15..2026-09-15` (2 folds) + OOS `2026-07-10..2026-08-18` | `2/2` folds completed (`0/2` profitable; Fold 1 test `20` trades `₹-10,270.64`; Fold 2 test `10` trades `₹-29,713.61`; aggregate `30` trades `₹-39,984.25`); Hold-out OOS `EXP_OUT__TREND__6BA7EAC8_86EC` (`is_contaminated=False`): `19` trades, `₹-21,546.97` (`-2.15%`), Expectancy `₹-1,134.05`, MaxDD `4.14%` |
| **D: Statistical & Comparison** | `STAT_BC4B89491E` (`seed=42`, 2000 bootstrap samples) + 3-strategy baseline compare | Classified `NEGATIVE_EXPECTANCY` (mean `₹-1,134.05`, IID 95% CI `[₹-3,071.77, ₹1,239.25]`, Circular Block 95% CI `[₹-3,370.91, ₹900.98]`, Wilson WR CI `[15.36%, 53.99%]`, warned `n=19 < 30`). Comparison `07-01..08-05`: `trend_following` `+1.30%` (`0.14`), `breakout` `-0.40%` (`-1.82`), `mean_reversion` `0` trades (`-5.0`) |
| **E: Promotion Gate** | `PROM_4D43044583` (`review_for_promotion`) | Rejected honestly as **`RESEARCH_ONLY`**: failed `walk_forward_consistency`, `oos_positive_expectancy`, `robustness_not_fragile`, `statistical_non_negative` |
| **F: Blocked Trial + Isolated Sandbox** | `launch_paper_trial` block + isolated SQLite `SIGNAL_ONLY` test | Rejected promotion raised `ValueError` cleanly; isolated sandbox created `PTRIAL_TREND__65D5F964` (`PACC_trialtre_D75090`, `mode=SIGNAL_ONLY`, `discrepancy=INSUFFICIENT_FORWARD_SAMPLE`, `equity=1000000.0`, `zero_unintended_orders=True`) |
| **G: Deterministic Repeat** | Re-run baseline (`2026-07-01..2026-08-05`) & `seed=42` bootstrap | `baseline_metrics_identical: True`, `bootstrap_intervals_identical: True`; `paper_nifty50_default` & `BacktestRunRecord` unchanged |
| **CLI Report Check** | `python main.py --task research-report --experiment EXP_OUT__TREND__6BA7EAC8_86EC --output-format markdown` | Exit code `0`; emitted experiment manifest, hashes, and `OOSRUN_D795AF3F66` summary |

