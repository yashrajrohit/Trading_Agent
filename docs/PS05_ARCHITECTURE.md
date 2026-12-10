# PS-05 — System Architecture & Integration Contracts

## 1. Data Flow
```
PS-03 Storage (Read-Only)             PS-04 Storage / Feed (Read-Only)
  PaperAccount / Position / Order       ForwardMarketObservationRecord
  PaperFill / PaperTransaction          MarketFeedService / NormalizedQuote
              \                                   /
               v                                 v
      PortfolioStateService              ValuationService
               \                                 /
                +-------> PositionMonitor <-----+
                                 |
          +----------------------+----------------------+
          v                      v                      v
      PnLService          ExposureAnalyzer        DrawdownMonitor
          |                      |                      |
          |               ConcentrationAnalyzer         |
          v                      |                      v
   ReconciliationMonitor <-------+----------> RiskUtilizationMonitor
          \                      |                      /
           +-------------> AlertService <--------------+
                                 |
                                 v
                          SnapshotService
                        (portfolio_snapshots + portfolio_metrics)
                                 |
                                 v
             PortfolioAnalytics & PortfolioReportGenerator
```

## 2. Package Layout (`backend/portfolio_monitoring/`)
- `config.py`: `PortfolioMonitoringConfig`, `ValuationConfig`, `ConcentrationConfig`, `DrawdownThresholdsConfig`, `AlertConfig`, `SnapshotConfig` with startup cross-field validation and `compute_hash()`.
- `schemas.py`: Strict Pydantic v2 contracts (`ValuationStatus`, `PositionMonitorStatus`, `RiskLevel`, `AlertCategory`, `AlertSeverity`, `AlertStatus`, `ReconciliationStatus`, `MonitoredPosition`, `PortfolioStateView`, `PortfolioValuationSummary`, `PnLSummary`, `ExposureSummary`, `ConcentrationReport`, `DrawdownStatus`, `RiskUtilizationReport`, `PortfolioSnapshotModel`, `PortfolioAlertModel`, `ReconciliationCheckResult`, `PortfolioMonitoringResult`).
- `repositories/monitoring_repository.py`: `PortfolioMonitoringRepository` — batched transactional SQLite persistence strictly for PS-05 tables.
- `services/portfolio_state_service.py`: `PortfolioStateService` — read-only observer of PS-03 ledgers + batched `Stock.sector` lookup (`"UNKNOWN"` if missing; never guesses).
- `services/valuation_service.py`: `ValuationService` — PS-04 mark resolution with no-look-ahead (`event_timestamp <= as_of`), NSE session-aware freshness rules, and strict missing-price safety.
- `services/position_monitor.py`: `PositionMonitor` — position valuation, unrealized P&L, holding duration, sector/strategy attribution, and stop-loss distance.
- `services/pnl_service.py`: `PnLService` — PS-03 accounting invariant check (`cash + market_value == initial_capital + realized_pnl + unrealized_pnl` within `accounting_tolerance_inr`).
- `services/exposure_analyzer.py` & `concentration_analyzer.py`: Stock, sector, strategy, cash share, and 0–10,000 HHI calculations.
- `services/drawdown_monitor.py`: Peak equity, current drawdown, historical max drawdown, recovery %, and time under water from chronological snapshots.
- `services/risk_utilization_monitor.py`: Passive observer of PS-02 `RiskConfig` profile limits (`CONSERVATIVE`, `BALANCED`, `AGGRESSIVE`).
- `services/reconciliation_monitor.py`: In-memory read-only runner wrapping PS-03 `AccountReconciler`.
- `services/alert_service.py`: 7-category alert engine with deduplication keys, cooldowns, escalation, ack/resolve lifecycle, and auto-resolution.
- `services/snapshot_service.py` & `analytics_service.py` & `reporting/portfolio_report.py`: Immutable snapshotting, snapshot delta comparison, non-look-ahead attribution, and atomic JSON/Markdown/CSV exports under `data/portfolio_monitoring/<account_id>/`.

## 3. Future Web API Integration Note
The repository currently contains no web framework (`fastapi`/`uvicorn` are not in `requirements.txt`). When a REST API layer is introduced later, `PortfolioMonitoringService` methods (`get_portfolio_status`, `get_positions`, `get_exposure`, `get_risk_utilization`, `get_drawdown_status`, `create_snapshot`, `get_snapshot_history`, `get_alerts`, `acknowledge_alert`, `resolve_alert`, `run_reconciliation`, `generate_portfolio_report`) map 1:1 to JSON-serializable FastAPI endpoints using `.model_dump(mode="json")`.

