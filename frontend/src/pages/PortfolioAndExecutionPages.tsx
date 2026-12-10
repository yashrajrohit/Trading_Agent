import React, { useEffect, useState } from "react";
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

export const PortfolioPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .portfolio()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load portfolio state"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const ps05 = data?.ps05_paper_snapshots || [];
  const ps09 = data?.ps09_allocation_runs || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Portfolio Monitoring (PS-05) & Construction (PS-09)</h1>
          <p className="page-sub">{data?.separation_notice}</p>
        </div>
        <StatusBadge status="RESEARCH_ONLY" />
      </div>

      <div className="banner-info">
        ISOLATED ACCOUNTS & RESEARCH: PS-05 observes MockBroker account snapshots without modifying PS-03 accounting. PS-09 offline portfolio optimization runs are shown separately below.
      </div>

      <div className="two-col">
        <div className="card">
          <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>PS-05 Paper Account Snapshots ({ps05.length})</h3>
          {ps05.length > 0 ? (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Snapshot ID</th>
                    <th>Account</th>
                    <th>Total Equity</th>
                    <th>Cash Balance</th>
                    <th>Timestamp</th>
                  </tr>
                </thead>
                <tbody>
                  {ps05.map((s: any) => (
                    <tr key={s.snapshot_id}>
                      <td className="mono">{s.snapshot_id}</td>
                      <td>{s.account_id}</td>
                      <td className="num">{formatInr(s.total_equity)}</td>
                      <td className="num">{formatInr(s.cash_balance ?? s.cash)}</td>
                      <td className="mono text-muted">{String(s.snapshot_timestamp || s.timestamp || "").slice(0, 19)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState title="No PS-05 Snapshots" detail="No persisted PS-05 snapshots available." />
          )}
        </div>

        <div className="card">
          <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>PS-09 Research Allocation Runs ({ps09.length})</h3>
          {ps09.length > 0 ? (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Run ID</th>
                    <th>Date</th>
                    <th>Optimizer</th>
                    <th>Invested Capital</th>
                    <th>Cash Reserve</th>
                    <th>Fallback</th>
                  </tr>
                </thead>
                <tbody>
                  {ps09.map((r: any) => (
                    <tr key={r.run_id}>
                      <td className="mono">{r.run_id}</td>
                      <td className="mono">{r.decision_date}</td>
                      <td>{r.optimizer_type}</td>
                      <td className="num">{formatInr(r.allocated_capital)}</td>
                      <td className="num">{formatInr(r.cash_reserve)}</td>
                      <td>{r.fallback_used ? <StatusBadge status="WARN" /> : <StatusBadge status="OK" />}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState title="No PS-09 Allocation Runs" detail="No offline portfolio optimization runs stored." />
          )}
        </div>
      </div>
    </div>
  );
};

export const PaperTradingPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .paperTrading()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load PS-03 paper trading state"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const acc = (data?.accounts || [])[0];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Paper Trading Monitor (PS-03 Read-Only)</h1>
          <p className="page-sub">{data?.execution_mode_note}</p>
        </div>
        <StatusBadge status="SIGNAL_ONLY" />
      </div>

      {acc ? (
        <>
          <div className="card-grid">
            <MetricCard label="Account Name" value={acc.account_name} sublabel={acc.account_id} status={acc.account_status} />
            <MetricCard label="Total Equity" value={formatInr(acc.total_equity)} sublabel={`Cash: ${formatInr(acc.current_cash)}`} status="RESEARCH" />
            <MetricCard label="Orders / Fills" value={`${acc.orders_count} / ${acc.fills_count}`} sublabel="Automated order routing disabled" status="INFO" />
            <MetricCard label="Kill Switch" value={acc.kill_switch_state} sublabel={`Signals: ${data.paper_signals_count} | Risk Checks: ${data.paper_risk_decisions_count}`} status="OK" />
          </div>
          {acc.positions?.length === 0 && (
            <EmptyState title="Zero Open Paper Positions" detail="paper_nifty50_default currently has 0 active orders and 0 open positions in SIGNAL_ONLY mode." />
          )}
        </>
      ) : (
        <EmptyState title="No Paper Account Found" detail="MockBroker storage returned zero accounts." />
      )}
    </div>
  );
};

export const TradeJournalPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .tradeJournal()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load trade journal"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const entries = data?.entries || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Trade Journal & Execution Attribution (PS-06)</h1>
          <p className="page-sub">{data?.note || "Paper trade attribution and realized R-multiple journal."}</p>
        </div>
        <StatusBadge status={entries.length > 0 ? "OK" : "PARTIALLY_VERIFIED"} />
      </div>

      <div className="card-grid">
        <MetricCard label="Journal Episodes" value={data?.journal_entries_count ?? 0} status="INFO" />
        <MetricCard label="Analytics Snapshots" value={(data?.analytics_snapshots || []).length} status="INFO" />
      </div>

      {entries.length > 0 ? (
        <div className="card">
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Trade ID</th>
                  <th>Symbol</th>
                  <th>Strategy</th>
                  <th>Net PnL</th>
                  <th>Quality</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((e: any) => (
                  <tr key={e.trade_id}>
                    <td className="mono">{e.trade_id}</td>
                    <td className="mono">{e.symbol}</td>
                    <td>{e.strategy_id}</td>
                    <td className={`num ${(e.realized_pnl ?? 0) < 0 ? "text-neg" : "text-pos"}`}>{formatInr(e.realized_pnl)}</td>
                    <td>{e.quality_classification || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <EmptyState
          title="Zero Executed Trade Journal Episodes"
          detail="Expected while paper_nifty50_default operates strictly in SIGNAL_ONLY mode with 0 broker fills."
        />
      )}
    </div>
  );
};

export const ExecutionPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    dashboardApi
      .executionResearch()
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.message || "Failed to load PS-10 execution research"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState />;
  if (err) return <ErrorState message={err} />;

  const lim = data?.microstructure_limitations || {};
  const tca = data?.latest_cost_analysis || {};
  const cap = data?.portfolio_capacity || {};
  const pols = data?.policies || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Execution Quality, Liquidity & TCA Research (PS-10)</h1>
          <p className="page-sub">EOD-derived transaction cost & liquidity modeling; L1/L2 microstructure explicitly disabled.</p>
        </div>
        <StatusBadge status="PARTIALLY_VERIFIED" />
      </div>

      <div className="banner-warn">
        <strong>Microstructure Telemetry Limitations:</strong> L1 Bid/Ask Spread = {lim.l1_bid_ask_spread} • L2 Order Book = {lim.l2_order_book} • True VWAP/TWAP = {lim.true_vwap_twap}
      </div>

      <div className="card-grid">
        <MetricCard
          label="Mean One-Way TCA Cost"
          value={tca.mean_cost_bps !== undefined ? `${formatNum(tca.mean_cost_bps, 2)} bps` : "N/A"}
          sublabel={`${tca.total_orders_analyzed ?? 0} orders analyzed`}
          status="WARN"
        />
        <MetricCard
          label="Total Cost Estimated"
          value={formatInr(tca.total_execution_cost_inr)}
          sublabel={`Notional: ${formatInr(tca.total_notional_inr)}`}
          status="INFO"
        />
        <MetricCard
          label="5% ADV Portfolio Capacity"
          value={formatInr(cap.portfolio_capacity_5pct_adv_inr)}
          sublabel={cap.decision_date ? `As of ${cap.decision_date}` : "No capacity snapshot"}
          status="INFO"
        />
        <MetricCard
          label="Execution Policies Evaluated"
          value={pols.length}
          sublabel="Standard EOD close vs buffered fills"
          status="RESEARCH"
        />
      </div>

      {data?.experiments?.length > 0 && (
        <div className="card">
          <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Execution Policy Simulation Runs</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Experiment ID</th>
                  <th>Type</th>
                  <th>Strategy</th>
                  <th>Span</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {data.experiments.map((e: any, idx: number) => (
                  <tr key={e.experiment_id || idx}>
                    <td className="mono">{e.experiment_id}</td>
                    <td>{e.experiment_type}</td>
                    <td>{e.strategy_id || "-"}</td>
                    <td className="mono text-muted">{e.start_date}..{e.end_date}</td>
                    <td className="text-secondary">{e.verdict || e.conclusion || "Completed"}</td>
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

