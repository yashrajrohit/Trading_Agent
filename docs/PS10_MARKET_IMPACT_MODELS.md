# PS-10 Market Impact Models & Calibration Rules

## 1. Supported Theoretical Models
Implemented in [`MarketImpactEstimator`](file:///C:/TRADING AGENT/backend/execution_research/market_impact/impact_models.py#L18-L100) with explicit `EvidenceSourceType.MODEL_ESTIMATE` provenance:

1. **`FIXED_BPS`**: Constant impact `fixed_bps` (default `10.0 bps`).
2. **`LINEAR_PARTICIPATION`**: `impact_rate = linear_coeff * (Q / ADV)`, with default `linear_coeff = 0.10`.
3. **`VOLATILITY_ADJUSTED`**: `impact_rate = 0.5 * sigma_daily * (Q / ADV)`, returning `UNAVAILABLE` if daily volatility is missing or non-positive.
4. **`SQUARE_ROOT`** *(default)*:
   $$
   \text{Impact Rate} = Y \cdot \sigma_{\text{daily}} \cdot \sqrt{\frac{Q}{\text{ADV}}}
   $$
   with default `sqrt_y_coeff = 0.35` (`volatility_lookback_sessions = 20`).

---

## 2. Empirical Calibration Guardrail
[`MarketImpactEstimator.check_calibration_eligibility`](file:///C:/TRADING AGENT/backend/execution_research/market_impact/impact_models.py#L24-L25) enforces:
- `calibration_eligible = observed_paper_fills_count >= min_calibration_samples` (default `30`).
- Whenever fewer than `30` genuine observed paper fills exist (for instance, `0` fills while the paper account runs in `SIGNAL_ONLY` mode), the estimator flags `calibration_eligible = False` and attaches warning `"UNCALIBRATED_COEFFICIENTS: observed paper fills=<n> < 30; using conservative defaults."`.

