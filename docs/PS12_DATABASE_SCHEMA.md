# PS-12 Operational Database Schema

PS-12 never mutates any PS-02 through PS-11 table. All dashboard operational telemetry lives in 6 additive SQLite tables defined in [`backend/database/models.py`](file:///C:/TRADING%20AGENT/backend/database/models.py):

| Table Name | SQLAlchemy Model | Purpose |
| :--- | :--- | :--- |
| `dashboard_health_snapshots` | `DashboardHealthSnapshotRecord` | Point-in-time platform health snapshot counts (`healthy`, `degraded`, `stale`, `error`, `db_size_bytes`) |
| `dashboard_subsystem_health` | `DashboardSubsystemHealthRecord` | Per-subsystem status & diagnostic JSON per probe |
| `dashboard_data_freshness` | `DashboardDataFreshnessRecord` | EOD, PS-04 feed, and PS-08 news freshness status & lag age |
| `dashboard_operational_events` | `DashboardOperationalEventRecord` | Operational dashboard lifecycle notices |
| `dashboard_cache_metadata` | `DashboardCacheMetadataRecord` | Cache TTL & refresh metadata tracking |
| `dashboard_audit_events` | `DashboardAuditEventRecord` | HTTP API request audit trail (`request_id`, `endpoint`, `status_code`, `created_at_utc`) |

