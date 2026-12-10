# PS-09 Covariance, Correlation & Risk Contribution Engine (`backend/portfolio_construction/risk/`)

## 1. Return & Covariance Estimators (`PortfolioRiskEstimator`)
- **Return Series**: `SIMPLE` or `LOG` daily returns strictly sliced to `date <= estimation_date` over trading session windows (`lookback_sessions = 60`, `trading_days_per_year = 252`).
- **Covariance Models**:
  - `LEDOIT_WOLF` (default, using `sklearn.covariance.LedoitWolf` shrinkage when `observations >= min_observations`).
  - `EWMA` (exponentially weighted covariance, configurable `ewma_halflife = 21`).
  - `SAMPLE` (sample / pairwise historical covariance).
- **Numerical Guards**:
  - Zero-variance / constant-price series detected explicitly (`CONSTANT_PRICE_SERIES_DETECTED`) and handled without shrinkage crash.
  - Eigenvalue flooring guarantees symmetric positive semi-definite (PSD) $\Sigma$ (`is_positive_semidefinite = True`) and flags high condition numbers (`> 1e5`).
  - Missing correlations are never silently initialized to zero when complete/pairwise overlap is insufficient (`PARTIAL_HISTORY_OVERLAP` warning logged).

## 2. Correlation Warnings & Portfolio Risk Decomposition
- `CorrelationAnalyzer` flags pairs breaching `high_correlation_warning = 0.80` and `very_high_correlation_warning = 0.90`, extracts connected high-correlation clusters, and summarizes intra-industry correlations.
- `compute_risk_contributions()` evaluates:
  $$\sigma_p = \sqrt{w^T \Sigma w}, \quad MRC_i = \frac{(\Sigma w)_i}{\sigma_p}, \quad RC_i = w_i \cdot MRC_i$$
  plus Diversification Ratio $DR(w) = \frac{w^T \sigma}{\sigma_p}$ and Effective Number of Positions $N_{\text{eff}} = \frac{1}{\sum (w_i / \sum w_j)^2}$.

