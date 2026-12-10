# PS-07 — Strategy Research, Robustness & Walk-Forward Validation Engine

## 1. Purpose & Scientific Philosophy
PS-07 transforms the PS-02/03/04/05/06 NIFTY 50 quantitative paper-trading platform into a reproducible empirical research and falsification laboratory. Its explicit goal is **not** to curve-fit historical data until backtests look profitable, but to determine rigorously whether candidate strategies exhibit genuine, cost-resilient out-of-sample expectancy—and to document negative findings, parameter fragility, and sample-size limits without suppression.

## 2. Core Guarantees
1. **Strategy Version Immutability**: Every researched candidate config (`StrategyConfig` + execution/risk/indicator/universe hashes) is persisted as an immutable `StrategyResearchVersion` record (`VER_<strategy>_<hash>`).
2. **PS-02 Isolation (`save=False`)**: All research evaluations invoke `BacktestService.run_backtest(..., save=False, generate_report=False)` so baseline/optimization/walk-forward runs never pollute PS-02 `backtest_runs`.
3. **Chronological Leak-Free Splits**: Parameter optimization operates strictly on `TRAIN` + `VALIDATION`; unseen `TEST` / `OUT_OF_SAMPLE` windows run only once with frozen selected parameters and detect repeated evaluation as `is_contaminated=True`.
4. **Honest Survivorship & Data Reporting**: Historical membership availability is verified via `ResearchDataValidator` & `HistoricalUniverseProvider`; fallback to current NIFTY 50 composition sets `is_survivorship_bias_free=False` (`ELIGIBLE_WITH_LIMITATIONS`).
5. **Account-Isolated Forward Validation**: Qualifying strategies only advance to isolated `PAPER_TRIAL` accounts (default `SIGNAL_ONLY`) after explicit `manual_review_approved=True`. No automated live real-money routing exists.

## 3. Quick CLI Usage
```bash
python main.py --task research-strategy-registry
python main.py --task research-register-strategy --strategy trend_following
python main.py --task research-baseline --strategy trend_following --start-date 2024-01-01 --end-date 2026-10-31
python main.py --task research-parameter-search --experiment <EXP_ID> --method random --budget 6 --seed 42
python main.py --task research-walk-forward --experiment <EXP_ID> --budget 4
python main.py --task research-out-of-sample --experiment <EXP_ID>
python main.py --task research-robustness --experiment <EXP_ID>
python main.py --task research-cost-sensitivity --experiment <EXP_ID>
python main.py --task research-regime-analysis --experiment <EXP_ID>
python main.py --task research-compare-strategies --start-date 2024-01-01 --end-date 2026-10-31
python main.py --task research-statistical-validation --experiment <EXP_ID> --seed 42
python main.py --task research-promotion-review --experiment <EXP_ID>
python main.py --task research-paper-trial-status --trial-id <TRIAL_ID>
python main.py --task research-report --experiment <EXP_ID> --output-format markdown
```

Standalone runner:
```bash
python scripts/run_strategy_research.py --strategy trend_following --start-date 2025-01-01 --end-date 2026-10-31
```

