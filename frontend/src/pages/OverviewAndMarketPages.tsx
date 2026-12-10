import React, { useEffect, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ChartProvenanceBar,
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
  StatusBadge,
  formatInr,
  formatNum,
} from "../components/Common";
import { dashboardApi } from "../services/api";
import type { OverviewData, RouteKey } from "../types/dashboard";

export const OverviewPage: React.FC<{ onNavigate: (r: RouteKey) => void }> = ({ onNavigate }) => {
  const [data, setData] = useState<OverviewData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = async (refresh = false) => {
    setLoading(true);
    setErr(null);
    try {
      const res = await dashboardApi.overview(refresh);
      setData(res.data);
    } catch (e: any) {
      setErr(e?.message || "Unknown error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(false);
  }, []);

  if (loading && !data) return <LoadingState />;
  if (err && !data) return <ErrorState message={err} onRetry={() => load(true)} />;
  if (!data) return <EmptyState title="No Overview State" detail="Dashboard summary unavailable." />;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Executive Research Overview</h1>
          <p className="page-sub">
            Session: <span className="mono">{data.market_session_status}</span> | Last EOD:{" "}
            <span className="mono">{data.last_market_data_date || "N/A"}</span> | IST:{" "}
            <span className="mono">{data.current_ist_time.slice(0, 19)}</span>
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <StatusBadge status={data.overall_health} />
          <button className="btn" onClick={() => load(true)}>
            Force Refresh
          </button>
        </div>
      </div>

      {data.key_findings_warnings.length > 0 && (
        <div className="banner-warn">
          <div style={{ fontWeight: 700, marginBottom: 4 }}>RESEARCH HONESTY & LIMITATIONS NOTICE</div>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {data.key_findings_warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="card-grid">
        {data.cards.map((c) => (
          <MetricCard
            key={c.key}
            label={c.label}
            value={c.value}
            sublabel={c.sublabel}
            status={c.status}
            valueClassName={
              c.status === "NEGATIVE" ? "text-neg" : c.status === "OK" ? "text-pos" : ""
            }
          />
        ))}
      </div>

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>Simulated Backtest Equity Curve (Net After Costs)</h3>
          <button className="btn" onClick={() => onNavigate("backtests")}>
            Inspect All Backtests
          </button>
        </div>
        <ChartProvenanceBar meta={data.performance_chart_meta} />
        {data.equity_comparison_series.length > 0 ? (
          <div style={{ width: "100%", height: 270 }}>
            <ResponsiveContainer>
              <LineChart data={data.equity_comparison_series}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis dataKey="date" stroke="#64748b" tick={{ fontSize: 11 }} minTickGap={24} />
                <YAxis stroke="#64748b" tick={{ fontSize: 11 }} domain={["auto", "auto"]} />
                <Tooltip
                  contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 12 }}
                />
                <Line
                  type="monotone"
                  dataKey="equity"
                  name="Net Equity (INR)"
                  stroke="#38bdf8"
                  strokeWidth={2}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <EmptyState title="No Equity Series" detail="No persisted backtest equity curve snapshots found." />
        )}
      </div>

      {data.strategies_summary.length > 0 && (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 10 }}>
            <h3 style={{ margin: 0, fontSize: 14 }}>PS-11 Multi-Strategy Reality Check (Gross vs Net)</h3>
            <button className="btn" onClick={() => onNavigate("intelligence")}>
              Open Strategy Intelligence
            </button>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Strategy ID</th>
                  <th>Trades</th>
                  <th>Gross Return</th>
                  <th>Net Return</th>
                  <th>Sharpe</th>
                  <th>Max DD</th>
                  <th>Expectancy (INR)</th>
                  <th>Cost Sensitive</th>
                  <th>Span</th>
                </tr>
              </thead>
              <tbody>
                {data.strategies_summary.map((s) => (
                  <tr key={s.strategy_id}>
                    <td className="mono" style={{ fontWeight: 600 }}>{s.strategy_id}</td>
                    <td className="num">{s.total_trades}</td>
                    <td className={`num ${(s.gross_return_pct ?? 0) < 0 ? "text-neg" : "text-pos"}`}>
                      {formatNum(s.gross_return_pct, 2, "%")}
                    </td>
                    <td className={`num ${(s.net_return_pct ?? 0) < 0 ? "text-neg" : "text-pos"}`}>
                      {formatNum(s.net_return_pct, 2, "%")}
                    </td>
                    <td className="num">{formatNum(s.sharpe_ratio, 3)}</td>
                    <td className="num">{formatNum(s.max_drawdown_pct, 2, "%")}</td>
                    <td className="num">{formatInr(s.expectancy_inr)}</td>
                    <td>{s.cost_sensitive ? <StatusBadge status="WARN" /> : <StatusBadge status="INFO" />}</td>
                    <td className="mono text-muted">{s.last_span}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 10 }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>Subsystem Software Health Matrix (PS-02 .. PS-12)</h3>
          <button className="btn" onClick={() => onNavigate("observability")}>
            System Diagnostics & Logs
          </button>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Subsystem</th>
                <th>Software Status</th>
                <th>Research / Mode Verdict</th>
                <th>Records</th>
                <th>Diagnostic Summary</th>
              </tr>
            </thead>
            <tbody>
              {data.subsystems_health.map((sub) => (
                <tr key={sub.subsystem}>
                  <td style={{ fontWeight: 600 }}>{sub.display_name}</td>
                  <td><StatusBadge status={sub.status} /></td>
                  <td>{sub.research_verdict ? <StatusBadge status={sub.research_verdict} /> : <span className="text-muted">-</span>}</td>
                  <td className="num">{sub.records_count}</td>
                  <td className="text-secondary">{sub.diagnostic_message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export const MarketPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    dashboardApi
      .market(180)
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load market overview"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;
  if (!data) return <EmptyState title="No Market Data" detail="Market overview unavailable." />;

  const constituents = (data.constituents || []).filter(
    (c: any) =>
      !filter ||
      c.symbol?.toLowerCase().includes(filter.toLowerCase()) ||
      c.company_name?.toLowerCase().includes(filter.toLowerCase())
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">NIFTY 50 Market & Universe Telemetry</h1>
          <p className="page-sub">{data.regime_explanation}</p>
        </div>
        <StatusBadge status={data.current_regime} />
      </div>

      <div className="card-grid">
        <MetricCard
          label="NIFTY 50 Close"
          value={formatNum(data.latest_close, 2)}
          sublabel={`Last EOD bar: ${data.latest_date || "N/A"}`}
          status="INFO"
        />
        <MetricCard
          label="1D Change"
          value={data.change_1d_pct !== null && data.change_1d_pct !== undefined ? `${data.change_1d_pct >= 0 ? "+" : ""}${data.change_1d_pct}%` : "N/A"}
          sublabel={`Regime strength: ${formatNum(data.regime_strength, 2)}`}
          status={(data.change_1d_pct ?? 0) < 0 ? "NEGATIVE" : "OK"}
        />
        <MetricCard
          label="Active Universe Coverage"
          value={`${data.available_constituents} / ${data.expected_constituents}`}
          sublabel={`${(data.missing_or_inactive_symbols || []).length} missing or inactive symbol(s)`}
          status={(data.missing_or_inactive_symbols || []).length > 0 ? "WARN" : "OK"}
        />
        <MetricCard
          label="Sector Metadata Coverage"
          value={`${Object.keys(data.sector_coverage || {}).length} Groups`}
          sublabel={data.sector_coverage?.UNKNOWN_MISSING ? `${data.sector_coverage.UNKNOWN_MISSING} stocks missing sector metadata` : "Complete"}
          status={data.sector_coverage?.UNKNOWN_MISSING ? "WARN" : "OK"}
        />
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>^NSEI Price vs SMA20 / SMA50 (Trailing EOD Bars)</h3>
        {data.index_series?.length > 0 ? (
          <div style={{ width: "100%", height: 270 }}>
            <ResponsiveContainer>
              <LineChart data={data.index_series}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis dataKey="date" stroke="#64748b" tick={{ fontSize: 11 }} minTickGap={24} />
                <YAxis stroke="#64748b" tick={{ fontSize: 11 }} domain={["auto", "auto"]} />
                <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 12 }} />
                <Line type="monotone" dataKey="close" name="^NSEI Close" stroke="#f1f5f9" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="sma20" name="SMA 20" stroke="#38bdf8" strokeWidth={1.5} dot={false} />
                <Line type="monotone" dataKey="sma50" name="SMA 50" stroke="#f59e0b" strokeWidth={1.5} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <EmptyState title="No Index Bars" detail="Benchmark EOD OHLCV bars unavailable locally." />
        )}
      </div>

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>NIFTY 50 Universe Constituents ({constituents.length})</h3>
          <input
            placeholder="Filter symbol or company..."
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "5px 10px", color: "#f1f5f9" }}
          />
        </div>
        <div className="table-wrap" style={{ maxHeight: 380 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>NSE Symbol</th>
                <th>Company Name</th>
                <th>Sector Metadata</th>
                <th>Active</th>
              </tr>
            </thead>
            <tbody>
              {constituents.map((c: any) => (
                <tr key={c.symbol}>
                  <td className="mono" style={{ fontWeight: 600 }}>{c.symbol}</td>
                  <td className="mono text-muted">{c.nse_symbol || "N/A"}</td>
                  <td>{c.company_name}</td>
                  <td>{c.sector ? c.sector : <StatusBadge status="UNAVAILABLE" />}</td>
                  <td><StatusBadge status={c.is_active ? "OK" : "ERROR"} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export const WatchlistPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .watchlist()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load watchlist/scanner"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;
  if (!data) return <EmptyState title="No Watchlist/Scanner" detail="No artifacts found." />;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Pre-Market Watchlist & Stock Scanner</h1>
          <p className="page-sub">
            Watchlist ID: <span className="mono">{data.watchlist_id || "N/A"}</span> | Scan ID:{" "}
            <span className="mono">{data.scan_id || "N/A"}</span>
          </p>
        </div>
        <StatusBadge status={data.market_regime || "INFO"} />
      </div>

      <div className="card-grid">
        <MetricCard label="Trading Date" value={data.trading_date || "N/A"} status="INFO" />
        <MetricCard label="Watchlist Selected" value={(data.selected_candidates || []).length} sublabel={`${data.rejected_count ?? 0} rejected`} status="OK" />
        <MetricCard label="Scanner Rankings" value={(data.rankings || []).length} sublabel={`Scan date: ${data.scan_date || "N/A"}`} status="INFO" />
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Watchlist Selected Candidates</h3>
        {(data.selected_candidates || []).length > 0 ? (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th>Setup Type</th>
                  <th>Score</th>
                  <th>Close</th>
                  <th>Rationale</th>
                </tr>
              </thead>
              <tbody>
                {data.selected_candidates.map((c: any, idx: number) => (
                  <tr key={`${c.symbol}-${idx}`}>
                    <td className="mono" style={{ fontWeight: 600 }}>{c.symbol}</td>
                    <td>{c.setup_type || c.strategy || "N/A"}</td>
                    <td className="num">{formatNum(c.composite_score ?? c.score, 2)}</td>
                    <td className="num">{formatInr(c.close ?? c.last_price)}</td>
                    <td className="text-secondary">{c.reason || c.selection_reason || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="Zero Selected Watchlist Candidates" detail="No candidates qualified under the latest watchlist run." />
        )}
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Scanner Top Rankings</h3>
        {(data.rankings || []).length > 0 ? (
          <div className="table-wrap" style={{ maxHeight: 380 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Rank</th>
                  <th>Symbol</th>
                  <th>Composite Score</th>
                  <th>Classification</th>
                </tr>
              </thead>
              <tbody>
                {data.rankings.map((r: any, idx: number) => (
                  <tr key={`${r.symbol}-${idx}`}>
                    <td className="num">{r.rank ?? idx + 1}</td>
                    <td className="mono" style={{ fontWeight: 600 }}>{r.symbol}</td>
                    <td className="num">{formatNum(r.composite_score ?? r.total_score, 2)}</td>
                    <td>{r.classification || r.bucket || "RANKED"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No Scanner Rankings" detail="Run stock scanner to populate NIFTY 50 rankings." />
        )}
      </div>
    </div>
  );
};

