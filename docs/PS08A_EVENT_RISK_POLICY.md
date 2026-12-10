# PS-08A Versioned Event-Risk Policies

All PS-08A policies are **research-only entry gates** evaluated via `PointInTimeEventFilter` against `BacktestService.run_backtest(..., save=False, entry_gate=...)`. Production strategies (PS-02) and paper trading accounts (PS-03) remain untouched (`enable_production_suppression = False`).

## Built-in Policies (`backend/event_risk_research/policies/policy_registry.py`)

| Policy ID | Name | Target Event Categories | Min Importance | Lookback Window (Cal Days / Post Sessions) | Sentiment Constraint |
|---|---|---|---|---|---|
| `POL_A_CONTROL_NONE` | Baseline Control (No Event Filter) | None (passthrough) | `0.0` | `1d / 0 sessions` | None |
| `POL_B_EARNINGS_WINDOW` | Earnings & Results Window Restriction | `RESULTS_ANNOUNCEMENT`, `EARNINGS_BEAT`, `EARNINGS_MISS`, `EARNINGS_CALL`, `GUIDANCE_CHANGE` | `40.0` | `4d / 2 sessions` | Any |
| `POL_C_REGULATORY_RISK` | High-Materiality Regulatory & Legal Restriction | `REGULATORY_PENALTY`, `INVESTIGATION`, `LEGAL_DISPUTE`, `INSOLVENCY`, `DEFAULT`, `ORDER_CANCELLATION` | `65.0` | `7d / 3 sessions` | Any |
| `POL_D_HIGH_IMPORTANCE` | High Materiality Threshold (>= 80) | Any classified event | `80.0` | `4d / 2 sessions` | Any |
| `POL_E_NEGATIVE_SENTIMENT` | Negative High-Confidence Disclosure Filter | Any classified event | `50.0` | `4d / 2 sessions` | `NEGATIVE` |
| `POL_F_COMBINED_RISK` | Combined Earnings + Regulatory High-Materiality Filter | `RESULTS_ANNOUNCEMENT`, `EARNINGS_BEAT`, `EARNINGS_MISS`, `REGULATORY_PENALTY`, `INVESTIGATION`, `INSOLVENCY`, `DEFAULT`, `ORDER_CANCELLATION` | `65.0` | `5d / 2 sessions` | Any |

## Common Policy Safety Controls
- **Minimum Confidence Guards**: `min_entity_confidence = 0.80`, `min_classification_confidence = 0.60`.
- **Timestamp Quality Requirement**: Only `TimestampQuality.HIGH` and `TimestampQuality.MEDIUM` qualify (`MISSING` / unverified records trigger `ALLOW_WITH_WARNING` unless overridden).
- **Unknown & Missing Event Handling**: Configurable via `missing_data_behavior` and `unknown_event_behavior` (both default `ALLOW_WITH_WARNING`).
- **Versioning**: Every policy computes a canonical 16-char SHA-256 `config_hash` stored in `event_risk_policies`.

