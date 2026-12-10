import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  Bot,
  TrendingUp,
  TrendingDown,
  Clock,
  Sparkles,
  ShieldCheck,
  ShieldAlert,
  AlertCircle,
  Activity,
  ChevronRight,
  ExternalLink,
  CheckCircle2,
  XCircle,
  Filter,
  RefreshCw,
} from "lucide-react";
import {
  Area,
  AreaChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatInr, formatNum, LoadingState, ErrorState, StatusBadge } from "../components/Common";
import { EducationalTerm, EmptyStateClean, HeroBalanceCard } from "../components/FintechComponents";
import { getCompanyName } from "../utils/companyNames";
import { dashboardApi } from "../services/api";
import type { OverviewData, RouteKey } from "../types/dashboard";

interface HomePageProps {
  onNavigate: (route: RouteKey, initialPrompt?: string) => void;
}

type WatchlistFilter = "ALL" | "BULLISH" | "BEARISH" | "WATCHLIST_ONLY" | "ELIGIBLE" | "REJECTED";

export const HomePage: React.FC<HomePageProps> = ({ onNavigate }) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [marketData, setMarketData] = useState<any>(null);
  const [paperAccount, setPaperAccount] = useState<any>(null);
  const [watchlistData, setWatchlistData] = useState<any>(null);
  const [recentSessions, setRecentSessions] = useState<any[]>([]);
  const [timeRange, setTimeRange] = useState<"1D" | "1W" | "1M" | "3M" | "ALL">("1M");
  const [quickPrompt, setQuickPrompt] = useState("");
  const [watchlistFilter, setWatchlistFilter] = useState<WatchlistFilter>("ALL");

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [ovRes, mktRes, accRes, wlRes, sessRes] = await Promise.all([
        dashboardApi.overview(false).catch(() => null),
        dashboardApi.market(30).catch(() => null),
        dashboardApi.agentPaperAccount("paper_hackathon_demo").catch(() => null),
        dashboardApi.watchlist().catch(() => null),
        dashboardApi.agentSessions(5).catch(() => null),
      ]);

      if (ovRes?.data) setOverview(ovRes.data);
      if (mktRes?.data) setMarketData(mktRes.data);
      if (accRes?.data) setPaperAccount(accRes.data);
      if (wlRes?.data) setWatchlistData(wlRes.data);
      if (sessRes?.data?.sessions) setRecentSessions(sessRes.data.sessions);
    } catch (e: any) {
      setError(e.message || "Failed to load dashboard data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleAsk = (e: React.FormEvent) => {
    e.preventDefault();
    if (quickPrompt.trim()) {
      onNavigate("assistant", quickPrompt.trim());
    }
  };

  const promptSuggestions = [
    "Tell me what stocks I should trade tomorrow.",
    "Explain my latest trade.",
    "Review my portfolio holdings and stops.",
    "What strategies are currently performing best?",
    "Show me tomorrow's watchlist.",
  ];

  if (loading && !overview && !paperAccount) {
    return <LoadingState label="Loading your portfolio summary..." />;
  }

  if (error && !overview && !paperAccount) {
    return <ErrorState message={error} onRetry={loadData} />;
  }

  // Derive verified balances and holdings from actual paper account
  const account = paperAccount?.account;
  const positions: any[] = account?.positions || paperAccount?.positions || [];
  const openOrders: any[] = account?.open_orders || paperAccount?.open_orders || [];

  const totalEquity = account?.total_equity ?? 0;
  const cashBalance = account?.available_cash ?? account?.cash_balance ?? 0;
  const initialCap = account?.initial_capital ?? 1000000.0;
  const investedValue = Math.max(0, totalEquity - cashBalance);
  const unrealizedPnl = account?.unrealized_pnl ?? 0;
  const overallPnl = totalEquity > 0 ? totalEquity - initialCap : 0;
  const overallPnlPct = initialCap > 0 ? (overallPnl / initialCap) * 100 : 0;

  // Chart data from actual backtest series
  const rawSeries: Array<Record<string, any>> = overview?.equity_comparison_series || [];

  const chartData = rawSeries.slice(
    timeRange === "1D" ? -2 : timeRange === "1W" ? -7 : timeRange === "1M" ? -30 : timeRange === "3M" ? -90 : 0
  );

  const computedMaxDd = (() => {
    if (chartData.length < 2) return 0;
    let peak = -Infinity;
    let maxDd = 0;
    for (const pt of chartData) {
      const eq = Number(pt.equity ?? 0);
      if (eq > peak) peak = eq;
      if (peak > 0) {
        const dd = ((peak - eq) / peak) * 100;
        if (dd > maxDd) maxDd = dd;
      }
    }
    return maxDd;
  })();

  // Live NIFTY 50 benchmark & watchlist metadata
  const niftyCard = overview?.cards?.find((c) => c.key === "nifty50");
  const ps11Card = overview?.cards?.find((c) => c.key === "ps11_verdict");
  const selectedCandidates: any[] = watchlistData?.selected_candidates || [];
  const allRankings: any[] = watchlistData?.rankings || [];
  const marketRegime = marketData?.current_regime || watchlistData?.market_regime || "NEUTRAL";
  const watchlistDate = watchlistData?.trading_date || marketData?.latest_date || overview?.last_market_data_date || "N/A";
  const niftyCloseDisplay =
    marketData?.latest_close != null
      ? formatNum(marketData.latest_close, 2)
      : niftyCard?.value || "N/A";
  const niftyChgPct: number | null = marketData?.change_1d_pct ?? marketData?.latest_change_pct ?? null;
  const niftyRefDate = marketData?.latest_date || overview?.last_market_data_date || watchlistDate;
  const activeConstituents = marketData?.available_constituents ?? 50;
  const expectedConstituents = marketData?.expected_constituents ?? 50;
  const rejectedCount = watchlistData?.rejected_count ?? 0;
  const totalScreenedCount = selectedCandidates.length + rejectedCount;
  const dailyLossPct = Number(account?.daily_loss_utilization_pct ?? 0);
  const killSwitchState = String(account?.kill_switch_state || "ACTIVE").toUpperCase();
  const isKillHalted = killSwitchState === "HALTED";
  const dailyLossMaxInr = totalEquity * 0.03;
  const dailyLossUsedInr = (dailyLossPct / 100) * dailyLossMaxInr;

  // Combined candidates for filtering
  const baseCandidates = selectedCandidates.length > 0 ? selectedCandidates : allRankings.slice(0, 10);

  const filteredCandidates = baseCandidates.filter((cand) => {
    const trend = cand.trend_metrics?.trend_classification || "BULLISH";
    const isBull = trend.includes("BULLISH") || (cand.score ?? 80) >= 70;
    const isBear = trend.includes("BEARISH") || (cand.score ?? 80) < 60;
    const isEligible = cand.eligibility_status === "ELIGIBLE" || cand.scanner_verdict?.includes("BUY");

    if (watchlistFilter === "BULLISH") return isBull;
    if (watchlistFilter === "BEARISH") return isBear;
    if (watchlistFilter === "WATCHLIST_ONLY") return true; // all candidates are watchlist only
    if (watchlistFilter === "ELIGIBLE") return isEligible;
    if (watchlistFilter === "REJECTED") return !isEligible;
    return true;
  });

  return (
    <div className="page-stack">
      {/* 1. Page Header Greeting */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>
              Welcome to QuantBench
            </h1>
            <span className="badge badge-paper">
              <ShieldCheck size={12} /> Paper Trading Sandbox
            </span>
          </div>
          <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 4 }}>
            Autonomous quantitative research, pre-market watchlist screening &amp; simulated execution.
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => void loadData()}
            disabled={loading}
            title="Refresh dashboard metrics"
          >
            <RefreshCw size={13} className={loading ? "spin" : ""} />
            <span>Refresh</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={() => onNavigate("settings")}>
            Settings
          </button>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => onNavigate("assistant")}>
            <Bot size={13} /> Open Assistant
          </button>
        </div>
      </div>

      {/* 2. SECTION 1: Portfolio Overview Hero */}
      <HeroBalanceCard
        totalEquity={totalEquity}
        cashBalance={cashBalance}
        todayPnl={unrealizedPnl}
        todayPnlPct={totalEquity > 0 ? (unrealizedPnl / totalEquity) * 100 : 0}
        investedValue={investedValue}
        unrealizedPnl={unrealizedPnl}
        isPaper={true}
      />

      {/* AI Assistant Search Bar */}
      <div className="card" style={{ background: "linear-gradient(135deg, rgba(79,70,229,0.04) 0%, rgba(124,58,237,0.04) 100%)", borderColor: "var(--accent-primary-border)" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <Sparkles size={16} color="#6366f1" />
          <span style={{ fontWeight: 600, fontSize: 14 }}>Ask QuantBench AI Assistant</span>
          <span className="badge badge-info" style={{ fontSize: 10 }}>Gemini Powered</span>
        </div>
        <div style={{ color: "var(--text-secondary)", fontSize: 12.5, marginBottom: 12 }}>
          Ask natural-language market queries. The assistant inspects pre-market watchlists, evaluates backtested strategies, and enforces strict risk management before proposing paper trades.
        </div>

        <form onSubmit={handleAsk} style={{ display: "flex", gap: 8 }}>
          <div style={{ position: "relative", flex: 1 }}>
            <input
              type="text"
              placeholder="e.g. Tell me what stocks I should trade tomorrow, or explain my open position..."
              value={quickPrompt}
              onChange={(e) => setQuickPrompt(e.target.value)}
              style={{
                width: "100%",
                padding: "10px 14px",
                borderRadius: "var(--radius-md)",
                border: "1px solid var(--border-strong)",
                backgroundColor: "var(--bg-surface)",
                color: "var(--text-primary)",
                fontSize: 13.5,
                outline: "none",
              }}
            />
          </div>
          <button type="submit" className="btn btn-primary" style={{ padding: "0 18px" }}>
            <span>Ask</span>
            <ArrowRight size={14} />
          </button>
        </form>

        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginTop: 12 }}>
          <span style={{ fontSize: 11.5, color: "var(--text-muted)", fontWeight: 500 }}>Try asking:</span>
          {promptSuggestions.map((prompt, i) => (
            <button
              key={i}
              type="button"
              className="btn btn-sm btn-pill"
              style={{ fontSize: 11.5, padding: "3px 10px", backgroundColor: "var(--bg-surface)" }}
              onClick={() => onNavigate("assistant", prompt)}
            >
              {prompt}
            </button>
          ))}
        </div>
      </div>

      {/* Simulated Equity Performance & Market Snapshot */}
      <div className="grid-2">
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <div>
              <div style={{ fontWeight: 600, fontSize: 14 }}>Strategy Reference Trajectory</div>
              <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                Historical backtest equity curve net of NSE costs ({overview?.performance_chart_meta?.date_range || "2026"})
              </div>
            </div>
            <div style={{ display: "flex", gap: 4 }}>
              {(["1W", "1M", "3M", "ALL"] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  className={`btn btn-sm ${timeRange === r ? "btn-primary" : ""}`}
                  style={{ padding: "2px 8px", fontSize: 11 }}
                  onClick={() => setTimeRange(r)}
                >
                  {r}
                </button>
              ))}
            </div>
          </div>

          <div style={{ height: 175, width: "100%" }}>
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="equityFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#4f46e5" stopOpacity={0.2} />
                    <stop offset="95%" stopColor="#4f46e5" stopOpacity={0.0} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="date" stroke="#94a3b8" fontSize={10} tickLine={false} />
                <YAxis
                  stroke="#94a3b8"
                  fontSize={10}
                  tickLine={false}
                  domain={["auto", "auto"]}
                  tickFormatter={(v) => `₹${(v / 1000).toFixed(0)}k`}
                />
                <RechartsTooltip
                  formatter={(val: any) => [formatInr(val), "Portfolio Value"]}
                  labelFormatter={(lbl) => `Date: ${lbl}`}
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    border: "none",
                    borderRadius: 8,
                    color: "#f8fafc",
                    fontSize: 12,
                  }}
                />
                <Area type="monotone" dataKey="equity" stroke="#4f46e5" strokeWidth={2} fillOpacity={1} fill="url(#equityFill)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5, color: "var(--text-secondary)", marginTop: 8, paddingTop: 8, borderTop: "1px solid var(--border-subtle)" }}>
            <span>
              Net Cumulative Return:{" "}
              <strong className={overallPnl >= 0 ? "text-positive" : "text-negative"}>
                {overallPnl >= 0 ? "+" : ""}{formatNum(overallPnlPct, 2)}%
              </strong>
            </span>
            <span>
              <EducationalTerm term="Max Drawdown" />: <strong>{formatNum(computedMaxDd, 2)}%</strong>
            </span>
          </div>
        </div>

        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <div>
              <div style={{ fontWeight: 600, fontSize: 14 }}>Benchmark Regime (NIFTY 50)</div>
              <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>NSE Cash Index Reference</div>
            </div>
            <StatusBadge status={marketRegime} />
          </div>

          <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
            <div className="stat-value num">{niftyCloseDisplay}</div>
            {niftyChgPct !== null && (
              <span className={`badge ${niftyChgPct >= 0 ? "badge-success" : "badge-danger"}`} style={{ fontSize: 11 }}>
                {niftyChgPct >= 0 ? <TrendingUp size={11} /> : <TrendingDown size={11} />}{" "}
                {niftyChgPct >= 0 ? "+" : ""}{formatNum(niftyChgPct, 2)}%
              </span>
            )}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
            Latest EOD Settlement: <strong>{niftyRefDate}</strong>
          </div>

          <div style={{ marginTop: 14, padding: "10px 12px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", fontSize: 12, lineHeight: 1.45 }}>
            <strong>Market Intelligence:</strong> Index trend is categorized as <strong>{marketRegime}</strong>. Strategy research (PS-07/PS-11) enforces capital preservation until out-of-sample promotion criteria clear.
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 12 }}>
            <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              {activeConstituents}/{expectedConstituents} Active NSE Constituents
            </span>
            <button
              type="button"
              className="btn btn-sm"
              style={{ border: "none", color: "var(--accent-primary)", padding: 0 }}
              onClick={() => onNavigate("research")}
            >
              <span>Explore Research Subsystems</span>
              <ExternalLink size={12} style={{ marginLeft: 4 }} />
            </button>
          </div>
        </div>
      </div>

      {/* 3. SECTION 2: Your Holdings Section */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14, flexWrap: "wrap", gap: 8 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <div style={{ fontWeight: 700, fontSize: 16 }}>Your Holdings</div>
              <span className="badge badge-paper">{positions.length} Active Position{positions.length === 1 ? "" : "s"}</span>
            </div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
              Actual stock positions currently held in your paper trading portfolio with real-time valuation & stop protection
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              Invested Capital: <strong>{formatInr(investedValue)}</strong>
            </span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => onNavigate("portfolio")}
            >
              <span>Manage Portfolio</span>
              <ChevronRight size={13} />
            </button>
          </div>
        </div>

        {positions.length === 0 ? (
          <EmptyStateClean
            title="No Open Holdings"
            description={`Your simulated portfolio currently holds 100% in available cash (${formatInr(cashBalance)}). Ask the AI assistant to scan NIFTY 50 candidates or evaluate strategy setups.`}
            actionText="Find Opportunities with AI"
            onAction={() => onNavigate("assistant", "Tell me what stocks I should trade tomorrow.")}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Stock Symbol & Company</th>
                  <th>Quantity</th>
                  <th>Avg Entry Price</th>
                  <th>Latest Available Price</th>
                  <th>Current Market Value</th>
                  <th>Unrealized P&L</th>
                  <th>Protective Stop Status</th>
                  <th>Position Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((pos) => {
                  const qty = pos.quantity ?? pos.net_quantity ?? 0;
                  const avgEntry = pos.average_entry_price ?? 0;
                  const pnl = pos.unrealized_pnl ?? 0;
                  const investedCost = qty * avgEntry;
                  const marketVal = investedCost + pnl;
                  const currentPx = qty > 0 ? marketVal / qty : avgEntry;
                  const pnlPct = investedCost > 0 ? (pnl / investedCost) * 100 : 0;
                  const isPos = pnl >= 0;

                  // Find matching open protective stop order
                  const stopOrder = openOrders.find(
                    (ord: any) =>
                      ord.symbol === pos.symbol &&
                      (ord.order_type === "STOP_MARKET" || ord.side === "SELL")
                  );

                  return (
                    <tr key={pos.position_id || pos.symbol}>
                      <td>
                        <div style={{ fontWeight: 600, fontSize: 13.5 }}>{pos.symbol}</div>
                        <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                          {getCompanyName(pos.symbol)}
                        </div>
                      </td>
                      <td className="num">{qty} shares</td>
                      <td className="num">{formatInr(avgEntry)}</td>
                      <td className="num">{formatInr(currentPx)}</td>
                      <td className="num">
                        <strong>{formatInr(marketVal)}</strong>
                      </td>
                      <td>
                        <span className={`badge ${isPos ? "badge-success" : "badge-danger"}`}>
                          {isPos ? "+" : ""}{formatInr(pnl)} ({isPos ? "+" : ""}{formatNum(pnlPct, 2)}%)
                        </span>
                      </td>
                      <td>
                        {stopOrder ? (
                          <span className="badge badge-paper" title={`Stop Order ID: ${stopOrder.order_id}`}>
                            <ShieldCheck size={11} /> Protected: SELL STOP @ ₹{formatNum(stopOrder.trigger_price, 2)}
                          </span>
                        ) : (
                          <span className="badge badge-warn">
                            <ShieldAlert size={11} /> No Active Stop
                          </span>
                        )}
                      </td>
                      <td>
                        <span className="badge badge-ok">OPEN</span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => onNavigate("assistant", `Explain my position in ${pos.symbol} and review risk.`)}
                        >
                          Ask AI
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 4. SECTION 3: Proper Market Watchlist */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14, flexWrap: "wrap", gap: 12 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <div style={{ fontWeight: 700, fontSize: 16 }}>Market Watchlist</div>
              <span className="badge badge-info">{watchlistDate}</span>
              <span className="badge badge-paper">PS-02 Pre-Market & PS-04 Feed</span>
            </div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
              High-liquidity NIFTY 50 candidates evaluated for momentum, relative strength, and technical setups.
            </div>
          </div>

          {/* Filter Pills */}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {(
              [
                { key: "ALL", label: "All Candidates" },
                { key: "BULLISH", label: "Bullish" },
                { key: "BEARISH", label: "Bearish" },
                { key: "WATCHLIST_ONLY", label: "Watchlist Only" },
                { key: "ELIGIBLE", label: "Eligible for Evaluation" },
                { key: "REJECTED", label: "Rejected" },
              ] as const
            ).map((f) => (
              <button
                key={f.key}
                type="button"
                className={`btn btn-sm ${watchlistFilter === f.key ? "btn-primary" : ""}`}
                style={{ fontSize: 11.5, padding: "3px 10px" }}
                onClick={() => setWatchlistFilter(f.key)}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        {filteredCandidates.length === 0 ? (
          <div style={{ padding: "30px 0", textAlign: "center", color: "var(--text-secondary)" }}>
            <div style={{ fontSize: 14, fontWeight: 600 }}>No Candidates Match This Filter</div>
            <div style={{ fontSize: 12, marginTop: 4 }}>
              Try selecting "All Candidates" or asking the AI assistant to refresh pre-market screening.
            </div>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              style={{ marginTop: 12 }}
              onClick={() => setWatchlistFilter("ALL")}
            >
              Reset Filter
            </button>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Stock</th>
                  <th>Latest Price</th>
                  <th>Trend &amp; Momentum</th>
                  <th>Setup &amp; Rationale</th>
                  <th>Status</th>
                  <th style={{ textAlign: "right" }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {filteredCandidates.map((cand) => {
                  const sym = cand.symbol || "UNKNOWN";
                  const company = cand.company_name || getCompanyName(sym);
                  const price = cand.market_metrics?.close ?? cand.latest_close ?? 0;
                  const rsi = cand.indicator_snapshot?.rsi_14 ?? cand.momentum_metrics?.rsi_14 ?? 0;
                  const macd = cand.indicator_snapshot?.macd ?? cand.momentum_metrics?.macd ?? 0;
                  const rvol = cand.indicator_snapshot?.relative_volume ?? cand.liquidity_metrics?.relative_volume ?? 1.0;
                  const trendClass = cand.trend_metrics?.trend_classification || "BULLISH";
                  const setupType = cand.setup?.setup_type || "MOMENTUM_CONTINUATION";
                  const stratLabel = cand.setup?.recommended_strategy || cand.strategy_id || setupType.toLowerCase();
                  const summary =
                    cand.explanation?.summary ||
                    cand.setup?.observed_facts?.[0] ||
                    `RVOL ${formatNum(rvol, 2)}x with RSI ${formatNum(rsi, 1)}.`;

                  return (
                    <tr key={sym}>
                      <td>
                        <div style={{ fontWeight: 600, fontSize: 13 }}>{sym}</div>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{company}</div>
                      </td>
                      <td className="num">
                        <strong>{formatInr(price)}</strong>
                      </td>
                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
                          <span
                            className={`badge ${
                              trendClass.includes("BULLISH")
                                ? "badge-success"
                                : trendClass.includes("BEARISH")
                                ? "badge-danger"
                                : "badge-paper"
                            }`}
                            style={{ fontSize: 10.5 }}
                          >
                            {trendClass.replace("_", " ")}
                          </span>
                        </div>
                        <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                          RSI <strong>{formatNum(rsi, 1)}</strong> • MACD {formatNum(macd, 1)} • RVOL {formatNum(rvol, 2)}x
                        </div>
                      </td>
                      <td style={{ maxWidth: 280 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 3, flexWrap: "wrap" }}>
                          <span className="badge badge-paper" style={{ fontSize: 10.5 }}>
                            {setupType}
                          </span>
                          <code style={{ fontSize: 11, color: "var(--text-muted)" }}>{stratLabel}</code>
                        </div>
                        <div style={{ fontSize: 11.5, lineHeight: 1.4, color: "var(--text-secondary)" }}>
                          {summary.length > 90 ? `${summary.slice(0, 90)}...` : summary}
                        </div>
                      </td>
                      <td>
                        <span
                          className="badge badge-warn"
                          style={{ fontSize: 10, letterSpacing: "0.02em" }}
                          title="Monitored on watchlist only. Not approved for paper order execution without explicit signal qualification."
                        >
                          WATCHLIST_ONLY
                        </span>
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => onNavigate("assistant", `Evaluate ${sym} for paper trading eligibility and explain risks.`)}
                        >
                          Analyze
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 5. SECTION 4: AI Research Insights Section */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12, flexWrap: "wrap", gap: 8 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Sparkles size={16} color="#6366f1" />
              <div style={{ fontWeight: 700, fontSize: 16 }}>AI Quantitative Research Insights</div>
              <span className="badge badge-info">PS-07 & PS-11 Intelligence</span>
            </div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
              Synthesized algorithmic findings, universe disqualifications, and capital preservation mandates.
            </div>
          </div>
          <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Snapshot: <strong>{watchlistDate}</strong>
          </span>
        </div>

        <div className="grid-3" style={{ marginBottom: 16 }}>
          <div style={{ padding: "12px 14px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)" }}>
            <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 500 }}>Leading Screened Candidates</div>
            <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 4 }}>
              {baseCandidates.slice(0, 3).map((c) => (
                <div key={c.symbol} style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                  <span style={{ fontWeight: 600 }}>{c.symbol}</span>
                  <span className="text-positive">Score: {formatNum(c.score ?? c.scanner_score ?? 0, 1)}/100</span>
                </div>
              ))}
            </div>
            <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 6 }}>
              Top momentum & volume breakout metrics across NIFTY 50 universe.
            </div>
          </div>

          <div style={{ padding: "12px 14px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)" }}>
            <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 500 }}>Screening Rejections ({rejectedCount})</div>
            <div style={{ fontSize: 12.5, marginTop: 6, lineHeight: 1.45 }}>
              <strong>{rejectedCount} of {totalScreenedCount || 50} stocks excluded</strong> during pre-market filtration due to:
            </div>
            <ul style={{ margin: "4px 0 0 16px", padding: 0, fontSize: 11.5, color: "var(--text-secondary)" }}>
              <li>Minimum composite score or quality threshold checks</li>
              <li>Sector concentration caps &amp; watchlist size limits</li>
              <li>Unconfirmed setup alignment or data quality gaps</li>
            </ul>
          </div>

          <div style={{ padding: "12px 14px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)" }}>
            <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 500 }}>PS-11 Adaptive Verdict</div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 6 }}>
              <span className="badge badge-warn" style={{ fontSize: 11.5 }}>{ps11Card?.value || "INSUFFICIENT_EVIDENCE"}</span>
            </div>
            <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 6, lineHeight: 1.4 }}>
              {ps11Card?.sublabel || "Adaptive model evaluated net of costs against equal-weight baseline. Capital preservation enforced."}
            </div>
          </div>
        </div>

        {/* Regulatory & Conceptual Clarification Note */}
        <div style={{ padding: "10px 14px", backgroundColor: "rgba(99, 102, 241, 0.06)", borderLeft: "3px solid #6366f1", borderRadius: 4, fontSize: 12, lineHeight: 1.5 }}>
          <strong>Watchlist vs Approved Order Distinction:</strong> Appearance on the pre-market watchlist represents algorithmic screening interest for observational study only. An approved paper trade requires explicit statistical edge validation under PS-07 backtesting, risk gate clearance, and protective bracket stop placement.
        </div>
      </div>

      {/* 6. SECTION 5: Dedicated Risk Protection Status */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 700, fontSize: 16 }}>Risk Protection Architecture</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
              Independent automated safety controls governing all simulated paper executions
            </div>
          </div>
          <span className="badge badge-paper">Hard Risk Controls</span>
        </div>

        <div className="grid-4">
          <div style={{ padding: 14, backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", border: "1px solid var(--border-subtle)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
              <CheckCircle2 size={16} color="#10b981" />
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-muted)" }}>Risk Engine</div>
            </div>
            <div style={{ fontSize: 16, fontWeight: 700, color: "#10b981" }}>OPERATIONAL</div>
            <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 4 }}>
              Pre-trade compliance gate validates position sizing & volatility limits.
            </div>
          </div>

          <div style={{ padding: 14, backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", border: "1px solid var(--border-subtle)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
              <ShieldCheck size={16} color="#6366f1" />
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-muted)" }}>Daily Loss Limit</div>
            </div>
            <div style={{ fontSize: 16, fontWeight: 700, color: "var(--text-primary)" }}>ENABLED (3.0%)</div>
            <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 4 }}>
              Current loss utilization: <strong>{formatNum(dailyLossPct, 2)}%</strong> ({formatInr(dailyLossUsedInr)} / {formatInr(dailyLossMaxInr)} cap).
            </div>
          </div>

          <div style={{ padding: 14, backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", border: "1px solid var(--border-subtle)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
              {isKillHalted ? <ShieldAlert size={16} color="#ef4444" /> : <CheckCircle2 size={16} color="#10b981" />}
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-muted)" }}>Emergency Kill Switch</div>
            </div>
            <div style={{ fontSize: 16, fontWeight: 700, color: isKillHalted ? "#ef4444" : "#10b981" }}>
              {isKillHalted ? "HALTED" : "NOT ENGAGED"}
            </div>
            <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 4 }}>
              {isKillHalted
                ? "New simulated BUY entries are blocked while existing stops remain active."
                : "Manual and automated kill switch armed & ready to halt all trading."}
            </div>
          </div>

          <div style={{ padding: 14, backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", border: "1px solid var(--border-subtle)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
              <ShieldCheck size={16} color="#6366f1" />
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-muted)" }}>Paper Execution</div>
            </div>
            <div style={{ fontSize: 16, fontWeight: 700, color: "var(--text-primary)" }}>ALLOWED (MockBroker)</div>
            <div style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 4 }}>
              Isolated sandbox execution only. Zero real-money or exchange exposure.
            </div>
          </div>
        </div>
      </div>

      {/* 7. Recent Activity Feed */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 14 }}>Recent Activity & Journal Logs</div>
            <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              Latest agent research decisions and simulated orders
            </div>
          </div>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => onNavigate("activity")}
          >
            <span>View All Activity</span>
            <ChevronRight size={13} />
          </button>
        </div>

        {recentSessions.length === 0 ? (
          <div style={{ padding: "20px 0", textAlign: "center", color: "var(--text-secondary)", fontSize: 13 }}>
            No recent research sessions. Click "Ask QuantBench AI Assistant" to start your first research session!
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {recentSessions.slice(0, 4).map((sess) => {
              const isTrade = sess.final_action === "PAPER_BUY";
              return (
                <div
                  key={sess.session_id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "10px 12px",
                    backgroundColor: "var(--bg-hover)",
                    borderRadius: "var(--radius-md)",
                    gap: 12,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
                    <div
                      style={{
                        width: 32,
                        height: 32,
                        borderRadius: "50%",
                        backgroundColor: isTrade ? "var(--emerald-subtle)" : "var(--bg-surface)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        color: isTrade ? "var(--emerald-text)" : "var(--text-secondary)",
                        flexShrink: 0,
                      }}
                    >
                      {isTrade ? <TrendingUp size={16} /> : <Activity size={16} />}
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 600, fontSize: 13, textOverflow: "ellipsis", overflow: "hidden", whiteSpace: "nowrap" }}>
                        {sess.user_objective?.slice(0, 65) || "Autonomous Market Analysis"}...
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                        {sess.created_at_utc?.slice(0, 16).replace("T", " ")} UTC • {sess.execution_mode}
                      </div>
                    </div>
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                    <StatusBadge status={sess.final_action || sess.status} />
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onNavigate("activity")}
                    >
                      Inspect
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
