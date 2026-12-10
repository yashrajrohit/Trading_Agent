# PS-12 Unified Experiment Tracking & Comparison

**Route**: `Experiments Registry` | **APIs**: `GET /api/dashboard/experiments`, `GET /api/dashboard/experiments/compare?exp_a=...&exp_b=...`

Aggregates reproducible experiments across `PS02_BACKTEST`, `PS07_STRATEGY_RESEARCH`, `PS08A_EVENT_RISK`, `PS09_PORTFOLIO`, `PS10_EXECUTION`, and `PS11_INTELLIGENCE`, normalizing dates (`ISO-8601`) and preserving `config_hash` + `strategy_id`.

### Compatibility Guard (`compare_experiments`)
Compares two experiments side-by-side and emits explicit `incompatibility_warnings` when:
- Subsystems differ (`DIFFERENT_SUBSYSTEMS`)
- Evaluation date ranges do not align (`DATE_MISMATCH`)
- Capital or cost metadata differ (`CAPITAL_OR_COST_METADATA_DIFFERENT`)

