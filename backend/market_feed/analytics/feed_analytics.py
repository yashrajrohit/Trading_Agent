"""
Feed Availability, Freshness, Quality, and Provider Performance Analytics for PS-04.
Calculates availability strictly against open market poll windows (never counts market-closed hours as missing).
"""

import numpy as np
from typing import Dict, Any, List

from backend.market_feed.schemas.quote_schema import (
    NormalizedQuote,
    PollCycleSummary,
    ProviderHealthSnapshot,
)


class FeedAnalytics:
    """Computes quantitative market feed quality & availability statistics."""

    @staticmethod
    def analyze_poll_snapshots(snapshots: List[PollCycleSummary]) -> Dict[str, Any]:
        """Aggregate availability & quality across open-session poll snapshots (excludes 0-expected closed polls)."""
        active_polls = [s for s in snapshots if s.expected_count > 0]
        if not active_polls:
            return {
                "total_polls": len(snapshots),
                "open_market_polls": 0,
                "expected_observations": 0,
                "received_observations": 0,
                "missing_observations": 0,
                "availability_pct": None,
                "valid_pct": None,
                "stale_count": 0,
                "invalid_count": 0,
                "denominator_note": "Excludes market-closed sessions where expected_count == 0.",
            }

        exp = sum(s.expected_count for s in active_polls)
        rec = sum(s.received_count for s in active_polls)
        val = sum(s.valid_count for s in active_polls)
        warn = sum(s.warning_count for s in active_polls)
        stl = sum(s.stale_count for s in active_polls)
        inv = sum(s.invalid_count for s in active_polls)
        mis = sum(s.missing_count for s in active_polls)

        return {
            "total_polls": len(snapshots),
            "open_market_polls": len(active_polls),
            "expected_observations": exp,
            "received_observations": rec,
            "missing_observations": mis,
            "availability_pct": round((rec / exp) * 100.0, 2) if exp > 0 else None,
            "valid_or_warning_pct": round(((val + warn) / max(1, rec)) * 100.0, 2) if rec > 0 else None,
            "valid_count": val,
            "warning_count": warn,
            "stale_count": stl,
            "invalid_count": inv,
            "duplicates_skipped": sum(s.duplicates_skipped for s in active_polls),
            "out_of_order_dropped": sum(s.out_of_order_dropped for s in active_polls),
            "denominator_note": "Excludes market-closed sessions where expected_count == 0.",
        }

    @staticmethod
    def analyze_freshness(observations: List[NormalizedQuote]) -> Dict[str, Any]:
        if not observations:
            return {
                "count": 0,
                "mean_age_sec": None,
                "median_age_sec": None,
                "p95_age_sec": None,
                "max_age_sec": None,
                "stale_count": 0,
            }
        ages = np.array([float(o.freshness_seconds) for o in observations], dtype=float)
        return {
            "count": len(observations),
            "mean_age_sec": round(float(np.mean(ages)), 2),
            "median_age_sec": round(float(np.median(ages)), 2),
            "p95_age_sec": round(float(np.percentile(ages, 95)), 2),
            "max_age_sec": round(float(np.max(ages)), 2),
            "stale_count": sum(1 for o in observations if o.is_stale),
        }

    @staticmethod
    def compare_providers(health_snapshots: List[ProviderHealthSnapshot]) -> List[Dict[str, Any]]:
        rows = []
        for h in health_snapshots:
            tot = h.success_count + h.error_count
            succ_rate = round((h.success_count / tot) * 100.0, 2) if tot > 0 else None
            rows.append(
                {
                    "provider": h.provider_name,
                    "data_mode": h.data_mode.value,
                    "connected": h.connected,
                    "circuit_state": h.circuit_state,
                    "avg_latency_ms": h.avg_latency_ms,
                    "success_rate_pct": succ_rate,
                    "error_count": h.error_count,
                    "timeout_count": h.timeout_count,
                    "rate_limit_count": h.rate_limit_count,
                }
            )
        return rows

