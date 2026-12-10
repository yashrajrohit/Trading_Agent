import React, { useEffect, useState } from "react";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
  StatusBadge,
} from "../components/Common";
import { dashboardApi } from "../services/api";

export const ExperimentsPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [subsystem, setSubsystem] = useState("");
  const [expA, setExpA] = useState("");
  const [expB, setExpB] = useState("");
  const [cmpRes, setCmpRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = (sub?: string) => {
    setLoading(true);
    dashboardApi
      .experiments(sub || undefined)
      .then((r) => {
        setData(r.data);
        const items = r.data?.items || [];
        if (items.length >= 2 && !expA) {
          setExpA(items[0].experiment_id);
          setExpB(items[1].experiment_id);
        }
      })
      .catch((e) => setErr(e?.message || "Failed to load experiments"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const runCompare = () => {
    if (!expA || !expB) return;
    dashboardApi
      .compareExperiments(expA, expB)
      .then((r) => setCmpRes(r.data))
      .catch((e) => setCmpRes({ error: e?.message || "Compare failed" }));
  };

  if (loading && !data) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const items = data?.items || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Unified Experiments Registry & Compatibility Comparator</h1>
          <p className="page-sub">Tracks reproducibility metadata, config hashes, date spans, and subsystem compatibility.</p>
        </div>
        <select
          value={subsystem}
          onChange={(e) => {
            setSubsystem(e.target.value);
            load(e.target.value);
          }}
          style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "6px 10px", color: "#f1f5f9" }}
        >
          <option value="">All Subsystems</option>
          <option value="PS02_BACKTEST">PS02_BACKTEST</option>
          <option value="PS07_STRATEGY_RESEARCH">PS07_STRATEGY_RESEARCH</option>
          <option value="PS08A_EVENT_RISK">PS08A_EVENT_RISK</option>
          <option value="PS09_PORTFOLIO">PS09_PORTFOLIO</option>
          <option value="PS10_EXECUTION">PS10_EXECUTION</option>
          <option value="PS11_INTELLIGENCE">PS11_INTELLIGENCE</option>
        </select>
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Side-by-Side Compatibility Check</h3>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <input
            value={expA}
            onChange={(e) => setExpA(e.target.value)}
            placeholder="Experiment A ID"
            style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "6px 10px", color: "#f1f5f9", minWidth: 230 }}
          />
          <span className="text-muted">vs</span>
          <input
            value={expB}
            onChange={(e) => setExpB(e.target.value)}
            placeholder="Experiment B ID"
            style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "6px 10px", color: "#f1f5f9", minWidth: 230 }}
          />
          <button className="btn btn-primary" onClick={runCompare}>Compare Runs</button>
        </div>
        {cmpRes && (
          <div style={{ marginTop: 10 }}>
            {cmpRes.error ? (
              <div className="banner-warn">{cmpRes.error}</div>
            ) : (
              <div className={cmpRes.compatible ? "banner-info" : "banner-warn"}>
                <strong>Compatible: {cmpRes.compatible ? "YES" : "NO — Warnings Detected"}</strong>{" "}
                {cmpRes.incompatibility_warnings?.length > 0
                  ? `| ${cmpRes.incompatibility_warnings.join(" • ")}`
                  : "| Matching subsystem, date span, and metadata."}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <div className="table-wrap" style={{ maxHeight: 460 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Experiment ID</th>
                <th>Subsystem</th>
                <th>Type</th>
                <th>Strategy</th>
                <th>Span</th>
                <th>Config Hash</th>
                <th>Verdict / Conclusion</th>
              </tr>
            </thead>
            <tbody>
              {items.map((e: any) => (
                <tr key={e.experiment_id}>
                  <td className="mono" style={{ fontWeight: 600 }}>{e.experiment_id}</td>
                  <td><StatusBadge status="INFO" /> <span className="mono">{e.subsystem}</span></td>
                  <td>{e.experiment_type}</td>
                  <td>{e.strategy_id || "-"}</td>
                  <td className="mono text-muted">{e.start_date || "-"}..{e.end_date || "-"}</td>
                  <td className="mono text-muted">{e.config_hash || "-"}</td>
                  <td>{e.conclusion || e.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export const ReportsPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [selected, setSelected] = useState<any>(null);
  const [fmt, setFmt] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadList = (f?: string) => {
    setLoading(true);
    dashboardApi
      .reports(undefined, f || undefined)
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to list reports"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    loadList();
  }, []);

  const openReport = (id: string) => {
    dashboardApi
      .reportDetail(id)
      .then((r) => setSelected(r.data))
      .catch((e) => setSelected({ error: e?.message || "Failed to open report" }));
  };

  if (loading && !data) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const items = data?.items || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Generated Research Reports Explorer</h1>
          <p className="page-sub">Path-jailed strictly inside authorized `reports/` directory ({items.length} artifacts).</p>
        </div>
        <select
          value={fmt}
          onChange={(e) => {
            setFmt(e.target.value);
            loadList(e.target.value);
          }}
          style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "6px 10px", color: "#f1f5f9" }}
        >
          <option value="">All Formats (.md, .json, .csv)</option>
          <option value="md">Markdown (.md)</option>
          <option value="json">JSON (.json)</option>
          <option value="csv">CSV (.csv)</option>
        </select>
      </div>

      <div className="two-col">
        <div className="card">
          <div className="table-wrap" style={{ maxHeight: 520 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Subsystem</th>
                  <th>Filename</th>
                  <th>Fmt</th>
                  <th>Size</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r: any) => (
                  <tr
                    key={r.report_id}
                    onClick={() => openReport(r.report_id)}
                    style={{ cursor: "pointer" }}
                  >
                    <td className="mono text-muted">{r.subsystem}</td>
                    <td style={{ fontWeight: 600 }}>{r.filename}</td>
                    <td><StatusBadge status="INFO" /> {r.format.toUpperCase()}</td>
                    <td className="num">{Math.round(r.size_bytes / 1024)} KB</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          {!selected ? (
            <EmptyState title="Select a Report Artifact" detail="Click any file on the left to inspect Markdown, JSON, or CSV table preview." />
          ) : selected.error ? (
            <ErrorState message={selected.error} />
          ) : selected.format === "csv" ? (
            <div>
              <h3 style={{ margin: "0 0 8px", fontSize: 14 }}>{selected.filename} (CSV Page {selected.page})</h3>
              <div className="table-wrap" style={{ maxHeight: 460 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      {(selected.headers || []).map((h: string) => <th key={h}>{h}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {(selected.rows || []).map((row: any, i: number) => (
                      <tr key={i}>
                        {(selected.headers || []).map((h: string) => <td key={h} className="mono">{row[h]}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div>
              <h3 style={{ margin: "0 0 8px", fontSize: 14 }}>{selected.filename}</h3>
              <pre className="code-block">
                {typeof selected.content === "string"
                  ? selected.content
                  : JSON.stringify(selected.content, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export const ObservabilityPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [sev, setSev] = useState("");
  const [search, setSearch] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = (s?: string, q?: string) => {
    setLoading(true);
    dashboardApi
      .health(s || undefined, undefined, q || undefined)
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load observability telemetry"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  if (loading && !data) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const db = data?.database || {};
  const freshness = data?.freshness || [];
  const jobs = data?.background_jobs || [];
  const logs = data?.recent_logs || [];
  const cacheStats = data?.cache_stats || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Data Quality, System Observability & Redacted Logs</h1>
          <p className="page-sub">
            Database: <span className="mono">{db.database_path}</span> | Checked UTC:{" "}
            <span className="mono">{String(data?.checked_at_utc || "").slice(0, 19)}</span>
          </p>
        </div>
        <StatusBadge status={data?.overall_status} />
      </div>

      <div className="card-grid">
        <MetricCard
          label="SQLite Database"
          value={db.connected ? "CONNECTED" : "DISCONNECTED"}
          sublabel={`${db.journal_mode} | ${db.accessible_tables_count} tables | ${db.probe_latency_ms} ms`}
          status={db.connected ? "OK" : "ERROR"}
        />
        <MetricCard
          label="DB & WAL Size"
          value={`${(Number(db.db_size_bytes || 0) / 1e6).toFixed(2)} MB`}
          sublabel={`WAL: ${(Number(db.wal_size_bytes || 0) / 1e6).toFixed(2)} MB`}
          status="INFO"
        />
        <MetricCard
          label="Dashboard Cache"
          value={`${cacheStats.entries ?? 0} Keys`}
          sublabel={`Hits: ${cacheStats.hits ?? 0} | Misses: ${cacheStats.misses ?? 0} | Stale Fallbacks: ${cacheStats.stale_fallbacks ?? 0}`}
          status="INFO"
        />
        <MetricCard
          label="Diagnostic Log Size"
          value={`${(Number(data?.log_file_size_bytes || 0) / 1e6).toFixed(2)} MB`}
          sublabel="Tokens & OS user paths redacted"
          status="OK"
        />
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Data Freshness SLA Monitor</h3>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Source</th>
                <th>Freshness</th>
                <th>Last Observation</th>
                <th>Age (Days)</th>
                <th>Missing/Alerts</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody>
              {freshness.map((f: any) => (
                <tr key={f.source_name}>
                  <td className="mono" style={{ fontWeight: 600 }}>{f.source_name}</td>
                  <td><StatusBadge status={f.freshness_status} /></td>
                  <td className="mono">{f.last_observation_date || f.last_ingestion_utc || "N/A"}</td>
                  <td className="num">{f.age_days ?? "-"}</td>
                  <td className="num">{f.missing_count}</td>
                  <td className="text-secondary">{f.notes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Background Jobs & Collectors Status</h3>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Job Name</th>
                <th>Subsystem</th>
                <th>Last Status</th>
                <th>Last Run</th>
                <th>Processed</th>
                <th>Failures</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((j: any) => (
                <tr key={j.job_name}>
                  <td className="mono">{j.job_name}</td>
                  <td>{j.subsystem}</td>
                  <td><StatusBadge status={j.status} /></td>
                  <td className="mono text-muted">{j.last_run_at || "NEVER"}</td>
                  <td className="num">{j.records_processed}</td>
                  <td className="num">{j.failure_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>Sanitized Operational Logs ({logs.length} shown)</h3>
          <div style={{ display: "flex", gap: 8 }}>
            <select
              value={sev}
              onChange={(e) => {
                setSev(e.target.value);
                load(e.target.value, search);
              }}
              style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "5px 8px", color: "#f1f5f9" }}
            >
              <option value="">ALL SEVERITIES</option>
              <option value="INFO">INFO</option>
              <option value="WARNING">WARNING</option>
              <option value="ERROR">ERROR</option>
            </select>
            <input
              placeholder="Search sanitized logs..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "5px 10px", color: "#f1f5f9" }}
            />
            <button className="btn btn-primary" onClick={() => load(sev, search)}>Apply</button>
          </div>
        </div>
        <div className="table-wrap" style={{ maxHeight: 360 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Level</th>
                <th>Subsystem</th>
                <th>Message (Redacted)</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l: any, idx: number) => (
                <tr key={idx}>
                  <td className="mono text-muted">{l.timestamp}</td>
                  <td><StatusBadge status={l.severity} /></td>
                  <td className="mono">{l.subsystem}</td>
                  <td className="mono">{l.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

