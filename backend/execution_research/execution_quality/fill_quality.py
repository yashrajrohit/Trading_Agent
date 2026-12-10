"""
Fill Quality, Order Lifecycle & Latency Analyzer (PS-10 Phase 6).
Strictly preserves PS-06 reuse and separates simulated latency from UNAVAILABLE exchange latency.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from backend.execution_research.enums import EvidenceSourceType
from backend.execution_research.schemas import FillQualityReport, NormalizedExecutionOrder


class FillQualityAnalyzer:
    """Computes FillRatio = FilledQuantity / RequestedQuantity and order-state breakdowns."""

    @staticmethod
    def analyze(
        orders: List[NormalizedExecutionOrder],
        ps06_reused_metrics: Optional[Dict[str, Any]] = None,
    ) -> FillQualityReport:
        tot = len(orders)
        if tot == 0:
            return FillQualityReport(
                analysis_id=f"PS10FQ_{uuid.uuid4().hex[:10].upper()}",
                ps06_reused_metrics=ps06_reused_metrics or {},
                provenance=EvidenceSourceType.UNAVAILABLE,
                notes=["No orders available in scope to compute fill quality."],
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        filled = sum(1 for o in orders if o.order_status == "FILLED")
        partial = sum(1 for o in orders if o.order_status == "PARTIALLY_FILLED" or (0 < o.filled_quantity < o.requested_quantity))
        unfilled = sum(1 for o in orders if o.filled_quantity == 0)
        cancelled = sum(1 for o in orders if o.order_status == "CANCELLED")
        rejected = sum(1 for o in orders if "REJECTED" in o.order_status)
        expired = sum(1 for o in orders if o.order_status == "EXPIRED")

        req_sum = sum(max(0, o.requested_quantity) for o in orders)
        fill_sum = sum(max(0, o.filled_quantity) for o in orders)
        mean_ratio = round(fill_sum / req_sum, 4) if req_sum > 0 else None

        fills_per_ord = round(sum(len(o.fills) for o in orders) / tot, 3)
        latencies = [float(o.simulated_latency_ms) for o in orders if o.simulated_latency_ms is not None]
        mean_lat = round(sum(latencies) / len(latencies), 2) if latencies else None

        provs = {o.provenance for o in orders}
        prov = next(iter(provs)) if len(provs) == 1 else EvidenceSourceType.SIMULATED

        return FillQualityReport(
            analysis_id=f"PS10FQ_{uuid.uuid4().hex[:10].upper()}",
            total_orders=tot,
            filled_orders=filled,
            partially_filled_orders=partial,
            unfilled_orders=unfilled,
            cancelled_orders=cancelled,
            rejected_orders=rejected,
            expired_orders=expired,
            mean_fill_ratio=mean_ratio,
            partial_fill_frequency_pct=round(100.0 * partial / tot, 2),
            cancellation_rate_pct=round(100.0 * cancelled / tot, 2),
            rejection_rate_pct=round(100.0 * rejected / tot, 2),
            expiration_rate_pct=round(100.0 * expired / tot, 2),
            mean_fills_per_order=fills_per_ord,
            completion_rate_pct=round(100.0 * (filled + partial) / tot, 2),
            mean_simulated_latency_ms=mean_lat,
            real_exchange_latency_status=EvidenceSourceType.UNAVAILABLE,
            ps06_reused_metrics=ps06_reused_metrics or {},
            provenance=prov,
            notes=[
                "Real exchange matching-engine latency is UNAVAILABLE; simulated_latency_ms measures MockBroker deterministic latency only."
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

