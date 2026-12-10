import React, { useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
  StatusBadge,
  formatInr,
  formatNum,
} from "../components/Common";
import { dashboardApi } from "../services/api";

export const BacktestsPage: React.FC = () => {
  const [listData, setListData] = useState<any>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .backtests()
      .then((r) => {
        setListData(r.data);
        if (r.data?.items?.length > 0) {
          setSelectedId(r.data.items[0].backtest_id);
        }
      })
      .catch((e) => setErr(e?.message || "Failed to load backtests"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    dashboardApi
      .backtestDetail(selectedId)
      .then((r) => setDetail(r.data))
      .catch(() => setDetail(null));
  }, [selectedId]);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const items = listData?.items || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Historical Backtesting Archive (PS-02)</h1>
          <p className="page-sub">
            Click any run to inspect simulated equity curve, drawdown, gross vs net trade costs, and bias warnings.
          </p>
        </div>
        <StatusBadge status="RESEARCH_ONLY" />
      </div>

      <div className="card">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Backtest ID</th>
                <th>Strategy</th>
                <th>Span</th>
                <th>Final Equity</th>
                <th>Return</th>
                <th>Sharpe</th>
                <th>Max DD</th>
                <th>Trades</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {items.map((b: any) => (
                <tr
                  key={b.backtest_id}
                  onClick={() => setSelectedId(b.backtest_id)}
                  style={{
                    cursor: "pointer",
                    background: selectedId === b.backtest_id ? "rgba(56,189,248,0.1)" : undefined,
                  }}
                >
                  <td className="mono" style={{ fontWeight: 600 }}>{b.backtest_id}</td>
                  <td>{b.strategy}</td>
                  <td className="mono text-muted">{b.start_date}..{b.end_date}</td>
                  <td className="num">{formatInr(b.final_equity)}</td>
                  <td className={`num ${(b.total_return_pct ?? 0) < 0 ? "text-neg" : "text-pos"}`}>
                    {formatNum(b.total_return_pct, 2, "%")}
                  </td>
                  <td className="num">{formatNum(b.sharpe_ratio, 3)}</td>
                  <td className="num">{formatNum(b.max_drawdown_pct, 2, "%")}</td>
                  <td className="num">{b.total_trades}</td>
                  <td><StatusBadge status={b.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {detail && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Run Detail: <span className="mono">{detail.backtest_id}</span></h3>
            <span className="mono text-muted">Cost Model: {detail.cost_model}</span>
          </div>
          <div className="banner-warn">
            {(detail.limitations || []).join(" • ")}
          </div>
          {detail.equity_curve?.length > 0 && (
            <div className="two-col">
              <div style={{ height: 240 }}>
                <ResponsiveContainer>
                  <LineChart data={detail.equity_curve}>
                    <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                    <XAxis dataKey="date" stroke="#64748b" tick={{ fontSize: 10 }} minTickGap={24} />
                    <YAxis stroke="#64748b" tick={{ fontSize: 10 }} domain={["auto", "auto"]} />
                    <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }} />
                    <Line type="monotone" dataKey="equity" name="Net Equity" stroke="#38bdf8" dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <div style={{ height: 240 }}>
                <ResponsiveContainer>
                  <AreaChart data={detail.equity_curve}>
                    <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                    <XAxis dataKey="date" stroke="#64748b" tick={{ fontSize: 10 }} minTickGap={24} />
                    <YAxis stroke="#64748b" tick={{ fontSize: 10 }} />
                    <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }} />
                    <Area type="monotone" dataKey="drawdown_pct" name="Drawdown %" stroke="#ef4444" fill="rgba(239,68,68,0.2)" />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {detail.trades?.length > 0 && (
            <div className="table-wrap" style={{ maxHeight: 320 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Symbol</th>
                    <th>Strategy</th>
                    <th>Entry</th>
                    <th>Exit</th>
                    <th>Qty</th>
                    <th>Gross PnL</th>
                    <th>Tx Cost</th>
                    <th>Net PnL</th>
                    <th>Exit Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.trades.slice(0, 80).map((t: any) => (
                    <tr key={t.trade_id}>
                      <td className="mono">{t.symbol}</td>
                      <td>{t.strategy_id}</td>
                      <td className="mono">{t.entry_date} @ {formatNum(t.entry_price)}</td>
                      <td className="mono">{t.exit_date} @ {formatNum(t.exit_price)}</td>
                      <td className="num">{t.quantity}</td>
                      <td className={`num ${(t.gross_pnl ?? 0) < 0 ? "text-neg" : "text-pos"}`}>{formatInr(t.gross_pnl)}</td>
                      <td className="num text-muted">{formatInr(t.transaction_cost)}</td>
                      <td className={`num ${(t.net_pnl ?? 0) < 0 ? "text-neg" : "text-pos"}`}>{formatInr(t.net_pnl)}</td>
                      <td>{t.exit_reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export const StrategyResearchPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .strategyResearch()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load strategy research"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const exps = data?.experiments || [];
  const promos = data?.promotions || [];
  const folds = data?.walk_forward_folds || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Strategy Research & Walk-Forward Validation (PS-07)</h1>
          <p className="page-sub">Promotion gating remains read-only; zero strategies passed live paper promotion.</p>
        </div>
        <StatusBadge status="RESEARCH_ONLY" />
      </div>

      <div className="card-grid">
        <MetricCard label="Strategy Versions" value={(data?.versions || []).length} status="INFO" />
        <MetricCard label="Research Experiments" value={exps.length} status="INFO" />
        <MetricCard label="Walk-Forward Folds" value={folds.length} status="INFO" />
        <MetricCard
          label="Approved Promotions"
          value={promos.filter((p: any) => p.status === "APPROVED").length}
          sublabel={`${promos.length} total promotion reviews`}
          status="WARN"
        />
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>PS-07 Experiments & Eligibility Status</h3>
        <div className="table-wrap" style={{ maxHeight: 360 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Experiment ID</th>
                <th>Type</th>
                <th>Strategy</th>
                <th>Span</th>
                <th>Survivorship Free</th>
                <th>Eligibility</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {exps.map((e: any) => (
                <tr key={e.experiment_id}>
                  <td className="mono">{e.experiment_id}</td>
                  <td>{e.experiment_type}</td>
                  <td>{e.strategy_id || "-"}</td>
                  <td className="mono text-muted">{e.start_date}..{e.end_date}</td>
                  <td>{e.is_survivorship_bias_free ? "YES" : "NO"}</td>
                  <td><StatusBadge status={e.eligibility_status} /></td>
                  <td><StatusBadge status={e.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export const StrategyIntelligencePage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .strategyIntelligence()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load PS-11"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;
  if (!data) return <EmptyState title="No PS-11 Data" detail="Run PS-11 strategy intelligence first." />;

  const rankingRows = data.ranking_report?.rankings || [];
  const allocRows = data.allocation_comparison?.method_rows || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Strategy Intelligence & Adaptive Allocation (PS-11)</h1>
          <p className="page-sub">
            Experiment: <span className="mono">{data.experiment_id || "N/A"}</span> | Span:{" "}
            <span className="mono">{data.start_date}..{data.end_date}</span>
          </p>
        </div>
        <StatusBadge status={data.overall_conclusion || "INSUFFICIENT_EVIDENCE"} />
      </div>

      {data.allocation_comparison?.conclusion_rationale && (
        <div className="banner-warn">{data.allocation_comparison.conclusion_rationale}</div>
      )}

      {allocRows.length > 0 && (
        <div className="card">
          <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Allocation Method Horse-Race (A–I)</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Method</th>
                  <th>Net Return</th>
                  <th>Diff vs Equal Weight</th>
                  <th>Sharpe</th>
                  <th>Max DD</th>
                  <th>Diversification Ratio</th>
                  <th>Effective Strategies</th>
                </tr>
              </thead>
              <tbody>
                {allocRows.map((m: any) => (
                  <tr key={m.method}>
                    <td className="mono" style={{ fontWeight: 600 }}>{m.method}</td>
                    <td className={`num ${(m.net_return_pct ?? 0) < 0 ? "text-neg" : "text-pos"}`}>
                      {formatNum(m.net_return_pct, 2, "%")}
                    </td>
                    <td className="num">{formatNum(m.net_diff_vs_equal_weight_pct, 2, "%")}</td>
                    <td className="num">{formatNum(m.sharpe_ratio, 3)}</td>
                    <td className="num">{formatNum(m.max_drawdown_pct, 2, "%")}</td>
                    <td className="num">{formatNum(m.diversification_ratio, 4)}</td>
                    <td className="num">{formatNum(m.effective_num_strategies, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {rankingRows.length > 0 && (
        <div className="card">
          <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Strategy Composite Health Ranking</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Rank</th>
                  <th>Strategy</th>
                  <th>Composite Score</th>
                  <th>Verdict</th>
                  <th>Cost Sensitive</th>
                </tr>
              </thead>
              <tbody>
                {rankingRows.map((r: any) => (
                  <tr key={r.strategy_id}>
                    <td className="num">{r.rank}</td>
                    <td className="mono">{r.strategy_id}</td>
                    <td className="num">{formatNum(r.composite_score, 3)}</td>
                    <td><StatusBadge status={r.recommendation || r.verdict || "HOLD"} /></td>
                    <td>{r.cost_sensitive ? <StatusBadge status="WARN" /> : <StatusBadge status="INFO" />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};

export const EventRiskPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [symbol, setSymbol] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = (sym?: string) => {
    setLoading(true);
    dashboardApi
      .newsEvents(sym)
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load PS-08/08A"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  if (loading && !data) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const sources = data?.sources || [];
  const events = data?.events || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">News Intelligence & Corporate Event-Risk Research (PS-08 / PS-08A)</h1>
          <p className="page-sub">Timestamp-verified corporate disclosures & deterministic NLP classification (local-first).</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <input
            placeholder="Symbol (e.g. TCS)..."
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            style={{ background: "#0b0f17", border: "1px solid #334155", borderRadius: 6, padding: "5px 10px", color: "#f1f5f9" }}
          />
          <button className="btn btn-primary" onClick={() => load(symbol || undefined)}>Filter</button>
        </div>
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Approved Intelligence Sources ({sources.length})</h3>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Source ID</th>
                <th>Provider</th>
                <th>Type</th>
                <th>Health</th>
                <th>Reliability</th>
                <th>Last Success</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s: any) => (
                <tr key={s.source_id}>
                  <td className="mono">{s.source_id}</td>
                  <td>{s.source_name}</td>
                  <td>{s.source_type}</td>
                  <td><StatusBadge status={s.health_status} /></td>
                  <td className="num">{formatNum(s.reliability_score, 2)}</td>
                  <td className="mono text-muted">{s.last_success_at || "N/A"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Recent Financial Events ({events.length})</h3>
        <div className="table-wrap" style={{ maxHeight: 380 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Category</th>
                <th>Sentiment</th>
                <th>Importance</th>
                <th>Title / Headline</th>
                <th>Available UTC</th>
              </tr>
            </thead>
            <tbody>
              {events.map((ev: any) => (
                <tr key={ev.event_id}>
                  <td className="mono" style={{ fontWeight: 600 }}>{ev.symbol || "MARKET"}</td>
                  <td>{ev.category}</td>
                  <td><StatusBadge status={ev.sentiment} /></td>
                  <td><StatusBadge status={ev.importance_level || "INFO"} /></td>
                  <td>{ev.title}</td>
                  <td className="mono text-muted">{String(ev.available_at_utc || "").slice(0, 19)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

