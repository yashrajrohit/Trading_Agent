import React, { useState } from "react";
import { HelpCircle, ChevronDown, ChevronUp, AlertCircle, CheckCircle2, Shield, Info } from "lucide-react";
import { formatInr, formatNum } from "./Common";

// ----------------------------------------------------------------------
// 1. Beginner-Friendly Financial Glossary / Educational Term Tooltip
// ----------------------------------------------------------------------

export const GLOSSARY: Record<string, string> = {
  "CAGR": "Compound Annual Growth Rate — the average yearly rate at which an investment grows over a specific period.",
  "Max Drawdown": "The largest peak-to-trough decline experienced by a portfolio before a new peak is achieved. Shows downside risk.",
  "Maximum Drawdown": "The largest peak-to-trough decline experienced by a portfolio before a new peak is achieved.",
  "Unrealized P&L": "Paper profit or loss on open positions that have not yet been closed. Value changes as market prices move.",
  "Realized P&L": "Profit or loss locked in from positions that have been exited/closed.",
  "Walk-Forward": "A robust quantitative testing technique where a strategy is validated on out-of-sample time periods it was not trained on.",
  "Walk-Forward Testing": "Validating strategies on unseen future market windows to prevent curve-fitting and false optimism.",
  "Protective Stop": "A simulated order intended to limit losses if the market moves against a position. Helps preserve capital.",
  "Stop Loss": "A pre-set exit threshold to automatically cut losses if price falls below this point.",
  "Buy and Hold": "A benchmark where the same capital is invested in the underlying asset for the entire duration.",
  "Sharpe Ratio": "A measure of risk-adjusted return. Above 1.0 is considered good; negative means return didn't beat risk-free rate.",
  "Paper Trading": "Simulated trading using live or historical market data without any real money or external brokers.",
  "Kill Switch": "An emergency safety control that immediately halts all new simulated buy orders to protect portfolio cash.",
};

export const EducationalTerm: React.FC<{ term: string; children?: React.ReactNode }> = ({ term, children }) => {
  const [show, setShow] = useState(false);
  const definition = GLOSSARY[term] || GLOSSARY[Object.keys(GLOSSARY).find(k => k.toLowerCase() === term.toLowerCase()) || ""] || "Financial concept used in quantitative portfolio analysis.";

  return (
    <span
      className="tooltip-term"
      title={`${term}: ${definition}`}
      aria-label={`${term}: ${definition}`}
      onMouseEnter={() => setShow(true)}
      onMouseLeave={() => setShow(false)}
      onClick={() => setShow(!show)}
      style={{ position: "relative", display: "inline-flex", alignItems: "center", cursor: "help" }}
    >
      <span>{children || term}</span>
      <HelpCircle size={12} color="#94a3b8" style={{ marginLeft: 3 }} aria-hidden="true" />
      {show && (
        <span
          role="tooltip"
          style={{
            position: "absolute",
            bottom: "100%",
            left: "50%",
            transform: "translateX(-50%)",
            marginBottom: 6,
            width: 240,
            padding: "8px 12px",
            backgroundColor: "#0f172a",
            color: "#f8fafc",
            fontSize: 11.5,
            lineHeight: 1.4,
            borderRadius: 8,
            boxShadow: "0 10px 15px -3px rgba(0,0,0,0.2)",
            zIndex: 100,
            pointerEvents: "none",
            textAlign: "left",
          }}
        >
          <strong>{term}:</strong> {definition}
        </span>
      )}
    </span>
  );
};

// ----------------------------------------------------------------------
// 2. Consumer Hero Balance Card
// ----------------------------------------------------------------------

export interface HeroBalanceProps {
  totalEquity: number;
  cashBalance: number;
  todayPnl: number;
  todayPnlPct: number;
  investedValue: number;
  unrealizedPnl?: number;
  isPaper?: boolean;
}

export const HeroBalanceCard: React.FC<HeroBalanceProps> = ({
  totalEquity,
  cashBalance,
  todayPnl,
  todayPnlPct,
  investedValue,
  unrealizedPnl = 0,
  isPaper = true,
}) => {
  const isPositive = todayPnl >= 0;
  const totalSafe = totalEquity > 0 ? totalEquity : cashBalance + investedValue;
  const investedPct = totalSafe > 0 ? Math.min(100, Math.max(0, (investedValue / totalSafe) * 100)) : 0;
  const cashPct = Math.max(0, 100 - investedPct);

  return (
    <div className="card card-hero" style={{ marginBottom: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: 16 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span className="stat-label">
              Total Portfolio Value
              <EducationalTerm term="Paper Trading" />
            </span>
            {isPaper && (
              <span className="badge badge-paper">
                <Shield size={11} /> SIMULATED ACCOUNT
              </span>
            )}
          </div>
          <div className="stat-value-lg num" style={{ marginTop: 4 }}>
            {formatInr(totalEquity)}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 8 }}>
            <span
              className={`badge ${isPositive ? "badge-success" : "badge-danger"}`}
              style={{ fontSize: 12, padding: "4px 9px" }}
            >
              {isPositive ? "+" : ""}{formatInr(todayPnl)} ({isPositive ? "+" : ""}{formatNum(todayPnlPct, 2)}%)
            </span>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>Unrealized P&amp;L</span>
          </div>
        </div>

        <div style={{ display: "flex", gap: 28, flexWrap: "wrap" }}>
          <div>
            <div className="stat-label">Available Cash ({formatNum(cashPct, 0)}%)</div>
            <div className="stat-value num" style={{ fontSize: 19 }}>{formatInr(cashBalance)}</div>
            <div className="stat-sub">Ready for allocation</div>
          </div>
          <div>
            <div className="stat-label">Invested ({formatNum(investedPct, 0)}%)</div>
            <div className="stat-value num" style={{ fontSize: 19 }}>{formatInr(investedValue)}</div>
            <div className="stat-sub">
              <EducationalTerm term="Unrealized P&L" />:{" "}
              <span className={unrealizedPnl >= 0 ? "text-positive" : "text-negative"}>
                {unrealizedPnl >= 0 ? "+" : ""}{formatInr(unrealizedPnl)}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Allocation bar: visual Cash vs Invested split */}
      <div className="alloc-bar-track" aria-label="Portfolio Cash vs Invested Split">
        <div className="alloc-bar-invested" style={{ width: `${investedPct}%` }} title={`Invested: ${formatNum(investedPct, 1)}%`} />
        <div className="alloc-bar-cash" style={{ width: `${cashPct}%` }} title={`Cash: ${formatNum(cashPct, 1)}%`} />
      </div>
    </div>
  );
};

// ----------------------------------------------------------------------
// 3. Progressive Disclosure Box (Advanced Quant Technical Details)
// ----------------------------------------------------------------------

export const AdvancedDetails: React.FC<{
  title?: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}> = ({ title = "Show Technical & Quantitative Details", defaultOpen = false, children }) => {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div className="disclosure-box">
      <button
        type="button"
        className="disclosure-trigger"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
      >
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Info size={14} color="#6366f1" aria-hidden="true" />
          <span>{title}</span>
        </span>
        {open ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
      </button>
      {open && <div className="disclosure-content">{children}</div>}
    </div>
  );
};

// ----------------------------------------------------------------------
// 4. Clean Empty State
// ----------------------------------------------------------------------

export const EmptyStateClean: React.FC<{
  title: string;
  description: string;
  actionText?: string;
  onAction?: () => void;
  icon?: React.ReactNode;
}> = ({ title, description, actionText, onAction, icon }) => (
  <div
    className="card"
    style={{
      textAlign: "center",
      padding: "48px 24px",
      display: "flex",
      flexDirection: "column",
      alignItems: "center",
      justifyContent: "center",
      gap: 12,
    }}
  >
    <div
      style={{
        width: 48,
        height: 48,
        borderRadius: "50%",
        backgroundColor: "var(--bg-hover)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        color: "var(--accent-primary)",
      }}
    >
      {icon || <AlertCircle size={24} />}
    </div>
    <div style={{ fontSize: 16, fontWeight: 700, color: "var(--text-primary)" }}>{title}</div>
    <div style={{ fontSize: 13, color: "var(--text-secondary)", maxWidth: 420 }}>{description}</div>
    {actionText && onAction && (
      <button type="button" className="btn btn-primary" onClick={onAction} style={{ marginTop: 8 }}>
        {actionText}
      </button>
    )}
  </div>
);

// ----------------------------------------------------------------------
// 5. Confirmation Modal
// ----------------------------------------------------------------------

export const ConfirmationModal: React.FC<{
  isOpen: boolean;
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  isDanger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}> = ({
  isOpen,
  title,
  message,
  confirmText = "Confirm",
  cancelText = "Cancel",
  isDanger = false,
  onConfirm,
  onCancel,
}) => {
  if (!isOpen) return null;

  return (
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
      onClick={onCancel}
    >
      <div
        className="card"
        style={{
          width: "100%",
          maxWidth: 440,
          margin: 0,
          boxShadow: "var(--shadow-lg)",
          backgroundColor: "var(--bg-surface)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
          {isDanger ? <AlertCircle size={20} color="#e11d48" /> : <Info size={20} color="#4f46e5" />}
          <div style={{ fontSize: 16, fontWeight: 700 }}>{title}</div>
        </div>
        <div style={{ fontSize: 13, color: "var(--text-secondary)", marginBottom: 20, lineHeight: 1.5 }}>
          {message}
        </div>
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 10 }}>
          <button type="button" className="btn" onClick={onCancel}>
            {cancelText}
          </button>
          <button
            type="button"
            className={`btn ${isDanger ? "btn-danger" : "btn-primary"}`}
            onClick={onConfirm}
          >
            {confirmText}
          </button>
        </div>
      </div>
    </div>
  );
};

// ----------------------------------------------------------------------
// 6. Robust Error Boundary to Prevent Blank Screens
// ----------------------------------------------------------------------

export interface ErrorBoundaryProps {
  children: React.ReactNode;
  fallbackTitle?: string;
  onReset?: () => void;
}

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  constructor(props: ErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error("ErrorBoundary caught rendering error:", error, errorInfo);
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null });
    if (this.props.onReset) this.props.onReset();
  };

  render() {
    if (this.state.hasError) {
      return (
        <div
          className="card"
          style={{
            padding: 20,
            borderColor: "var(--rose-border)",
            backgroundColor: "var(--rose-subtle)",
            margin: "12px 0",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8, color: "var(--rose-text)" }}>
            <AlertCircle size={18} />
            <strong style={{ fontSize: 14 }}>
              {this.props.fallbackTitle || "Error Rendering Component"}
            </strong>
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginBottom: 12, lineHeight: 1.5 }}>
            {this.state.error?.message || "An unexpected error occurred while displaying this section."}
          </div>
          <button type="button" className="btn btn-sm" onClick={this.handleReset}>
            Retry View
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

