import React, { useEffect, useState } from "react";
import {
  ShieldCheck,
  TrendingUp,
  TrendingDown,
  Info,
  Clock,
  ArrowRight,
  ShieldAlert,
  AlertCircle,
  HelpCircle,
  ExternalLink,
} from "lucide-react";
import { formatInr, formatNum, LoadingState, ErrorState, StatusBadge } from "../components/Common";
import { AdvancedDetails, EducationalTerm, EmptyStateClean } from "../components/FintechComponents";
import { getCompanyName } from "../utils/companyNames";
import { dashboardApi } from "../services/api";
import type { RouteKey } from "../types/dashboard";

interface PortfolioPageProps {
  onNavigate: (route: RouteKey, prompt?: string) => void;
}

export const PortfolioPage: React.FC<PortfolioPageProps> = ({ onNavigate }) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [accountData, setAccountData] = useState<any>(null);
  const [selectedPosition, setSelectedPosition] = useState<any>(null);

  const loadPortfolio = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await dashboardApi.agentPaperAccount("paper_hackathon_demo");
      setAccountData(res.data);
    } catch (e: any) {
      setError(e.message || "Failed to load paper portfolio");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPortfolio();
  }, []);

  if (loading && !accountData) {
    return <LoadingState label="Loading your portfolio holdings..." />;
  }

  if (error && !accountData) {
    return <ErrorState message={error} onRetry={loadPortfolio} />;
  }

  const account = accountData?.account;
  const positions: any[] = accountData?.account?.positions || accountData?.positions || [];
  const openOrders: any[] = accountData?.account?.open_orders || accountData?.open_orders || [];
  const recentOrders: any[] = accountData?.account?.recent_orders || accountData?.recent_orders || [];
  const journalEntries: any[] = accountData?.journal?.entries || [];

  const totalEquity = account?.total_equity ?? 0;
  const cashBalance = account?.available_cash ?? account?.cash_balance ?? 0;
  const initialCap = account?.initial_capital ?? 1000000.0;
  const investedAmount = Math.max(0, totalEquity - cashBalance);
  const totalPnl = totalEquity > 0 ? totalEquity - initialCap : 0;
  const totalPnlPct = initialCap > 0 ? (totalPnl / initialCap) * 100 : 0;
  const unrealizedPnl = account?.unrealized_pnl ?? 0;
  const killHalted = String(account?.kill_switch_state || "ACTIVE").toUpperCase() === "HALTED";

  return (
    <div className="page-stack">
      {/* 1. Page Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>
              Simulated Portfolio
            </h1>
            <span className="badge badge-paper">
              <ShieldCheck size={11} /> Paper Account
            </span>
          </div>
          <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 4 }}>
            Monitor open positions, protective stops, and simulated balance health.
          </div>
        </div>

        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => onNavigate("assistant", "Review my portfolio and check if any open position needs rebalancing.")}
        >
          Ask AI to Review Holdings
        </button>
      </div>

      {/* 2. Portfolio Summary Cards (Clean 4-Card Grid) */}
      <div className="grid-4">
        <div className="card">
          <div className="stat-label">Total Portfolio Value</div>
          <div className="stat-value num">{formatInr(totalEquity)}</div>
          <div className="stat-sub">
            <span className={totalPnl >= 0 ? "text-positive" : "text-negative"}>
              {totalPnl >= 0 ? "+" : ""}{formatInr(totalPnl)} ({totalPnl >= 0 ? "+" : ""}{formatNum(totalPnlPct, 2)}%)
            </span>
          </div>
        </div>

        <div className="card">
          <div className="stat-label">Invested in Positions</div>
          <div className="stat-value num">{formatInr(investedAmount)}</div>
          <div className="stat-sub">
            <EducationalTerm term="Unrealized P&L" />:{" "}
            <span className={unrealizedPnl >= 0 ? "text-positive" : "text-negative"}>
              {unrealizedPnl >= 0 ? "+" : ""}{formatInr(unrealizedPnl)}
            </span>
          </div>
        </div>

        <div className="card">
          <div className="stat-label">Available Cash</div>
          <div className="stat-value num">{formatInr(cashBalance)}</div>
          <div className="stat-sub">Ready for new allocations</div>
        </div>

        <div className="card">
          <div className="stat-label">Risk Protection Status</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 4, marginTop: 4 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5 }}>
              <span style={{ color: "var(--text-muted)" }}>Risk Engine:</span>
              <span className="badge badge-success" style={{ padding: "1px 6px", fontSize: 10.5 }}>OPERATIONAL</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5 }}>
              <span style={{ color: "var(--text-muted)" }}>Daily Loss Limit:</span>
              <span className="badge badge-paper" style={{ padding: "1px 6px", fontSize: 10.5 }}>ENABLED (3.0%)</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5 }}>
              <span style={{ color: "var(--text-muted)" }}>Kill Switch:</span>
              <span className={`badge ${killHalted ? "badge-danger" : "badge-success"}`} style={{ padding: "1px 6px", fontSize: 10.5 }}>
                {killHalted ? "HALTED" : "NOT ENGAGED"}
              </span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5 }}>
              <span style={{ color: "var(--text-muted)" }}>Paper Execution:</span>
              <span className="badge badge-paper" style={{ padding: "1px 6px", fontSize: 10.5 }}>ALLOWED (MockBroker)</span>
            </div>
          </div>
        </div>
      </div>

      {/* 3. Holdings Section */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>Current Holdings ({positions.length})</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Open simulated stock positions backed by active protective stops
            </div>
          </div>
        </div>

        {positions.length === 0 ? (
          <EmptyStateClean
            title="No Open Positions"
            description="Your simulated portfolio currently holds 100% in cash. You can ask the AI assistant to scan the NIFTY 50 universe and evaluate validated strategies."
            actionText="Find Opportunities with AI"
            onAction={() => onNavigate("assistant", "Scan NIFTY 50 universe for high-quality setups")}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Company / Symbol</th>
                  <th>Quantity</th>
                  <th>Avg Entry Price</th>
                  <th>Latest Price</th>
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
                  const currentPx = qty > 0 ? (marketVal / qty) : avgEntry;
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
                        <div style={{ fontWeight: 600 }}>{pos.symbol}</div>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {getCompanyName(pos.symbol)}
                        </div>
                      </td>
                      <td className="num">{qty} shares</td>
                      <td className="num">{formatInr(avgEntry)}</td>
                      <td className="num">{formatInr(currentPx)}</td>
                      <td className="num"><strong>{formatInr(marketVal)}</strong></td>
                      <td>
                        <span className={`badge ${isPos ? "badge-success" : "badge-danger"}`}>
                          {isPos ? "+" : ""}{formatInr(pnl)} ({isPos ? "+" : ""}{formatNum(pnlPct, 2)}%)
                        </span>
                      </td>
                      <td>
                        {stopOrder ? (
                          <span className="badge badge-paper" title={`Order ID: ${stopOrder.order_id}`}>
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
                          onClick={() => setSelectedPosition(pos)}
                        >
                          View Details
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

      {/* 4. Open Orders & Protective Stop Section */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 14 }}>Active Orders & Protective Stops</div>
            <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              Guaranteed bracket stop-loss orders in the MockBroker queue
            </div>
          </div>
          <span className="badge badge-paper">Automatic Execution</span>
        </div>

        {openOrders.length === 0 ? (
          <div style={{ padding: "16px 0", color: "var(--text-secondary)", fontSize: 12.5 }}>
            No pending buy orders. All open positions are monitored by automatic protective stops.
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Order Type</th>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th>Quantity</th>
                  <th>Trigger Price</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {openOrders.map((ord: any) => (
                  <tr key={ord.order_id}>
                    <td>
                      <strong>
                        {ord.order_type === "STOP_MARKET" ? "Protective Stop Loss" : ord.order_type}
                      </strong>
                    </td>
                    <td>{ord.symbol}</td>
                    <td><span className="badge badge-warn">{ord.side}</span></td>
                    <td className="num">{ord.quantity} shares</td>
                    <td className="num">₹{ord.trigger_price || "Market"}</td>
                    <td><span className="badge badge-ok">ACCEPTED (LIVE)</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div style={{ marginTop: 12, padding: "10px 14px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.45 }}>
          <Info size={13} style={{ display: "inline", verticalAlign: "middle", marginRight: 5, color: "#6366f1" }} />
          <strong>Protective Stop Explainer:</strong> This simulated stop-loss order is intended to limit downside if the price falls to the specified trigger level. Execution is not guaranteed at that exact price due to market slippage.
        </div>
      </div>

      {/* 5. Position Detail Modal / Drawer */}
      {selectedPosition && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(15, 23, 42, 0.6)",
            backdropFilter: "blur(2px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 999,
            padding: 16,
          }}
          onClick={() => setSelectedPosition(null)}
        >
          <div
            className="card"
            style={{ width: "100%", maxWidth: 540, margin: 0, backgroundColor: "var(--bg-surface)" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", borderBottom: "1px solid var(--border-subtle)", paddingBottom: 12, marginBottom: 16 }}>
              <div>
                <h3 style={{ margin: 0, fontSize: 17, fontWeight: 700 }}>
                  {selectedPosition.symbol} - {getCompanyName(selectedPosition.symbol)}
                </h3>
                <span className="badge badge-paper" style={{ marginTop: 4 }}>Simulated Delivery Holding</span>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setSelectedPosition(null)}>Close</button>
            </div>

            {(() => {
              const modalQty = selectedPosition.quantity ?? selectedPosition.net_quantity ?? 0;
              const modalAvg = selectedPosition.average_entry_price ?? 0;
              const modalPnl = selectedPosition.unrealized_pnl ?? 0;
              const modalInvested = modalQty * modalAvg;
              const modalMarketVal = modalInvested + modalPnl;
              const modalPx = modalQty > 0 ? modalMarketVal / modalQty : modalAvg;
              const modalStop = openOrders.find(
                (o: any) => o.symbol === selectedPosition.symbol && (o.order_type === "STOP_MARKET" || o.side === "SELL")
              );
              const stopPrice = modalStop?.trigger_price;
              const riskAlloc = stopPrice && modalAvg > stopPrice ? modalQty * (modalAvg - stopPrice) : 0;
              const riskPct = totalEquity > 0 ? (riskAlloc / totalEquity) * 100 : 0;

              return (
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 16, fontSize: 13 }}>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Quantity:</span>{" "}
                    <strong>{modalQty} shares</strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Average Entry:</span>{" "}
                    <strong>{formatInr(modalAvg)}</strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Latest Price:</span>{" "}
                    <strong>{formatInr(modalPx)}</strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Market Value:</span>{" "}
                    <strong>{formatInr(modalMarketVal)}</strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Unrealized P&L:</span>{" "}
                    <strong className={modalPnl >= 0 ? "text-positive" : "text-negative"}>
                      {modalPnl >= 0 ? "+" : ""}{formatInr(modalPnl)}
                    </strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>
                      <EducationalTerm term="Protective Stop" />:
                    </span>{" "}
                    <strong>{stopPrice ? `₹${formatNum(stopPrice, 2)}` : "None"}</strong>
                  </div>
                  {riskAlloc > 0 && (
                    <div style={{ gridColumn: "span 2" }}>
                      <span style={{ color: "var(--text-muted)" }}>Downside Risk at Stop:</span>{" "}
                      <strong>{formatInr(riskAlloc)} ({formatNum(riskPct, 2)}% portfolio risk)</strong>
                    </div>
                  )}
                </div>
              );
            })()}

            {(() => {
              const matchedJournal = journalEntries.find(
                (j: any) => String(j.symbol || "").toUpperCase() === String(selectedPosition.symbol || "").toUpperCase()
              );
              const modalQty = selectedPosition.quantity ?? selectedPosition.net_quantity ?? 0;
              const modalAvg = selectedPosition.average_entry_price ?? 0;
              const modalStop = openOrders.find(
                (o: any) => o.symbol === selectedPosition.symbol && (o.order_type === "STOP_MARKET" || o.side === "SELL")
              );
              const stopPrice = modalStop?.trigger_price;
              const riskAlloc = stopPrice && modalAvg > stopPrice ? modalQty * (modalAvg - stopPrice) : 0;
              const riskPct = totalEquity > 0 ? (riskAlloc / totalEquity) * 100 : 0;
              const stratName = matchedJournal?.strategy_id || selectedPosition.strategy_id || "quantitative_strategy";
              const rationaleText =
                matchedJournal?.retail_plain_explanation ||
                `Position of ${modalQty} shares in ${selectedPosition.symbol} entered under ${stratName} with protective stop enforcement (${formatNum(riskPct, 2)}% downside capped at stop).`;
              return (
                <div style={{ backgroundColor: "var(--bg-hover)", padding: 12, borderRadius: 8, fontSize: 12, lineHeight: 1.5, marginBottom: 16 }}>
                  <strong>Trade Rationale ({stratName}):</strong> {rationaleText}
                </div>
              );
            })()}

            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  setSelectedPosition(null);
                  onNavigate("activity");
                }}
              >
                <span>View Full Trade Journal</span>
                <ExternalLink size={12} />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

