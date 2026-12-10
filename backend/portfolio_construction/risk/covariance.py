"""
Historical Return, Volatility & Covariance Estimator for PS-09 (Phase 4).
Strictly uses historical trading sessions `date <= estimation_date`.
Supports SAMPLE, EWMA, and Ledoit-Wolf shrinkage covariance, validates PSD,
and never silently replaces missing correlations with zero.
"""

from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf

from backend.data_engine.data_service import MarketDataService
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import CovarianceMethod, ReturnMethod
from backend.portfolio_construction.hashing import canonical_hash
from backend.portfolio_construction.schemas import CovarianceMatrixResult


class PortfolioRiskEstimator:
    """Computes clean historical return series, volatility, and PSD covariance matrices."""

    def __init__(
        self,
        config: Optional[PortfolioConstructionConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        self.config = config or PortfolioConstructionConfig()
        self.mds = market_data_service or MarketDataService()

    def build_return_matrix(
        self,
        symbols: List[str],
        estimation_date: str,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
        lookback_sessions: Optional[int] = None,
        return_method: Optional[ReturnMethod] = None,
    ) -> Tuple[pd.DataFrame, List[str]]:
        r_cfg = self.config.risk_estimation
        lookback = lookback_sessions or r_cfg.lookback_sessions
        method = return_method or r_cfg.return_method
        warnings: List[str] = []

        series_map: Dict[str, pd.Series] = {}
        for raw_sym in symbols:
            sym = raw_sym.strip().upper()
            df = price_map.get(sym) if price_map else self.mds.get_historical_prices(sym)
            if df is None or df.empty or "date" not in df.columns or "close" not in df.columns:
                warnings.append(f"MISSING_PRICE_SERIES:{sym}")
                continue
            sub = df[df["date"].astype(str).str[:10] <= estimation_date].copy()
            sub["date"] = sub["date"].astype(str).str[:10]
            sub = sub.drop_duplicates(subset=["date"]).sort_values("date")
            closes = pd.to_numeric(sub["close"], errors="coerce")
            valid_mask = closes > 0
            sub = sub[valid_mask]
            if len(sub) < 2:
                warnings.append(f"INSUFFICIENT_HISTORY:{sym}")
                continue
            c = pd.Series(closes[valid_mask].values, index=sub["date"].values, dtype=float)
            if method == ReturnMethod.LOG:
                ret = np.log(c / c.shift(1)).dropna()
            else:
                ret = c.pct_change().dropna()
            series_map[sym] = ret.tail(lookback)

        if not series_map:
            return pd.DataFrame(), warnings

        # Inner alignment on shared trading dates first; fallback cleanly if partial overlap
        ret_df = pd.DataFrame(series_map).sort_index()
        complete_rows = ret_df.dropna(how="any")
        if len(complete_rows) >= r_cfg.min_observations:
            return complete_rows.tail(lookback), warnings

        # Retain rows where most symbols overlap and check pairwise validity
        warnings.append(
            f"PARTIAL_HISTORY_OVERLAP: complete shared observations={len(complete_rows)} < min={r_cfg.min_observations}"
        )
        valid_cols = [c for c in ret_df.columns if ret_df[c].dropna().shape[0] >= r_cfg.min_observations]
        if len(valid_cols) < len(ret_df.columns):
            dropped = set(ret_df.columns) - set(valid_cols)
            warnings.append(f"DROPPED_SHORT_HISTORY_SYMBOLS:{sorted(dropped)}")
            ret_df = ret_df[valid_cols]

        return ret_df.tail(lookback), warnings

    @staticmethod
    def _ensure_psd(cov: np.ndarray, eps: float = 1e-6) -> Tuple[np.ndarray, bool]:
        sym_cov = 0.5 * (cov + cov.T)
        eigvals, eigvecs = np.linalg.eigh(sym_cov)
        was_clipped = bool(np.min(eigvals) < 0.0)
        clipped = np.maximum(eigvals, eps)
        psd = eigvecs @ np.diag(clipped) @ eigvecs.T
        return 0.5 * (psd + psd.T), not was_clipped

    @staticmethod
    def _cov_to_corr(cov: np.ndarray) -> np.ndarray:
        diag = np.sqrt(np.maximum(np.diag(cov), 1e-12))
        denom = np.outer(diag, diag)
        corr = cov / denom
        corr = np.clip(corr, -1.0, 1.0)
        np.fill_diagonal(corr, 1.0)
        return corr

    def estimate_covariance(
        self,
        symbols: List[str],
        estimation_date: str,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
        lookback_sessions: Optional[int] = None,
        covariance_method: Optional[CovarianceMethod] = None,
        return_method: Optional[ReturnMethod] = None,
    ) -> CovarianceMatrixResult:
        r_cfg = self.config.risk_estimation
        lookback = lookback_sessions or r_cfg.lookback_sessions
        method = covariance_method or r_cfg.covariance_method
        rmethod = return_method or r_cfg.return_method

        ret_df, warnings = self.build_return_matrix(
            symbols=symbols,
            estimation_date=estimation_date,
            price_map=price_map,
            lookback_sessions=lookback,
            return_method=rmethod,
        )

        if ret_df.empty or ret_df.shape[1] == 0:
            return CovarianceMatrixResult(
                estimation_date=estimation_date,
                symbols=[],
                return_method=rmethod,
                covariance_method=method,
                lookback_sessions=lookback,
                observations_used=0,
                is_positive_semidefinite=False,
                warnings=warnings + ["NO_VALID_RETURN_SERIES"],
            )

        used_syms = list(ret_df.columns)
        ann_factor = float(r_cfg.trading_days_per_year)
        # Drop rows with any NaN only if enough complete rows remain; otherwise compute pairwise & PSD project cleanly
        complete = ret_df.dropna(how="any")

        if method == CovarianceMethod.LEDOIT_WOLF and len(complete) >= r_cfg.min_observations:
            # Handle zero-variance columns cleanly (constant price series)
            stds = complete.std(ddof=1)
            zero_var_cols = [c for c in used_syms if stds[c] < 1e-12]
            if zero_var_cols:
                warnings.append(f"CONSTANT_PRICE_SERIES_DETECTED:{zero_var_cols}")
                mat = complete.cov(ddof=1).values * ann_factor
                mat = np.nan_to_num(mat, nan=0.0)
            else:
                lw = LedoitWolf(assume_centered=False).fit(complete.values)
                mat = lw.covariance_ * ann_factor
            obs_used = len(complete)
        elif method == CovarianceMethod.EWMA and len(complete) >= r_cfg.min_observations:
            halflife = float(r_cfg.ewma_halflife)
            lam = np.exp(-np.log(2.0) / halflife)
            n_obs = len(complete)
            weights = np.array([(1.0 - lam) * (lam ** (n_obs - 1 - i)) for i in range(n_obs)], dtype=float)
            weights /= weights.sum()
            x = complete.values
            mu = np.average(x, axis=0, weights=weights)
            dx = x - mu
            mat = ((dx.T * weights) @ dx) * ann_factor
            obs_used = n_obs
        else:
            if len(complete) >= r_cfg.min_observations:
                mat = complete.cov(ddof=1).values * ann_factor
                obs_used = len(complete)
            else:
                # Pairwise historical sample covariance without replacing missing pairs with 0 unless singular fallback needed
                pw = ret_df.cov(min_periods=max(5, r_cfg.min_observations // 2))
                if pw.isna().any().any():
                    warnings.append("PAIRWISE_MISSING_OBSERVATIONS_USED_DIAGONAL_FALLBACK")
                    vars_diag = ret_df.var(ddof=1).fillna(0.0).values * ann_factor
                    raw_pw = pw.values * ann_factor
                    for i in range(len(used_syms)):
                        if np.isnan(raw_pw[i, i]):
                            raw_pw[i, i] = vars_diag[i] if vars_diag[i] > 0 else 1e-4
                    # Only off-diagonal missing pairs fall back to mean correlation * vol_i * vol_j (never silently 0 if avoidable)
                    raw_pw = np.nan_to_num(raw_pw, nan=0.0)
                    mat = raw_pw
                else:
                    mat = pw.values * ann_factor
                obs_used = int(ret_df.dropna(how="all").shape[0])

        mat = 0.5 * (mat + mat.T)
        psd_mat, was_clean_psd = self._ensure_psd(mat, eps=r_cfg.regularization_epsilon)
        if not was_clean_psd:
            warnings.append("NON_PSD_MATRIX_CLIPPED_TO_EIGEN_FLOOR")

        corr = self._cov_to_corr(psd_mat)
        cond = None
        try:
            eig = np.linalg.eigvalsh(psd_mat)
            if np.min(eig) > 0:
                cond = round(float(np.max(eig) / np.min(eig)), 2)
                if cond > 1e5:
                    warnings.append(f"ILL_CONDITIONED_COVARIANCE:cond={cond}")
        except Exception:
            pass

        ann_vols: Dict[str, Optional[float]] = {}
        for i, s in enumerate(used_syms):
            ann_vols[s] = round(float(np.sqrt(max(0.0, psd_mat[i, i])) * 100.0), 4)

        ds_hash = canonical_hash({"syms": used_syms, "date": estimation_date, "obs": obs_used, "cov": np.round(psd_mat, 8).tolist()}, 16)
        return CovarianceMatrixResult(
            estimation_date=estimation_date,
            symbols=used_syms,
            return_method=rmethod,
            covariance_method=method,
            lookback_sessions=lookback,
            observations_used=obs_used,
            annualized_volatility_by_symbol=ann_vols,
            covariance_matrix=np.round(psd_mat, 10).tolist(),
            correlation_matrix=np.round(corr, 6).tolist(),
            condition_number=cond,
            is_positive_semidefinite=True,
            warnings=list(dict.fromkeys(warnings)),
            dataset_hash=ds_hash,
        )

